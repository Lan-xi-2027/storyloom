"""Local secret storage for provider API keys.

On Windows every value is encrypted with the current user's DPAPI key
(``CryptProtectData``), so the JSON file contains no plaintext and cannot be
decrypted by another Windows account or machine. On other platforms values are
only base64-encoded in a ``0600`` file: that is obfuscation, not encryption,
and relies on operating-system file permissions. Callers must never log or
return plaintext values except through the explicit ``get`` call.
"""

from __future__ import annotations

import base64
import contextlib
import ctypes
import json
import os
import sys
import tempfile
from ctypes import wintypes
from pathlib import Path
from typing import Any

CREDENTIALS_FILE = "credentials.json"
CREDENTIALS_VERSION = 1
CRYPTPROTECT_UI_FORBIDDEN = 0x1


class SecretStoreError(RuntimeError):
    """Raised when the local credential store cannot be read or written."""


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


_DPAPI_LIBRARIES: dict[str, Any] = {}


def _dpapi_libraries() -> tuple[Any, Any]:
    if sys.platform != "win32":
        raise SecretStoreError("Windows DPAPI is only available on Windows.")
    if not _DPAPI_LIBRARIES:
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        blob_pointer = ctypes.POINTER(_DataBlob)
        crypt32.CryptProtectData.argtypes = [
            blob_pointer,
            wintypes.LPCWSTR,
            blob_pointer,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            blob_pointer,
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        crypt32.CryptUnprotectData.argtypes = [
            blob_pointer,
            ctypes.c_void_p,
            blob_pointer,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            blob_pointer,
        ]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        _DPAPI_LIBRARIES["crypt32"] = crypt32
        _DPAPI_LIBRARIES["kernel32"] = kernel32
    return _DPAPI_LIBRARIES["crypt32"], _DPAPI_LIBRARIES["kernel32"]


def _input_blob(data: bytes) -> tuple[_DataBlob, Any]:
    buffer = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    return blob, buffer


def _dpapi_protect(data: bytes) -> bytes:
    crypt32, kernel32 = _dpapi_libraries()
    blob_in, _buffer = _input_blob(data)
    blob_out = _DataBlob()
    if not crypt32.CryptProtectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    ):
        raise SecretStoreError(
            f"Windows DPAPI could not encrypt the secret (error {ctypes.get_last_error()})."
        )
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def _dpapi_unprotect(data: bytes) -> bytes:
    crypt32, kernel32 = _dpapi_libraries()
    blob_in, _buffer = _input_blob(data)
    blob_out = _DataBlob()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    ):
        raise SecretStoreError(
            "Stored secret could not be decrypted for the current Windows user "
            f"(error {ctypes.get_last_error()})."
        )
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def _encode(value: str) -> str:
    raw = value.encode("utf-8")
    if sys.platform == "win32":
        raw = _dpapi_protect(raw)
    return base64.b64encode(raw).decode("ascii")


def _decode(token: str) -> str:
    try:
        raw = base64.b64decode(token.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError) as exc:
        raise SecretStoreError("The stored credential is not valid base64 data.") from exc
    if sys.platform == "win32":
        raw = _dpapi_unprotect(raw)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SecretStoreError("The stored credential is not valid text.") from exc


class SecretStore:
    """JSON file of API keys, encrypted with DPAPI on Windows."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _read_entries(self) -> dict[str, str]:
        if not self.path.is_file():
            return {}
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SecretStoreError("The credential store could not be read.") from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SecretStoreError("The credential store is not valid JSON.") from exc
        if not isinstance(data, dict) or data.get("version") != CREDENTIALS_VERSION:
            raise SecretStoreError("The credential store has an unsupported format.")
        entries = data.get("entries")
        if not isinstance(entries, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in entries.items()
        ):
            raise SecretStoreError("The credential store has an unsupported format.")
        return entries

    def _write_entries(self, entries: dict[str, str]) -> None:
        payload = json.dumps(
            {"version": CREDENTIALS_VERSION, "entries": entries}, ensure_ascii=False, indent=2
        )
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(
                prefix=f".{self.path.name}.", suffix=".tmp", dir=str(self.path.parent)
            )
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as stream:
                    stream.write(payload + "\n")
                if sys.platform != "win32":
                    os.chmod(temporary, 0o600)
                os.replace(temporary, self.path)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(temporary)
                raise
        except OSError as exc:
            raise SecretStoreError("The credential store could not be written.") from exc

    def set(self, name: str, value: str) -> None:
        if not name or not value:
            raise ValueError("Secret name and value must not be empty.")
        entries = self._read_entries()
        entries[name] = _encode(value)
        self._write_entries(entries)

    def get(self, name: str) -> str | None:
        token = self._read_entries().get(name)
        if token is None:
            return None
        return _decode(token)

    def delete(self, name: str) -> bool:
        entries = self._read_entries()
        if name not in entries:
            return False
        del entries[name]
        self._write_entries(entries)
        return True

    def names(self) -> list[str]:
        return sorted(self._read_entries())


def default_secret_path() -> Path:
    """Return the per-user credential path used by the desktop application."""
    if sys.platform == "win32":
        from storyloom.desktop.paths import data_root

        return data_root() / CREDENTIALS_FILE
    return Path.home() / ".config" / "storyloom" / CREDENTIALS_FILE


def apply_stored_key(name: str, store_path: Path | None = None) -> bool:
    """Load a stored key into the environment when the variable is not already set."""
    if os.environ.get(name):
        return False
    store = SecretStore(store_path or default_secret_path())
    try:
        value = store.get(name)
    except SecretStoreError:
        return False
    if not value:
        return False
    os.environ[name] = value
    return True
