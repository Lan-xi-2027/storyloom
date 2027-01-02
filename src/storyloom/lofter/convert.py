"""Convert between LOFTER HTML and StoryLoom's Markdown-superset markup.

Everything in this module is pure: no browser, no network.  The caller may
pass an image resolver so remote pictures can be mirrored locally before the
markup is built.  StoryLoom stores rich text as readable Markdown with a few
inline tags (``<b>``, ``<i>``, ``<u>`` and ``![alt](relative/path)``); see
``storyloom.services.richtext``.
"""

# 中文提示信息使用全角标点, 与项目其它中文模块一致.
# ruff: noqa: RUF001

from __future__ import annotations

import html as html_lib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser

from storyloom.services.richtext import ImageRun, parse_rich, sanitize_alt

ImageResolver = Callable[[str, str], str]

_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][a-zA-Z0-9:-]*(?:\s[^<>]*)?/?>")

# Tags whose content never belongs in an imported article body.
_SKIP_TAGS = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "head",
        "title",
        "meta",
        "link",
        "iframe",
        "object",
        "embed",
        "svg",
        "canvas",
        "form",
        "button",
        "input",
        "select",
        "textarea",
        "audio",
        "video",
        "source",
    }
)
_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "main",
        "header",
        "footer",
        "aside",
        "blockquote",
        "figure",
        "figcaption",
        "pre",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "ul",
        "ol",
        "li",
        "dl",
        "dt",
        "dd",
        "table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "td",
        "th",
        "hr",
        "address",
        "details",
        "summary",
    }
)
# Inline elements that map onto a StoryLoom formatting tag.
_INLINE_STYLE_TAGS = {
    "b": "bold",
    "strong": "bold",
    "i": "italic",
    "em": "italic",
    "u": "underline",
    "ins": "underline",
}
_MARKUP_TAGS = {
    "bold": ("<b>", "</b>"),
    "italic": ("<i>", "</i>"),
    "underline": ("<u>", "</u>"),
}
_LOFTER_EMPHASIS = {
    "bold": ("<strong>", "</strong>"),
    "italic": ("<em>", "</em>"),
    "underline": ("<u>", "</u>"),
}
_CELL_TAGS = frozenset({"td", "th"})
_DEFAULT_MAX_IMAGES = 120


# ---------------------------------------------------------------------------
# Tiny DOM tree built on the standard library HTML parser
# ---------------------------------------------------------------------------


@dataclass
class _Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[_Node] = field(default_factory=list)
    text: str = ""


def _new_node(tag: str, attrs: dict[str, str] | None = None) -> _Node:
    return _Node(tag=tag, attrs=attrs if attrs is not None else {})


class _TreeBuilder(HTMLParser):
    """Build a forgiving element tree from real-world editor HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _new_node("#root")
        self.stack: list[_Node] = [self.root]

    def _append(self, node: _Node) -> None:
        parent = self.stack[-1]
        if node.tag == "" and parent.children and parent.children[-1].tag == "":
            parent.children[-1].text += node.text
        else:
            parent.children.append(node)

    def _close_open(self, name: str) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == name:
                del self.stack[index:]
                return

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        attrs_map = {key.lower(): (value or "") for key, value in attrs}
        if name == "br":
            self._append(_new_node("br"))
            return
        if name in _VOID_TAGS:
            if name == "img":
                self._append(_new_node("img", attrs_map))
            return
        if name in _BLOCK_TAGS:
            self._close_open("p")
            if name in {"li", "dt", "dd", "tr", "td", "th"}:
                self._close_open(name)
        node = _new_node(name, attrs_map)
        self._append(node)
        self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == name:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        if data:
            self._append(_Node(tag="", text=data))

    # Comments, doctypes and processing instructions never reach the article.
    def handle_comment(self, data: str) -> None:
        return

    def handle_decl(self, decl: str) -> None:
        return

    def handle_pi(self, data: str) -> None:
        return

    def unknown_decl(self, data: str) -> None:
        return

    def error(self, message: str) -> None:  # pragma: no cover - HTMLParser compat
        return


def looks_like_html(value: str) -> bool:
    """Whether a string contains at least one HTML-ish tag."""
    return bool(value) and bool(_HTML_TAG_RE.search(value))


def _collapse_text(value: str) -> str:
    """Collapse source whitespace the way a browser would render inline text."""
    return re.sub(r"\s+", " ", value.replace("\xa0", " "))


def _normalize_block(value: str) -> str:
    text = value.replace("\xa0", " ").replace("\r", "")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


class _Renderer:
    def __init__(
        self,
        resolve_image: ImageResolver | None,
        max_images: int,
    ) -> None:
        self.resolve_image = resolve_image
        self.max_images = max_images
        self.image_count = 0

    # -- block flow ---------------------------------------------------------
    def render(self, root: _Node) -> str:
        blocks = self._collect(root.children)
        return "\n\n".join(block for block in blocks if block)

    def _collect(self, nodes: list[_Node]) -> list[str]:
        blocks: list[str] = []
        self._flow(nodes, blocks)
        return blocks

    def _flush(self, buffer: list[str], blocks: list[str]) -> None:
        if not buffer:
            return
        text = "".join(buffer)
        buffer.clear()
        cleaned = _normalize_block(text)
        if cleaned:
            blocks.append(cleaned)

    def _flow(self, nodes: list[_Node], blocks: list[str]) -> None:
        buffer: list[str] = []
        for node in nodes:
            tag = node.tag
            if tag == "":
                buffer.append(_collapse_text(node.text))
            elif tag == "br":
                buffer.append("\n")
            elif tag == "img":
                piece = self._image(node)
                if piece:
                    buffer.append(piece)
            elif tag in _SKIP_TAGS:
                continue
            elif tag in _BLOCK_TAGS:
                self._flush(buffer, blocks)
                self._block(node, blocks)
            elif tag in _INLINE_STYLE_TAGS:
                buffer.append(self._inline(node))
            elif self._contains_block(node):
                # An inline wrapper around block content (e.g. <a><p>..</p></a>).
                self._flush(buffer, blocks)
                blocks.extend(self._collect(node.children))
            else:
                buffer.append(self._inline(node))
        self._flush(buffer, blocks)

    def _block(self, node: _Node, blocks: list[str]) -> None:
        tag = node.tag
        if tag in _SKIP_TAGS:
            return
        if tag == "hr":
            return
        if tag == "li":
            sub = self._collect(node.children)
            if sub:
                first = sub[0]
                blocks.append("• " + first)
                blocks.extend(sub[1:])
            return
        if tag in {"ul", "ol", "dl", "table", "thead", "tbody", "tfoot"}:
            blocks.extend(self._collect(node.children))
            return
        if tag == "tr":
            cells: list[str] = []
            for child in node.children:
                if child.tag in _CELL_TAGS:
                    cell_blocks = self._collect(child.children)
                    cell = " ".join(part for part in cell_blocks if part)
                    if cell.strip():
                        cells.append(cell.strip())
            if cells:
                blocks.append(" | ".join(cells))
            return
        if tag in _CELL_TAGS:
            blocks.extend(self._collect(node.children))
            return
        blocks.extend(self._collect(node.children))

    # -- inline -------------------------------------------------------------
    def _contains_block(self, node: _Node) -> bool:
        for child in node.children:
            if child.tag in _BLOCK_TAGS or child.tag == "tr":
                return True
            if child.tag and self._contains_block(child):
                return True
        return False

    def _inline(self, node: _Node) -> str:
        tag = node.tag
        if tag == "":
            return _collapse_text(node.text)
        if tag == "br":
            return "\n"
        if tag == "img":
            return self._image(node)
        if tag in _SKIP_TAGS or tag == "hr":
            return ""
        if tag in _INLINE_STYLE_TAGS:
            inner = "".join(self._inline(child) for child in node.children)
            return _wrap_markup(inner, _INLINE_STYLE_TAGS[tag])
        if self._contains_block(node):
            return " ".join(part for part in self._collect(node.children) if part)
        return "".join(self._inline(child) for child in node.children)

    def _image(self, node: _Node) -> str:
        attrs = node.attrs
        raw_src = (
            attrs.get("data-original")
            or attrs.get("data-src")
            or attrs.get("data-lazyload")
            or attrs.get("src")
            or ""
        ).strip()
        if not raw_src or raw_src.lower().startswith(("data:", "javascript:", "about:")):
            return ""
        alt = sanitize_alt(attrs.get("alt") or attrs.get("title") or "")
        if self.image_count >= self.max_images:
            return ""
        self.image_count += 1
        target = raw_src
        if self.resolve_image is not None:
            try:
                resolved = self.resolve_image(raw_src, alt) or ""
            except Exception:
                resolved = ""
            if resolved:
                target = resolved
        target = (
            target.replace(" ", "%20").replace("(", "%28").replace(")", "%29").replace("\n", "")
        )
        if not target:
            return ""
        safe_alt = re.sub(r"[\[\]()\n\r]", " ", alt).strip()[:120]
        return f"![{safe_alt}]({target})"


def _wrap_markup(inner: str, kind: str) -> str:
    """Wrap the non-whitespace core of ``inner`` with a StoryLoom tag."""
    if not inner or not inner.strip():
        return inner
    opening, closing = _MARKUP_TAGS[kind]
    match = re.match(r"^(\s*)(.*?)(\s*)$", inner, flags=re.S)
    assert match is not None
    lead, core, trail = match.groups()
    return f"{lead}{opening}{core}{closing}{trail}"


def html_to_storyloom(
    html: str,
    *,
    resolve_image: ImageResolver | None = None,
    max_images: int = _DEFAULT_MAX_IMAGES,
) -> str:
    """Convert LOFTER/editor HTML to StoryLoom's readable rich markup.

    * paragraph-ish blocks become blank-line separated blocks;
    * ``<br>`` becomes a line break inside a block;
    * ``<b>/<strong>``, ``<i>/<em>`` and ``<u>/<ins>`` map onto StoryLoom tags;
    * other formatting (colour, alignment, fonts) is dropped but its text kept;
    * ``<script>``/``<style>`` and form/embed content is stripped;
    * HTML entities are decoded by the parser;
    * images become ``![alt](resolved)`` where ``resolved`` comes from
      ``resolve_image(src, alt)`` (or the original URL when no resolver is given);
    * text without any HTML tag is returned unchanged apart from outer whitespace.
    """
    if not html:
        return ""
    text = str(html).replace("\r\n", "\n").replace("\r", "\n")
    if not looks_like_html(text):
        return text.strip()
    builder = _TreeBuilder()
    builder.feed(text)
    builder.close()
    renderer = _Renderer(resolve_image, max_images)
    rendered = renderer.render(builder.root)
    return rendered


# ---------------------------------------------------------------------------
# StoryLoom -> LOFTER paragraph HTML (for the in-browser editor)
# ---------------------------------------------------------------------------


def _wrap_run(text: str, tags: tuple[str, ...]) -> str:
    escaped = html_lib.escape(text, quote=False)
    if "underline" in tags:
        escaped = f"<u>{escaped}</u>"
    if "italic" in tags:
        escaped = f"<em>{escaped}</em>"
    if "bold" in tags:
        escaped = f"<strong>{escaped}</strong>"
    return escaped


def storyloom_to_lofter_html(content: str) -> str:
    """Render StoryLoom content as LOFTER-friendly paragraph HTML.

    Every non-empty line becomes its own ``<p>``.  ``<b>``/``<i>``/``<u>`` are
    translated to ``<strong>``/``<em>``/``<u>`` with HTML escaping; StoryLoom
    colour/highlight spans are dropped (the text is kept).  Inline images are
    replaced by a visible placeholder because this version does not upload
    pictures to the LOFTER image host.
    """
    if not content:
        return ""
    paragraphs: list[list[tuple[str, tuple[str, ...]]]] = [[]]
    for run in parse_rich(content):
        if isinstance(run, ImageRun):
            placeholder = f"[图片：{run.alt}]" if run.alt else "[图片]"
            paragraphs[-1].append((placeholder, ()))
            continue
        lines = run.text.split("\n")
        for index, line in enumerate(lines):
            if index > 0:
                paragraphs.append([])
            if line:
                paragraphs[-1].append((line, run.tags))
    rendered: list[str] = []
    for pieces in paragraphs:
        if not pieces:
            continue
        inner = "".join(_wrap_run(text, tags) for text, tags in pieces)
        if not inner.strip():
            continue
        rendered.append(f"<p>{inner}</p>")
    return "\n".join(rendered)


# ---------------------------------------------------------------------------
# Titles and tags
# ---------------------------------------------------------------------------

MAX_TEXT_TITLE = 50
MAX_TAGS = 10
MAX_TAG_LENGTH = 20
_TAG_SPLIT_RE = re.compile(r"[,，、;；#\n\r]+")


def clip_title(title: str, limit: int = MAX_TEXT_TITLE) -> tuple[str, bool]:
    """Collapse whitespace and clip a title to ``limit`` code points.

    Returns ``(title, truncated)``.  The LOFTER "text" modal accepts roughly
    50 characters; longer titles are clipped instead of being rejected.
    """
    text = " ".join(str(title or "").split())
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def parse_tags(value: str | list[str] | tuple[str, ...] | None) -> list[str]:
    """Split a comma-separated (or list) tag string into cleaned unique tags."""
    if value is None:
        return []
    raw_items = [value] if isinstance(value, str) else [str(item) for item in value]
    tags: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        for raw in _TAG_SPLIT_RE.split(item):
            tag = raw.strip().strip("#").strip()
            tag = re.sub(r"\s+", " ", tag)
            if not tag:
                continue
            key = tag.casefold()
            if key in seen:
                continue
            seen.add(key)
            tags.append(tag)
    return tags


def validate_tags(tags: list[str]) -> None:
    """Raise ``ValueError`` when tags exceed LOFTER's practical limits."""
    if len(tags) > MAX_TAGS:
        raise ValueError(f"老福特最多支持 {MAX_TAGS} 个标签（当前 {len(tags)} 个）。")
    for tag in tags:
        if len(tag) > MAX_TAG_LENGTH:
            raise ValueError(f"标签「{tag}」超过 {MAX_TAG_LENGTH} 个字符，请缩短后再发布。")
