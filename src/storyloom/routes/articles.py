"""Article library and chapter endpoints."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from storyloom.security import SecurityError, read_limited
from storyloom.services.articles import (
    MAX_IMPORT_FILES,
    ArticleService,
    decode_text,
    import_title,
)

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


def upload_filename(value: str | None, fallback: str = "article.txt") -> str:
    """Keep the original filename (including non-ASCII) for titles and suffix checks."""
    name = (value or fallback).replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = name.replace("\x00", "")
    return name[:200] or fallback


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
    filename = upload_filename(file.filename)
    try:
        content = await read_limited(file)
        text, fmt = decode_text(content, filename)
    except SecurityError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return service(request).create(title or import_title(filename, text), text, fmt)


@router.post("/import-batch", status_code=201)
async def import_articles(request: Request, files: list[UploadFile] = File(...)) -> dict:
    if not files:
        raise HTTPException(status_code=422, detail="No files were uploaded.")
    if len(files) > MAX_IMPORT_FILES:
        raise HTTPException(
            status_code=422,
            detail=f"No more than {MAX_IMPORT_FILES} files can be imported at once.",
        )
    importer = service(request)
    imported: list[dict] = []
    failed: list[dict[str, str]] = []
    for upload in files:
        filename = upload_filename(upload.filename)
        try:
            content = await read_limited(upload)
        except SecurityError as exc:
            failed.append({"filename": filename, "error": exc.detail})
            continue
        result = importer.import_files([(filename, content)])
        imported.extend(result["imported"])
        failed.extend(result["failed"])
    return {"imported": imported, "failed": failed}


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
