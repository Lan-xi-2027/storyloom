"""Static regression checks for the relationship-network frontend."""

import json
import re
from pathlib import Path

WEB = Path(__file__).parents[1] / "src" / "storyloom" / "web"
JS = WEB / "static" / "js"
PAGES = JS / "pages"
CSS = WEB / "static" / "css" / "app.css"
CATALOGS = WEB.parent / "i18n"

RELATION_KEYS = {
    "nav.relations",
    "relations.title",
    "relations.subtitle",
    "relations.extract",
    "relations.organize",
    "relations.useWeb",
    "relations.refresh",
    "relations.add",
    "relations.source",
    "relations.target",
    "relations.label",
    "relations.detail",
    "relations.selectCharacter",
    "relations.list",
    "relations.empty",
    "relations.graphEmpty",
    "relations.noCharacters",
    "relations.pickCharacters",
    "relations.labelRequired",
    "relations.added",
    "relations.deleted",
    "relations.confirmDelete",
    "relations.extractDone",
    "relations.extractNone",
    "relations.organizeHint",
    "relations.organizeNone",
    "relations.organizeConfirm",
    "relations.organizeDetail",
    "relations.organizeMerged",
}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_catalogs() -> dict[str, dict[str, str]]:
    return {name: json.loads(read(CATALOGS / name)) for name in ("en-US.json", "zh-CN.json")}


def test_relations_page_wires_network_endpoints_and_controls():
    source = read(PAGES / "relations.js")
    assert "export async function relationsPage" in source
    for endpoint in (
        "'/api/characters'",
        "'/api/characters/network'",
        "'/api/characters/relations'",
        "/api/characters/relations/extract",
        "'/api/characters/organize'",
        "'/api/characters/merge'",
    ):
        assert endpoint in source
    for element_id in (
        "relations-extract",
        "relations-organize",
        "relations-use-web",
        "relations-refresh",
        "relations-graph",
        "relations-list",
        "relation-form",
        "relation-source",
        "relation-target",
        "relation-label",
        "relation-detail",
        "relation-add",
    ):
        assert f'id="{element_id}"' in source
    assert "<svg" in source
    assert "viewBox=" in source
    assert "escapeHtml" in source
    assert "return () => {};" in source


def test_relations_graph_rendering_is_self_contained_and_guards_nan():
    source = read(PAGES / "relations.js")
    lowered = source.lower()
    assert "http://" not in lowered
    assert "https://" not in lowered
    assert "cdn" not in lowered
    assert "Number.isFinite" in source
    assert "Math.hypot" in source
    assert "relations.graphEmpty" in source
    assert "relations.organizeConfirm" in source
    assert "relations.organizeDetail" in source


def test_app_registers_relations_route_and_navigation():
    source = read(JS / "app.js")
    assert "import { relationsPage } from './pages/relations.js';" in source
    assert "route('relations', relationsPage);" in source
    assert "['relations', 'nav.relations']" in source
    assert source.index("route('characters', charactersPage);") < source.index(
        "route('relations', relationsPage);"
    )
    assert source.index("['characters', 'nav.characters']") < source.index(
        "['relations', 'nav.relations']"
    )


def test_characters_page_adds_ai_organize_entry():
    source = read(PAGES / "characters.js")
    assert 'id="characters-organize"' in source
    assert 'id="characters-use-web"' in source
    assert "'/api/characters/organize'" in source
    assert "'/api/characters/merge'" in source
    assert "t('relations.organize')" in source
    assert "t('relations.useWeb')" in source
    assert "t('relations.organizeConfirm'" in source
    assert "t('relations.organizeMerged'" in source
    # The existing batch extraction entry stays intact.
    assert 'id="characters-extract"' in source
    assert "'/api/characters/extract-batch'" in source


def test_relations_styles_cover_graph_and_narrow_screens():
    source = read(CSS)
    for selector in (
        ".relations-toolbar",
        ".relations-actions",
        ".relations-layout",
        ".relations-graph",
        ".relations-graph svg",
        ".graph-edge",
        ".graph-node",
        ".relations-list",
        ".relation-item",
        ".relation-form",
        ".characters-organize",
    ):
        assert selector in source
    assert re.search(r"@media \(max-width: 900px\)\s*\{\s*\.relations-layout", source)


def test_relation_catalog_keys_match_across_languages():
    catalogs = load_catalogs()
    for name, catalog in catalogs.items():
        missing = RELATION_KEYS - catalog.keys()
        assert not missing, (name, sorted(missing))
    english = catalogs["en-US.json"]
    chinese = catalogs["zh-CN.json"]
    for key in RELATION_KEYS:
        placeholders_en = set(re.findall(r"\{([a-z]+)\}", english[key]))
        placeholders_zh = set(re.findall(r"\{([a-z]+)\}", chinese[key]))
        assert placeholders_en == placeholders_zh, (key, placeholders_en, placeholders_zh)


def test_relations_page_translation_keys_exist_in_both_catalogs():
    catalogs = load_catalogs()
    for page in ("relations.js", "characters.js"):
        source = read(PAGES / page)
        for key in re.findall(r"\bt\('([^']+)'", source):
            if key.startswith(("relations.", "nav.")):
                assert key in catalogs["en-US.json"], (page, key)
                assert key in catalogs["zh-CN.json"], (page, key)
