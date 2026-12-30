"""Shared safe application errors."""

from __future__ import annotations


class AppError(Exception):
    def __init__(self, message_key: str, detail: str = "", status_code: int = 400):
        super().__init__(detail or message_key)
        self.message_key = message_key
        self.detail = detail
        self.status_code = status_code


class ProviderError(AppError):
    def __init__(self, kind: str, detail: str = "", status_code: int = 502):
        super().__init__(f"provider.{kind}", detail, status_code)
        self.kind = kind
