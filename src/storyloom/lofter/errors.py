"""Exceptions raised by the LOFTER integration.

Messages are user-facing Chinese strings: they are shown directly by the
native page and end up in the diagnostics log, so they avoid dumping raw
exception tracebacks or any session material.
"""

from __future__ import annotations


class LofterError(RuntimeError):
    """Base class for LOFTER automation errors with a readable message."""


class LofterUnavailableError(LofterError):
    """Playwright or a supported browser is not installed on this machine."""


class LofterNotLoggedInError(LofterError):
    """The dedicated browser profile has no LOFTER session (or it expired)."""


class LofterLoginTimeout(LofterError):
    """The user did not finish logging in before the wait expired."""
