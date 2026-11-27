"""Open a browser database through a private copy so the evidence file is never touched."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .model import HistoryError


@contextmanager
def open_copy(path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a query-only connection to a temporary copy of ``path`` (and its -wal file)."""
    with tempfile.TemporaryDirectory(prefix="visitchain-") as tmp:
        target = Path(tmp) / path.name
        try:
            shutil.copyfile(path, target)
            wal = path.with_name(path.name + "-wal")
            if wal.exists():
                shutil.copyfile(wal, target.with_name(target.name + "-wal"))
        except OSError as exc:
            raise HistoryError(f"{path.name}: cannot copy ({exc.strerror or exc})") from exc
        conn = sqlite3.connect(target)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA query_only = ON")
            yield conn
        except sqlite3.DatabaseError as exc:
            raise HistoryError(f"{path.name}: {exc}") from exc
        finally:
            conn.close()


def columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def filename_of(path: str) -> str:
    """Last path component of a POSIX, Windows or file:// path."""
    return path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
