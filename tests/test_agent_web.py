"""Static regression checks for the AI creation assistant frontend."""

import json
import re
from pathlib import Path

WEB = Path(__file__).parents[1] / "src" / "storyloom" / "web"
JS = WEB / "static" / "js"
PAGES = JS / "pages"
CSS = WEB / "static" / "css" / "app.css"
CATALOGS = WEB.parent / "i18n"

AGENT_KEYS = {
    "nav.agent",
    "agent.title",
    "agent.subtitle",
    "agent.newChat",
    "agent.sessions",
    "agent.untitled",
    "agent.empty",
    "agent.emptyHint",
    "agent.article",
    "agent.noArticle",
    "agent.placeholder",
    "agent.send",
    "agent.stop",
    "agent.you",
    "agent.assistant",
    "agent.thinking",
    "agent.toolCall",
    "agent.toolDone",
    "agent.toolFailed",
    "agent.toolArgs",
    "agent.toolResult",
    "agent.cancelled",
    "agent.error",
    "agent.deleteConfirm",
    "agent.deleteSession",
    "agent.suggest1",
    "agent.suggest2",
    "agent.suggest3",
}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_catalogs() -> dict[str, dict[str, str]]:
    return {name: json.loads(read(CATALOGS / name)) for name in ("en-US.json", "zh-CN.json")}


def test_agent_page_exports_and_renders_required_controls():
    source = read(PAGES / "agent.js")
    assert "export async function agentPage" in source
    for element_id in (
        "agent-new",
        "agent-sessions",
        "agent-article",
        "agent-messages",
        "agent-input",
        "agent-send",
        "agent-stop",
    ):
        assert f'id="{element_id}"' in source, element_id
    for endpoint in (
        "'/api/agent/sessions'",
        "/api/agent/sessions/${sessionId}",
        "'/api/articles'",
        "/api/images/",
    ):
        assert endpoint in source, endpoint
    assert "escapeHtml" in source
    assert "renderSafeMarkdown" in source
    assert 'loading="lazy"' in source


def test_agent_page_handles_stream_lifecycle_and_sessions():
    source = read(PAGES / "agent.js")
    for callback in ("onDelta", "onToolCall", "onToolResult", "onDone", "onCancelled", "onError"):
        assert callback in source, callback
    assert "streamAgent(sessionId, { content, article_id: articleId }" in source
    assert "title: content.slice(0, 40), article_id: articleId" in source
    assert "new AbortController()" in source
    assert "controller?.abort()" in source
    assert "sendButton.disabled = value" in source
    assert "stopButton.disabled = !value" in source
    assert "input.disabled = value" in source
    assert "confirm(t('agent.deleteConfirm'))" in source
    assert "t('agent.untitled')" in source
    assert re.search(
        r"return \(\) => \{\s*disposed = true;\s*controller\?\.abort\(\);\s*\};",
        source,
    )


def test_agent_page_renders_tool_cards_images_and_history():
    source = read(PAGES / "agent.js")
    for token in (
        "agent-tool",
        "agent-tool-result",
        "agent-images",
        "agent-tool-name",
        "tool_call_id",
        "tool_name",
        "tool_args",
        "tool_result",
        "tool_ok",
        "message?.role === 'user'",
        "message?.role === 'assistant'",
        "message?.role === 'tool'",
        "image_id",
        "TOOL_SUMMARY_LIMIT = 280",
    ):
        assert token in source, token


def test_agent_page_renders_empty_state_and_suggestions():
    source = read(PAGES / "agent.js")
    for key in (
        "agent.empty",
        "agent.emptyHint",
        "agent.suggest1",
        "agent.suggest2",
        "agent.suggest3",
    ):
        assert f"t('{key}')" in source, key
    assert 'data-suggest="agent.suggest1"' in source


def test_stream_agent_parses_all_sse_events_and_keeps_stream_writing():
    source = read(JS / "api.js")
    assert "export async function streamAgent" in source
    assert "export async function streamWriting" in source
    assert "'/api/writing/generate'" in source
    assert "/api/agent/sessions/${sessionId}/messages" in source
    for name in ("onDelta", "onToolCall", "onToolResult", "onDone", "onCancelled", "onError"):
        assert name in source, name
    for event in ("'delta'", "'tool_call'", "'tool_result'", "'done'", "'cancelled'", "'error'"):
        assert event in source, event
    assert "JSON.parse" in source
    assert "response.ok" in source


def test_app_registers_agent_route_and_navigation_order():
    source = read(JS / "app.js")
    assert "import { agentPage } from './pages/agent.js';" in source
    assert "route('agent', agentPage);" in source
    assert "['agent', 'nav.agent']" in source
    assert (
        source.index("route('writing', writingPage);")
        < source.index("route('agent', agentPage);")
        < source.index("route('characters', charactersPage);")
    )
    assert (
        source.index("['writing', 'nav.writing']")
        < source.index("['agent', 'nav.agent']")
        < source.index("['characters', 'nav.characters']")
    )


def test_agent_catalog_keys_match_across_languages():
    catalogs = load_catalogs()
    for name, catalog in catalogs.items():
        missing = AGENT_KEYS - catalog.keys()
        assert not missing, (name, sorted(missing))
    english = catalogs["en-US.json"]
    chinese = catalogs["zh-CN.json"]
    for key in AGENT_KEYS:
        placeholders_en = set(re.findall(r"\{([a-z]+)\}", english[key]))
        placeholders_zh = set(re.findall(r"\{([a-z]+)\}", chinese[key]))
        assert placeholders_en == placeholders_zh, (key, placeholders_en, placeholders_zh)
    assert {"nav.writing", "nav.characters", "relations.title"} <= english.keys()


def test_agent_page_translation_keys_exist_in_both_catalogs():
    catalogs = load_catalogs()
    source = read(PAGES / "agent.js")
    used = set(re.findall(r"\bt\('(agent\.[^']+)'", source))
    expected = {key for key in AGENT_KEYS if key.startswith("agent.")}
    assert used == expected, sorted(expected - used)
    for key in used | {"nav.agent"}:
        assert key in catalogs["en-US.json"], key
        assert key in catalogs["zh-CN.json"], key


def test_agent_styles_cover_layout_and_narrow_screens():
    source = read(CSS)
    for selector in (
        ".agent-layout",
        ".agent-sessions-panel",
        ".agent-sessions",
        ".agent-session",
        ".agent-session.active",
        ".agent-chat",
        ".agent-toolbar",
        ".agent-messages",
        ".agent-message",
        ".agent-message.user",
        ".agent-message.assistant",
        ".agent-tool",
        ".agent-tool-result",
        ".agent-images",
        ".agent-composer",
    ):
        assert selector in source, selector
    assert re.search(r"@media \(max-width: 900px\)\s*\{\s*\.agent-layout", source)


def test_agent_frontend_has_no_external_resources():
    for path in (PAGES / "agent.js", JS / "api.js", JS / "app.js"):
        source = read(path).lower()
        assert "http://" not in source, path.name
        assert "https://" not in source, path.name
        assert "cdn" not in source, path.name
