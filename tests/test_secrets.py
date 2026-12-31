"""Local credential store tests (DPAPI on Windows, permission fallback elsewhere)."""

import base64
import json
import os
import sys

import pytest

from storyloom import secrets


def test_secret_store_round_trip_and_overwrite(tmp_path):
    store = secrets.SecretStore(tmp_path / "nested" / "credentials.json")
    assert store.get("STORYLOOM_LLM_API_KEY") is None
    assert store.names() == []
    store.set("STORYLOOM_LLM_API_KEY", "sk-test-密钥-123")
    assert store.get("STORYLOOM_LLM_API_KEY") == "sk-test-密钥-123"
    store.set("STORYLOOM_LLM_API_KEY", "sk-second-value")
    assert store.get("STORYLOOM_LLM_API_KEY") == "sk-second-value"
    store.set("OTHER_KEY", "another-secret")
    assert store.names() == ["OTHER_KEY", "STORYLOOM_LLM_API_KEY"]

    raw = store.path.read_text(encoding="utf-8")
    assert "sk-second-value" not in raw
    assert "another-secret" not in raw
    data = json.loads(raw)
    assert data["version"] == 1
    assert set(data["entries"]) == {"OTHER_KEY", "STORYLOOM_LLM_API_KEY"}

    assert store.delete("STORYLOOM_LLM_API_KEY") is True
    assert store.delete("STORYLOOM_LLM_API_KEY") is False
    assert store.get("STORYLOOM_LLM_API_KEY") is None
    assert store.get("OTHER_KEY") == "another-secret"


def test_secret_store_rejects_empty_values(tmp_path):
    store = secrets.SecretStore(tmp_path / "credentials.json")
    with pytest.raises(ValueError):
        store.set("", "value")
    with pytest.raises(ValueError):
        store.set("NAME", "")


def test_secret_store_reports_corrupt_file(tmp_path):
    path = tmp_path / "credentials.json"
    path.write_text("not json", encoding="utf-8")
    store = secrets.SecretStore(path)
    with pytest.raises(secrets.SecretStoreError):
        store.get("STORYLOOM_LLM_API_KEY")
    path.write_text(json.dumps({"version": 99, "entries": {}}), encoding="utf-8")
    with pytest.raises(secrets.SecretStoreError):
        store.names()
    path.write_text(json.dumps({"version": 1, "entries": {"K": 5}}), encoding="utf-8")
    with pytest.raises(secrets.SecretStoreError):
        store.names()


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_secret_store_uses_dpapi_on_windows(tmp_path):
    store = secrets.SecretStore(tmp_path / "credentials.json")
    store.set("STORYLOOM_LLM_API_KEY", "sk-dpapi-secret")
    entries = json.loads(store.path.read_text(encoding="utf-8"))["entries"]
    encoded = entries["STORYLOOM_LLM_API_KEY"]
    assert encoded != base64.b64encode(b"sk-dpapi-secret").decode("ascii")
    assert store.get("STORYLOOM_LLM_API_KEY") == "sk-dpapi-secret"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission fallback")
def test_secret_store_uses_private_permissions_on_posix(tmp_path):
    store = secrets.SecretStore(tmp_path / "credentials.json")
    store.set("STORYLOOM_LLM_API_KEY", "sk-posix")
    assert oct(store.path.stat().st_mode & 0o777) == "0o600"
    assert store.get("STORYLOOM_LLM_API_KEY") == "sk-posix"


def test_apply_stored_key_loads_only_when_missing(tmp_path, monkeypatch):
    path = tmp_path / "credentials.json"
    secrets.SecretStore(path).set("STORYLOOM_TEST_APPLY_KEY", "sk-stored")
    monkeypatch.delenv("STORYLOOM_TEST_APPLY_KEY", raising=False)
    assert secrets.apply_stored_key("STORYLOOM_TEST_APPLY_KEY", path) is True
    assert os.environ["STORYLOOM_TEST_APPLY_KEY"] == "sk-stored"
    monkeypatch.setenv("STORYLOOM_TEST_APPLY_KEY", "sk-existing")
    assert secrets.apply_stored_key("STORYLOOM_TEST_APPLY_KEY", path) is False
    assert os.environ["STORYLOOM_TEST_APPLY_KEY"] == "sk-existing"
    monkeypatch.delenv("STORYLOOM_TEST_APPLY_KEY", raising=False)
    assert secrets.apply_stored_key("MISSING_KEY", path) is False
    assert "MISSING_KEY" not in os.environ


def test_apply_stored_key_ignores_unreadable_store(tmp_path, monkeypatch):
    path = tmp_path / "credentials.json"
    path.write_text("bad", encoding="utf-8")
    monkeypatch.delenv("STORYLOOM_TEST_APPLY_KEY", raising=False)
    assert secrets.apply_stored_key("STORYLOOM_TEST_APPLY_KEY", path) is False
    assert "STORYLOOM_TEST_APPLY_KEY" not in os.environ


def test_default_secret_path_follows_platform(tmp_path, monkeypatch):
    if sys.platform == "win32":
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        assert secrets.default_secret_path() == tmp_path / "StoryLoom" / "credentials.json"
    else:
        monkeypatch.setenv("HOME", str(tmp_path))
        assert (
            secrets.default_secret_path() == tmp_path / ".config" / "storyloom" / "credentials.json"
        )
