"""Character profiles: migration, CRM-style service, extraction, and prompt references."""

from __future__ import annotations

import asyncio
import json
import types

import pytest

from storyloom.db import Database
from storyloom.providers.llm.demo import DemoLLMProvider
from storyloom.services.characters import (
    CHARACTER_SCHEMA,
    EXTRACTION_CONCURRENCY,
    EXTRACTION_MAX_TOKENS,
    EXTRACTION_TIMEOUT_SECONDS,
    CharacterService,
    character_context,
    characters_messages,
    extract_characters,
    resolve_mentions,
)
from storyloom.services.writing import writing_messages


def make_service(tmp_path) -> tuple[Database, CharacterService]:
    database = Database(tmp_path / "data")
    database.initialize()
    return database, CharacterService(database)


def test_migration_creates_characters_table(tmp_path):
    database, service = make_service(tmp_path)
    connection = database.connect()
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        columns = {row[1] for row in connection.execute("PRAGMA table_info(characters)")}
    finally:
        connection.close()
    assert version == 7
    assert "characters" in tables
    assert "character_relations" in tables
    assert {"age", "gender", "catchphrases", "outfit"}.issubset(columns)
    assert service.count() == 0
    assert service.list() == []


def test_character_crud_search_and_limits(tmp_path):
    _database, service = make_service(tmp_path)
    with pytest.raises(ValueError, match="name"):
        service.create({"name": "   "})
    with pytest.raises(ValueError, match="120"):
        service.create({"name": "N" * 121})

    first = service.create(
        {
            "name": "  Mara  ",
            "aliases": "M",
            "role": "Traveler",
            "summary": "Waits at the station for the last train.",
            "personality": "Quiet and observant.",
            "unknown": "ignored",
        }
    )
    assert first["name"] == "Mara"
    assert first["source"] == "manual"
    assert first["article_id"] is None
    second = service.create(
        {"name": "The Porter", "role": "Station porter"},
    )
    assert second["id"] != first["id"]
    assert service.count() == 2

    found = service.list("porter")
    assert [item["name"] for item in found] == ["The Porter"]
    assert len(service.list("station")) == 2
    assert len(service.list("Traveler")) == 1
    assert len(service.list()) == 2
    assert service.list("no-such-character") == []

    updated = service.update(first["id"], {"summary": "Carries an unsigned letter.", "role": ""})
    assert updated is not None
    assert updated["summary"] == "Carries an unsigned letter."
    assert updated["role"] == ""
    assert service.update(first["id"], {"unknown": "ignored"})["name"] == "Mara"
    assert service.update(99999, {"summary": "x"}) is None
    assert service.get(first["id"])["aliases"] == "M"
    assert service.get(99999) is None

    assert service.delete(second["id"]) is True
    assert service.delete(second["id"]) is False
    assert service.count() == 1


def test_character_update_article_link_and_source(tmp_path):
    database, service = make_service(tmp_path)
    article_id = database.execute(
        "INSERT INTO articles(title, content, format, created_at, updated_at) "
        "VALUES ('Story', 'Mara waits.', 'markdown', 'now', 'now')"
    )
    character = service.create({"name": "Mara", "article_id": article_id, "source": "ai"})
    assert character["article_id"] == article_id
    assert character["source"] == "ai"
    relinked = service.update(character["id"], {"article_id": None, "source": "manual"})
    assert relinked["article_id"] is None
    assert relinked["source"] == "manual"
    converted = service.update(character["id"], {"article_id": str(article_id), "source": "ai"})
    assert converted["article_id"] == article_id
    assert converted["source"] == "ai"
    with pytest.raises(ValueError, match="article_id"):
        service.update(character["id"], {"article_id": "not-a-number"})
    with pytest.raises(ValueError, match="120"):
        service.update(character["id"], {"name": "N" * 121})
    with pytest.raises(ValueError, match="name"):
        service.update(character["id"], {"name": "  "})


def test_import_extracted_merges_case_insensitively(tmp_path):
    database, service = make_service(tmp_path)
    article_id = database.execute(
        "INSERT INTO articles(title, content, format, created_at, updated_at) "
        "VALUES ('Story', 'Mara meets the porter.', 'markdown', 'now', 'now')"
    )
    service.create({"name": "Mara", "summary": "Manual summary", "role": "Old role"})
    saved = service.import_extracted(
        [
            {"name": "mara", "role": "Traveler", "summary": "", "aliases": ["M", "Mara V"]},
            {"name": "The Porter", "role": "Porter", "summary": "S" * 9000},
            {"name": "", "role": "Nameless"},
            "not-a-dict",
        ],
        article_id=article_id,
    )
    assert [item["name"] for item in saved] == ["Mara", "The Porter"]
    assert service.count() == 2
    merged = service.get(saved[0]["id"])
    assert merged["summary"] == "Manual summary"
    assert merged["role"] == "Traveler"
    assert merged["aliases"] == "M, Mara V"
    assert merged["source"] == "ai"
    assert merged["article_id"] == article_id
    porter = saved[1]
    assert len(porter["summary"]) == 8000
    assert porter["source"] == "ai"
    assert porter["article_id"] == article_id
    updated = service.import_extracted([{"name": "the porter", "appearance": "Tall"}])
    assert len(updated) == 1
    assert updated[0]["appearance"] == "Tall"
    assert updated[0]["role"] == "Porter"


def test_resolve_mentions_longest_alias_and_dedupe():
    characters = [
        {"id": 1, "name": "Mara", "aliases": "M, M. Vale", "role": "Traveler"},
        {"id": 2, "name": "Mara Vane", "aliases": "", "role": "Archivist"},
        {"id": 3, "name": "The Porter", "aliases": "porter", "role": "Porter"},
        {"id": 4, "name": " ", "aliases": ""},
    ]
    assert resolve_mentions("@Mara Vane arrives.", characters) == [characters[1]]
    assert resolve_mentions("Ask @M and @Mara.", characters) == [characters[0]]
    assert resolve_mentions("Ask @PORTER.", characters) == [characters[2]]
    assert resolve_mentions("@Mara Vane and @porter, then @M.", characters) == [
        characters[1],
        characters[2],
        characters[0],
    ]
    assert resolve_mentions("No mentions here.", characters) == []
    assert resolve_mentions("", characters) == []
    assert resolve_mentions("@Mara", None) == []


def test_character_context_skips_empty_fields():
    context = character_context(
        [
            {
                "name": "Mara",
                "aliases": "M",
                "role": "Traveler",
                "summary": "Waits for the train.",
                "appearance": "",
                "voice": "Soft",
            },
            {"name": "", "summary": "should be skipped"},
            "not-a-dict",
        ]
    )
    assert "[Character] Mara" in context
    assert "Aliases: M" in context
    assert "Role: Traveler" in context
    assert "Summary: Waits for the train." in context
    assert "Voice: Soft" in context
    assert "Appearance:" not in context
    assert "should be skipped" not in context
    assert character_context([]) == ""
    assert character_context(None) == ""


def test_writing_messages_injects_character_profiles():
    plain = writing_messages("continue", "The train waited.", "")
    assert "Character profiles" not in plain[1]["content"]
    assert "profiles" not in plain[0]["content"]

    messages = writing_messages(
        "rewrite",
        "The train waited.",
        "Keep it short.",
        [{"name": "Mara", "role": "Traveler", "personality": "Quiet."}],
    )
    assert "[Character] Mara" in messages[1]["content"]
    assert "Personality: Quiet." in messages[1]["content"]
    assert "Source:\nThe train waited." in messages[1]["content"]
    assert "character profiles" in messages[0]["content"]
    assert "Keep it short." in messages[1]["content"]


def test_characters_messages_and_demo_extraction():
    messages = characters_messages("Mara waits for the train.")
    combined = "\n".join(message["content"] for message in messages)
    assert '"characters"' in combined
    assert '"aliases"' in combined
    for field in ("age", "gender", "catchphrases", "personality", "background", "voice"):
        assert f'"{field}"' in combined
    assert "at most two sentences" not in combined.lower()
    assert "detailed" in combined.lower()
    assert "strict json" not in combined.lower()
    with pytest.raises(ValueError):
        characters_messages("   ")

    characters = asyncio.run(extract_characters(DemoLLMProvider(), "Mara waits."))
    assert any(item["name"] == "Mara" for item in characters)
    assert all(item["name"] for item in characters)
    assert "characters" in CHARACTER_SCHEMA["properties"]

    with pytest.raises(ValueError):
        asyncio.run(extract_characters(DemoLLMProvider(), ""))


class StubProvider:
    def __init__(self, response):
        self.response = response

    async def chat(self, messages, *, stream=True):
        return self.response


class StreamingStubProvider:
    def __init__(self, chunks):
        self.chunks = chunks

    async def chat(self, messages, *, stream=True):
        async def generate():
            for chunk in self.chunks:
                yield chunk

        return generate()


def test_extract_characters_repairs_fenced_json_and_coerces_fields():
    response = (
        "```json\n"
        + json.dumps(
            {
                "characters": [
                    {
                        "name": " Alice ",
                        "aliases": ["Al", "A"],
                        "role": None,
                        "age": " 22 ",
                        "gender": "female",
                        "catchphrases": ["Hi", "Bye"],
                        "summary": "S" * 9000,
                        "extra": "ignored",
                    },
                    {"name": "  "},
                    "junk",
                ]
            }
        )
        + "\n```"
    )
    characters = asyncio.run(extract_characters(StubProvider(response), "Alice walks."))
    assert len(characters) == 1
    assert characters[0]["name"] == "Alice"
    assert characters[0]["aliases"] == "Al, A"
    assert characters[0]["role"] == ""
    assert characters[0]["age"] == "22"
    assert characters[0]["gender"] == "female"
    assert characters[0]["catchphrases"] == "Hi, Bye"
    assert len(characters[0]["summary"]) == 8000
    assert "extra" not in characters[0]

    streamed = asyncio.run(
        extract_characters(
            StreamingStubProvider(['{"characters": [{"name": "Bob",', ' "role": "Pilot"}]}']),
            "Bob flies.",
        )
    )
    assert streamed[0]["name"] == "Bob"
    assert streamed[0]["role"] == "Pilot"

    with pytest.raises(ValueError, match="characters list"):
        asyncio.run(extract_characters(StubProvider('{"other": []}'), "Nobody."))
    empty = asyncio.run(extract_characters(StubProvider('{"characters": []}'), "Nobody."))
    assert empty == []


def test_extract_characters_salvages_truncated_json():
    response = (
        '{"characters": [{"name": "Alice", "role": "Pilot"}, '
        '{"name": "Bob", "role": "Mechanic"}, {"name": "Car'
    )
    characters = asyncio.run(extract_characters(StubProvider(response), "Alice and Bob."))
    assert [item["name"] for item in characters] == ["Alice", "Bob"]
    assert characters[1]["role"] == "Mechanic"


def test_extract_articles_processes_each_and_isolates_failures(tmp_path):
    database, service = make_service(tmp_path)
    article_ids: list[int] = []
    for title, content in [
        ("One", "Mara waits."),
        ("Two", "Mara returns."),
        ("Empty", "   "),
    ]:
        article_ids.append(
            database.execute(
                "INSERT INTO articles(title, content, format, created_at, updated_at) "
                "VALUES (?, ?, 'markdown', 'now', 'now')",
                (title, content),
            )
        )
    articles = [
        {"id": article_ids[0], "title": "One", "content": "Mara waits."},
        {
            "id": article_ids[1],
            "title": "Two",
            "content": "Mara returns.",
            "chapters": [{"content": "The Porter arrives."}],
        },
        {"id": article_ids[2], "title": "Empty", "content": "   "},
    ]
    progress: list[tuple[int, int, str]] = []
    result = asyncio.run(
        service.extract_articles(
            DemoLLMProvider(),
            articles,
            lambda done, total, outcome: progress.append((done, total, outcome["title"])),
        )
    )
    assert result["articles_total"] == 3
    assert result["articles_failed"] == 1
    assert [item["name"] for item in result["items"]] == ["Mara", "The Porter"]
    assert [entry["title"] for entry in result["articles"]] == ["One", "Two", "Empty"]
    assert result["articles"][2]["error"]
    assert [entry[0] for entry in progress] == [1, 2, 3]
    assert {entry[2] for entry in progress} == {"One", "Two", "Empty"}
    assert service.count() == 2


def test_character_service_persists_detail_fields(tmp_path):
    _database, service = make_service(tmp_path)
    created = service.create(
        {
            "name": "蓝晞",
            "age": "22岁",
            "gender": "女",
            "personality": "温柔、可靠。遇事冷静。对朋友非常照顾。",
            "catchphrases": "「别慌。交给我。」",
        }
    )
    assert created["age"] == "22岁"
    assert created["gender"] == "女"
    assert created["catchphrases"] == "「别慌。交给我。」"
    assert "Personality:" in character_context([created])
    assert "Catchphrases:" in character_context([created])
    updated = service.update(created["id"], {"age": "23岁", "catchphrases": "“走了。”"})
    assert updated["age"] == "23岁"
    assert updated["catchphrases"] == "“走了。”"
    with pytest.raises(ValueError, match="age"):
        service.update(created["id"], {"age": "A" * 101})


def test_extract_characters_requests_larger_output_budget():
    seen: dict[str, object] = {}

    class BudgetProvider:
        config = types.SimpleNamespace(max_tokens=4096, timeout_seconds=120)

        async def chat(self, messages, *, stream=True, max_tokens=None, timeout=None):
            seen["max_tokens"] = max_tokens
            seen["timeout"] = timeout
            return '{"characters": [{"name": "Alice", "age": "22", "catchphrases": "Hi"}]}'

    characters = asyncio.run(extract_characters(BudgetProvider(), "Alice walks."))
    assert seen == {
        "max_tokens": EXTRACTION_MAX_TOKENS,
        "timeout": EXTRACTION_TIMEOUT_SECONDS,
    }
    assert characters[0]["age"] == "22"
    assert characters[0]["catchphrases"] == "Hi"


def test_extract_articles_runs_concurrently_and_keeps_order(tmp_path):
    database, service = make_service(tmp_path)
    rows = [("One", "Alice"), ("Two", "Bob"), ("Three", "Carol")]
    articles: list[dict[str, object]] = []
    for title, name in rows:
        content = f"CHAR:{name}"
        article_id = database.execute(
            "INSERT INTO articles(title, content, format, created_at, updated_at) "
            "VALUES (?, ?, 'markdown', 'now', 'now')",
            (title, content),
        )
        articles.append({"id": article_id, "title": title, "content": content})

    class SlowProvider:
        def __init__(self):
            self.active = 0
            self.peak = 0

        async def chat(self, messages, *, stream=True):
            self.active += 1
            self.peak = max(self.peak, self.active)
            await asyncio.sleep(0.05)
            self.active -= 1
            name = messages[-1]["content"].split("CHAR:")[-1].split()[0]
            return json.dumps({"characters": [{"name": name}]})

    provider = SlowProvider()
    progress: list[tuple[int, int, str]] = []
    result = asyncio.run(
        service.extract_articles(
            provider,
            articles,
            lambda done, total, outcome: progress.append((done, total, outcome["title"])),
        )
    )
    assert 2 <= provider.peak <= EXTRACTION_CONCURRENCY
    assert [entry["title"] for entry in result["articles"]] == ["One", "Two", "Three"]
    assert [entry[0] for entry in progress] == [1, 2, 3]
    assert {entry[2] for entry in progress} == {"One", "Two", "Three"}
    assert result["articles_failed"] == 0
    assert [item["name"] for item in result["items"]] == ["Alice", "Bob", "Carol"]


def test_demo_provider_branches_remain_separate():
    provider = DemoLLMProvider()
    writing = asyncio.run(
        provider.chat(writing_messages("continue", "The rain fell.", ""), stream=False)
    )
    assert "station lights" in writing
    scenes = asyncio.run(
        provider.chat(
            [{"role": "user", "content": 'Return "scenes" as strict JSON.'}], stream=False
        )
    )
    assert "scenes" in json.loads(scenes)


def test_extract_characters_retries_after_empty_reasoning_response():
    seen: list[dict[str, object]] = []

    class ReasoningBudgetProvider:
        config = types.SimpleNamespace(max_tokens=4096, timeout_seconds=120)

        async def chat(
            self, messages, *, stream=True, max_tokens=None, timeout=None, json_mode=False
        ):
            seen.append(
                {
                    "messages": list(messages),
                    "max_tokens": max_tokens,
                    "timeout": timeout,
                    "json_mode": json_mode,
                }
            )
            if len(seen) == 1:
                return ""
            return '{"characters": [{"name": "Alice", "role": "Pilot"}]}'

    characters = asyncio.run(extract_characters(ReasoningBudgetProvider(), "Alice flies."))
    assert [(item["name"], item["role"]) for item in characters] == [("Alice", "Pilot")]
    assert len(seen) == 2
    first, second = seen
    assert first["json_mode"] is True
    assert first["max_tokens"] == EXTRACTION_MAX_TOKENS
    assert first["timeout"] == EXTRACTION_TIMEOUT_SECONDS
    assert second["json_mode"] is True
    assert second["max_tokens"] == EXTRACTION_MAX_TOKENS * 2
    assert second["timeout"] == EXTRACTION_TIMEOUT_SECONDS
    retry_messages = second["messages"]
    assert retry_messages[: len(first["messages"])] == first["messages"]
    assert retry_messages[-2]["role"] == "assistant"
    assert "empty response" in retry_messages[-2]["content"]
    assert retry_messages[-1]["role"] == "user"
    assert "JSON object" in retry_messages[-1]["content"]


def test_extract_characters_retries_when_required_key_is_missing():
    class WrongShapeProvider:
        def __init__(self):
            self.calls = 0

        async def chat(self, messages, *, stream=True):
            self.calls += 1
            if self.calls == 1:
                return '{"people": [{"name": "Bob"}]}'
            return '{"characters": [{"name": "Bob"}]}'

    provider = WrongShapeProvider()
    characters = asyncio.run(extract_characters(provider, "Bob arrives."))
    assert [item["name"] for item in characters] == ["Bob"]
    assert provider.calls == 2


def test_extract_characters_reports_readable_error_after_retry():
    class EmptyProvider:
        def __init__(self):
            self.calls = 0

        async def chat(self, messages, *, stream=True):
            self.calls += 1
            return "   "

    provider = EmptyProvider()
    with pytest.raises(ValueError) as error:
        asyncio.run(extract_characters(provider, "Alice walks."))
    message = str(error.value)
    assert provider.calls == 2
    assert "Character extraction failed after one automatic retry" in message
    assert "parseable JSON" in message
    assert "finish_reason=length" in message
    assert "关闭思考模式" in message
