"""SQLite-backed serial background job queue."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from storyloom.db import Database, utcnow


class JobQueue:
    def __init__(self, database: Database):
        self.db = database
        self.handlers: dict[str, Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]] = {}
        self._queue: asyncio.Queue[str] | None = None
        self._worker: asyncio.Task | None = None

    def register(
        self, kind: str, handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
    ) -> None:
        self.handlers[kind] = handler

    def start(self) -> None:
        if self._queue is None:
            self._queue = asyncio.Queue()
            self._worker = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._worker:
            self._worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._worker
        self._worker = None
        self._queue = None

    def enqueue(self, kind: str, payload: dict[str, Any]) -> str:
        if kind not in self.handlers:
            raise ValueError(f"No handler registered for job kind {kind!r}.")
        job_id = uuid4().hex
        now = utcnow()
        self.db.execute(
            "INSERT INTO jobs(id, kind, status, payload, result, created_at, updated_at) "
            "VALUES (?, ?, 'queued', ?, '{}', ?, ?)",
            (job_id, kind, json.dumps(payload), now, now),
        )
        if self._queue:
            self._queue.put_nowait(job_id)
        return job_id

    async def _run(self) -> None:
        assert self._queue is not None
        while True:
            job_id = await self._queue.get()
            await self._process(job_id)
            self._queue.task_done()

    async def _process(self, job_id: str) -> None:
        job = self.get(job_id)
        if not job:
            return
        self._update(job_id, "running")
        try:
            result = await self.handlers[job["kind"]](json.loads(job["payload"]))
            self.db.execute(
                "UPDATE jobs SET status = 'succeeded', result = ?, error = NULL, updated_at = ? "
                "WHERE id = ?",
                (json.dumps(result), utcnow(), job_id),
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Persist only the safe exception message; never log request headers or tracebacks.
            self.db.execute(
                "UPDATE jobs SET status = 'failed', error = ?, updated_at = ? WHERE id = ?",
                (str(exc)[:2000], utcnow(), job_id),
            )

    def _update(self, job_id: str, status: str) -> None:
        self.db.execute(
            "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
            (status, utcnow(), job_id),
        )

    def get(self, job_id: str) -> dict[str, Any] | None:
        return self.db.fetch_one("SELECT * FROM jobs WHERE id = ?", (job_id,))
