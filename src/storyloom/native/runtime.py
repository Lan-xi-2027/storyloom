"""Direct desktop services shared by native widgets and packaging tests."""

from __future__ import annotations

import asyncio
import contextlib
import os
import threading
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from storyloom.config import LLMConfig, StoryConfig
from storyloom.db import Database
from storyloom.demo import seed_demo
from storyloom.desktop.config import save_desktop_config
from storyloom.promptlab.export import export_items
from storyloom.promptlab.styles import get_style, list_styles
from storyloom.providers.errors import ProviderFailure
from storyloom.providers.image.detect import adopt_local_image_backend
from storyloom.providers.image.registry import create_image
from storyloom.providers.llm.catalog import fetch_models as fetch_provider_models
from storyloom.providers.llm.registry import create_llm
from storyloom.secrets import SecretStore, SecretStoreError, apply_stored_key
from storyloom.secrets import default_secret_path as secret_path
from storyloom.services.agent import AgentService
from storyloom.services.articles import ArticleService
from storyloom.services.backup import export_archive, restore_archive
from storyloom.services.characters import CharacterService
from storyloom.services.characters import extract_characters as extract_profiles
from storyloom.services.images import ImageService
from storyloom.services.outfit import generate_outfit as build_outfit
from storyloom.services.promptlab import PromptService, generate_scenes
from storyloom.services.writing import writing_messages

try:  # The deployment backend is optional for minimal native builds.
    from storyloom.localgen import LocalImageService as _LocalImageService
except ImportError:  # pragma: no cover - only when the backend is absent
    _LocalImageService = None

try:  # LOFTER browser automation is optional when Playwright is absent.
    from storyloom.lofter import LofterService as _LofterService
except ImportError:  # pragma: no cover - only when the integration is absent
    _LofterService = None

try:  # Mobile sync (optional LAN server); FastAPI/uvicorn load only on start().
    from storyloom.mobile import MobileSyncService as _MobileSyncService
except ImportError:  # pragma: no cover - only when the web stack is absent
    _MobileSyncService = None


def _create_localgen(config: StoryConfig) -> Any:
    """Build the local image deployment service, falling back to None on failure."""
    factory = _LocalImageService
    if factory is None:
        return None
    try:
        return factory(config)
    except Exception:
        return None


class NativeRuntime:
    """Own desktop state without FastAPI, uvicorn, sockets, or WebView."""

    def __init__(self, config: StoryConfig):
        self.config = config
        self.secrets = SecretStore(secret_path())
        apply_stored_key(config.llm.api_key_env)
        self.database = Database(config.data_dir)
        self.database.initialize()
        if config.app.demo_mode:
            seed_demo(self.database)
        self.articles = ArticleService(self.database)
        self.characters = CharacterService(self.database)
        self.prompts = PromptService(self.database, config)
        self.images = ImageService(self.database, config)
        self.agent = AgentService(self.database, config)
        self.localgen = _create_localgen(config)
        self.lofter: Any = None
        if _LofterService is not None:
            try:
                self.lofter = _LofterService(config, self.database)
            except Exception:  # keep the workbench usable if the browser layer fails
                self.lofter = None
        self.mobile_sync: Any = None
        if _MobileSyncService is not None:
            try:
                self.mobile_sync = _MobileSyncService(self)
            except Exception:  # keep the workbench usable if the LAN server fails
                self.mobile_sync = None
        self._image_loop = asyncio.new_event_loop()
        self._image_thread = threading.Thread(
            target=self._run_image_loop, name="storyloom-native-images", daemon=True
        )
        self._image_thread.start()

    def _run_image_loop(self) -> None:
        asyncio.set_event_loop(self._image_loop)
        self._image_loop.run_forever()

    @staticmethod
    def run_async(coroutine: Any) -> Any:
        return asyncio.run(coroutine)

    def styles(self) -> list[dict[str, Any]]:
        return [style.model_dump() for style in list_styles(self.config.data_dir)]

    def articles_tree(self, query: str = "") -> list[dict[str, Any]]:
        """Lightweight article + chapter rows for the native library tree."""
        return self.articles.list_tree(query)

    def character_briefs(self, query: str = "") -> list[dict[str, Any]]:
        """Lightweight character rows for native list views."""
        return self.characters.list_brief(query)

    async def write(
        self,
        mode: str,
        text: str,
        instruction: str,
        characters: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[str]:
        provider = create_llm(self.config.llm)
        result = await provider.chat(
            writing_messages(mode, text, instruction, characters),
            stream=True,
        )
        if isinstance(result, str):
            yield result
        else:
            async for token in result:
                yield token

    def extract_characters(self, text: str, article_id: int | None = None) -> list[dict[str, Any]]:
        provider = create_llm(self.config.llm)
        items = self.run_async(extract_profiles(provider, text))
        return self.characters.import_extracted(items, article_id)

    def extract_characters_batch(
        self,
        article_ids: list[int] | None = None,
        progress: Callable[[int, int, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        provider = create_llm(self.config.llm)
        if article_ids is None:
            ids = [int(article["id"]) for article in self.articles.list()]
        else:
            ids = list(dict.fromkeys(int(value) for value in article_ids))
        articles: list[dict[str, Any]] = []
        missing: list[int] = []
        for article_id in ids:
            article = self.articles.get(article_id)
            if article is None:
                missing.append(article_id)
            else:
                articles.append(article)
        result = self.run_async(self.characters.extract_articles(provider, articles, progress))
        if missing:
            result["missing"] = missing
        return result

    def characters_network(self) -> dict[str, Any]:
        return self.characters.network()

    def create_character_relation(self, data: dict[str, Any]) -> dict[str, Any]:
        return self.characters.create_relation(data)

    def update_character_relation(self, relation_id: int, data: dict[str, Any]) -> dict[str, Any]:
        result = self.characters.update_relation(relation_id, data)
        if result is None:
            raise ValueError("Relationship not found.")
        return result

    def delete_character_relation(self, relation_id: int) -> bool:
        return self.characters.delete_relation(relation_id)

    def extract_relations(self) -> dict[str, Any]:
        provider = create_llm(self.config.llm)
        return self.run_async(self.characters.extract_relations(provider))

    def organize_characters(self, use_web: bool = True) -> dict[str, Any]:
        provider = create_llm(self.config.llm)
        return self.run_async(self.characters.organize_characters(provider, use_web=use_web))

    def generate_outfit(
        self,
        character: dict[str, Any],
        image_paths: list[str] | None = None,
        *,
        use_web: bool = True,
        hint: str = "",
        progress: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Generate one character's costume setting from reference images and research."""
        provider = create_llm(self.config.llm)
        offline = bool(self.config.app.demo_mode) or self.config.llm.provider == "demo"
        return self.run_async(
            build_outfit(
                provider,
                character,
                image_paths=image_paths or [],
                use_web=use_web and not offline,
                hint=hint,
                progress=progress,
            )
        )

    def merge_characters(self, keep_id: int, merge_ids: list[int]) -> dict[str, Any]:
        return self.characters.merge(keep_id, merge_ids)

    def fetch_models(self, config: LLMConfig | None = None) -> list[str]:
        return self.run_async(fetch_provider_models(config or self.config.llm))

    def has_stored_key(self) -> bool:
        try:
            return bool(self.secrets.get(self.config.llm.api_key_env))
        except SecretStoreError:
            return False

    def store_api_key(self, value: str) -> None:
        name = self.config.llm.api_key_env
        self.secrets.set(name, value)
        os.environ[name] = value

    def clear_api_key(self) -> bool:
        name = self.config.llm.api_key_env
        os.environ.pop(name, None)
        try:
            return self.secrets.delete(name)
        except SecretStoreError:
            return False

    def generate_prompts(
        self,
        source: str,
        style_id: str,
        count: int,
        width: int,
        height: int,
        create_image: bool,
        article_id: int | None = None,
    ) -> dict[str, Any]:
        if (width, height) not in {(1024, 1024), (832, 1216), (1216, 832)}:
            raise ValueError("Choose a supported image size.")
        style = get_style(self.config.data_dir, style_id)
        if style is None:
            raise ValueError("Style not found.")
        characters = self.prompts.reference_characters(source)
        scenes = self.run_async(
            generate_scenes(
                create_llm(self.config.llm), source, style, count, characters=characters
            )
        )
        return self.prompts.persist(
            source, style, scenes, article_id, None, width, height, create_image
        )

    def update_prompt(self, item_id: int, values: dict[str, Any]) -> dict[str, Any]:
        result = self.prompts.update_item(item_id, values)
        if result is None:
            raise ValueError("Prompt item not found.")
        return result

    def export_prompts(self, run_id: int, fmt: str, english_only: bool) -> str:
        result = self.prompts.get_run(run_id)
        if result is None:
            raise ValueError("Prompt run not found.")
        return export_items(result["items"], fmt, english_only)[0]

    def generate_image(self, payload: dict[str, Any]) -> dict[str, Any]:
        future = asyncio.run_coroutine_threadsafe(self.images.generate(payload), self._image_loop)
        return future.result()

    def auto_detect_image_backend(self) -> str | None:
        """Use a reachable local backend and remember it for later launches."""
        provider = adopt_local_image_backend(self.config)
        if provider is None:
            return None
        if self.config.source_path is not None:
            with contextlib.suppress(OSError):
                save_desktop_config(self.config, self.config.source_path)
        return provider

    def agent_sessions(self) -> list[dict[str, Any]]:
        return self.agent.list_sessions()

    def create_agent_session(
        self, title: str = "", article_id: int | None = None
    ) -> dict[str, Any]:
        return self.agent.create_session(title, article_id)

    def agent_session(self, session_id: int) -> dict[str, Any] | None:
        return self.agent.get_session(session_id)

    def delete_agent_session(self, session_id: int) -> bool:
        return self.agent.delete_session(session_id)

    async def agent_reply(
        self,
        session_id: int,
        content: str,
        article_id: int | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        try:
            async for event in self.agent.stream_reply(
                session_id,
                content,
                article_id=article_id,
                should_cancel=should_cancel,
            ):
                yield event
        except ProviderFailure as exc:
            yield {"type": "error", "kind": exc.kind, "message": exc.kind}
        except ValueError as exc:
            yield {"type": "error", "kind": "agent", "message": str(exc)[:500]}

    def test_llm(self) -> dict[str, Any]:
        return self.run_async(create_llm(self.config.llm).health())

    def test_image(self) -> dict[str, Any]:
        if self.config.image.provider == "none":
            self.auto_detect_image_backend()
        if self.config.image.provider == "none":
            return {
                "ok": False,
                "kind": "disabled",
                "detail": "Image generation is disabled. No local ComfyUI (127.0.0.1:8188) or "
                "A1111 (127.0.0.1:7860) was detected. Start one or select a backend in Settings.",
            }
        return self.run_async(create_image(self.config.image, self.config).health())

    def export_backup(self) -> bytes:
        return export_archive(self.database, self.config)

    def restore_backup(self, content: bytes) -> dict[str, Any]:
        return restore_archive(self.database, content)

    async def _cancel_image_tasks(self) -> None:
        current = asyncio.current_task()
        tasks = [
            task
            for task in asyncio.all_tasks(self._image_loop)
            if task is not current and not task.done()
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def close(self) -> None:
        lofter = getattr(self, "lofter", None)
        if lofter is not None:
            with contextlib.suppress(Exception):
                lofter.close()
            self.lofter = None
        mobile = getattr(self, "mobile_sync", None)
        if mobile is not None:
            with contextlib.suppress(Exception):
                mobile.close()
            self.mobile_sync = None
        if self._image_thread.is_alive():
            future = asyncio.run_coroutine_threadsafe(self._cancel_image_tasks(), self._image_loop)
            try:
                future.result(timeout=8)
            except Exception:
                future.cancel()
            self._image_loop.call_soon_threadsafe(self._image_loop.stop)
            self._image_thread.join(timeout=10)
        if not self._image_thread.is_alive() and not self._image_loop.is_closed():
            self._image_loop.close()

    @property
    def data_dir(self) -> Path:
        return self.config.data_dir
