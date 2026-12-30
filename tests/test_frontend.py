import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from storyloom.app import create_app
from storyloom.config import load_config
from tests.test_bootstrap import demo_config

WEB = Path(__file__).parents[1] / "src" / "storyloom" / "web"


def test_i18n_catalogs_have_identical_keys():
    catalogs = WEB.parent / "i18n"
    english = json.loads((catalogs / "en-US.json").read_text(encoding="utf-8"))
    chinese = json.loads((catalogs / "zh-CN.json").read_text(encoding="utf-8"))
    assert english.keys() == chinese.keys()
    for path in (WEB / "static" / "js").rglob("*.js"):
        source = path.read_text(encoding="utf-8")
        for key in re.findall(r"\bt\('([^']+)'", source):
            assert key in english, f"Missing i18n key {key} in {path.name}"


def test_all_javascript_module_imports_resolve():
    for path in (WEB / "static" / "js").rglob("*.js"):
        source = path.read_text(encoding="utf-8")
        for specifier in re.findall(r"from\s+['\"](\.[^'\"]+)['\"]", source):
            assert (path.parent / specifier).resolve().is_file(), (path, specifier)


def test_frontend_has_no_external_resources():
    for path in (WEB / "templates").rglob("*"):
        if path.is_file():
            source = path.read_text(encoding="utf-8")
            assert "https://" not in source
            assert "http://" not in source
            assert "cdn" not in source.lower()


def test_demo_serves_every_frontend_module(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        index = client.get("/")
        assert index.status_code == 200
        for path in (WEB / "static").rglob("*"):
            if path.is_file():
                relative = path.relative_to(WEB / "static").as_posix()
                response = client.get(f"/static/{relative}")
                assert response.status_code == 200, relative


def test_demo_forces_fake_providers_even_with_real_config(tmp_path, monkeypatch):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        '[app]\ndata_dir = "./data"\n[llm]\nprovider = "openai_compatible"\n'
        'base_url = "http://example.invalid"\nmodel = "private-model"\n'
        '[image]\nprovider = "a1111"\nbase_url = "http://example.invalid"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    config = load_config(demo=True)
    assert config.llm.provider == "demo"
    assert config.image.provider == "demo"
    assert config.llm.base_url == ""
    assert config.image.base_url == ""
