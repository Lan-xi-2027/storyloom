"""Resumable model downloads with mirror and local-proxy fallback.

Only URLs derived from the built-in catalog (Hugging Face and its mirror) are
ever requested. Callers pass a model id/dict, never a URL. Downloads write to
``<name>.part`` and are renamed only after the size and SHA-256 match.
"""

from __future__ import annotations

import contextlib
import copy
import errno
import hashlib
import os
import re
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from storyloom.localgen.catalog import (
    HF_HOST,
    HF_MIRROR_HOST,
    is_safe_filename,
    model_files,
    safe_dest,
)

CHUNK_SIZE = 1024 * 1024
CONNECT_TIMEOUT = 10.0
READ_TIMEOUT = 30.0
DISK_BUFFER_GB = 2.0
GB = 1_000_000_000
ACTIVE_STATES = ("queued", "running")
USER_AGENT = "StoryLoom local-image-downloader"
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_CONTENT_RANGE_PATTERN = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", re.IGNORECASE)


class DownloadError(RuntimeError):
    """A download could not start or finish; ``code`` is machine readable."""

    def __init__(self, message: str, *, code: str = "download_failed"):
        super().__init__(message)
        self.message = message
        self.code = code


class _Cancelled(Exception):
    """Internal control flow: the running task was cancelled."""


def _now() -> float:
    return time.time()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(block)
    return digest.hexdigest()


def _parse_content_range(value: str | None) -> tuple[int | None, int | None]:
    if not value:
        return None, None
    match = _CONTENT_RANGE_PATTERN.search(value)
    if not match:
        return None, None
    start = int(match.group(1))
    total = None if match.group(3) == "*" else int(match.group(3))
    return start, total


def _parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _existing_anchor(path: Path) -> Path:
    anchor = path
    while not anchor.exists():
        parent = anchor.parent
        if parent == anchor:
            break
        anchor = parent
    return anchor


def _disk_free_bytes(path: Path) -> int:
    try:
        return int(shutil.disk_usage(str(_existing_anchor(path))).free)
    except OSError:
        return 0


def _short_error(exc: BaseException) -> str:
    message = str(exc).strip() or exc.__class__.__name__
    if len(message) > 180:
        message = message[:177] + "..."
    return message


# ---------------------------------------------------------------------------
# Proxy discovery (Windows: registry ProxyServer and PAC origin)
# ---------------------------------------------------------------------------


def _read_internet_settings() -> dict[str, Any]:
    """Read WinINET proxy settings; never raises. Tests monkeypatch this."""
    if os.name != "nt":
        return {}
    try:
        import winreg
    except ImportError:
        return {}
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    settings: dict[str, Any] = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            for name in ("ProxyEnable", "ProxyServer", "AutoConfigURL"):
                try:
                    value, _kind = winreg.QueryValueEx(key, name)
                except OSError:
                    continue
                settings[name] = value
    except OSError:
        return {}
    return settings


def _normalize_proxy_value(value: str) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if "://" not in text:
        text = f"http://{text}"
    parsed = urlparse(text)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc}"


def _parse_proxy_server(value: Any) -> list[str]:
    """Parse ``host:port`` or ``http=host:port;https=host:port`` WinINET values."""
    text = str(value or "").strip()
    if not text:
        return []
    if "=" not in text:
        proxy = _normalize_proxy_value(text)
        return [proxy] if proxy else []
    mapping: dict[str, str] = {}
    for part in text.split(";"):
        key, sep, address = part.partition("=")
        if not sep:
            continue
        mapping[key.strip().lower()] = address.strip()
    proxies: list[str] = []
    for scheme in ("https", "http"):
        if scheme in mapping:
            proxy = _normalize_proxy_value(mapping[scheme])
            if proxy and proxy not in proxies:
                proxies.append(proxy)
    return proxies


def _pac_origin(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc}"


def local_proxy_candidates() -> list[str]:
    """Return local HTTP proxy origins from Windows WinINET settings."""
    try:
        settings = _read_internet_settings()
    except Exception:
        return []
    if not isinstance(settings, dict):
        return []
    proxies: list[str] = []

    def add(proxy: str | None) -> None:
        if proxy and proxy not in proxies:
            proxies.append(proxy)

    try:
        enabled = bool(int(settings.get("ProxyEnable", 0)))
    except (TypeError, ValueError):
        enabled = False
    if enabled:
        for proxy in _parse_proxy_server(settings.get("ProxyServer")):
            add(proxy)
    add(_pac_origin(settings.get("AutoConfigURL")))
    return proxies


def build_candidate_sources(
    file: dict[str, Any], proxies: list[str] | None = None
) -> list[dict[str, Any]]:
    """Ordered candidates: direct HF, direct mirror, then each local proxy."""
    if proxies is None:
        proxies = local_proxy_candidates()
    candidates: list[dict[str, Any]] = [
        {"url": file["url"], "proxy": None, "label": "Hugging Face"},
        {"url": file["mirror_url"], "proxy": None, "label": "hf-mirror.com"},
    ]
    for proxy in proxies:
        host = urlparse(proxy).netloc or proxy
        candidates.append({"url": file["url"], "proxy": proxy, "label": f"proxy {host}"})
        candidates.append(
            {"url": file["mirror_url"], "proxy": proxy, "label": f"mirror via {host}"}
        )
    return candidates


# ---------------------------------------------------------------------------
# Model validation and target resolution
# ---------------------------------------------------------------------------


def validate_model_spec(model: Any) -> tuple[str, str, list[dict[str, Any]]]:
    """Validate a catalog model entry and return safe file specs."""
    if not isinstance(model, dict):
        raise DownloadError("Model entry must be an object.", code="invalid_model")
    model_id = str(model.get("id") or "").strip()
    if not model_id:
        raise DownloadError("Model entry is missing an id.", code="invalid_model")
    name = str(model.get("name") or model_id)
    try:
        raw_files = model_files(model)
    except Exception as exc:
        raise DownloadError(
            f"Model {model_id!r} has no usable file metadata: {exc}", code="invalid_model"
        ) from exc
    files: list[dict[str, Any]] = []
    for raw in raw_files:
        if not isinstance(raw, dict):
            raise DownloadError(
                f"Model {model_id!r} has an invalid file entry.", code="invalid_model"
            )
        filename = raw.get("filename")
        if not isinstance(filename, str) or not is_safe_filename(filename):
            raise DownloadError(f"Unsafe checkpoint file name: {filename!r}", code="invalid_target")
        url = str(raw.get("url") or "")
        parsed = urlparse(url)
        if (
            parsed.scheme != "https"
            or (parsed.hostname or "").lower() != HF_HOST
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise DownloadError(
                f"Only verified Hugging Face catalog URLs are allowed for {filename}.",
                code="invalid_model",
            )
        if (parsed.path or "").rsplit("/", 1)[-1] != filename:
            raise DownloadError(
                f"Download URL does not match file name {filename}.", code="invalid_model"
            )
        sha = str(raw.get("sha256") or "").lower()
        if not _SHA256_PATTERN.fullmatch(sha):
            raise DownloadError(f"Invalid SHA-256 for {filename}.", code="invalid_model")
        size = raw.get("size_bytes")
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
            raise DownloadError(f"Invalid size for {filename}.", code="invalid_model")
        try:
            dest = safe_dest(raw.get("dest", model.get("dest", "checkpoints")))
        except ValueError as exc:
            raise DownloadError(str(exc), code="invalid_target") from exc
        files.append(
            {
                "filename": filename,
                "url": url,
                "mirror_url": f"https://{HF_MIRROR_HOST}{parsed.path}",
                "size_bytes": size,
                "sha256": sha,
                "dest": dest,
            }
        )
    if not files:
        raise DownloadError(f"Model {model_id!r} has no files.", code="invalid_model")
    return model_id, name, files


def build_targets(root: Path, files: list[dict[str, Any]]) -> tuple[Path, list[dict[str, Any]]]:
    """Resolve final and ``.part`` paths, rejecting any escape from ``root``."""
    root_path = Path(root).expanduser()
    try:
        root_path = root_path.resolve()
    except OSError:
        root_path = root_path.absolute()
    if root_path.exists() and not root_path.is_dir():
        raise DownloadError(f"Models path is not a directory: {root_path}", code="invalid_target")
    targets: list[dict[str, Any]] = []
    for spec in files:
        try:
            dest = safe_dest(spec["dest"])
        except ValueError as exc:
            raise DownloadError(str(exc), code="invalid_target") from exc
        base = (root_path / dest).resolve()
        if base != root_path and root_path not in base.parents:
            raise DownloadError(
                "Download destination escapes the models directory.", code="invalid_target"
            )
        final = base / spec["filename"]
        if final.parent != base:
            raise DownloadError(
                f"Unsafe checkpoint file name: {spec['filename']!r}", code="invalid_target"
            )
        if final.exists() and final.is_dir():
            raise DownloadError(f"Target path is a directory: {final}", code="invalid_target")
        if base.exists() and not base.is_dir():
            raise DownloadError(
                f"Download folder is not a directory: {base}", code="invalid_target"
            )
        part = base / (spec["filename"] + ".part")
        targets.append({"spec": spec, "final": final, "part": part})
    return root_path, targets


# ---------------------------------------------------------------------------
# Download manager
# ---------------------------------------------------------------------------


class DownloadManager:
    """Background downloads keyed by model id; shared through ``get_download_manager``."""

    def __init__(
        self,
        models_root: Path | str,
        *,
        transport: httpx.BaseTransport | None = None,
        client_factory: Callable[[str | None], httpx.Client] | None = None,
        proxy_candidates: list[str] | Callable[[], list[str]] | None = None,
        timeout: httpx.Timeout | float | None = None,
        chunk_size: int = CHUNK_SIZE,
    ):
        self.models_root = Path(models_root).expanduser().resolve()
        self._transport = transport
        self._client_factory = client_factory
        self._proxy_candidates = proxy_candidates
        if timeout is None:
            self._timeout: httpx.Timeout | float = httpx.Timeout(
                connect=CONNECT_TIMEOUT,
                read=READ_TIMEOUT,
                write=READ_TIMEOUT,
                pool=CONNECT_TIMEOUT,
            )
        else:
            self._timeout = timeout
        self._chunk_size = max(1, int(chunk_size))
        self._lock = threading.RLock()
        self._tasks: dict[str, dict[str, Any]] = {}
        self._cancels: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}

    # -- public API ---------------------------------------------------------

    def start(
        self, model: dict[str, Any], *, target_root: Path | str | None = None
    ) -> dict[str, Any]:
        model_id, name, files = validate_model_spec(model)
        root = Path(target_root) if target_root is not None else self.models_root
        root_path, targets = build_targets(root, files)
        total = sum(target["spec"]["size_bytes"] for target in targets)

        with self._lock:
            current = self._tasks.get(model_id)
            if current is not None and current["state"] in ACTIVE_STATES:
                return copy.deepcopy(current)

        all_done = True
        remaining_bytes = 0
        for target in targets:
            spec = target["spec"]
            final = target["final"]
            part = target["part"]
            if final.is_file() and final.stat().st_size == spec["size_bytes"]:
                if _sha256_file(final) == spec["sha256"]:
                    continue
                with contextlib.suppress(OSError):
                    final.unlink()
            all_done = False
            part_size = 0
            if part.is_file():
                part_size = part.stat().st_size
                if part_size > spec["size_bytes"]:
                    with contextlib.suppress(OSError):
                        part.unlink()
                    part_size = 0
            remaining_bytes += max(spec["size_bytes"] - part_size, 0)

        if all_done:
            task = self._new_task(model_id, name, targets, state="done")
            task.update(
                {
                    "bytes": total,
                    "percent": 100.0,
                    "eta_seconds": 0.0,
                    "files": [
                        {**entry, "bytes": entry["total"], "state": "done"}
                        for entry in task["files"]
                    ],
                }
            )
            with self._lock:
                current = self._tasks.get(model_id)
                if current is not None and current["state"] in ACTIVE_STATES:
                    return copy.deepcopy(current)
                self._tasks[model_id] = task
                self._cancels.pop(model_id, None)
            return copy.deepcopy(task)

        needed = remaining_bytes + int(DISK_BUFFER_GB * GB)
        free = _disk_free_bytes(root_path)
        if free < needed:
            raise DownloadError(
                f"Not enough disk space for {name}: need {needed / GB:.1f} GB, "
                f"{free / GB:.1f} GB free.",
                code="disk_full",
            )

        task = self._new_task(model_id, name, targets, state="queued")
        event = threading.Event()
        thread = threading.Thread(
            target=self._run,
            args=(task, targets, event),
            name=f"storyloom-download-{model_id}",
            daemon=True,
        )
        with self._lock:
            current = self._tasks.get(model_id)
            if current is not None and current["state"] in ACTIVE_STATES:
                return copy.deepcopy(current)
            self._tasks[model_id] = task
            self._cancels[model_id] = event
            self._threads[model_id] = thread
        try:
            thread.start()
        except Exception as exc:  # pragma: no cover - thread start failure is rare
            with self._lock:
                if self._tasks.get(model_id) is task:
                    self._mark_failed_locked(
                        task, f"Cannot start download thread: {exc}", "download_failed"
                    )
            raise DownloadError(
                f"Cannot start download thread: {exc}", code="download_failed"
            ) from exc
        with self._lock:
            return copy.deepcopy(self._tasks.get(model_id, task))

    def status(self, model_id: str) -> dict[str, Any] | None:
        with self._lock:
            task = self._tasks.get(model_id)
            return copy.deepcopy(task) if task is not None else None

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            tasks = sorted(self._tasks.values(), key=lambda item: item.get("started_at", 0.0))
            return [copy.deepcopy(task) for task in tasks]

    def cancel(self, model_id: str) -> dict[str, Any] | None:
        with self._lock:
            task = self._tasks.get(model_id)
            if task is None:
                return None
            if task["state"] in ACTIVE_STATES:
                event = self._cancels.get(model_id)
                if event is not None:
                    event.set()
                task["state"] = "cancelled"
                task["speed_bps"] = 0.0
                task["eta_seconds"] = None
                task["error"] = ""
                task["error_code"] = "cancelled"
                task["updated_at"] = _now()
                for entry in task["files"]:
                    if entry["state"] in ACTIVE_STATES:
                        entry["state"] = "cancelled"
            return copy.deepcopy(task)

    def is_installed(self, model: dict[str, Any]) -> bool:
        try:
            _model_id, _name, files = validate_model_spec(model)
            _root, targets = build_targets(self.models_root, files)
        except DownloadError:
            return False
        for target in targets:
            spec = target["spec"]
            final = target["final"]
            try:
                if not final.is_file() or final.stat().st_size != spec["size_bytes"]:
                    return False
            except OSError:
                return False
        return True

    # -- internals ----------------------------------------------------------

    def _new_task(
        self,
        model_id: str,
        name: str,
        targets: list[dict[str, Any]],
        *,
        state: str = "queued",
    ) -> dict[str, Any]:
        now = _now()
        total = sum(target["spec"]["size_bytes"] for target in targets)
        return {
            "model_id": model_id,
            "name": name,
            "state": state,
            "bytes": 0,
            "total": total,
            "percent": 0.0,
            "speed_bps": 0.0,
            "eta_seconds": None,
            "file": str(targets[0]["final"]) if targets else "",
            "mirror": "",
            "url": targets[0]["spec"]["url"] if targets else "",
            "error": "",
            "error_code": "",
            "started_at": now,
            "updated_at": now,
            "files": [
                {
                    "filename": target["spec"]["filename"],
                    "dest": target["spec"]["dest"],
                    "path": str(target["final"]),
                    "bytes": 0,
                    "total": target["spec"]["size_bytes"],
                    "state": "queued",
                }
                for target in targets
            ],
        }

    def _is_current(self, task: dict[str, Any]) -> bool:
        return self._tasks.get(task["model_id"]) is task

    def _make_client(self, proxy: str | None) -> httpx.Client:
        if self._client_factory is not None:
            return self._client_factory(proxy)
        if self._transport is not None:
            return httpx.Client(timeout=self._timeout, transport=self._transport)
        if proxy:
            return httpx.Client(timeout=self._timeout, proxy=proxy)
        return httpx.Client(timeout=self._timeout)

    def _proxies(self) -> list[str]:
        resolver = self._proxy_candidates
        try:
            if resolver is None:
                return local_proxy_candidates()
            if callable(resolver):
                return [str(item) for item in resolver()]
            return [str(item) for item in resolver]
        except Exception:
            return []

    def _run(
        self,
        task: dict[str, Any],
        targets: list[dict[str, Any]],
        event: threading.Event,
    ) -> None:
        with self._lock:
            if self._is_current(task) and task["state"] == "queued":
                task["state"] = "running"
                task["updated_at"] = _now()
        try:
            for index, target in enumerate(targets):
                if event.is_set():
                    raise _Cancelled
                self._download_one(task, index, target, event)
            self._mark_done(task)
        except _Cancelled:
            self._mark_cancelled(task)
        except DownloadError as exc:
            self._mark_failed(task, str(exc), exc.code)
        except Exception as exc:  # pragma: no cover - defensive
            code = (
                "disk_full"
                if isinstance(exc, OSError) and getattr(exc, "errno", None) == errno.ENOSPC
                else "download_failed"
            )
            self._mark_failed(task, f"{exc.__class__.__name__}: {exc}", code)
        finally:
            with self._lock:
                model_id = task["model_id"]
                if self._threads.get(model_id) is threading.current_thread():
                    self._threads.pop(model_id, None)

    def _download_one(
        self,
        task: dict[str, Any],
        index: int,
        target: dict[str, Any],
        event: threading.Event,
    ) -> None:
        spec = target["spec"]
        final = target["final"]
        part = target["part"]
        expected = spec["size_bytes"]
        sha = spec["sha256"]

        if final.is_file() and final.stat().st_size == expected:
            self._mark_file_done(task, index, target)
            return

        part_size = 0
        if part.exists():
            if not part.is_file():
                raise DownloadError(
                    f"Partial download path is not a file: {part}", code="invalid_target"
                )
            part_size = part.stat().st_size
            if part_size > expected:
                part.unlink(missing_ok=True)
                part_size = 0
            elif part_size == expected:
                if _sha256_file(part) == sha:
                    self._finalize_file(task, index, target, "", event, expected)
                    return
                part.unlink(missing_ok=True)

        with self._lock:
            if self._is_current(task):
                entry = task["files"][index]
                if entry["state"] not in ("done", "cancelled"):
                    entry["state"] = "running"
                task["updated_at"] = _now()

        candidates = build_candidate_sources(spec, self._proxies())
        errors: list[str] = []
        last_code = "network_error"
        for candidate in candidates:
            if event.is_set():
                raise _Cancelled
            try:
                self._attempt_candidate(task, index, target, candidate, event)
                return
            except _Cancelled:
                raise
            except Exception as exc:
                code = exc.code if isinstance(exc, DownloadError) else "network_error"
                last_code = code
                errors.append(f"{candidate['label']}: {_short_error(exc)}")
                with self._lock:
                    if self._is_current(task) and task["state"] == "running":
                        task["speed_bps"] = 0.0
                        task["eta_seconds"] = None
        summary = "; ".join(errors)[:600] or "no download source was available"
        raise DownloadError(f"Download failed for {spec['filename']}: {summary}", code=last_code)

    def _attempt_candidate(
        self,
        task: dict[str, Any],
        index: int,
        target: dict[str, Any],
        candidate: dict[str, Any],
        event: threading.Event,
    ) -> None:
        spec = target["spec"]
        part = target["part"]
        expected = spec["size_bytes"]
        sha = spec["sha256"]

        restarts = 0
        while True:
            if event.is_set():
                raise _Cancelled
            part_size = 0
            if part.is_file():
                part_size = part.stat().st_size
                if part_size > expected:
                    part.unlink(missing_ok=True)
                    part_size = 0
            headers = {"Accept-Encoding": "identity", "User-Agent": USER_AGENT}
            if part_size > 0:
                headers["Range"] = f"bytes={part_size}-"
            try:
                client = self._make_client(candidate["proxy"])
            except TypeError:
                # Old httpx releases only accepted the ``proxies=`` keyword.
                if not candidate["proxy"]:
                    raise
                client = httpx.Client(timeout=self._timeout, proxies=candidate["proxy"])
            with (
                client,
                client.stream(
                    "GET", candidate["url"], headers=headers, follow_redirects=True
                ) as response,
            ):
                status = response.status_code
                if status == 416 and part_size > 0:
                    part.unlink(missing_ok=True)
                    if restarts >= 1:
                        raise DownloadError(
                            f"Server rejected the resume range ({status})", code="http_error"
                        )
                    restarts += 1
                    continue
                if status not in (200, 206):
                    raise DownloadError(f"HTTP {status}", code="http_error")
                base = 0
                mode = "wb"
                if status == 206:
                    start, total = _parse_content_range(response.headers.get("Content-Range"))
                    if total is not None and total != expected:
                        raise DownloadError(
                            f"Server file size {total} does not match the catalog size {expected}",
                            code="size_mismatch",
                        )
                    if part_size > 0:
                        if start != part_size:
                            part.unlink(missing_ok=True)
                            if restarts >= 1:
                                raise DownloadError(
                                    "Server returned a different resume offset",
                                    code="http_error",
                                )
                            restarts += 1
                            continue
                        base, mode = part_size, "ab"
                    else:
                        if start not in (None, 0):
                            if restarts >= 1:
                                raise DownloadError(
                                    "Unexpected partial response from the server",
                                    code="http_error",
                                )
                            restarts += 1
                            continue
                        base, mode = 0, "wb"
                elif part_size > 0:
                    # The server ignored Range: overwrite from the beginning.
                    part_size = 0
                content_length = _parse_int(response.headers.get("Content-Length"))
                if content_length is not None and base + content_length != expected:
                    raise DownloadError(
                        f"Server reported {base + content_length} bytes, expected {expected}",
                        code="size_mismatch",
                    )
                written = self._stream_response(
                    task,
                    index,
                    target,
                    response,
                    mode=mode,
                    base=base,
                    expected=expected,
                    candidate_label=candidate["label"],
                    event=event,
                )
                if written < expected:
                    raise DownloadError(
                        f"Incomplete download ({written} of {expected} bytes)",
                        code="size_mismatch",
                    )
                if written > expected:
                    raise DownloadError(
                        f"Server sent more than the catalog size ({expected} bytes)",
                        code="size_mismatch",
                    )
                with self._lock:
                    if self._is_current(task) and task["state"] == "running":
                        task["speed_bps"] = 0.0
                        task["eta_seconds"] = None
                        task["updated_at"] = _now()
                if _sha256_file(part) != sha:
                    part.unlink(missing_ok=True)
                    raise DownloadError("SHA-256 mismatch after download", code="sha_mismatch")
                self._finalize_file(task, index, target, candidate["label"], event, expected)
                return

    def _stream_response(
        self,
        task: dict[str, Any],
        index: int,
        target: dict[str, Any],
        response: httpx.Response,
        *,
        mode: str,
        base: int,
        expected: int,
        candidate_label: str,
        event: threading.Event,
    ) -> int:
        part = target["part"]
        part.parent.mkdir(parents=True, exist_ok=True)
        written = base
        speed_base = base
        speed_started = time.monotonic()
        oversized = False
        with part.open(mode) as handle:
            for chunk in response.iter_bytes(self._chunk_size):
                if event.is_set():
                    raise _Cancelled
                if not chunk:
                    continue
                written += len(chunk)
                if written > expected:
                    oversized = True
                    break
                handle.write(chunk)
                self._record_progress(
                    task,
                    index,
                    written,
                    speed_base=speed_base,
                    speed_started=speed_started,
                    candidate_label=candidate_label,
                )
            handle.flush()
        if oversized:
            part.unlink(missing_ok=True)
            raise DownloadError(
                f"Server sent more than the catalog size ({expected} bytes)",
                code="size_mismatch",
            )
        return written

    def _record_progress(
        self,
        task: dict[str, Any],
        index: int,
        file_bytes: int,
        *,
        speed_base: int,
        speed_started: float,
        candidate_label: str,
    ) -> None:
        elapsed = time.monotonic() - speed_started
        delta = max(file_bytes - speed_base, 0)
        speed = delta / elapsed if elapsed > 0.05 else 0.0
        with self._lock:
            if not self._is_current(task) or task["state"] == "cancelled":
                return
            task["files"][index]["bytes"] = file_bytes
            total_bytes = sum(int(entry.get("bytes") or 0) for entry in task["files"])
            total = int(task.get("total") or 0)
            task["bytes"] = total_bytes
            task["percent"] = round(total_bytes / total * 100, 2) if total else 0.0
            task["speed_bps"] = round(speed, 1)
            remaining = max(total - total_bytes, 0)
            task["eta_seconds"] = round(remaining / speed, 1) if speed > 0 else None
            task["mirror"] = candidate_label
            task["updated_at"] = _now()

    def _finalize_file(
        self,
        task: dict[str, Any],
        index: int,
        target: dict[str, Any],
        label: str,
        event: threading.Event,
        expected: int,
    ) -> None:
        with self._lock:
            if not self._is_current(task) or event.is_set() or task["state"] == "cancelled":
                raise _Cancelled
            try:
                os.replace(target["part"], target["final"])
            except OSError as exc:
                raise DownloadError(
                    f"Cannot move the finished download into place: {exc}", code="write_error"
                ) from exc
            entry = task["files"][index]
            entry["state"] = "done"
            entry["bytes"] = expected
            total_bytes = sum(int(item.get("bytes") or 0) for item in task["files"])
            total = int(task.get("total") or 0)
            task["bytes"] = total_bytes
            task["percent"] = round(total_bytes / total * 100, 2) if total else 0.0
            if label:
                task["mirror"] = label
            task["updated_at"] = _now()

    def _mark_file_done(self, task: dict[str, Any], index: int, target: dict[str, Any]) -> None:
        with self._lock:
            if not self._is_current(task):
                return
            entry = task["files"][index]
            entry["state"] = "done"
            entry["bytes"] = target["spec"]["size_bytes"]
            total_bytes = sum(int(item.get("bytes") or 0) for item in task["files"])
            total = int(task.get("total") or 0)
            task["bytes"] = total_bytes
            task["percent"] = round(total_bytes / total * 100, 2) if total else 0.0
            task["updated_at"] = _now()

    def _mark_done(self, task: dict[str, Any]) -> None:
        with self._lock:
            if not self._is_current(task) or task["state"] == "cancelled":
                return
            total = int(task.get("total") or 0)
            task["state"] = "done"
            task["bytes"] = total
            task["percent"] = 100.0
            task["speed_bps"] = 0.0
            task["eta_seconds"] = 0.0
            task["error"] = ""
            task["error_code"] = ""
            task["updated_at"] = _now()
            for entry in task["files"]:
                entry["state"] = "done"
                entry["bytes"] = entry["total"]

    def _mark_failed_locked(self, task: dict[str, Any], message: str, code: str) -> None:
        if task["state"] == "cancelled":
            return
        task["state"] = "failed"
        task["error"] = message[:800]
        task["error_code"] = code
        task["speed_bps"] = 0.0
        task["eta_seconds"] = None
        task["updated_at"] = _now()
        for entry in task["files"]:
            if entry["state"] in ACTIVE_STATES:
                entry["state"] = "failed"

    def _mark_failed(self, task: dict[str, Any], message: str, code: str) -> None:
        with self._lock:
            if not self._is_current(task):
                return
            self._mark_failed_locked(task, message, code)

    def _mark_cancelled(self, task: dict[str, Any]) -> None:
        with self._lock:
            if not self._is_current(task):
                return
            if task["state"] != "cancelled":
                task["state"] = "cancelled"
                task["speed_bps"] = 0.0
                task["eta_seconds"] = None
                task["error"] = ""
                task["error_code"] = "cancelled"
                task["updated_at"] = _now()
            for entry in task["files"]:
                if entry["state"] in ACTIVE_STATES:
                    entry["state"] = "cancelled"


_MANAGERS: dict[str, DownloadManager] = {}
_MANAGERS_LOCK = threading.Lock()


def get_download_manager(models_root: Path | str) -> DownloadManager:
    """Return the shared manager for a resolved models root (thread safe)."""
    key = str(Path(models_root).expanduser().resolve())
    with _MANAGERS_LOCK:
        manager = _MANAGERS.get(key)
        if manager is None:
            manager = DownloadManager(Path(key))
            _MANAGERS[key] = manager
        return manager


def registered_download_managers() -> list[DownloadManager]:
    """Return all shared managers (newest last); used by the service facade."""
    with _MANAGERS_LOCK:
        return list(_MANAGERS.values())
