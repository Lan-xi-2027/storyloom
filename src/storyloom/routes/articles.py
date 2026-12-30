"""Article library and chapter endpoints."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from storyloom.security import read_limited, safe_filename
from storyloom.services.articles import ArticleService, decode_text, import_title

router = APIRouter(prefix="/api/articles", tags=["articles"])


class ArticleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    content: str = Field(default="", max_length=5_000_000)
    format: str = Field(default="markdown", pattern="^(markdown|text)$")


class ArticleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=300)
    content: str | None = Field(default=None, max_length=5_000_000)


class ChapterInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    content: str = Field(default="", max_length=5_000_000)


class ChapterUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=300)
    content: str | None = Field(default=None, max_length=5_000_000)


def service(request: Request) -> ArticleService:
    return ArticleService(request.app.state.database)


@router.get("")
def articles(request: Request, q: str = "") -> dict:
    return {"items": service(request).list(q[:200])}


@router.post("", status_code=201)
def create_article(payload: ArticleInput, request: Request) -> dict:
    return service(request).create(payload.title, payload.content, payload.format)


@router.post("/import", status_code=201)
async def import_article(
    request: Request, file: UploadFile = File(...), title: str | None = Form(default=None)
) -> dict:
    filename = safe_filename(file.filename or "article.txt", "article.txt")
    if not filename.lower().endswith((".md", ".txt", ".docx")):
        raise HTTPException(
            status_code=415, detail="Only .md, .txt, and .docx files are supported."
        )
    content = await read_limited(file)
    try:
        text, fmt = decode_text(content, filename)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return service(request).create(title or import_title(filename, text), text, fmt)


@router.get("/{article_id}")
def get_article(article_id: int, request: Request) -> dict:
    article = service(request).get(article_id)
    if not article:
        raise HTTPException(status_code=404, detail="Article not found.")
    return article


@router.patch("/{article_id}")
def update_article(article_id: int, payload: ArticleUpdate, request: Request) -> dict:
    article = service(request).update(article_id, payload.title, payload.content)
    if not article:
        raise HTTPException(status_code=404, detail="Article not found.")
    return article


@router.delete("/{article_id}", status_code=204)
def delete_article(article_id: int, request: Request) -> None:
    if not service(request).delete(article_id):
        raise HTTPException(status_code=404, detail="Article not found.")


@router.post("/{article_id}/chapters", status_code=201)
def add_chapter(article_id: int, payload: ChapterInput, request: Request) -> dict:
    chapter = service(request).add_chapter(article_id, payload.title, payload.content)
    if not chapter:
        raise HTTPException(status_code=404, detail="Article not found.")
    return chapter


@router.patch("/chapters/{chapter_id}")
def update_chapter(chapter_id: int, payload: ChapterUpdate, request: Request) -> dict:
    chapter = service(request).update_chapter(chapter_id, payload.title, payload.content)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found.")
    return chapter


@router.delete("/chapters/{chapter_id}", status_code=204)
def delete_chapter(chapter_id: int, request: Request) -> None:
    if not service(request).delete_chapter(chapter_id):
        raise HTTPException(status_code=404, detail="Chapter not found.")
