"""Offline deterministic provider used only in explicit demo mode."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from storyloom.providers.base import ChatResult, DeltaCallback, LLMProvider, ToolCall


def _tool_result(messages: list[dict[str, Any]], name: str) -> dict[str, Any]:
    for message in reversed(messages):
        if message.get("role") == "tool" and message.get("name") == name:
            try:
                value = json.loads(str(message.get("content") or "{}"))
            except (TypeError, json.JSONDecodeError):
                return {}
            return value if isinstance(value, dict) else {}
    return {}


def _call(messages: list[dict[str, Any]], name: str, arguments: dict[str, Any]) -> ChatResult:
    step = sum(1 for message in messages if message.get("role") == "tool") + 1
    return ChatResult(tool_calls=[ToolCall(id=f"demo_call_{step}", name=name, arguments=arguments)])


def _content_text(messages: list[dict[str, Any]]) -> str:
    """Flatten the last message, including multimodal content-part lists."""
    if not messages:
        return ""
    content = messages[-1].get("content", "")
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return str(content or "")


class DemoLLMProvider(LLMProvider):
    async def health(self) -> dict[str, Any]:
        return {"ok": True, "provider": "demo", "detail": "Offline demo provider"}

    async def list_models(self) -> list[str]:
        return ["local-demo"]

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        stream: bool = True,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> AsyncIterator[str] | str:
        prompt = _content_text(messages)
        if '"observed_outfit"' in prompt:
            text = json.dumps(
                {
                    "observed_outfit": (
                        "（离线演示）整体风格：深蓝色修身马甲与长裤的侍者/管家制服，白色衬衫。"
                        "上装：深蓝马甲带金色滚边与金色纽扣，白色长袖衬衫配条纹领带。"
                        "下装：深蓝色修身长裤。配饰：编发发环与蓝白蝴蝶结，金色发箍束起的两侧马尾。"
                    ),
                    "image_notes": "离线演示不会真正分析上传的图片。",
                },
                ensure_ascii=False,
            )
        elif '"search_queries"' in prompt:
            text = json.dumps({"search_queries": []}, ensure_ascii=False)
        elif '"uncertainties"' in prompt:
            text = json.dumps(
                {
                    "outfit": (
                        "（离线演示）整体风格：简洁利落的故事风便装。\n"
                        "上装：深蓝色短外套，内搭白色衬衫。\n"
                        "下装：深色长裤。\n"
                        "鞋袜：深色短靴。\n"
                        "配饰与道具：随身小包。\n"
                        "配色与材质：深蓝、白色与少量金色点缀。"
                    ),
                    "uncertainties": ["离线演示模式没有联网，也没有真正分析参考图。"],
                },
                ensure_ascii=False,
            )
        elif '"merges"' in prompt or '"queries"' in prompt:
            text = __import__("json").dumps({"queries": [], "merges": []}, ensure_ascii=False)
        elif '"relations"' in prompt and '"source_id"' in prompt:
            from storyloom.demo import demo_relations

            text = __import__("json").dumps(demo_relations(prompt), ensure_ascii=False)
        elif '"characters"' in prompt and '"aliases"' in prompt:
            from storyloom.demo import demo_characters

            text = __import__("json").dumps(demo_characters(), ensure_ascii=False)
        elif '"scenes"' in prompt or "strict JSON" in prompt:
            from storyloom.demo import demo_scenes

            scene_prompt = "\n".join(message["content"] for message in messages)
            text = __import__("json").dumps(demo_scenes(scene_prompt), ensure_ascii=False)
        else:
            text = (
                "\n\nThe station lights came on one by one as the evening train approached. "
                "Mara folded the unfinished letter and listened to the rails hum. For the first "
                "time that day, leaving felt less like an escape and more like a choice."
            )
        if not stream:
            return text

        async def generate() -> AsyncIterator[str]:
            for token in text.split(" "):
                await asyncio.sleep(0.015)
                yield token + " "

        return generate()

    async def chat_json(
        self, messages: list[dict[str, str]], schema: dict[str, Any]
    ) -> dict[str, Any]:
        import json

        result = await self.chat(messages, stream=False)
        return json.loads(result)

    async def chat_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        on_delta: DeltaCallback | None = None,
    ) -> ChatResult:
        """Deterministic offline agent: prose request → article → prompts → render."""
        del on_delta
        last = messages[-1] if messages else {}
        role = last.get("role")
        if role == "user":
            return self._demo_user_step(str(last.get("content") or ""), messages)
        if role == "tool":
            return self._demo_tool_step(str(last.get("name") or ""), messages)
        return ChatResult(content="")

    @staticmethod
    def _demo_user_step(text: str, messages: list[dict[str, Any]]) -> ChatResult:
        lowered = text.lower()
        if any(
            word in lowered
            for word in ("插画", "配图", "生图", "图片", "image", "illustration", "picture", "draw")
        ):
            return _call(messages, "list_articles", {})
        if any(word in lowered for word in ("角色", "character", "人物")):
            return _call(messages, "list_characters", {})
        if any(word in lowered for word in ("搜索", "搜一下", "查找", "search")):
            return _call(messages, "search_articles", {"query": text[:80], "limit": 5})
        return ChatResult(
            content=(
                "（离线演示）我是 StoryLoom 创作助手：可以帮你续写与改写文章、整理章节、"
                "参考角色档案，并把文章片段生成生图提示词后直接调用生图后端。"
                "试试说「给这篇文章配一张插画」，或直接描述你想写的内容。"
            )
        )

    @staticmethod
    def _demo_tool_step(name: str, messages: list[dict[str, Any]]) -> ChatResult:
        if name == "list_articles":
            articles = _tool_result(messages, "list_articles").get("articles") or []
            if not articles:
                return ChatResult(content="（离线演示）文章库目前是空的，请先新建或导入一篇文章。")
            return _call(messages, "read_article", {"article_id": articles[0].get("id")})
        if name == "read_article":
            article = _tool_result(messages, "read_article").get("article") or {}
            if not article.get("content"):
                return ChatResult(content="（离线演示）没有读到文章正文，请检查文章 ID。")
            return _call(messages, "list_style_templates", {})
        if name == "list_style_templates":
            styles = _tool_result(messages, "list_style_templates").get("styles") or []
            style_id = str(styles[0].get("id")) if styles else "soft-anime"
            article = _tool_result(messages, "read_article").get("article") or {}
            source = str(article.get("content") or article.get("title") or "A quiet scene")
            arguments: dict[str, Any] = {
                "source": source[:4000],
                "style_id": style_id,
                "scene_count": 2,
            }
            if article.get("id") is not None:
                arguments["article_id"] = article["id"]
            return _call(messages, "draft_image_prompts", arguments)
        if name == "draft_image_prompts":
            result = _tool_result(messages, "draft_image_prompts")
            run_id = result.get("run_id")
            if run_id is None:
                return ChatResult(content="（离线演示）提示词生成失败，无法继续生图。")
            return _call(messages, "generate_images", {"run_id": run_id})
        if name == "generate_images":
            result = _tool_result(messages, "generate_images")
            images = result.get("images") or []
            ids = [
                str(item.get("image_id"))
                for item in images
                if isinstance(item, dict) and item.get("image_id") is not None
            ]
            failed = result.get("failed") or []
            if ids:
                return ChatResult(
                    content=(
                        f"（离线演示）已完成：生成了 {len(ids)} 张插画"
                        f"（图片 ID：{', '.join(ids)}）。打开「图片库」即可查看。"
                    )
                )
            error = failed[0].get("error") if failed and isinstance(failed[0], dict) else ""
            return ChatResult(
                content=(
                    f"（离线演示）图片生成没有成功：{error or '未知错误'}。"
                    "可以在设置里选择生图后端后再试。"
                )
            )
        if name == "list_characters":
            characters = _tool_result(messages, "list_characters").get("characters") or []
            names = "、".join(str(item.get("name")) for item in characters[:10])
            return ChatResult(
                content=(
                    f"（离线演示）角色档案里有 {len(characters)} 位角色"
                    f"{'：' + names if names else ''}。"
                )
            )
        if name == "get_character_network":
            network = _tool_result(messages, "get_character_network")
            nodes = network.get("nodes") or []
            edges = network.get("edges") or []
            return ChatResult(
                content=f"（离线演示）关系网里有 {len(nodes)} 个节点、{len(edges)} 条关系。"
            )
        if name == "search_articles":
            articles = _tool_result(messages, "search_articles").get("articles") or []
            titles = "、".join(str(item.get("title")) for item in articles[:5])
            return ChatResult(
                content=f"（离线演示）找到 {len(articles)} 篇文章{'：' + titles if titles else ''}。"
            )
        if name in {"create_article", "update_article", "add_chapter", "update_chapter"}:
            result = _tool_result(messages, name)
            payload = result.get("article") or result.get("chapter") or {}
            if isinstance(payload, dict):
                return ChatResult(
                    content=(
                        f"（离线演示）已完成 {name}："
                        f"#{payload.get('id', '?')} {payload.get('title', '')}".strip()
                    )
                )
            return ChatResult(content=f"（离线演示）已完成 {name}。")
        if name == "list_images":
            images = _tool_result(messages, "list_images").get("images") or []
            return ChatResult(content=f"（离线演示）图片库最近有 {len(images)} 张图片。")
        if name == "web_search":
            snippets = _tool_result(messages, "web_search").get("snippets") or []
            return ChatResult(content=f"（离线演示）联网搜索返回了 {len(snippets)} 条摘要。")
        return ChatResult(content="（离线演示）工具调用完成。")
