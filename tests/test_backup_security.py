import io
import json
import sqlite3
import zipfile

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from storyloom.app import create_app
from storyloom.db import Database
from storyloom.security import safe_child
from storyloom.services.backup import export_archive, restore_archive
from tests.test_bootstrap import demo_config


def test_backup_round_trip_preserves_data_and_sanitizes_config(tmp_path):
    config = demo_config(tmp_path)
    database = Database(config.data_dir)
    database.initialize()
    database.execute(
        "INSERT INTO articles(title, content, created_at, updated_at) "
        "VALUES ('Original', 'text', 'now', 'now')"
    )
    archive = export_archive(database, config)
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        exported_config = json.loads(zipped.read("config.sanitized.json"))
        assert exported_config["app"]["data_dir"] == "./data"
        assert "api_key_configured" not in exported_config["llm"]
    database.execute("DELETE FROM articles")
    result = restore_archive(database, archive)
    assert result["ok"] is True
    assert database.fetch_one("SELECT title FROM articles")["title"] == "Original"
    assert list((tmp_path / "data" / "backups").glob("before-restore-*.db"))


def test_backup_rejects_zip_traversal(tmp_path):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("storyloom.db", b"bad")
        archive.writestr("../outside.txt", b"bad")
    with pytest.raises(ValueError, match="Unsafe archive path"):
        restore_archive(Database(tmp_path / "data"), output.getvalue())
    assert not (tmp_path / "outside.txt").exists()


def test_backup_rejects_non_database(tmp_path):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("storyloom.db", b"not sqlite")
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        restore_archive(Database(tmp_path / "data"), output.getvalue())


def test_path_traversal_guard(tmp_path):
    with pytest.raises(HTTPException):
        safe_child(tmp_path, "../secret")
    with pytest.raises(HTTPException):
        safe_child(tmp_path, "images/../../secret")
    assert safe_child(tmp_path, "images/ok.png") == tmp_path / "images" / "ok.png"


def test_backup_http_export(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        response = client.get("/api/backup/export")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert "storyloom.db" in archive.namelist()
