"""Creative agent conversations, persisted sessions, and SSE streaming."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from storyloom.i18n import negotiate, translate
from storyloom.providers.errors import ProviderFailure
from storyloom.services.agent import AgentService

router = APIRouter(prefix="/api/agent", tags=["agent"])


class SessionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="", max_length=200)
    article_id: int | None = None


class MessageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=100_000)
    article_id: int | None = None


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def service(request: Request) -> AgentService:
    return AgentService(
        request.app.state.database,
        request.app.state.config,
        disabled_tools=getattr(request.app.state, "disabled_tools", ()) or (),
    )


@router.get("/sessions")
def sessions(request: Request) -> dict:
    return {"items": service(request).list_sessions()}


@router.post("/sessions", status_code=201)
def create_session(payload: SessionInput, request: Request) -> dict:
    try:
        return service(request).create_session(payload.title, payload.article_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/sessions/{session_id}")
def get_session(session_id: int, request: Request) -> dict:
    session = service(request).get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    return session


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: int, request: Request) -> None:
    if not service(request).delete_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found.")


@router.post("/sessions/{session_id}/messages")
async def send_message(
    session_id: int, payload: MessageInput, request: Request
) -> StreamingResponse:
    agent = service(request)
    if agent.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    async def stream() -> AsyncIterator[str]:
        try:
            async for event in agent.stream_reply(
                session_id, payload.content, article_id=payload.article_id
            ):
                if await request.is_disconnected():
                    yield sse("cancelled", {})
                    return
                event_type = str(event.get("type") or "message")
                data = {key: value for key, value in event.items() if key != "type"}
                yield sse(event_type, data)
        except ProviderFailure as exc:
            language = negotiate(
                request.app.state.config.app.language,
                request.headers.get("accept-language", ""),
            )
            yield sse(
                "error",
                {
                    "kind": exc.kind,
                    "message": translate(f"provider.{exc.kind}", language, status=exc.status),
                },
            )
        except ValueError as exc:
            yield sse("error", {"kind": "agent", "message": str(exc)[:500]})
        except Exception:
            language = negotiate(
                request.app.state.config.app.language,
                request.headers.get("accept-language", ""),
            )
            yield sse("error", {"kind": "agent", "message": translate("common.error", language)})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
