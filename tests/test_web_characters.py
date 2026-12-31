"""Web API tests for character profiles and writing references."""

from __future__ import annotations

from fastapi.testclient import TestClient

from storyloom.app import create_app
from tests.test_bootstrap import demo_config


def test_character_api_crud_extract_and_writing(tmp_path):
    with TestClient(create_app(demo_config(tmp_path / "runtime"))) as client:
        created = client.post(
            "/api/characters",
            json={"name": "Mara", "role": "Traveler", "summary": "Waiting for the last train."},
        )
        assert created.status_code == 201, created.text
        character = created.json()
        assert client.get("/api/characters").json()["items"][0]["name"] == "Mara"
        assert client.get("/api/characters?q=Travel").json()["items"]
        patched = client.patch(
            f"/api/characters/{character['id']}",
            json={
                "personality": "Quiet and careful",
                "age": "22",
                "gender": "female",
                "catchphrases": "Stay close.",
                "outfit": "深蓝色短外套与白色衬衫, 深色长裤。",
            },
        )
        assert patched.status_code == 200
        assert patched.json()["personality"] == "Quiet and careful"
        assert patched.json()["age"] == "22"
        assert patched.json()["gender"] == "female"
        assert patched.json()["catchphrases"] == "Stay close."
        assert patched.json()["outfit"] == "深蓝色短外套与白色衬衫, 深色长裤。"
        assert client.get(f"/api/characters/{character['id']}").status_code == 200

        article = client.get("/api/articles").json()["items"][0]
        extracted = client.post("/api/characters/extract", json={"article_id": article["id"]})
        assert extracted.status_code == 201, extracted.text
        assert [item["name"] for item in extracted.json()["items"]] == ["Mara", "The Porter"]
        assert client.post("/api/characters/extract", json={}).status_code == 422

        response = client.post(
            "/api/writing/generate",
            json={
                "mode": "continue",
                "text": "The station waited.",
                "instruction": "@Mara continue the scene",
                "character_ids": [character["id"]],
            },
        )
        assert response.status_code == 200
        assert '"station "' in response.text
        assert "lights" in response.text
        assert "event: done" in response.text

        assert client.delete(f"/api/characters/{character['id']}").status_code == 204
        assert client.get(f"/api/characters/{character['id']}").status_code == 404
        assert client.post("/api/characters", json={"name": ""}).status_code == 422


def test_writing_route_combines_selected_and_mentioned_characters(tmp_path, monkeypatch):
    import storyloom.routes.writing as writing_routes

    captured: dict = {}
    original = writing_routes.writing_messages

    def spy(mode, text, instruction, characters=None):
        captured["characters"] = characters
        return original(mode, text, instruction, characters)

    monkeypatch.setattr(writing_routes, "writing_messages", spy)
    with TestClient(create_app(demo_config(tmp_path / "runtime"))) as client:
        first = client.post("/api/characters", json={"name": "Mara"}).json()
        client.post("/api/characters", json={"name": "Blue"})
        response = client.post(
            "/api/writing/generate",
            json={
                "mode": "continue",
                "text": "The station waited.",
                "instruction": "@Blue keep the tone",
                "character_ids": [first["id"]],
            },
        )
        assert response.status_code == 200
    assert sorted(item["name"] for item in captured["characters"]) == ["Blue", "Mara"]


def test_character_api_batch_extract_selected_and_all(tmp_path):
    with TestClient(create_app(demo_config(tmp_path / "runtime"))) as client:
        articles = client.get("/api/articles").json()["items"]
        assert articles
        selected = client.post(
            "/api/characters/extract-batch", json={"article_ids": [articles[0]["id"]]}
        )
        assert selected.status_code == 200, selected.text
        body = selected.json()
        assert body["articles_total"] == 1
        assert body["articles_failed"] == 0
        assert [item["name"] for item in body["items"]] == ["Mara", "The Porter"]

        everything = client.post("/api/characters/extract-batch", json={})
        assert everything.status_code == 200, everything.text
        assert everything.json()["articles_total"] == len(articles)

        assert (
            client.post("/api/characters/extract-batch", json={"article_ids": []}).status_code
            == 422
        )
        missing = client.post("/api/characters/extract-batch", json={"article_ids": [999999]})
        assert missing.status_code == 200
        assert missing.json()["articles_total"] == 0
        assert missing.json()["missing"] == [999999]


def test_character_network_relation_organize_and_merge_api(tmp_path):
    with TestClient(create_app(demo_config(tmp_path / "runtime"))) as client:
        ling = client.post(
            "/api/characters", json={"name": "乐正绫", "aliases": "阿绫", "role": "客人"}
        ).json()
        a_ling = client.post("/api/characters", json={"name": "阿绫", "role": "客人"}).json()
        luo = client.post(
            "/api/characters", json={"name": "洛天依", "aliases": "天依", "role": "客人"}
        ).json()
        relation = client.post(
            "/api/characters/relations",
            json={
                "source_id": luo["id"],
                "target_id": ling["id"],
                "label": "朋友",
                "detail": "递水",
            },
        )
        assert relation.status_code == 201, relation.text
        body = relation.json()
        assert body["source_name"] == "洛天依"
        assert body["target_name"] == "乐正绫"

        network = client.get("/api/characters/network")
        assert network.status_code == 200
        assert len(network.json()["nodes"]) == 3
        assert network.json()["edges"][0]["label"] == "朋友"
        assert client.get("/api/characters/relations").json()["items"][0]["id"] == body["id"]

        assert (
            client.post(
                "/api/characters/relations",
                json={"source_id": luo["id"], "target_id": luo["id"], "label": "自己"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/characters/relations",
                json={"source_id": luo["id"], "target_id": ling["id"], "label": "朋友"},
            ).status_code
            == 422
        )
        patched = client.patch(f"/api/characters/relations/{body['id']}", json={"label": "挚友"})
        assert patched.status_code == 200
        assert patched.json()["label"] == "挚友"
        assert (
            client.patch("/api/characters/relations/999999", json={"label": "x"}).status_code == 404
        )

        extracted = client.post("/api/characters/relations/extract")
        assert extracted.status_code == 200, extracted.text
        assert extracted.json()["added"] == 1
        assert extracted.json()["characters"] == 3

        organize = client.post("/api/characters/organize", json={"use_web": False})
        assert organize.status_code == 200, organize.text
        assert organize.json()["groups"] == []

        merged = client.post(
            "/api/characters/merge",
            json={"keep_id": ling["id"], "merge_ids": [a_ling["id"]]},
        )
        assert merged.status_code == 200, merged.text
        item = merged.json()["item"]
        assert item["name"] == "乐正绫"
        assert "阿绫" in item["aliases"]
        assert client.get(f"/api/characters/{a_ling['id']}").status_code == 404
        assert (
            client.post(
                "/api/characters/merge",
                json={"keep_id": ling["id"], "merge_ids": []},
            ).status_code
            == 422
        )

        assert client.delete(f"/api/characters/relations/{body['id']}").status_code == 204
        assert client.delete(f"/api/characters/relations/{body['id']}").status_code == 404
