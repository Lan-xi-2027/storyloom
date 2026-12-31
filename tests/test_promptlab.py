import json

import pytest
from fastapi.testclient import TestClient

from storyloom.app import create_app
from storyloom.promptlab.assemble import (
    approximate_token_count,
    assemble_positive,
    deduplicate_tags,
    split_tags,
)
from storyloom.promptlab.json_repair import repair_json
from storyloom.promptlab.styles import load_builtin_styles, parse_style
from storyloom.providers.llm.demo import DemoLLMProvider
from storyloom.services.promptlab import generate_scenes
from tests.test_bootstrap import demo_config


def test_prompt_assembly_deduplicates_and_preserves_weights():
    result = assemble_positive("soft light, (blue eyes:1.2)", "soft light, (blue eyes:1.1), rain")
    assert result == "soft light, (blue eyes:1.2), rain"
    assert split_tags("a, (foo, bar:1.2), c") == ["a", "(foo, bar:1.2)", "c"]
    assert deduplicate_tags("One, two", "one, THREE") == "One, two, THREE"
    assert approximate_token_count("soft light, detailed face") > 1


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"scenes": []}', {"scenes": []}),
        ('```json\n{"scenes": [],}\n```', {"scenes": []}),
        ('Result:\n{"scenes": [], "x": "}"}', {"scenes": [], "x": "}"}),
        (
            '{"scenes": [], "quote": "蓝晞\uff1a“假投降。蓝晓。”"}',
            {"scenes": [], "quote": "蓝晞\uff1a“假投降。蓝晓。”"},
        ),
        ("{“scenes”: []}", {"scenes": []}),
    ],
)
def test_json_repair(raw, expected):
    assert repair_json(raw) == expected


def test_json_repair_keeps_chinese_quotes_inside_strings_when_salvaging():
    raw = (
        '{"characters": [{"name": "Alice", "catchphrases": "“走了。”"}, '
        '{"name": "Bob", "role": "Pilot"}, {"name": "Car'
    )
    repaired = repair_json(raw)
    assert [item["name"] for item in repaired["characters"]] == ["Alice", "Bob"]
    assert repaired["characters"][0]["catchphrases"] == "“走了。”"


def test_builtin_styles_are_generic_and_valid():
    styles = load_builtin_styles()
    assert len(styles) == 5
    assert len({style.id for style in styles}) == 5
    imported = parse_style(json.dumps(styles[0].model_dump()).encode(), "style.json")
    assert imported.id == styles[0].id


def test_prompt_generation_history_edit_and_exports(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        styles = client.get("/api/promptlab/styles").json()["items"]
        assert len(styles) == 5
        response = client.post(
            "/api/promptlab/generate",
            json={
                "source": "Rain falls on an empty station.",
                "style_id": styles[0]["id"],
                "scene_count": 2,
                "width": 1024,
                "height": 1024,
            },
        )
        assert response.status_code == 201, response.text
        run = response.json()
        assert len(run["items"]) == 2
        item_id = run["items"][0]["id"]
        edited = client.patch(
            f"/api/promptlab/items/{item_id}", json={"positive_en": "soft light, quiet station"}
        )
        assert edited.status_code == 200
        assert "quiet station" in edited.json()["final_positive"]
        assert len(client.get("/api/promptlab/runs").json()["items"]) == 1
        csv_export = client.get(f"/api/promptlab/runs/{run['id']}/export?format=csv")
        assert "final_positive" in csv_export.text
        english = client.get(
            f"/api/promptlab/runs/{run['id']}/export?format=json&english_only=true"
        ).json()
        assert "positive_zh" not in english[0]
        exported_style = client.get(f"/api/promptlab/styles/{styles[0]['id']}/export?format=json")
        assert exported_style.status_code == 200


def test_prompt_generation_repairs_exactly_once():
    import asyncio

    from storyloom.demo import demo_scenes

    class RepairProvider(DemoLLMProvider):
        def __init__(self):
            self.calls = 0

        async def chat(self, messages, *, stream=True):
            self.calls += 1
            if self.calls == 1:
                return "not valid JSON"
            return json.dumps(demo_scenes("Generate 1"))

    async def run():
        provider = RepairProvider()
        scenes = await generate_scenes(provider, "A station.", load_builtin_styles()[0], 1)
        assert len(scenes) == 1
        assert provider.calls == 2

    asyncio.run(run())


def test_prompt_generation_retries_empty_reasoning_reply_with_json_mode():
    import asyncio

    from storyloom.demo import demo_scenes

    class JsonModeProvider:
        def __init__(self):
            self.calls: list[dict] = []

        async def chat(self, messages, *, stream=True, max_tokens=None, json_mode=False):
            self.calls.append(
                {"messages": list(messages), "max_tokens": max_tokens, "json_mode": json_mode}
            )
            if len(self.calls) == 1:
                return ""
            return json.dumps(demo_scenes("Generate 1"))

    async def run():
        provider = JsonModeProvider()
        scenes = await generate_scenes(provider, "A station.", load_builtin_styles()[0], 1)
        assert len(scenes) == 1
        assert len(provider.calls) == 2
        assert provider.calls[0]["json_mode"] is True
        assert provider.calls[0]["max_tokens"] is None
        assert provider.calls[1]["json_mode"] is True
        retry_roles = [message["role"] for message in provider.calls[1]["messages"]]
        assert retry_roles[-2:] == ["assistant", "user"]

    asyncio.run(run())


def test_prompt_generation_reports_readable_error_after_two_empty_replies():
    import asyncio

    class EmptyProvider:
        def __init__(self):
            self.calls = 0

        async def chat(self, messages, *, stream=True):
            self.calls += 1
            return ""

    async def run():
        provider = EmptyProvider()
        with pytest.raises(ValueError) as error:
            await generate_scenes(provider, "A station.", load_builtin_styles()[0], 1)
        assert provider.calls == 2
        message = str(error.value)
        assert "Prompt generation failed after one automatic repair attempt" in message
        assert "finish_reason=length" in message
        assert "关闭思考模式" in message

    asyncio.run(run())


def test_json_repair_explains_empty_response():
    with pytest.raises(ValueError, match="empty response"):
        repair_json("   ")
