"""Local image deployment assistant: hardware, model catalog, downloads, ComfyUI."""

from storyloom.localgen.catalog import (
    CatalogError,
    ModelNotFoundError,
    get_model,
    load_catalog,
    recommend_models,
)
from storyloom.localgen.comfy import find_comfyui_installs, probe_comfyui
from storyloom.localgen.downloads import (
    DownloadError,
    DownloadManager,
    get_download_manager,
)
from storyloom.localgen.hardware import probe_hardware
from storyloom.localgen.service import LocalImageService

__all__ = [
    "CatalogError",
    "DownloadError",
    "DownloadManager",
    "LocalImageService",
    "ModelNotFoundError",
    "find_comfyui_installs",
    "get_download_manager",
    "get_model",
    "load_catalog",
    "probe_comfyui",
    "probe_hardware",
    "recommend_models",
]
