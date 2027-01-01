"""Small sqlite3 data layer with automatic, backed-up migrations."""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MIGRATIONS_DIR = Path(__file__).with_name("migrations")


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Database:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir.resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "images").mkdir(exist_ok=True)
        (self.data_dir / "backups").mkdir(exist_ok=True)
        self.path = self.data_dir / "storyloom.db"
        self._migration_lock = threading.Lock()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._migration_lock:
            migrations = sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql"))
            connection = self.connect()
            try:
                current = int(connection.execute("PRAGMA user_version").fetchone()[0])
                latest = len(migrations)
                if current > latest:
                    raise RuntimeError(
                        f"Database schema {current} is newer than supported schema {latest}."
                    )
                if current < latest and current > 0:
                    self.backup("before-migration")
                for version, migration in enumerate(migrations, start=1):
                    if version <= current:
                        continue
                    script = migration.read_text(encoding="utf-8")
                    with connection:
                        connection.executescript(script)
                        connection.execute(f"PRAGMA user_version = {version}")
            finally:
                connection.close()

    def backup(self, label: str = "backup") -> Path:
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        destination = self.data_dir / "backups" / f"{label}-{timestamp}.db"
        source = self.connect()
        target = sqlite3.connect(destination)
        try:
            with target:
                source.backup(target)
        finally:
            target.close()
            source.close()
        return destination

    def restore(self, source_path: Path) -> Path:
        """Validate a database in staging, preserve a restore point, then replace atomically."""
        source = sqlite3.connect(f"file:{source_path.as_posix()}?mode=ro", uri=True)
        try:
            row = source.execute("PRAGMA user_version").fetchone()
            version = int(row[0]) if row else 0
            if version < 1:
                raise ValueError(
                    "The backup is not a StoryLoom database (schema_version is missing)."
                )
            latest = len(sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")))
            if version > latest:
                raise ValueError(
                    f"The backup uses a newer database schema ({version}) than this app "
                    f"supports ({latest}). Update StoryLoom before restoring it."
                )
            required = {
                "articles",
                "chapters",
                "prompt_runs",
                "prompt_items",
                "images",
                "jobs",
                "settings",
            }
            names = {
                row[0]
                for row in source.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            if not required.issubset(names):
                raise ValueError("The backup is missing required StoryLoom tables.")
            integrity = source.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise ValueError(f"Backup database integrity check failed: {integrity}")
        finally:
            source.close()
        restore_point = self.backup("before-restore") if self.path.exists() else None
        temporary = self.path.with_suffix(".restore.tmp")
        shutil.copy2(source_path, temporary)
        temporary.replace(self.path)
        self.initialize()
        return restore_point or self.path

    def execute(self, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        with self.transaction() as connection:
            cursor = connection.execute(sql, parameters)
            return int(cursor.lastrowid)

    def fetch_one(self, sql: str, parameters: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        connection = self.connect()
        try:
            row = connection.execute(sql, parameters).fetchone()
            return dict(row) if row else None
        finally:
            connection.close()

    def fetch_all(self, sql: str, parameters: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        connection = self.connect()
        try:
            return [dict(row) for row in connection.execute(sql, parameters).fetchall()]
        finally:
            connection.close()

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.fetch_one("SELECT value FROM settings WHERE key = ?", (key,))
        return json.loads(row["value"]) if row else default
