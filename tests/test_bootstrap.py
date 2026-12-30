from pathlib import Path

from fastapi.testclient import TestClient

from storyloom.app import create_app
from storyloom.config import StoryConfig, load_config
from storyloom.db import Database


def demo_config(tmp_path: Path) -> StoryConfig:
    return StoryConfig.model_validate(
        {
            "app": {"data_dir": str(tmp_path / "data"), "demo_mode": True},
            "llm": {"provider": "demo", "model": "local-demo"},
            "image": {"provider": "demo"},
        }
    )


def test_health_and_setup_status(tmp_path):
    config = demo_config(tmp_path)
    with TestClient(create_app(config)) as client:
        assert client.get("/api/health").json()["demo"] is True
        status = client.get("/api/setup/status").json()
        assert status["configured"] is True
        assert status["config"]["llm"]["api_key_configured"] is False


def test_database_initializes_all_tables(tmp_path):
    database = Database(tmp_path)
    database.initialize()
    database.initialize()
    tables = database.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table'")
    names = {row["name"] for row in tables}
    assert {
        "articles",
        "chapters",
        "prompt_runs",
        "prompt_items",
        "images",
        "jobs",
        "settings",
    } <= names


def test_missing_config_is_allowed_for_wizard(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("STORYLOOM_CONFIG", raising=False)
    config = load_config()
    assert config.configured is False
    assert config.data_dir == tmp_path / "data"
