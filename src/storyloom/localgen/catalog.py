"""Built-in local image model catalog: loading, validation, and lookups.

The catalog is the only source of download URLs, file names, sizes and SHA-256
digests. Callers may pass a model id around, but never a URL or a path.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

HF_HOST = "huggingface.co"
HF_MIRROR_HOST = "hf-mirror.com"
GB = 1_000_000_000
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SAFE_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
REQUIRED_NUMBERS = (
    "size_bytes",
    "min_vram_gb",
    "recommended_vram_gb",
    "min_ram_gb",
    "recommended_ram_gb",
    "quality",
)
REQUIRED_FIELDS = (
    "id",
    "name",
    "filename",
    "repo",
    "size_bytes",
    "sha256",
    "min_vram_gb",
    "recommended_vram_gb",
    "min_ram_gb",
    "recommended_ram_gb",
    "quality",
    "workflow",
    "license",
)


class CatalogError(ValueError):
    """The built-in catalog (or a supplied catalog copy) is malformed."""


class ModelNotFoundError(ValueError):
    """An unknown model id; ``code`` is machine readable for UI messages."""

    code = "model_unknown"

    def __init__(self, model_id: str, known: list[str]):
        self.model_id = model_id
        self.known = known
        available = ", ".join(known) if known else "none"
        super().__init__(f"Unknown model id {model_id!r}. Available models: {available}")


def resources_dir() -> Path:
    """Return the packaged resources directory (dev tree or PyInstaller bundle)."""
    packaged = Path(__file__).resolve().parents[1] / "resources"
    if (packaged / "models.json").is_file():
        return packaged
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "storyloom" / "resources"
        if (bundled / "models.json").is_file():
            return bundled
    return packaged


def catalog_path() -> Path:
    return resources_dir() / "models.json"


def is_safe_filename(value: str) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and ".." not in value
        and "/" not in value
        and "\\" not in value
        and ":" not in value
        and bool(SAFE_NAME.fullmatch(value))
    )


def safe_dest(value: Any, default: str = "checkpoints") -> str:
    """Normalize a relative destination directory and reject traversal."""
    if value is None:
        value = default
    if not isinstance(value, str) or not value.strip():
        raise CatalogError("dest must be a non-empty relative directory")
    text = value.strip().replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise CatalogError(f"dest must be a relative directory: {value!r}")
    parts = [part for part in text.split("/") if part]
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise CatalogError(f"dest is not a safe relative directory: {value!r}")
    if any(not SAFE_NAME.fullmatch(part) for part in parts):
        raise CatalogError(f"dest contains unsupported characters: {value!r}")
    return "/".join(parts)


def _hf_url(repo: str, filename: str) -> str:
    return f"https://{HF_HOST}/{repo}/resolve/main/{filename}"


def _mirror_url(repo: str, filename: str) -> str:
    return f"https://{HF_MIRROR_HOST}/{repo}/resolve/main/{filename}"


def _validate_file(raw: dict[str, Any], *, label: str, dest: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CatalogError(f"{label}: file entry must be an object")
    filename = raw.get("filename")
    if not is_safe_filename(filename):
        raise CatalogError(f"{label}: unsafe or missing filename {filename!r}")
    repo = raw.get("repo")
    url = raw.get("url")
    if url is None:
        if not isinstance(repo, str) or not SAFE_REPO.fullmatch(repo):
            raise CatalogError(f"{label}: missing repo for {filename}")
        url = _hf_url(repo, filename)
    if not isinstance(url, str) or not url.startswith(f"https://{HF_HOST}/"):
        raise CatalogError(f"{label}: unsupported download URL for {filename}")
    if ".." in url:
        raise CatalogError(f"{label}: suspicious download URL for {filename}")
    size = raw.get("size_bytes")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise CatalogError(f"{label}: size_bytes must be a positive integer")
    sha = raw.get("sha256")
    if not isinstance(sha, str) or not SHA256_PATTERN.fullmatch(sha.lower()):
        raise CatalogError(f"{label}: sha256 must be 64 hexadecimal characters")
    file_dest = safe_dest(raw.get("dest", dest), dest)
    return {
        "filename": filename,
        "url": url,
        "mirror_url": _mirror_url(repo, filename)
        if isinstance(repo, str) and SAFE_REPO.fullmatch(repo)
        else _mirror_from_url(url),
        "size_bytes": size,
        "sha256": sha.lower(),
        "dest": file_dest,
    }


def _mirror_from_url(url: str) -> str:
    prefix = f"https://{HF_HOST}/"
    if url.startswith(prefix):
        return f"https://{HF_MIRROR_HOST}/" + url[len(prefix) :]
    raise CatalogError(f"unsupported download URL: {url}")


def _normalize_model(raw: dict[str, Any], index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CatalogError(f"models[{index}] must be an object")
    missing = [field for field in REQUIRED_FIELDS if field not in raw]
    if missing:
        raise CatalogError(f"models[{index}] is missing fields: {', '.join(missing)}")
    model = dict(raw)
    model_id = model["id"]
    if not isinstance(model_id, str) or not SAFE_NAME.fullmatch(model_id):
        raise CatalogError(f"models[{index}]: invalid id {model_id!r}")
    label = f"model {model_id}"
    if not isinstance(model.get("name"), str) or not model["name"].strip():
        raise CatalogError(f"{label}: name must not be empty")
    filename = model["filename"]
    if not is_safe_filename(filename):
        raise CatalogError(f"{label}: unsafe filename {filename!r}")
    repo = model["repo"]
    if not isinstance(repo, str) or not SAFE_REPO.fullmatch(repo):
        raise CatalogError(f"{label}: invalid repo {repo!r}")
    expected = _hf_url(repo, filename)
    url = model.get("url") or expected
    if url != expected:
        raise CatalogError(f"{label}: url does not match repo and filename")
    for field in REQUIRED_NUMBERS:
        value = model.get(field)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
            raise CatalogError(f"{label}: {field} must be a non-negative number")
    if not isinstance(model.get("size_bytes"), int) or model["size_bytes"] <= 0:
        raise CatalogError(f"{label}: size_bytes must be a positive integer")
    sha = model.get("sha256")
    if not isinstance(sha, str) or not SHA256_PATTERN.fullmatch(sha.lower()):
        raise CatalogError(f"{label}: sha256 must be 64 hexadecimal characters")
    model["sha256"] = sha.lower()
    workflow = model.get("workflow")
    if not isinstance(workflow, str) or not workflow.strip() or ".." in workflow:
        raise CatalogError(f"{label}: invalid workflow path")
    dest = safe_dest(model.get("dest", "checkpoints"))
    model["dest"] = dest
    model["url"] = expected
    model["mirror_url"] = _mirror_url(repo, filename)
    model["download_page"] = model.get("download_page") or f"https://{HF_HOST}/{repo}"
    model["cpu_capable"] = bool(model.get("cpu_capable", False))
    model["tags"] = list(model.get("tags") or [])
    model["sample_width"] = int(model.get("sample_width") or 1024)
    model["sample_height"] = int(model.get("sample_height") or 1024)
    model["license_note"] = str(model.get("license_note") or "")
    model["family"] = str(model.get("family") or "")
    model["summary"] = str(model.get("summary") or "")
    model["summary_zh"] = str(model.get("summary_zh") or "")

    raw_files = model.get("files")
    if raw_files is not None:
        if not isinstance(raw_files, list) or not raw_files:
            raise CatalogError(f"{label}: files must be a non-empty list")
        normalized_files = []
        for file_index, item in enumerate(raw_files):
            enriched = dict(item) if isinstance(item, dict) else item
            if isinstance(enriched, dict):
                enriched.setdefault("repo", repo)
                if item.get("dest") is None:
                    enriched["dest"] = dest
            normalized_files.append(
                _validate_file(enriched, label=f"{label} files[{file_index}]", dest=dest)
            )
        model["files"] = normalized_files
    else:
        model["files"] = [
            {
                "filename": filename,
                "url": expected,
                "mirror_url": model["mirror_url"],
                "size_bytes": model["size_bytes"],
                "sha256": model["sha256"],
                "dest": dest,
            }
        ]
    return model


def normalize_catalog(data: Any) -> dict[str, Any]:
    """Validate a raw catalog object/list and return the canonical dict shape."""
    if isinstance(data, list):
        raw_models = data
        schema = 1
    elif isinstance(data, dict):
        schema = data.get("schema", 1)
        raw_models = data.get("models")
    else:
        raise CatalogError("Catalog must be a list or an object with a models list")
    if schema != 1:
        raise CatalogError(f"Unsupported catalog schema: {schema!r}")
    if not isinstance(raw_models, list) or not raw_models:
        raise CatalogError("Catalog must contain a non-empty models list")
    models = [_normalize_model(raw, index) for index, raw in enumerate(raw_models)]
    seen: set[str] = set()
    for model in models:
        if model["id"] in seen:
            raise CatalogError(f"Duplicate model id: {model['id']}")
        seen.add(model["id"])
    return {"schema": 1, "models": models}


def load_catalog(path: Path | str | None = None) -> dict[str, Any]:
    """Load the built-in catalog, or a catalog file from ``path`` (tests/tools)."""
    target = Path(path) if path is not None else catalog_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CatalogError(f"Catalog file not found: {target}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"Cannot read catalog {target.name}: {exc}") from exc
    return normalize_catalog(raw)


def catalog_models(catalog: Any) -> list[dict[str, Any]]:
    """Accept ``{"schema": 1, "models": [...]}`` or a bare list."""
    models = catalog.get("models") if isinstance(catalog, dict) else catalog
    if not isinstance(models, list):
        raise CatalogError("Catalog must provide a models list")
    return models


def public_model(model: dict[str, Any]) -> dict[str, Any]:
    """Return a copy safe to hand to UI/agent callers (no internal objects)."""
    return dict(model)


def model_files(model: dict[str, Any]) -> list[dict[str, Any]]:
    """Return normalized file entries, including the legacy single-file shape."""
    files = model.get("files")
    if isinstance(files, list) and files:
        return files
    filename = model["filename"]
    dest = safe_dest(model.get("dest", "checkpoints"))
    url = model["url"]
    return [
        {
            "filename": filename,
            "url": url,
            "mirror_url": model.get("mirror_url") or _mirror_from_url(url),
            "size_bytes": int(model["size_bytes"]),
            "sha256": str(model["sha256"]).lower(),
            "dest": dest,
        }
    ]


def get_model(catalog: Any, model_id: str) -> dict[str, Any]:
    """Look up one model by id, raising ``ModelNotFoundError`` with valid ids."""
    models = catalog_models(catalog)
    for model in models:
        if model.get("id") == model_id:
            return model
    raise ModelNotFoundError(str(model_id), [str(model.get("id")) for model in models])


def find_model_by_filename(catalog: Any, filename: str) -> dict[str, Any] | None:
    """Find a catalog model by its ComfyUI checkpoint file name."""
    wanted = str(filename or "").strip()
    if not wanted:
        return None
    for model in catalog_models(catalog):
        candidates = {model.get("filename")}
        candidates.update(
            item.get("filename") for item in model.get("files", []) if isinstance(item, dict)
        )
        if wanted in candidates:
            return model
    return None


RUNNABLE_FITS = ("great", "runs", "cpu")
DISK_BUFFER_GB = 2.0
_FIT_ORDER = {"great": 0, "runs": 1, "cpu": 2}


def _fmt_gb(value: float) -> str:
    return f"{float(value):g}"


def _model_download_bytes(model: dict[str, Any]) -> int:
    return sum(int(item["size_bytes"]) for item in model_files(model))


def _model_is_installed(model: dict[str, Any], installed: set[str]) -> bool:
    if not installed:
        return False
    names = {str(model.get("id") or "")}
    names.update(str(item.get("filename") or "") for item in model_files(model))
    return bool(names & installed)


def _evaluate_fit(
    model: dict[str, Any], hardware: dict[str, Any], size_gb: float
) -> tuple[str, str]:
    disk_free = float(hardware.get("disk_free_gb") or 0.0)
    needed = size_gb + DISK_BUFFER_GB
    if disk_free < needed:
        return (
            "disk_insufficient",
            f"Not enough disk space (needs {size_gb:.1f} GB, {disk_free:.1f} GB free)",
        )
    vram = float(hardware.get("vram_gb") or 0.0)
    ram = float(hardware.get("ram_gb") or 0.0)
    has_gpu = hardware.get("has_gpu")
    if has_gpu is None:
        has_gpu = bool(hardware.get("gpu_count")) or vram > 0
    min_vram = float(model.get("min_vram_gb") or 0.0)
    rec_vram = float(model.get("recommended_vram_gb") or 0.0)
    min_ram = float(model.get("min_ram_gb") or 0.0)
    rec_ram = float(model.get("recommended_ram_gb") or 0.0)
    if not has_gpu:
        if model.get("cpu_capable") and ram >= min_ram:
            return "cpu", f"Runs on CPU (slow; {_fmt_gb(min_ram)} GB RAM minimum)"
        if model.get("cpu_capable"):
            return (
                "unsupported",
                f"Requires {_fmt_gb(min_ram)} GB RAM for CPU mode (you have {_fmt_gb(ram)} GB)",
            )
        return (
            "unsupported",
            f"Requires a GPU with {_fmt_gb(min_vram)} GB VRAM (this model cannot run on CPU)",
        )
    if vram >= rec_vram and ram >= rec_ram:
        return "great", f"Runs comfortably in {_fmt_gb(vram)} GB VRAM"
    if vram >= min_vram and ram >= min_ram:
        parts: list[str] = []
        if vram < rec_vram:
            parts.append(f"Runs in {_fmt_gb(vram)} GB VRAM; {_fmt_gb(rec_vram)} GB recommended")
        else:
            parts.append(f"Runs in {_fmt_gb(vram)} GB VRAM")
        if ram < rec_ram:
            parts.append(f"{_fmt_gb(rec_ram)} GB RAM recommended")
        return "runs", "; ".join(parts)
    shortages: list[str] = []
    if vram < min_vram:
        shortages.append(f"{_fmt_gb(min_vram)} GB VRAM (you have {_fmt_gb(vram)} GB)")
    if ram < min_ram:
        shortages.append(f"{_fmt_gb(min_ram)} GB RAM (you have {_fmt_gb(ram)} GB)")
    if shortages:
        return "unsupported", "Requires " + " and ".join(shortages)
    return (
        "unsupported",
        f"Requires {_fmt_gb(min_vram)} GB VRAM and {_fmt_gb(min_ram)} GB RAM",
    )


def recommend_models(
    catalog: Any,
    hardware: dict[str, Any] | None,
    installed_ids: Any = (),
) -> dict[str, Any]:
    """Evaluate every catalog model for the given hardware and pick the best one.

    Returns ``{"primary": model | None, "recommended_id": id | None, "models": [...]}``.
    ``primary`` is the same dict object that appears in ``models``.
    """
    models = catalog_models(catalog)
    info = hardware or {}
    installed = {str(item) for item in (installed_ids or ()) if item}

    entries: list[tuple[int, dict[str, Any]]] = []
    for index, model in enumerate(models):
        download_bytes = _model_download_bytes(model)
        size_gb = download_bytes / GB
        fit, reason = _evaluate_fit(model, info, size_gb)
        entry = dict(model)
        entry.update(
            {
                "fit": fit,
                "fit_reason_en": reason,
                "download_bytes": download_bytes,
                "size_gb": round(size_gb, 1),
                "required_vram_gb": model.get("min_vram_gb"),
                "required_ram_gb": model.get("min_ram_gb"),
                "installed": _model_is_installed(model, installed),
                "recommended": False,
            }
        )
        entries.append((index, entry))

    candidates = [(index, entry) for index, entry in entries if entry["fit"] in RUNNABLE_FITS]
    primary: dict[str, Any] | None = None
    primary_index: int | None = None
    if candidates:
        primary_index, primary = min(
            candidates,
            key=lambda item: (
                -float(item[1].get("quality") or 0.0),
                _FIT_ORDER.get(item[1]["fit"], 9),
                item[0],
            ),
        )
        primary["recommended"] = True

    def order_key(item: tuple[int, dict[str, Any]]) -> tuple[int, float, float, int]:
        index, entry = item
        if index == primary_index:
            return (0, -float(entry.get("quality") or 0.0), 0.0, index)
        return (
            1,
            -float(entry.get("quality") or 0.0),
            float(entry.get("recommended_vram_gb") or 0.0),
            index,
        )

    ordered = [entry for _index, entry in sorted(entries, key=order_key)]
    return {
        "primary": primary,
        "recommended_id": primary["id"] if primary is not None else None,
        "models": ordered,
    }
