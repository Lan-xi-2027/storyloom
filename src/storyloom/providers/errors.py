"""Map network/provider failures to safe, localized error categories."""

from __future__ import annotations

import httpx


class ProviderFailure(Exception):
    def __init__(self, kind: str, status: int | None = None, detail: str = ""):
        super().__init__(kind)
        self.kind = kind
        self.status = status
        self.detail = detail


def map_http_status(status: int) -> ProviderFailure:
    if status in {401, 403}:
        return ProviderFailure("auth", status)
    if status == 404:
        return ProviderFailure("not_found", status)
    if status == 429:
        return ProviderFailure("rate_limit", status)
    return ProviderFailure("http", status)


def map_network_error(exc: Exception) -> ProviderFailure:
    if isinstance(exc, httpx.TimeoutException):
        return ProviderFailure("timeout")
    if isinstance(exc, httpx.HTTPError):
        return ProviderFailure("connection")
    return ProviderFailure("response")


def check_response(response: httpx.Response) -> None:
    if response.is_error:
        raise map_http_status(response.status_code)
