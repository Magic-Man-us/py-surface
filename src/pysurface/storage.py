"""Short, independent SQLite transactions for local state."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from fastapi import HTTPException


@contextmanager
def transaction(path: Path) -> Iterator[sqlite3.Connection]:
    """Commit on success, roll back on error and always release the connection."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            yield db
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(503, "Local storage unavailable. Retry your changes.") from exc
