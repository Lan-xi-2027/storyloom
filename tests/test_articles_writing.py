from storyloom.app import create_app
from storyloom.demo import seed_demo
from storyloom.services.writing import writing_messages
from tests.test_bootstrap import demo_config


def test_article_crud_search_and_import(tmp_path):
    from fastapi.testclient import TestClient

    with TestClient(create_app(demo_config(tmp_path))) as client:
        created = client.post(
            "/api/articles", json={"title": "A Generic Tale", "content": "A lantern glows."}
        )
        assert created.status_code == 201
        article_id = created.json()["id"]
        assert client.get("/api/articles?q=lantern").json()["items"][0]["id"] == article_id
        chapter = client.post(
            f"/api/articles/{article_id}/chapters",
            json={"title": "Arrival", "content": "The road bends."},
        )
        assert chapter.status_code == 201
        chapter_id = chapter.json()["id"]
        assert (
            client.patch(
                f"/api/articles/chapters/{chapter_id}", json={"content": "The road turns."}
            ).json()["content"]
            == "The road turns."
        )
        imported = client.post(
            "/api/articles/import",
            files={"file": ("sample.md", b"# Imported title\n\nText.", "text/markdown")},
        )
        assert imported.json()["title"] == "Imported title"
        assert client.delete(f"/api/articles/chapters/{chapter_id}").status_code == 204
        assert client.delete(f"/api/articles/{article_id}").status_code == 204


def test_demo_seed_and_streaming_writing(tmp_path):
    from fastapi.testclient import TestClient

    app = create_app(demo_config(tmp_path))
    seed_demo(app.state.database)
    with TestClient(app) as client:
        assert len(client.get("/api/articles").json()["items"]) == 1
        response = client.post(
            "/api/writing/generate",
            json={"text": "The door opened.", "instruction": "Keep it quiet.", "stream": True},
        )
        assert response.status_code == 200
        assert "event: delta" in response.text
        assert "event: done" in response.text
        import json

        text = "".join(
            json.loads(line[5:]).get("text", "")
            for line in response.text.splitlines()
            if line.startswith("data:")
        )
        assert "station lights" in text


def test_writing_prompt_modes():
    assert "Continue" in writing_messages("continue", "text", "")[1]["content"]
    assert "Rewrite" in writing_messages("rewrite", "text", "shorter")[1]["content"]
