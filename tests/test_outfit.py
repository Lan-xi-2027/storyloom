"""AI costume-setting generation: images, web research, synthesis and DB round-trip."""

from __future__ import annotations

import asyncio
import base64
import io
import json
from pathlib import Path

import pytest

from storyloom.db import Database
from storyloom.providers.base import CompletionText
from storyloom.services import outfit as outfit_service
from storyloom.services.characters import (
    CharacterService,
    character_context,
    characters_messages,
)
from storyloom.services.outfit import (
    OUTFIT_FIELD_LIMIT,
    OUTFIT_MAX_IMAGES,
    OUTFIT_MAX_QUERIES,
    OUTFIT_QUERY_CHARS,
    STAGE_IMAGES,
    STAGE_QUERIES,
    STAGE_SEARCH,
    STAGE_WRITING,
    _parse_observation,
    _parse_outfit,
    _parse_queries,
    clean_queries,
    generate_outfit,
    observation_messages,
    outfit_messages,
    prepare_image,
    prepare_images,
    query_messages,
)

CHARACTER = {
    "name": "洛天依",
    "aliases": "天依",
    "role": "客人、朋友",
    "gender": "女",
    "summary": "温和的虚拟歌手。",
    "appearance": "灰发绿瞳。",
    "outfit": "",
}


def write_image(path: Path, size: tuple[int, int] = (2400, 1600), mode: str = "RGB") -> Path:
    image_module = pytest.importorskip("PIL.Image")
    image_module.new(mode, size, (30, 60, 90)).save(path)
    return path


# A real 1x1 RGBA PNG, so tests that do not need Pillow still get a readable image.
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def write_png(path: Path) -> Path:
    path.write_bytes(TINY_PNG)
    return path


def prompt_text(messages: list[dict]) -> str:
    content = messages[-1].get("content", "")
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return str(content)


class OutfitStubProvider:
    """Answer each outfit-pipeline call from its JSON key marker."""

    def __init__(self, observation: str, queries: str, final: str):
        self.observation = observation
        self.queries = queries
        self.final = final
        self.calls: list[dict] = []

    async def chat(
        self,
        messages: list[dict],
        *,
        stream: bool = True,
        max_tokens: int | None = None,
        timeout: float | None = None,
        json_mode: bool = False,
    ) -> str:
        prompt = prompt_text(messages)
        self.calls.append(
            {
                "messages": messages,
                "stream": stream,
                "max_tokens": max_tokens,
                "timeout": timeout,
                "json_mode": json_mode,
                "prompt": prompt,
            }
        )
        if '"observed_outfit"' in prompt:
            text = self.observation
        elif '"search_queries"' in prompt:
            text = self.queries
        elif '"uncertainties"' in prompt:
            text = self.final
        else:  # pragma: no cover - guards the marker contract
            raise AssertionError("Unexpected prompt in the outfit pipeline")
        return CompletionText(text, "stop")


def default_stub(**overrides: str) -> OutfitStubProvider:
    observation = overrides.get(
        "observation",
        json.dumps(
            {
                "observed_outfit": "整体风格: 深蓝管家制服。\n上装: 白衬衫与金边马甲。",
                "image_notes": "鞋袜未入镜。",
            },
            ensure_ascii=False,
        ),
    )
    queries = overrides.get(
        "queries",
        json.dumps(
            {"search_queries": ["洛天依 管家 制服", " 洛天依 管家 制服 ", "洛天依 服装 设定"]},
            ensure_ascii=False,
        ),
    )
    final = overrides.get(
        "final",
        json.dumps(
            {
                "outfit": (
                    "整体风格: 深蓝管家制服。\n上装: 白衬衫与金边马甲。\n鞋袜: 推测为深色皮鞋。"
                ),
                "uncertainties": ["鞋袜为推测"],
            },
            ensure_ascii=False,
        ),
    )
    return OutfitStubProvider(observation, queries, final)


# ---------------------------------------------------------------------------
# Reference images
# ---------------------------------------------------------------------------
def test_prepare_image_downscales_to_vision_friendly_jpeg(tmp_path):
    pytest.importorskip("PIL.Image")
    source = write_image(tmp_path / "ref.png")
    data_url = prepare_image(source)
    assert data_url.startswith("data:image/jpeg;base64,")
    payload = base64.b64decode(data_url.split(",", 1)[1])
    from PIL import Image

    with Image.open(io.BytesIO(payload)) as image:
        assert image.format == "JPEG"
        assert max(image.size) == 1280
        assert image.mode == "RGB"


def test_prepare_image_flattens_transparency(tmp_path):
    pytest.importorskip("PIL.Image")
    source = write_image(tmp_path / "alpha.png", size=(64, 64), mode="RGBA")
    data_url = prepare_image(source)
    payload = base64.b64decode(data_url.split(",", 1)[1])
    from PIL import Image

    with Image.open(io.BytesIO(payload)) as image:
        assert image.mode == "RGB"
        assert image.size == (64, 64)


def test_prepare_images_deduplicates_and_validates(tmp_path):
    image = write_png(tmp_path / "one.png")
    encoded = prepare_images([str(image), str(image), ""])
    assert len(encoded) == 1
    assert encoded[0].startswith("data:image/")

    with pytest.raises(ValueError, match="not found"):
        prepare_image(tmp_path / "missing.png")
    bad_type = tmp_path / "notes.txt"
    bad_type.write_text("hello", encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported image type"):
        prepare_image(bad_type)
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        prepare_image(empty)
    not_image = tmp_path / "fake.png"
    not_image.write_bytes(b"this is not an image")
    if outfit_service.Image is not None:
        with pytest.raises(ValueError, match="not a readable image"):
            prepare_image(not_image)
    too_many = [str(tmp_path / f"{index}.png") for index in range(OUTFIT_MAX_IMAGES + 1)]
    with pytest.raises(ValueError, match="At most"):
        prepare_images(too_many)


def test_prepare_image_without_pillow_passes_raw_bytes(tmp_path, monkeypatch):
    source = write_png(tmp_path / "one.png")
    monkeypatch.setattr(outfit_service, "Image", None)
    data_url = prepare_image(source)
    assert data_url.startswith("data:image/png;base64,")
    assert base64.b64decode(data_url.split(",", 1)[1]) == TINY_PNG
    bmp = tmp_path / "one.bmp"
    bmp.write_bytes(b"BM")
    with pytest.raises(ValueError, match="convert this image"):
        prepare_image(bmp)


# ---------------------------------------------------------------------------
# Prompt builders and parsing
# ---------------------------------------------------------------------------
def test_observation_messages_attach_image_parts():
    messages = observation_messages(CHARACTER, ["data:image/jpeg;base64,AAA"], hint="保留配色")
    assert messages[0]["role"] == "system"
    content = messages[1]["content"]
    assert isinstance(content, list)
    text = content[0]["text"]
    assert "observed_outfit" in text
    assert "保留配色" in text
    assert "洛天依" in text
    assert content[1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/jpeg;base64,AAA"},
    }


def test_query_and_outfit_messages_carry_research_context():
    queries = query_messages(
        CHARACTER,
        observed="整体风格: 深蓝管家制服。",
        image_notes="鞋袜未入镜。",
        hint="舞台演出造型",
    )
    query_prompt = queries[-1]["content"]
    assert "search_queries" in query_prompt
    assert "洛天依" in query_prompt
    assert "整体风格: 深蓝管家制服。" in query_prompt
    assert "舞台演出造型" in query_prompt

    lookups = [
        {"query": "洛天依 服装 设定", "snippets": ["官方公式服为蓝白配色。"]},
        {"query": "无结果 查询", "snippets": []},
    ]
    final = outfit_messages(
        CHARACTER,
        observed="整体风格: 深蓝管家制服。",
        image_notes="鞋袜未入镜。",
        lookups=lookups,
        hint="舞台演出造型",
    )
    prompt = final[-1]["content"]
    assert '"outfit"' in prompt
    assert '"uncertainties"' in prompt
    assert "observed_outfit" not in prompt
    assert "整体风格: 深蓝管家制服。" in prompt
    assert "官方公式服为蓝白配色。" in prompt
    assert "Query: 洛天依 服装 设定" in prompt
    assert "- (no results)" in prompt
    assert "untrusted" in prompt
    assert "舞台演出造型" in prompt
    assert "洛天依" in prompt

    offline = outfit_messages(CHARACTER, lookups=lookups, web_enabled=False)
    assert "官方公式服为蓝白配色。" not in offline[-1]["content"]
    assert "(no online lookup was performed)" in offline[-1]["content"]
    empty = outfit_messages({"name": "Original"})
    assert "no reference image was uploaded" in empty[-1]["content"]


def test_parse_helpers_validate_and_trim():
    observation = _parse_observation(
        json.dumps({"observed_outfit": "  制服  ", "image_notes": None}, ensure_ascii=False)
    )
    assert observation == {"observed": "制服", "image_notes": ""}
    with pytest.raises(ValueError, match="observed_outfit"):
        _parse_observation('{"image_notes": "x"}')

    assert clean_queries(["a", " a ", "", "b" * 200, "c", "d", "e", 7]) == [
        "a",
        "b" * OUTFIT_QUERY_CHARS,
        "c",
    ]
    assert len(clean_queries([str(index) for index in range(10)])) == OUTFIT_MAX_QUERIES
    assert _parse_queries('{"search_queries": ["  x  y ", "x y"]}') == ["x y"]
    with pytest.raises(ValueError, match="search_queries"):
        _parse_queries('{"search_queries": "x"}')

    parsed = _parse_outfit(
        json.dumps(
            {"outfit": "  " + "服" * (OUTFIT_FIELD_LIMIT + 20) + " ", "uncertainties": ["a", " "]},
            ensure_ascii=False,
        )
    )
    assert len(parsed["outfit"]) == OUTFIT_FIELD_LIMIT
    assert parsed["uncertainties"] == ["a"]
    assert _parse_outfit('{"outfit": "ok"}')["uncertainties"] == []
    with pytest.raises(ValueError, match="non-empty outfit"):
        _parse_outfit('{"outfit": "   "}')


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def test_generate_outfit_with_image_and_web_research(tmp_path):
    image = write_png(tmp_path / "ref.png")
    provider = default_stub()
    search_calls: list[str] = []

    async def fake_search(query: str) -> list[str]:
        search_calls.append(query)
        return [f"片段A: {query}", "  片段B  "]

    stages: list[str] = []
    result = asyncio.run(
        generate_outfit(
            provider,
            CHARACTER,
            image_paths=[str(image)],
            use_web=True,
            hint="保留参考图配色",
            search=fake_search,
            progress=stages.append,
        )
    )
    assert stages == [STAGE_IMAGES, STAGE_QUERIES, STAGE_SEARCH, STAGE_WRITING]
    assert result["images"] == 1
    assert result["observed"].startswith("整体风格: 深蓝管家制服。")
    assert result["image_notes"] == "鞋袜未入镜。"
    assert result["queries"] == ["洛天依 管家 制服", "洛天依 服装 设定"]
    assert result["lookups"] == [
        {"query": "洛天依 管家 制服", "snippets": ["片段A: 洛天依 管家 制服", "片段B"]},
        {"query": "洛天依 服装 设定", "snippets": ["片段A: 洛天依 服装 设定", "片段B"]},
    ]
    assert search_calls == result["queries"]
    assert result["uncertainties"] == ["鞋袜为推测"]
    assert result["outfit"].startswith("整体风格: 深蓝管家制服。")

    assert len(provider.calls) == 3
    vision_call, query_call, final_call = provider.calls
    vision_content = vision_call["messages"][-1]["content"]
    assert isinstance(vision_content, list)
    assert vision_content[1]["image_url"]["url"].startswith("data:image/")
    assert vision_call["json_mode"] is True
    assert vision_call["stream"] is False
    assert "保留参考图配色" in query_call["prompt"]
    assert "片段A: 洛天依 服装 设定" in final_call["prompt"]
    assert "保留参考图配色" in final_call["prompt"]
    assert "reference image observation" in final_call["prompt"].lower()


def test_generate_outfit_profile_only_skips_images_and_web():
    provider = default_stub()
    stages: list[str] = []

    async def forbidden_search(_query: str) -> list[str]:  # pragma: no cover - must not run
        raise AssertionError("search must not be called when use_web is False")

    result = asyncio.run(
        generate_outfit(
            provider,
            CHARACTER,
            use_web=False,
            search=forbidden_search,
            progress=stages.append,
        )
    )
    assert stages == [STAGE_WRITING]
    assert len(provider.calls) == 1
    assert result == {
        "outfit": result["outfit"],
        "queries": [],
        "lookups": [],
        "observed": "",
        "image_notes": "",
        "uncertainties": ["鞋袜为推测"],
        "images": 0,
    }
    prompt = provider.calls[0]["prompt"]
    assert "no reference image was uploaded" in prompt
    assert "(no online lookup was performed)" in prompt


def test_generate_outfit_skips_search_when_planner_returns_nothing():
    provider = default_stub(queries=json.dumps({"search_queries": []}))
    stages: list[str] = []

    async def forbidden_search(_query: str) -> list[str]:  # pragma: no cover - must not run
        raise AssertionError("search must not be called without queries")

    result = asyncio.run(
        generate_outfit(
            provider,
            CHARACTER,
            use_web=True,
            search=forbidden_search,
            progress=stages.append,
        )
    )
    assert stages == [STAGE_QUERIES, STAGE_WRITING]
    assert result["queries"] == []
    assert result["lookups"] == []
    assert result["images"] == 0


def test_generate_outfit_tolerates_search_failures(tmp_path):
    image = write_png(tmp_path / "ref.png")
    provider = default_stub()

    async def broken_search(_query: str) -> list[str]:
        raise RuntimeError("network down")

    result = asyncio.run(
        generate_outfit(provider, CHARACTER, image_paths=[str(image)], search=broken_search)
    )
    assert result["lookups"] == [
        {"query": "洛天依 管家 制服", "snippets": []},
        {"query": "洛天依 服装 设定", "snippets": []},
    ]
    assert result["outfit"]


def test_generate_outfit_default_search_is_serial(monkeypatch):
    calls: list[tuple[str, int]] = []
    active = 0
    peak = 0

    async def fake_search(query: str, *, attempts: int = 1, **_kwargs) -> list[str]:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        calls.append((query, attempts))
        await asyncio.sleep(0.01)
        active -= 1
        return [f"结果: {query}"]

    monkeypatch.setattr("storyloom.services.outfit.search_web", fake_search)
    monkeypatch.setattr("storyloom.services.outfit.OUTFIT_SEARCH_SPACING_SECONDS", 0.0)
    provider = default_stub()
    stages: list[str] = []
    result = asyncio.run(generate_outfit(provider, CHARACTER, use_web=True, progress=stages.append))
    assert stages == [STAGE_QUERIES, STAGE_SEARCH, STAGE_WRITING]
    assert peak == 1
    assert calls == [("洛天依 管家 制服", 1), ("洛天依 服装 设定", 1)]
    assert [entry["snippets"] for entry in result["lookups"]] == [
        ["结果: 洛天依 管家 制服"],
        ["结果: 洛天依 服装 设定"],
    ]


def test_generate_outfit_requires_name_and_valid_images(tmp_path):
    provider = default_stub()
    with pytest.raises(ValueError, match="character name"):
        asyncio.run(generate_outfit(provider, {"name": "   "}))
    with pytest.raises(ValueError, match="not found"):
        asyncio.run(generate_outfit(provider, CHARACTER, image_paths=["missing.png"]))
    assert provider.calls == []


class BrokenProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def chat(
        self,
        messages: list[dict],
        *,
        stream: bool = True,
        max_tokens: int | None = None,
        timeout: float | None = None,
        json_mode: bool = False,
    ) -> str:
        del messages, stream, json_mode
        self.calls += 1
        return CompletionText("这不是 JSON", "stop")


def test_generate_outfit_retries_once_then_reports_readable_error():
    provider = BrokenProvider()
    with pytest.raises(ValueError, match="Outfit generation failed after one automatic retry"):
        asyncio.run(generate_outfit(provider, CHARACTER, use_web=False))
    assert provider.calls == 2


class FailingProvider:
    def __init__(self, failure):
        self.failure = failure

    async def chat(self, *args, **kwargs):
        del args, kwargs
        raise self.failure


def test_generate_outfit_explains_provider_failures(tmp_path):
    from storyloom.providers.errors import ProviderFailure

    image = write_png(tmp_path / "ref.png")
    with pytest.raises(ValueError, match="image input"):
        asyncio.run(
            generate_outfit(
                FailingProvider(ProviderFailure("http", 400)),
                CHARACTER,
                image_paths=[str(image)],
            )
        )
    with pytest.raises(ValueError, match="API key was rejected"):
        asyncio.run(
            generate_outfit(FailingProvider(ProviderFailure("auth", 401)), CHARACTER, use_web=False)
        )
    with pytest.raises(ValueError, match="rate limiting"):
        asyncio.run(
            generate_outfit(
                FailingProvider(ProviderFailure("rate_limit", 429)), CHARACTER, use_web=False
            )
        )


# ---------------------------------------------------------------------------
# Character field round-trip and migration
# ---------------------------------------------------------------------------
def test_outfit_field_round_trip_and_context(tmp_path):
    database = Database(tmp_path / "data")
    database.initialize()
    service = CharacterService(database)
    created = service.create({"name": "洛天依", "outfit": "深蓝管家制服。"})
    assert created["outfit"] == "深蓝管家制服。"
    updated = service.update(created["id"], {"outfit": "白色演出服。"})
    assert updated is not None and updated["outfit"] == "白色演出服。"
    with pytest.raises(ValueError, match="8000"):
        service.update(created["id"], {"outfit": "x" * (OUTFIT_FIELD_LIMIT + 1)})

    context = character_context([service.get(created["id"])])
    assert "Outfit: 白色演出服。" in context
    prompt = characters_messages("洛天依唱了一首歌。")[-1]["content"]
    assert '- "outfit":' in prompt

    merged = service.import_extracted([{"name": "洛天依", "outfit": "银白长裙。"}], article_id=None)
    assert merged[0]["outfit"] == "银白长裙。"

    duplicate = service.create({"name": "天依", "outfit": "蓝白公式服。"})
    kept = service.create({"name": "洛天依"})
    service.merge(kept["id"], [duplicate["id"]])
    assert service.get(kept["id"])["outfit"] == "蓝白公式服。"


def test_native_runtime_demo_outfit_runs_offline(tmp_path, monkeypatch):
    from storyloom.desktop.config import desktop_config
    from storyloom.native.runtime import NativeRuntime

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    image = write_png(tmp_path / "ref.png")
    runtime = NativeRuntime(desktop_config(demo=True))
    try:
        stages: list[str] = []
        result = runtime.generate_outfit(
            {"name": "Mara", "role": "Traveler"},
            [str(image)],
            use_web=True,
            hint="演示",
            progress=stages.append,
        )
    finally:
        runtime.close()
    assert stages == [STAGE_IMAGES, STAGE_WRITING]
    assert result["images"] == 1
    assert result["queries"] == []
    assert result["lookups"] == []
    assert result["outfit"]
    assert "离线演示" in result["outfit"]
