"""Article persistence and safe text import."""

from __future__ import annotations

import re
from typing import Any

from storyloom.db import Database, utcnow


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
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else "txt"
    if suffix == "docx":
        try:
            import docx
        except ImportError as exc:
            raise ValueError("DOCX support requires: pip install 'storyloom[docx]'") from exc
        from io import BytesIO

        document = docx.Document(BytesIO(content))
        return "\n\n".join(p.text for p in document.paragraphs), "text"
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Text imports must be UTF-8 encoded.") from exc
    if "\x00" in text:
        raise ValueError("Binary files are not supported.")
    return text, "markdown" if suffix == "md" else "text"


def import_title(filename: str, content: str) -> str:
    first = next((line.strip() for line in content.splitlines() if line.strip()), "")
    heading = re.sub(r"^#+\s*", "", first)
    if heading and len(heading) <= 120:
        return heading
    return filename.rsplit(".", 1)[0] or "Imported article"
