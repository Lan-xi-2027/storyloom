"""Lightweight rich-text markup shared by the editors and text consumers.

Article content stays a readable Markdown superset so that imports, exports and
existing plain-text workflows keep working:

* ``<b>text</b>``, ``<i>text</i>``, ``<u>text</u>`` for emphasis;
* ``<span style="color:#d24747">text</span>`` for font colour;
* ``<span style="background-color:#ffe58f">text</span>`` for highlight;
* ``![alt](images/articles/....png)`` for an inline image stored inside the
  workspace data directory.

Plain text that does not use this markup is returned unchanged.  ``plain_text``
strips the formatting for AI prompts, character extraction and word counts.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from storyloom.security import SecurityError, safe_child

HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
ALLOWED_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})
MAX_ARTICLE_IMAGE_BYTES = 25 * 1024 * 1024
ARTICLE_IMAGE_FOLDER = "images/articles"
_RICH_TAG_PREFIXES = ("color_", "mark_")
_RICH_TAG_NAMES = ("bold", "italic", "underline")

_TOKEN_RE = re.compile(
    r"<span style=\"(?P<span_kind>color|background-color):(?P<span_hex>#[0-9a-fA-F]{6})\">"
    r"|</span>"
    r"|<(?P<open>b|i|u)>"
    r"|</(?P<close>b|i|u)>",
    re.IGNORECASE,
)
_IMAGE_RE = re.compile(r"!\[(?P<alt>[^\]\n]*)\]\((?P<path>[^)\n]+)\)")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['\u2019-][A-Za-z0-9]+)*")
_TAG_KIND_ORDER = {"bold": 0, "italic": 1, "underline": 2}


@dataclass(frozen=True)
class TextRun:
    """A run of text carrying a set of editor tags such as ``bold``."""

    text: str
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class ImageRun:
    """An inline image reference with optional alternative text."""

    path: str
    alt: str = ""


Run = TextRun | ImageRun


def normalize_color(value: str) -> str:
    """Return a lowercase ``#rrggbb`` colour or raise ``ValueError``."""
    candidate = value.strip()
    if not HEX_COLOR.match(candidate):
        raise ValueError(f"Invalid colour: {value!r}")
    return candidate.lower()


def span_open(kind: str, color: str) -> str:
    """Markup for opening a colour or highlight span."""
    property_name = "color" if kind == "color" else "background-color"
    return f'<span style="{property_name}:{normalize_color(color)}">'


def tag_markup(tag: str) -> tuple[str, str]:
    """Return the opening and closing markup for one editor tag."""
    if tag == "bold":
        return "<b>", "</b>"
    if tag == "italic":
        return "<i>", "</i>"
    if tag == "underline":
        return "<u>", "</u>"
    if tag.startswith("color_"):
        return span_open("color", "#" + tag[6:]), "</span>"
    if tag.startswith("mark_"):
        return span_open("mark", "#" + tag[5:]), "</span>"
    return "", ""


def is_rich_tag(tag: str) -> bool:
    """Whether an editor tag is persisted in the markup."""
    return tag in _RICH_TAG_NAMES or tag.startswith(_RICH_TAG_PREFIXES)


def tag_sort_key(tag: str) -> tuple[int, str]:
    if tag in _TAG_KIND_ORDER:
        return _TAG_KIND_ORDER[tag], tag
    if tag.startswith("color_"):
        return 3, tag
    if tag.startswith("mark_"):
        return 4, tag
    return 5, tag


def _push(stack: list[str], tag: str) -> None:
    if tag not in stack:
        stack.append(tag)


def _pop(stack: list[str], tag: str) -> None:
    if tag in stack:
        stack.remove(tag)


def _pop_prefix(stack: list[str], prefixes: tuple[str, ...]) -> None:
    for index in range(len(stack) - 1, -1, -1):
        if stack[index].startswith(prefixes):
            del stack[index]
            return


def parse_rich(content: str) -> list[Run]:
    """Split stored content into text runs (with tags) and image runs."""
    if not content:
        return []
    runs: list[Run] = []
    stack: list[str] = []
    position = 0
    length = len(content)
    while position < length:
        tag_match = _TOKEN_RE.search(content, position)
        image_match = _IMAGE_RE.search(content, position)
        matches = [match for match in (tag_match, image_match) if match is not None]
        if not matches:
            runs.append(TextRun(content[position:], tuple(stack)))
            break
        match = min(matches, key=lambda item: (item.start(), 0 if item is tag_match else 1))
        if match.start() > position:
            runs.append(TextRun(content[position : match.start()], tuple(stack)))
        if match is image_match:
            runs.append(ImageRun(path=match.group("path").strip(), alt=match.group("alt")))
            position = match.end()
            continue
        name = match.group("open") or match.group("close")
        if name:
            lowered = name.lower()
            tag = {"b": "bold", "i": "italic", "u": "underline"}[lowered]
            if match.group("open"):
                _push(stack, tag)
            else:
                _pop(stack, tag)
        elif match.group("span_kind"):
            kind = match.group("span_kind").lower()
            prefix = "color_" if kind == "color" else "mark_"
            _push(stack, prefix + match.group("span_hex").lower()[1:])
        else:
            _pop_prefix(stack, _RICH_TAG_PREFIXES)
        position = match.end()
    return runs


def plain_text(content: str) -> str:
    """Return the readable text with all rich markup removed."""
    if not content:
        return ""
    if "!" not in content and "<" not in content:
        return content
    pieces: list[str] = []
    for run in parse_rich(content):
        if isinstance(run, ImageRun):
            pieces.append(f"[图片：{run.alt}]" if run.alt else "[图片]")
        else:
            pieces.append(run.text)
    return "".join(pieces)


def has_rich_markup(content: str) -> bool:
    """Whether the text uses any persisted rich-formatting element."""
    if not content:
        return False
    return bool(_TOKEN_RE.search(content) or _IMAGE_RE.search(content))


def text_stats(content: str) -> dict[str, int]:
    """Count CJK characters plus Latin words, characters and images."""
    runs = parse_rich(content)
    text = "".join(run.text for run in runs if isinstance(run, TextRun))
    images = sum(1 for run in runs if isinstance(run, ImageRun))
    cjk = len(_CJK_RE.findall(text))
    words = cjk + len(_WORD_RE.findall(_CJK_RE.sub(" ", text)))
    chars = len(text.replace("\n", "").replace("\r", ""))
    return {"words": words, "chars": chars, "images": images}


def count_words(content: str) -> int:
    return text_stats(content)["words"]


def store_article_image(data_dir: Path, source: Path | str) -> str:
    """Copy an image into the workspace and return its relative path.

    Files are content-addressed so inserting the same picture twice does not
    duplicate storage, and the original file name is never trusted.
    """
    source_path = Path(source)
    if not source_path.is_file():
        raise ValueError("Image file not found.")
    suffix = source_path.suffix.lower()
    if suffix not in ALLOWED_IMAGE_SUFFIXES:
        raise ValueError("Unsupported image type. Use PNG, JPG, WEBP, GIF or BMP.")
    size = source_path.stat().st_size
    if size <= 0:
        raise ValueError("The image file is empty.")
    if size > MAX_ARTICLE_IMAGE_BYTES:
        raise ValueError(
            f"The image is larger than {MAX_ARTICLE_IMAGE_BYTES // (1024 * 1024)} MiB."
        )
    data = source_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()[:16]
    extension = ".jpg" if suffix == ".jpeg" else suffix
    relative = f"{ARTICLE_IMAGE_FOLDER}/{digest}{extension}"
    target = safe_child(data_dir, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file() or target.stat().st_size != len(data):
        target.write_bytes(data)
    return relative


def article_image_path(data_dir: Path, relative: str) -> Path | None:
    """Resolve a stored image reference inside the workspace, or ``None``."""
    candidate = (relative or "").strip()
    if not candidate or candidate.startswith(("http://", "https://", "data:")):
        return None
    try:
        path = safe_child(Path(data_dir), candidate)
    except (SecurityError, OSError):
        return None
    return path if path.is_file() else None


def sanitize_alt(text: str) -> str:
    """Keep alt text on one line and free of Markdown control characters."""
    cleaned = str(text)
    for character in "[]()":
        cleaned = cleaned.replace(character, " ")
    return " ".join(cleaned.split())[:120]
