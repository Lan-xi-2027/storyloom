"""Full local data backup and restore."""

from datetime import UTC, datetime

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import Response

from storyloom.security import MAX_BACKUP_BYTES, read_limited
from storyloom.services.backup import export_archive, restore_archive

router = APIRouter(prefix="/api/backup", tags=["backup"])


@router.get("/export")
def export(request: Request) -> Response:
    content = export_archive(request.app.state.database, request.app.state.config)
    date = datetime.now(UTC).strftime("%Y%m%d")
    return Response(
        content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="storyloom-backup-{date}.zip"'},
    )


@router.post("/restore")
async def restore(request: Request, file: UploadFile = File(...)) -> dict:  # noqa: B008
    content = await read_limited(file, MAX_BACKUP_BYTES)
    try:
        return restore_archive(request.app.state.database, content)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
