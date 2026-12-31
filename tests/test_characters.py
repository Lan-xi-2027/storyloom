"""Character profiles: migration, CRM-style service, extraction, and prompt references."""

from __future__ import annotations

import asyncio
import json

import pytest

from storyloom.db import Database
from storyloom.providers.llm.demo import DemoLLMProvider
from storyloom.services.characters import (
    CHARACTER_SCHEMA,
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
    finally:
        connection.close()
    assert version == 2
    assert "characters" in tables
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
    assert progress == [(1, 3, "One"), (2, 3, "Two"), (3, 3, "Empty")]
    assert service.count() == 2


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
