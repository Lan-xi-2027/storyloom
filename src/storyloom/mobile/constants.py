"""Shared constants for the mobile (LAN) client."""

from __future__ import annotations

# Tools that render or deploy images on the desktop.  They are hidden from the
# model and refused if the model still tries to call them on a phone.
# ``draft_image_prompts`` is intentionally NOT disabled: it only writes prompt
# text into the prompt workshop and always persists ``create_image=False``.
MOBILE_DISABLED_TOOLS: tuple[str, ...] = (
    "generate_images",
    "list_images",
    "inspect_local_image_environment",
    "download_local_image_model",
    "setup_local_image_backend",
    "test_local_image_generation",
)

MOBILE_NAME = "StoryLoom Mobile"
MOBILE_STATIC_DIR_NAME = "static"
MOBILE_DEFAULT_PORT = 8787
MOBILE_DEFAULT_BIND = "0.0.0.0"
MOBILE_STATE_FILE = "mobile_sync.json"
MOBILE_MAX_PORT_ATTEMPTS = 20
MOBILE_TMP_DIR = "mobile_tmp"
MOBILE_MAX_REQUEST_BYTES = 160 * 1024 * 1024  # 6 reference images x 20 MB, base64 + JSON slack
