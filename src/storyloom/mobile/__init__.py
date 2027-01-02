"""StoryLoom mobile (LAN) companion: service lifecycle, routes, and static web app.

The mobile client is a mobile-first web app served by a LAN-only HTTP server that
the desktop starts on demand.  It shares the desktop runtime's database and
configuration, so there is no separate sync protocol.  Image generation is not
available on this client:

* image routes are not mounted on the mobile FastAPI app;
* the prompt workshop always runs with ``create_image=False``;
* the creative agent runs with :data:`MOBILE_DISABLED_TOOLS` removed.
"""

from __future__ import annotations

from .constants import MOBILE_DISABLED_TOOLS

__all__ = ["MOBILE_DISABLED_TOOLS", "MobileSyncService", "create_mobile_app"]


def __getattr__(name: str):
    # Imported lazily so ``storyloom.mobile.auth`` and tests that only need the
    # constants do not pull in uvicorn/FastAPI at import time.
    if name == "MobileSyncService":
        from .service import MobileSyncService

        return MobileSyncService
    if name == "create_mobile_app":
        from .app import create_mobile_app

        return create_mobile_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
