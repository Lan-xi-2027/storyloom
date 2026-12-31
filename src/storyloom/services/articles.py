"""Article persistence and safe text import."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zlib
from collections.abc import Iterable
from io import BytesIO
from typing import Any
from zipfile import BadZipFile, ZipFile

from storyloom.db import Database, utcnow

MAX_IMPORT_FILES = 50
TEXT_SUFFIXES = (".md", ".txt")
WORD_SUFFIXES = (".docx", ".docm")
_WORD_NAMESPACE = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MAX_DOCX_XML_BYTES = 64 * 1024 * 1024


class ArticleService:
    def __init__(self, database: Database):
        self.db = database

    def list(self, query: str = "") -> list[dict[str, Any]]:
        if query:
            pattern = f"%{query}%"
            return self.db.fetch_all(
                "SELECT id, title, substr(content, 1, 240) AS excerpt, format, "
                "created_at, updated_at FROM articles "
                "WHERE title LIKE ? OR content LIKE ? ORDER BY updated_at DESC",
                (pattern, pattern),
            )
        return self.db.fetch_all(
            "SELECT id, title, substr(content, 1, 240) AS excerpt, format, created_at, updated_at "
            "FROM articles ORDER BY updated_at DESC"
        )

    def list_tree(self, query: str = "") -> list[dict[str, Any]]:
        """Return articles with lightweight chapter rows for the library tree.

        Unlike ``list`` + per-article ``get`` calls this never loads article or chapter
        bodies and uses a fixed two queries, independent of the number of articles.
        """
        if query:
            pattern = f"%{query}%"
            articles = self.db.fetch_all(
                "SELECT id, title, format, updated_at FROM articles "
                "WHERE title LIKE ? OR content LIKE ? ORDER BY updated_at DESC",
                (pattern, pattern),
            )
            chapters = self.db.fetch_all(
                "SELECT id, article_id, title, position FROM chapters "
                "WHERE article_id IN (SELECT id FROM articles "
                "WHERE title LIKE ? OR content LIKE ?) "
                "ORDER BY article_id, position, id",
                (pattern, pattern),
            )
        else:
            articles = self.db.fetch_all(
                "SELECT id, title, format, updated_at FROM articles ORDER BY updated_at DESC"
            )
            chapters = self.db.fetch_all(
                "SELECT id, article_id, title, position FROM chapters "
                "ORDER BY article_id, position, id"
            )
        chapters_by_article: dict[int, list[dict[str, Any]]] = {}
        for chapter in chapters:
            chapters_by_article.setdefault(int(chapter["article_id"]), []).append(
                {
                    "id": chapter["id"],
                    "title": chapter["title"],
                    "position": chapter["position"],
                }
            )
        return [
            {**article, "chapters": chapters_by_article.get(int(article["id"]), [])}
            for article in articles
        ]

    def get(self, article_id: int) -> dict[str, Any] | None:
        article = self.db.fetch_one("SELECT * FROM articles WHERE id = ?", (article_id,))
        if article:
            article["chapters"] = self.db.fetch_all(
                "SELECT * FROM chapters WHERE article_id = ? ORDER BY position, id", (article_id,)
            )
        return article

    def create(self, title: str, content: str = "", fmt: str = "markdown") -> dict[str, Any]:
        now = utcnow()
        article_id = self.db.execute(
            "INSERT INTO articles(title, content, format, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (title.strip(), content, fmt, now, now),
        )
        return self.get(article_id)

    def update(
        self, article_id: int, title: str | None, content: str | None
    ) -> dict[str, Any] | None:
        current = self.get(article_id)
        if not current:
            return None
        self.db.execute(
            "UPDATE articles SET title = ?, content = ?, updated_at = ? WHERE id = ?",
            (
                title.strip() if title is not None else current["title"],
                content if content is not None else current["content"],
                utcnow(),
                article_id,
            ),
        )
        return self.get(article_id)

    def delete(self, article_id: int) -> bool:
        with self.db.transaction() as connection:
            cursor = connection.execute("DELETE FROM articles WHERE id = ?", (article_id,))
            return cursor.rowcount > 0

    def add_chapter(self, article_id: int, title: str, content: str) -> dict[str, Any] | None:
        if not self.get(article_id):
            return None
        now = utcnow()
        chapter_id = self.db.execute(
            "INSERT INTO chapters(article_id, title, content, position, created_at, updated_at) "
            "VALUES (?, ?, ?, COALESCE((SELECT MAX(position) + 1 FROM chapters "
            "WHERE article_id = ?), 0), ?, ?)",
            (article_id, title, content, article_id, now, now),
        )
        return self.db.fetch_one("SELECT * FROM chapters WHERE id = ?", (chapter_id,))

    def import_files(self, files: Iterable[tuple[str, bytes]]) -> dict[str, Any]:
        """Import several files, collecting per-file failures instead of aborting."""
        imported: list[dict[str, Any]] = []
        failed: list[dict[str, str]] = []
        for filename, content in files:
            try:
                text, fmt = decode_text(content, filename)
            except ValueError as exc:
                failed.append({"filename": filename, "error": str(exc)})
                continue
            imported.append(self.create(import_title(filename, text), text, fmt))
        return {"imported": imported, "failed": failed}

    def update_chapter(
        self, chapter_id: int, title: str | None, content: str | None
    ) -> dict[str, Any] | None:
        current = self.db.fetch_one("SELECT * FROM chapters WHERE id = ?", (chapter_id,))
        if not current:
            return None
        self.db.execute(
            "UPDATE chapters SET title = ?, content = ?, updated_at = ? WHERE id = ?",
            (
                title if title is not None else current["title"],
                content if content is not None else current["content"],
                utcnow(),
                chapter_id,
            ),
        )
        return self.db.fetch_one("SELECT * FROM chapters WHERE id = ?", (chapter_id,))

    def delete_chapter(self, chapter_id: int) -> bool:
        with self.db.transaction() as connection:
            cursor = connection.execute("DELETE FROM chapters WHERE id = ?", (chapter_id,))
            return cursor.rowcount > 0


def decode_text(content: bytes, filename: str) -> tuple[str, str]:
    suffix = import_suffix(filename)
    if f".{suffix}" in WORD_SUFFIXES:
        return extract_docx_text(content), "text"
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Text imports must be UTF-8 encoded.") from exc
    if "\x00" in text:
        raise ValueError("Binary files are not supported.")
    return text, "markdown" if suffix == "md" else "text"


def import_suffix(filename: str) -> str:
    lowered = filename.lower()
    if lowered.endswith(".doc"):
        raise ValueError("Legacy .doc files are not supported; save the document as .docx first.")
    for suffix in (*TEXT_SUFFIXES, *WORD_SUFFIXES):
        if lowered.endswith(suffix):
            return suffix[1:]
    raise ValueError("Only .md, .txt, .docx, and .docm files are supported.")


def extract_docx_text(content: bytes) -> str:
    """Extract paragraphs and tables from a Word document using only the standard library."""
    try:
        with ZipFile(BytesIO(content)) as archive:
            try:
                info = archive.getinfo("word/document.xml")
            except KeyError as exc:
                raise ValueError("The Word file has no readable document body.") from exc
            if info.file_size > _MAX_DOCX_XML_BYTES:
                raise ValueError("The Word document is too large to import.")
            xml = archive.read(info)
    except (BadZipFile, OSError, RuntimeError, EOFError, zlib.error) as exc:
        raise ValueError("This file is not a valid .docx document.") from exc
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError("This Word document could not be parsed.") from exc
    body = root.find(f"{_WORD_NAMESPACE}body")
    if body is None:
        return ""
    blocks: list[str] = []
    _collect_docx_blocks(body, blocks)
    return "\n\n".join(block for block in blocks if block.strip())


def _collect_docx_blocks(parent: ET.Element, blocks: list[str]) -> None:
    for child in parent:
        if child.tag == f"{_WORD_NAMESPACE}p":
            blocks.append(_docx_paragraph_text(child))
        elif child.tag == f"{_WORD_NAMESPACE}tbl":
            blocks.append(_docx_table_text(child))
        elif child.tag in {
            f"{_WORD_NAMESPACE}sdt",
            f"{_WORD_NAMESPACE}sdtContent",
            f"{_WORD_NAMESPACE}customXml",
            f"{_WORD_NAMESPACE}smartTag",
        }:
            _collect_docx_blocks(child, blocks)


def _docx_paragraph_text(paragraph: ET.Element) -> str:
    parts: list[str] = []
    _collect_docx_run_text(paragraph, parts)
    return "".join(parts).strip()


def _collect_docx_run_text(element: ET.Element, parts: list[str]) -> None:
    for child in element:
        tag = child.tag
        if tag in {
            f"{_WORD_NAMESPACE}pPr",
            f"{_WORD_NAMESPACE}rPr",
            f"{_WORD_NAMESPACE}sectPr",
        }:
            continue
        if tag == f"{_WORD_NAMESPACE}t":
            parts.append(child.text or "")
        elif tag == f"{_WORD_NAMESPACE}tab":
            parts.append("\t")
        elif tag in {f"{_WORD_NAMESPACE}br", f"{_WORD_NAMESPACE}cr"}:
            parts.append("\n")
        elif tag == f"{_WORD_NAMESPACE}noBreakHyphen":
            parts.append("-")
        else:
            _collect_docx_run_text(child, parts)


def _docx_table_text(table: ET.Element) -> str:
    rows: list[str] = []
    for row in table.findall(f"{_WORD_NAMESPACE}tr"):
        cells: list[str] = []
        for cell in row.findall(f"{_WORD_NAMESPACE}tc"):
            texts = [
                text
                for text in (
                    _docx_paragraph_text(paragraph)
                    for paragraph in cell.findall(f"{_WORD_NAMESPACE}p")
                )
                if text
            ]
            cells.append(" ".join(texts))
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def import_title(filename: str, content: str) -> str:
    first = next((line.strip() for line in content.splitlines() if line.strip()), "")
    heading = re.sub(r"^#+\s*", "", first)
    if heading and len(heading) <= 120:
        return heading
    return filename.rsplit(".", 1)[0] or "Imported article"
