"""LOFTER (老福特) integration for StoryLoom.

The package is import-safe without Playwright: the browser driver is only
loaded on the service's worker thread when a command that needs a browser is
actually executed.

Public entry points::

    from storyloom.lofter import LofterService
    service = LofterService(config, database)
    service.status()
    service.open_login()
    service.list_drafts()
    service.import_drafts(drafts, article_service)
    service.publish_article(article_id, {"mode": "assist", "tags": "..."})
    service.close()
"""

from __future__ import annotations

from .convert import html_to_storyloom, storyloom_to_lofter_html
from .errors import (
    LofterError,
    LofterLoginTimeout,
    LofterNotLoggedInError,
    LofterUnavailableError,
)
from .service import LofterService, detected_browsers

__all__ = [
    "LofterError",
    "LofterLoginTimeout",
    "LofterNotLoggedInError",
    "LofterService",
    "LofterUnavailableError",
    "detected_browsers",
    "html_to_storyloom",
    "storyloom_to_lofter_html",
]
