"""Image generation jobs and local image library."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from storyloom.services.images import ImageService

router = APIRouter(prefix="/api/images", tags=["images"])


class GenerateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt_item_id: int | None = None
    run_id: int | None = None
    positive: str = Field(min_length=1, max_length=20_000)
    negative: str = Field(default="", max_length=20_000)
    seed: int = Field(default=-1, ge=-1, le=2**63 - 1)
    width: int = 1024
    height: int = 1024
    client_id: str | None = Field(default=None, max_length=100)


@router.get("")
def images(request: Request) -> dict:
    return {"items": ImageService(request.app.state.database, request.app.state.config).list()}


@router.post("/generate", status_code=202)
def generate(payload: GenerateInput, request: Request) -> dict:
    if (payload.width, payload.height) not in {(1024, 1024), (832, 1216), (1216, 832)}:
        raise HTTPException(status_code=422, detail="Choose a supported image size.")
    job_id = request.app.state.jobs.enqueue("image.generate", payload.model_dump())
    return {"job_id": job_id, "status": "queued"}


@router.post("/{image_id}/retry", status_code=202)
def retry(image_id: int, request: Request) -> dict:
    service = ImageService(request.app.state.database, request.app.state.config)
    payload = service.retry_payload(image_id)
    if not payload:
        raise HTTPException(status_code=422, detail="This image has no reproducible prompt record.")
    job_id = request.app.state.jobs.enqueue("image.generate", payload)
    return {"job_id": job_id, "status": "queued"}


@router.get("/{image_id}/file")
def image_file(image_id: int, request: Request) -> FileResponse:
    service = ImageService(request.app.state.database, request.app.state.config)
    path = service.file_path(image_id)
    if not path:
        raise HTTPException(status_code=404, detail="Image file not found.")
    return FileResponse(path)


@router.get("/jobs/{job_id}")
def job(job_id: str, request: Request) -> dict:
    result = request.app.state.jobs.get(job_id)
    if not result:
        raise HTTPException(status_code=404, detail="Job not found.")
    return result
