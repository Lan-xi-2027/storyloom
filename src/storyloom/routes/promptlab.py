"""Prompt workshop, style templates, history, and exports."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from storyloom.promptlab.export import export_items
from storyloom.promptlab.styles import (
    StyleTemplate,
    delete_style,
    export_style,
    get_style,
    list_styles,
    parse_style,
    save_style,
)
from storyloom.providers.llm.registry import create_llm
from storyloom.security import read_limited
from storyloom.services.promptlab import PromptService, generate_scenes

router = APIRouter(prefix="/api/promptlab", tags=["promptlab"])

SIZES = {(1024, 1024), (832, 1216), (1216, 832)}


class GenerateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, max_length=500_000)
    style_id: str
    scene_count: int = Field(default=3, ge=1, le=12)
    width: int = 1024
    height: int = 1024
    create_image: bool = False
    article_id: int | None = None
    chapter_id: int | None = None


class ItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_quote: str | None = None
    positive_en: str | None = None
    negative_en: str | None = None
    style_en: str | None = None
    positive_zh: str | None = None
    negative_zh: str | None = None
    style_zh: str | None = None
    notes: str | None = None


@router.get("/styles")
def styles(request: Request) -> dict:
    return {
        "items": [style.model_dump() for style in list_styles(request.app.state.config.data_dir)]
    }


@router.post("/styles", status_code=201)
def create_style(style: StyleTemplate, request: Request) -> dict:
    save_style(request.app.state.config.data_dir, style)
    return style.model_dump()


@router.post("/styles/import", status_code=201)
async def import_style(request: Request, file: UploadFile = File(...)) -> dict:  # noqa: B008
    filename = file.filename or "style.yaml"
    if not filename.lower().endswith((".yaml", ".yml", ".json")):
        raise HTTPException(status_code=415, detail="Style imports accept YAML or JSON.")
    try:
        style = parse_style(await read_limited(file, 1024 * 1024), filename)
        save_style(request.app.state.config.data_dir, style)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return style.model_dump()


@router.get("/styles/{style_id}/export")
def download_style(style_id: str, request: Request, format: str = "yaml") -> Response:
    style = get_style(request.app.state.config.data_dir, style_id)
    if not style:
        raise HTTPException(status_code=404, detail="Style not found.")
    content, media_type = export_style(style, format)
    extension = "json" if format == "json" else "yaml"
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{style.id}.{extension}"'},
    )


@router.delete("/styles/{style_id}", status_code=204)
def remove_style(style_id: str, request: Request) -> None:
    if not delete_style(request.app.state.config.data_dir, style_id):
        raise HTTPException(status_code=404, detail="Only user-defined styles can be deleted.")


@router.post("/generate", status_code=201)
async def generate(payload: GenerateInput, request: Request) -> dict:
    if (payload.width, payload.height) not in SIZES:
        raise HTTPException(status_code=422, detail="Choose a supported image size.")
    config = request.app.state.config
    style = get_style(config.data_dir, payload.style_id)
    if not style:
        raise HTTPException(status_code=404, detail="Style not found.")
    service = PromptService(request.app.state.database, config)
    try:
        scenes = await generate_scenes(
            create_llm(config.llm),
            payload.source,
            style,
            payload.scene_count,
            characters=service.reference_characters(payload.source),
        )
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    allow_image_generation = bool(getattr(request.app.state, "allow_image_generation", True))
    return service.persist(
        payload.source,
        style,
        scenes,
        payload.article_id,
        payload.chapter_id,
        payload.width,
        payload.height,
        payload.create_image and allow_image_generation,
    )


@router.get("/runs")
def runs(request: Request) -> dict:
    return {"items": PromptService(request.app.state.database, request.app.state.config).history()}


@router.get("/runs/{run_id}")
def run(run_id: int, request: Request) -> dict:
    result = PromptService(request.app.state.database, request.app.state.config).get_run(run_id)
    if not result:
        raise HTTPException(status_code=404, detail="Prompt run not found.")
    return result


@router.patch("/items/{item_id}")
def update_item(item_id: int, payload: ItemUpdate, request: Request) -> dict:
    values = payload.model_dump(exclude_none=True)
    result = PromptService(request.app.state.database, request.app.state.config).update_item(
        item_id, values
    )
    if not result:
        raise HTTPException(status_code=404, detail="Prompt item not found.")
    return result


@router.get("/runs/{run_id}/export")
def export_run(
    run_id: int,
    request: Request,
    format: Literal["json", "csv", "txt"] = "json",
    english_only: bool = False,
) -> Response:
    result = PromptService(request.app.state.database, request.app.state.config).get_run(run_id)
    if not result:
        raise HTTPException(status_code=404, detail="Prompt run not found.")
    content, media_type = export_items(result["items"], format, english_only)
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="prompt-run-{run_id}.{format}"'},
    )
