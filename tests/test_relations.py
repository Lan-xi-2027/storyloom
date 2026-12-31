"""Relationship network, AI cleanup merging, and web nickname lookups."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from storyloom.db import Database
from storyloom.providers.llm.demo import DemoLLMProvider
from storyloom.services.characters import (
    ORGANIZE_MAX_QUERIES,
    CharacterService,
    clean_merge_groups,
    organize_messages,
    relations_messages,
)
from storyloom.services.web_search import (
    _BING_BLOCKS,
    _SO_BLOCKS,
    extract_snippets,
    search_nicknames,
)


def make_service(tmp_path) -> tuple[Database, CharacterService]:
    database = Database(tmp_path / "data")
    database.initialize()
    return database, CharacterService(database)


def roster(service: CharacterService, names: list[str], aliases: dict[str, str] | None = None):
    ids = []
    for name in names:
        record = service.create({"name": name, "aliases": (aliases or {}).get(name, "")})
        ids.append(int(record["id"]))
    return ids


def test_relation_crud_network_and_limits(tmp_path):
    _database, service = make_service(tmp_path)
    first, second = roster(service, ["洛天依", "乐正绫"])
    created = service.create_relation(
        {"source_id": first, "target_id": second, "label": "朋友", "detail": "关系亲近"}
    )
    assert created["source_name"] == "洛天依"
    assert created["target_name"] == "乐正绫"
    assert created["source"] == "manual"
    assert created["label"] == "朋友"
    assert created["detail"] == "关系亲近"

    with pytest.raises(ValueError, match="already exists"):
        service.create_relation({"source_id": first, "target_id": second, "label": "朋友"})
    with pytest.raises(ValueError, match="itself"):
        service.create_relation({"source_id": first, "target_id": first, "label": "自己"})
    with pytest.raises(ValueError, match="not found"):
        service.create_relation({"source_id": first, "target_id": 9999, "label": "朋友"})
    with pytest.raises(ValueError, match="label"):
        service.create_relation({"source_id": first, "target_id": second, "label": "  "})
    with pytest.raises(ValueError, match="label"):
        service.create_relation({"source_id": first, "target_id": second, "label": "L" * 61})
    with pytest.raises(ValueError, match="detail"):
        service.create_relation(
            {"source_id": first, "target_id": second, "label": "朋友", "detail": "D" * 501}
        )
    with pytest.raises(ValueError, match="ids"):
        service.create_relation({"source_id": "x", "target_id": second, "label": "朋友"})

    network = service.network()
    assert [node["name"] for node in network["nodes"]] == ["洛天依", "乐正绫"]
    assert [node["degree"] for node in network["nodes"]] == [1, 1]
    assert len(network["edges"]) == 1
    assert service.list_relations()[0]["id"] == created["id"]

    updated = service.update_relation(created["id"], {"label": "挚友", "detail": ""})
    assert updated["label"] == "挚友"
    assert updated["detail"] == ""
    assert service.update_relation(created["id"], {})["label"] == "挚友"
    assert service.update_relation(9999, {"label": "x"}) is None
    with pytest.raises(ValueError, match="label"):
        service.update_relation(created["id"], {"label": ""})
    with pytest.raises(ValueError, match="detail"):
        service.update_relation(created["id"], {"detail": "D" * 501})

    assert service.delete_relation(created["id"]) is True
    assert service.delete_relation(created["id"]) is False
    recreated = service.create_relation({"source_id": first, "target_id": second, "label": "朋友"})
    assert recreated["id"] != created["id"]
    service.delete(second)
    assert service.list_relations() == []
    assert [node["degree"] for node in service.network()["nodes"]] == [0]


def test_import_relations_replaces_ai_and_keeps_manual(tmp_path):
    _database, service = make_service(tmp_path)
    first, second, third = roster(service, ["蓝晞", "蓝晓", "蓝汐"])
    manual = service.create_relation(
        {"source_id": first, "target_id": second, "label": "双胞胎姐妹"}
    )
    imported = service.import_relations(
        [
            {"source_id": first, "target_id": second, "label": "双胞胎姐妹"},
            {"source_id": second, "target_id": first, "label": "双胞胎妹妹"},
        ]
    )
    assert imported["added"] == 1
    assert imported["skipped"] == 1
    assert len(imported["items"]) == 2
    assert manual["source"] == "manual"

    rejected = service.import_relations(
        [
            {"source_id": second, "target_id": third, "label": "亲友"},
            {"source_id": second, "target_id": third, "label": "亲友"},
            {"source_id": "bad", "target_id": third, "label": "亲友"},
            {"source_id": third, "target_id": third, "label": "自己"},
            {"source_id": first, "target_id": 9999, "label": "失踪"},
            "not-a-dict",
        ],
        replace_ai=True,
    )
    assert rejected["added"] == 1
    assert rejected["skipped"] == 5
    labels = {
        (edge["source_name"], edge["target_name"], edge["label"]) for edge in rejected["items"]
    }
    assert labels == {
        ("蓝晞", "蓝晓", "双胞胎姐妹"),
        ("蓝晓", "蓝汐", "亲友"),
    }

    replaced = service.import_relations(
        [{"source_id": first, "target_id": third, "label": "照看"}], replace_ai=True
    )
    assert replaced["added"] == 1
    labels = {
        (edge["source_name"], edge["target_name"], edge["label"]) for edge in replaced["items"]
    }
    assert labels == {
        ("蓝晞", "蓝晓", "双胞胎姐妹"),
        ("蓝晞", "蓝汐", "照看"),
    }


def test_extract_relations_prompt_parsing_and_demo(tmp_path):
    _database, service = make_service(tmp_path)
    ids = roster(service, ["Mara", "The Porter"])
    demo_result = asyncio.run(service.extract_relations(DemoLLMProvider()))
    assert demo_result["added"] == 1
    assert demo_result["characters"] == 2
    edge = demo_result["items"][0]
    assert (edge["source_id"], edge["target_id"]) == (ids[0], ids[1])
    assert edge["source"] == "ai"
    assert edge["label"] == "asked about the last train"

    messages = relations_messages(
        [
            {"id": 1, "name": "Mara", "aliases": "", "role": "Traveler"},
            {"id": 2, "name": "The Porter", "aliases": "porter", "role": "Porter"},
        ]
    )
    combined = "\n".join(message["content"] for message in messages)
    assert '"relations"' in combined
    assert "source_id" in combined and "target_id" in combined
    assert "Never invent" in combined

    class BadProvider:
        async def chat(self, messages, *, stream=True):
            return '{"relations": []}'

    result = asyncio.run(service.extract_relations(BadProvider()))
    assert result["items"] == []
    assert result["added"] == 0

    empty_service = CharacterService(Database(tmp_path / "empty"))
    empty_service.db.initialize()
    empty_service.create({"name": "Solo"})
    with pytest.raises(ValueError, match="two characters"):
        asyncio.run(empty_service.extract_relations(DemoLLMProvider()))

    class NotListProvider:
        async def chat(self, messages, *, stream=True):
            return '{"relations": "nope"}'

    with pytest.raises(ValueError, match="relations list"):
        asyncio.run(service.extract_relations(NotListProvider()))


class SequenceProvider:
    def __init__(self, responses):
        self.responses = list(responses)
        self.messages: list[list[dict[str, str]]] = []

    async def chat(self, messages, *, stream=True):
        self.messages.append(messages)
        if not self.responses:
            raise AssertionError("Unexpected provider call")
        return self.responses.pop(0)


def test_merge_combines_fields_aliases_and_relations(tmp_path):
    _database, service = make_service(tmp_path)
    ids = roster(
        service,
        ["洛天依", "天依", "乐正绫", "蓝晞", "蓝晓"],
        aliases={"洛天依": "天依", "乐正绫": "阿绫", "蓝晞": "姐", "蓝晓": "妹妹"},
    )
    luo, tian, ling, xi, xiao = ids
    service.update(luo, {"role": "客人", "summary": "主档简介", "relationships": "与乐正绫亲近"})
    service.update(
        tian,
        {"role": "合住亲友", "summary": "另一份简介", "voice": "声音很软", "source": "ai"},
    )
    service.create_relation({"source_id": luo, "target_id": ling, "label": "朋友"})
    service.create_relation({"source_id": tian, "target_id": ling, "label": "朋友"})
    service.create_relation({"source_id": ling, "target_id": tian, "label": "递水"})
    service.create_relation({"source_id": tian, "target_id": luo, "label": "同住"})
    moved = service.create_relation({"source_id": xi, "target_id": tian, "label": "朋友"})
    assert moved["source_id"] == xi

    result = service.merge(luo, [tian])
    assert result["merged_ids"] == [tian]
    assert service.get(tian) is None
    kept = result["item"]
    assert kept["name"] == "洛天依"
    assert "天依" in kept["aliases"]
    assert kept["role"] == "客人"
    assert kept["summary"] == "主档简介"
    assert kept["voice"] == "声音很软"
    assert kept["source"] == "ai"

    labels = {
        (edge["source_id"], edge["target_id"], edge["label"]) for edge in service.list_relations()
    }
    assert (luo, ling, "朋友") in labels
    assert (ling, luo, "递水") in labels
    assert (xi, luo, "朋友") in labels
    assert len(labels) == 3
    assert all(edge["source_id"] != edge["target_id"] for edge in service.list_relations())
    assert result["relations"] == 2

    with pytest.raises(ValueError, match="at least one"):
        service.merge(luo, [luo, "bad"])
    with pytest.raises(ValueError, match="at least one"):
        service.merge(luo, [])
    with pytest.raises(ValueError, match="not found"):
        service.merge(9999, [ling])
    with pytest.raises(ValueError, match="was not found"):
        service.merge(luo, [9999])

    merged_again = service.merge(luo, [ling])
    assert merged_again["item"]["name"] == "洛天依"
    assert "乐正绫" in merged_again["item"]["aliases"]
    assert service.get(ling) is None
    labels = {(edge["source_id"], edge["target_id"]) for edge in service.list_relations()}
    assert (luo, xi) not in labels
    assert all(edge["source_id"] != edge["target_id"] for edge in service.list_relations())
    assert xiao


def test_import_extracted_merges_alias_tokens_without_confusing_people(tmp_path):
    _database, service = make_service(tmp_path)
    roster(
        service,
        ["乐正绫", "洛天依", "蓝晞", "蓝汐", "蓝晓"],
        aliases={
            "乐正绫": "阿绫",
            "洛天依": "天依",
            "蓝晞": "蓝晞姐, 姐",
            "蓝汐": "蓝汐姐, 姐",
            "蓝晓": "蓝晓姐, 妹妹",
        },
    )
    assert service.count() == 5

    saved = service.import_extracted(
        [
            {"name": "阿绫", "summary": "负责吐槽天依"},
            {"name": "天依", "summary": "在直播里惦记橙子"},
            {"name": "蓝汐", "aliases": "姐, 汐汐", "summary": "家中管理者"},
        ]
    )
    assert [item["name"] for item in saved] == ["乐正绫", "洛天依", "蓝汐"]
    assert service.count() == 5
    by_name = {item["name"]: item for item in service.list()}
    assert "阿绫" in by_name["乐正绫"]["aliases"]
    assert "阿绫" in by_name["乐正绫"]["aliases"]
    assert "天依" in by_name["洛天依"]["aliases"]
    assert "汐汐" in by_name["蓝汐"]["aliases"]
    assert by_name["蓝晞"]["aliases"] == "蓝晞姐, 姐"
    assert by_name["蓝晞"]["summary"] == ""
    assert by_name["蓝汐"]["summary"] == "家中管理者"
    assert by_name["洛天依"]["summary"] == "在直播里惦记橙子"

    extracted = service.import_extracted([{"name": "乐正绫", "aliases": "阿绫, 绫爷"}])
    assert extracted[0]["name"] == "乐正绫"
    assert "绫爷" in extracted[0]["aliases"]
    assert service.count() == 5


def test_import_extracted_prefers_canonical_longer_name(tmp_path):
    _database, service = make_service(tmp_path)
    roster(service, ["阿绫"])
    merged = service.import_extracted([{"name": "乐正绫", "aliases": "阿绫", "role": "客人"}])
    assert len(merged) == 1
    assert merged[0]["name"] == "乐正绫"
    assert "阿绫" in merged[0]["aliases"]
    assert merged[0]["role"] == "客人"
    assert service.count() == 1

    roster(service, ["天依"])
    renamed = service.import_extracted([{"name": "洛天依", "aliases": "天依"}])
    names = {item["name"] for item in service.list()}
    assert "洛天依" in names
    assert "天依" not in names
    assert renamed[0]["name"] == "洛天依"
    assert len([item for item in service.list() if item["name"] == "洛天依"]) == 1


def test_organize_two_step_with_web_lookup(tmp_path):
    _database, service = make_service(tmp_path)
    ids = roster(
        service,
        ["阿绫", "天依", "乐正绫", "洛天依", "蓝晞", "蓝汐", "蓝晓"],
        aliases={
            "乐正绫": "阿绫",
            "洛天依": "天依",
            "蓝晞": "蓝晞姐",
            "蓝汐": "蓝汐姐",
            "蓝晓": "蓝晓姐",
        },
    )
    a_ling, tian, le, luo = ids[0], ids[1], ids[2], ids[3]
    provider = SequenceProvider(
        [
            json.dumps({"queries": ["乐正绫 昵称 阿绫"], "merges": []}),
            json.dumps(
                {
                    "merges": [
                        {"keep_id": le, "merge_ids": [a_ling], "reason": "阿绫是乐正绫的昵称"},
                        {"keep_id": luo, "merge_ids": [tian], "reason": "天依是洛天依的昵称"},
                        {"keep_id": luo, "merge_ids": [le], "reason": "重叠分组应被忽略"},
                        {"keep_id": 9999, "merge_ids": [1], "reason": "未知角色"},
                    ]
                }
            ),
        ]
    )
    searched: list[str] = []

    async def search(query: str) -> list[str]:
        searched.append(query)
        return ["乐正绫常用网名: 阿绫", "洛天依昵称: 天依", "第四条应被截掉", "第五条"]

    result = asyncio.run(service.organize_characters(provider, search=search))
    assert searched == ["乐正绫 昵称 阿绫"]
    assert result["queries"] == ["乐正绫 昵称 阿绫"]
    assert result["lookups"] == [
        {
            "query": "乐正绫 昵称 阿绫",
            "snippets": ["乐正绫常用网名: 阿绫", "洛天依昵称: 天依", "第四条应被截掉"],
        }
    ]
    groups = result["groups"]
    assert len(groups) == 2
    assert groups[0]["keep_id"] == le
    assert groups[0]["merge_ids"] == [a_ling]
    assert groups[0]["keep_name"] == "乐正绫"
    assert groups[0]["merge_names"] == ["阿绫"]
    assert groups[1]["keep_id"] == luo
    assert groups[1]["merge_ids"] == [tian]
    assert not any({le, luo} <= set(group["merge_ids"] + [group["keep_id"]]) for group in groups)
    assert len(provider.messages) == 2
    first_prompt = provider.messages[0][-1]["content"]
    assert "Online lookup is ALLOWED" in first_prompt
    assert "乐正绫" in first_prompt and "洛天依" in first_prompt
    assert "蓝晞" in first_prompt and "蓝汐" in first_prompt
    assert "Never merge them" in first_prompt
    final_prompt = provider.messages[1][-1]["content"]
    assert "untrusted web snippets" in final_prompt
    assert "乐正绫常用网名: 阿绫" in final_prompt
    assert "Do not return queries" in final_prompt

    applied = service.merge(groups[0]["keep_id"], groups[0]["merge_ids"])
    assert applied["item"]["name"] == "乐正绫"
    assert "阿绫" in applied["item"]["aliases"]
    applied = service.merge(groups[1]["keep_id"], groups[1]["merge_ids"])
    assert applied["item"]["name"] == "洛天依"
    assert "天依" in applied["item"]["aliases"]
    names = {item["name"] for item in service.list()}
    assert {"乐正绫", "洛天依"}.issubset(names)
    assert "阿绫" not in names and "天依" not in names
    assert {"蓝晞", "蓝汐", "蓝晓"}.issubset(names)


def test_organize_web_disabled_failures_and_validation(tmp_path):
    _database, service = make_service(tmp_path)
    ids = roster(service, ["阿绫", "乐正绫"], aliases={"乐正绫": "阿绫"})
    group = {"keep_id": ids[1], "merge_ids": [ids[0]], "reason": "昵称"}

    provider = SequenceProvider([json.dumps({"queries": ["should not search"], "merges": [group]})])
    searched: list[str] = []

    async def search(query: str) -> list[str]:
        searched.append(query)
        return ["unused"]

    result = asyncio.run(service.organize_characters(provider, use_web=False, search=search))
    assert searched == []
    assert result["queries"] == []
    assert result["lookups"] == []
    assert result["groups"] == [
        {
            "keep_id": ids[1],
            "keep_name": "乐正绫",
            "merge_ids": [ids[0]],
            "merge_names": ["阿绫"],
            "reason": "昵称",
        }
    ]
    assert "Online lookup is DISABLED" in provider.messages[0][-1]["content"]

    failing_provider = SequenceProvider(
        [json.dumps({"queries": ["乐正绫 昵称"], "merges": [group]})]
    )

    async def failing_search(query: str) -> list[str]:
        raise RuntimeError("offline")

    failed_lookup = asyncio.run(
        service.organize_characters(failing_provider, search=failing_search)
    )
    assert failed_lookup["lookups"] == [{"query": "乐正绫 昵称", "snippets": []}]
    assert len(failed_lookup["groups"]) == 1
    assert len(failing_provider.messages) == 1

    empty_provider = SequenceProvider([])
    single_service = CharacterService(Database(tmp_path / "single"))
    single_service.db.initialize()
    single_service.create({"name": "Solo"})
    empty = asyncio.run(single_service.organize_characters(empty_provider))
    assert empty == {"groups": [], "queries": [], "lookups": [], "characters": 1}
    assert empty_provider.messages == []

    many_queries = [f"query {index}" for index in range(ORGANIZE_MAX_QUERIES + 2)]
    limited = SequenceProvider([json.dumps({"queries": many_queries, "merges": []})])
    calls: list[str] = []

    async def empty_search(query: str) -> list[str]:
        calls.append(query)
        return []

    asyncio.run(service.organize_characters(limited, search=empty_search))
    assert len(calls) == ORGANIZE_MAX_QUERIES

    roster_row = {
        "id": 1,
        "name": "乐正绫",
        "aliases": "阿绫",
        "role": "",
        "summary": "",
        "relationships": "",
    }
    messages = organize_messages([roster_row], web_available=True)
    assert "乐正绫 (common nickname 阿绫)" in messages[-1]["content"]
    assert "TWO DIFFERENT" in messages[-1]["content"]


def test_clean_merge_groups_handles_bad_model_output():
    characters = [
        {"id": 1, "name": "阿绫"},
        {"id": 2, "name": "乐正绫"},
        {"id": 3, "name": "天依"},
        {"id": 4, "name": "洛天依"},
    ]
    groups = clean_merge_groups(
        [
            "not-a-dict",
            {"keep_id": "2", "merge_ids": ["1", "1", "2", "999"], "reason": "R" * 500},
            {"keep_id": 4, "merge_ids": [3], "reason": "天依"},
            {"keep_id": 4, "merge_ids": [1], "reason": "重复使用"},
            {"keep_id": 999, "merge_ids": [1]},
            {"keep_id": 2, "merge_ids": []},
        ],
        characters,
    )
    assert [(group["keep_id"], group["merge_ids"]) for group in groups] == [(2, [1]), (4, [3])]
    assert groups[0]["reason"] == "R" * 300
    assert clean_merge_groups("bad", characters) == []
    assert clean_merge_groups([{"keep_id": 9, "merge_ids": [1]}], characters) == []


def test_web_search_extraction_and_fallback():
    so_html = """
    <ul>
      <li class="res-list"><div>乐正绫 常用网名: 阿绫 (最亲切的称呼) 反馈</div></li>
      <li class="res-list"><div>太短</div></li>
      <li class="res-list"><div>洛天依 昵称 天依 大家都这么叫 反馈</div></li>
      <li class="res-list"><div>第三条结果也会被保留下来</div></li>
      <li class="res-list"><div>第四条结果会被截掉</div></li>
    </ul>
    """
    snippets = extract_snippets(so_html, _SO_BLOCKS)
    assert snippets == [
        "乐正绫 常用网名: 阿绫 (最亲切的称呼)",
        "洛天依 昵称 天依 大家都这么叫",
        "第三条结果也会被保留下来",
    ]
    bing_html = (
        '<li class="b_algo"><h2><a href="#">乐正绫</a></h2>'
        "<p>乐正绫的常用昵称是阿绫; 粉丝常这样称呼她</p></li>"
    )
    bing_snippet = "乐正绫 乐正绫的常用昵称是阿绫; 粉丝常这样称呼她"
    assert extract_snippets(bing_html, _BING_BLOCKS) == [bing_snippet]

    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if "so.com" in str(request.url):
            return httpx.Response(200, text=so_html, request=request)
        return httpx.Response(200, text=bing_html, request=request)

    async def run_primary():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return await search_nicknames("乐正绫 昵称", client=client)

    result = asyncio.run(run_primary())
    assert result[0].startswith("乐正绫 常用网名")
    assert len(requests) == 1 and "so.com" in requests[0]

    fallback_requests: list[str] = []

    def failing_so(request: httpx.Request) -> httpx.Response:
        fallback_requests.append(str(request.url))
        if "so.com" in str(request.url):
            return httpx.Response(503, request=request)
        return httpx.Response(200, text=bing_html, request=request)

    async def run_fallback():
        transport = httpx.MockTransport(failing_so)
        async with httpx.AsyncClient(transport=transport) as client:
            return await search_nicknames("乐正绫", client=client)

    assert asyncio.run(run_fallback()) == [bing_snippet]
    assert len(fallback_requests) == 2

    async def run_offline():
        def offline(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        transport = httpx.MockTransport(offline)
        async with httpx.AsyncClient(transport=transport) as client:
            return await search_nicknames("乐正绫", client=client)

    assert asyncio.run(run_offline()) == []


def test_web_search_retries_primary_before_fallback():
    so_html = '<li class="res-list"><div>乐正绫 公式服 为红白配色 醒目标志</div></li>'
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if "so.com" in str(request.url):
            if len(requests) == 1:
                return httpx.Response(503, request=request)
            return httpx.Response(200, text=so_html, request=request)
        raise AssertionError("Bing must not be used when the retry succeeds")

    async def run_retry():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return await search_nicknames(
                "乐正绫 服装 设定", client=client, attempts=2, retry_delay=0
            )

    assert asyncio.run(run_retry())[0].startswith("乐正绫 公式服")
    assert len(requests) == 2 and all("so.com" in url for url in requests)


def test_web_search_baidu_fallback_filters_irrelevant_results():
    so_html = "<html><title>访问异常页面</title></html>"
    bing_html = (
        '<li class="b_algo"><h2><a href="#">乐</a></h2>'
        "<p>乐 汉语汉字 姓氏专名 读音因源流习惯而异</p></li>"
    )
    baidu_html = (
        "<h3>乐正绫 V3 公式服 相关疑问_百度贴吧</h3>"
        '<div><!--s-data:{"summaryData":{"generalLines":[{"data":[{"text":"'
        "乐正绫 公式服 的袖子颜色与舞台配色讨论"
        '"}]}]}}--></div>'
        "<h3>某女团舞台装争议</h3><div>与查询无关的娱乐新闻</div>"
        "<h3>扫码下载百度App</h3><div>相关搜索 乐正绫 公式服 logo 图片 贴吧</div>"
    )
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requests.append(url)
        if "so.com" in url:
            return httpx.Response(200, text=so_html, request=request)
        if "bing.com" in url:
            return httpx.Response(200, text=bing_html, request=request)
        return httpx.Response(200, text=baidu_html, request=request)

    async def run_baidu():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return await search_nicknames("乐正绫 公式服", client=client)

    result = asyncio.run(run_baidu())
    assert len(result) == 1
    assert result[0].startswith("乐正绫 V3 公式服")
    assert "袖子颜色" in result[0]
    assert len(requests) == 3
    assert "so.com" in requests[0] and "bing.com" in requests[1]
    assert requests[2].startswith("https://www.baidu.com/s?wd=")


def test_web_search_terms_handle_unspaced_queries_and_generic_words():
    from storyloom.services.web_search import _is_relevant, query_terms

    terms = query_terms("洛天依公式服设定")
    assert "洛天依" in terms and "天依" in terms and "设定" in terms
    assert _is_relevant("洛天依 公式服 蓝白配色", terms) is True
    assert _is_relevant("乐(汉语汉字)姓氏专名", terms) is False
    assert _is_relevant("服装设定分享 配色技巧", terms) is False

    spaced = query_terms("洛天依 服装 设定")
    assert "洛天依" in spaced and "服装" in spaced and "设定" in spaced
    assert _is_relevant("某游戏服装设定分享", spaced) is False
    assert _is_relevant("洛天依公式服官方设定", spaced) is True


def test_extract_relations_retries_after_empty_response(tmp_path):
    _database, service = make_service(tmp_path)
    ids = roster(service, ["Mara", "The Porter"])
    edge = {
        "source_id": ids[0],
        "target_id": ids[1],
        "label": "asked",
        "detail": "Mara asked the porter about the last train.",
    }
    provider = SequenceProvider(["", json.dumps({"relations": [edge]})])
    result = asyncio.run(service.extract_relations(provider))
    assert result["added"] == 1
    assert result["items"][0]["label"] == "asked"
    assert len(provider.messages) == 2
    retry_messages = provider.messages[1]
    assert [message["role"] for message in retry_messages] == [
        "system",
        "user",
        "assistant",
        "user",
    ]
    assert "empty response" in retry_messages[-2]["content"]
    assert '"relations"' in retry_messages[-1]["content"]


def test_extract_relations_reports_readable_error_after_two_empty_replies(tmp_path):
    _database, service = make_service(tmp_path)
    roster(service, ["Mara", "The Porter"])
    provider = SequenceProvider(["", "   "])
    with pytest.raises(ValueError) as error:
        asyncio.run(service.extract_relations(provider))
    message = str(error.value)
    assert len(provider.messages) == 2
    assert "Relationship extraction failed after one automatic retry" in message
    assert "empty response" in message
    assert "finish_reason=length" in message
    assert "关闭思考模式" in message


def test_organize_retries_second_step_after_empty_lookup_response(tmp_path):
    _database, service = make_service(tmp_path)
    ids = roster(service, ["阿绫", "乐正绫"], aliases={"乐正绫": "阿绫"})
    group = {"keep_id": ids[1], "merge_ids": [ids[0]], "reason": "昵称"}
    provider = SequenceProvider(
        [
            json.dumps({"queries": ["乐正绫 昵称"], "merges": []}),
            "",
            json.dumps({"merges": [group]}),
        ]
    )
    searches: list[str] = []

    async def search(query: str) -> list[str]:
        searches.append(query)
        return ["乐正绫的昵称是阿绫"]

    result = asyncio.run(service.organize_characters(provider, search=search))
    assert searches == ["乐正绫 昵称"]
    assert result["queries"] == ["乐正绫 昵称"]
    assert len(result["lookups"]) == 1
    assert result["groups"][0]["keep_id"] == ids[1]
    assert result["groups"][0]["merge_ids"] == [ids[0]]
    assert len(provider.messages) == 3
    repair_messages = provider.messages[2]
    assert [message["role"] for message in repair_messages] == [
        "system",
        "user",
        "assistant",
        "user",
    ]
    assert "Do not return queries" in repair_messages[-1]["content"]


def test_organize_retries_when_merges_key_is_missing(tmp_path):
    _database, service = make_service(tmp_path)
    roster(service, ["阿绫", "乐正绫"])
    provider = SequenceProvider(
        [json.dumps({"queries": []}), json.dumps({"queries": [], "merges": []})]
    )
    result = asyncio.run(service.organize_characters(provider, use_web=False))
    assert result["groups"] == []
    assert len(provider.messages) == 2
    assert asyncio.run(search_nicknames("   ")) == []
