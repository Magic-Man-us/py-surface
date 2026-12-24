"""Durable, versioned builder checkpoints. Publishing uses the separate project file."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from logging import getLogger
from pathlib import Path
from sqlite3 import Connection, Row
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator

from .base import MAX_SAFE_INTEGER, Contract, check_wire_numbers
from .components import Definition
from .layouts import BoardState
from .query import DEFAULT_PAGE_SIZE, Query
from .storage import transaction


class InspectorEdit(Contract):
    """Only touched authoring fields. Incomplete JSON and number inputs stay as text."""

    kind: Literal["inspector"]
    path: tuple[StrictStr | Annotated[StrictInt, Field(ge=0)], ...]
    panel: str
    values: dict[str, StrictStr | StrictBool]


class PendingQuery(Query):
    """The row count may be temporarily empty or invalid before Run query."""

    limit: StrictInt = Field(default=DEFAULT_PAGE_SIZE, ge=-MAX_SAFE_INTEGER, le=MAX_SAFE_INTEGER)


class BoardEdit(Contract):
    """Keep the last run query and the unfinished filter editor distinct."""

    kind: Literal["board"]
    state: BoardState
    pending: PendingQuery | None = None


Revision = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Draft(Contract):
    """All recoverable authoring state, without runtime records or command values."""

    version: Literal[1] = 1
    revision: Revision
    base: Definition
    definition: Definition
    route: str
    edit: Annotated[InspectorEdit | BoardEdit, Field(discriminator="kind")] | None = None

    @field_validator("base", "definition")
    @classmethod
    def check_numbers(cls, value: Definition) -> Definition:
        """A checkpoint must round-trip through the browser even without service bindings."""
        check_wire_numbers(value.model_dump(mode="json"))
        return value


class Receipt(Contract):
    """Compare the sequence on every mutation, including discard."""

    id: UUID
    sequence: int = Field(ge=1, le=MAX_SAFE_INTEGER)
    updated: datetime
    title: str


@dataclass(frozen=True, slots=True)
class DraftStore:
    """Each tab owns a checkpoint within a project and authenticated scope."""

    project: Path
    scope: str

    @property
    def database(self) -> Path:
        return self.project.parent / ".pysurface" / "drafts.sqlite3"

    @property
    def partition(self) -> tuple[str, str]:
        return self.project.name, self.scope

    @contextmanager
    def _connect(self) -> Iterator[Connection]:
        with transaction(self.database) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS drafts (
                project TEXT NOT NULL, scope TEXT NOT NULL, id TEXT NOT NULL,
                sequence INTEGER NOT NULL, updated TEXT NOT NULL, title TEXT NOT NULL,
                document TEXT NOT NULL, PRIMARY KEY(project, scope, id))""")
            yield db

    def list(self) -> list[Receipt]:
        """Load metadata only. A damaged document cannot hide other recoverable drafts."""
        with self._connect() as db:
            db.row_factory = Row
            rows = db.execute(
                """SELECT id, sequence, updated, title FROM drafts
                WHERE project=? AND scope=? ORDER BY updated DESC""",
                self.partition,
            )
            receipts: list[Receipt] = []
            for row in rows:
                try:
                    receipts.append(Receipt.model_validate(dict(row)))
                except ValueError:
                    getLogger(__name__).warning("Skipped unreadable checkpoint metadata")
            return receipts

    def read(self, key: UUID, sequence: int) -> Draft:
        """Read the same revision the editor selected, never a newer tab's changes."""
        with self._connect() as db:
            row = db.execute(
                """SELECT document FROM drafts
                WHERE project=? AND scope=? AND id=? AND sequence=?""",
                (*self.partition, str(key), sequence),
            ).fetchone()
        if not row:
            raise changed()
        try:
            return Draft.model_validate_json(row[0])
        except ValueError as exc:
            raise HTTPException(409, "This draft needs a compatible editor.") from exc

    def write(self, key: UUID, sequence: int, draft: Draft) -> Receipt:
        """A zero sequence creates a new tab. Later updates cannot resurrect a deletion."""
        if sequence >= MAX_SAFE_INTEGER:
            raise changed()
        now = datetime.now(UTC)
        receipt = Receipt(id=key, sequence=sequence + 1, updated=now, title=draft.definition.title)
        data = (receipt.sequence, now.isoformat(), receipt.title, draft.model_dump_json())
        identity = (*self.partition, str(key))
        with self._connect() as db:
            if sequence == 0:
                cursor = db.execute(
                    "INSERT INTO drafts VALUES(?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                    (*identity, *data),
                )
            else:
                cursor = db.execute(
                    """UPDATE drafts SET sequence=?, updated=?, title=?, document=?
                    WHERE project=? AND scope=? AND id=? AND sequence=?""",
                    (*data, *identity, sequence),
                )
            if cursor.rowcount != 1:
                raise changed()
        return receipt

    def remove(self, key: UUID, sequence: int) -> None:
        """Discard only the checkpoint acknowledged by this editor."""
        with self._connect() as db:
            cursor = db.execute(
                "DELETE FROM drafts WHERE project=? AND scope=? AND id=? AND sequence=?",
                (*self.partition, str(key), sequence),
            )
            if cursor.rowcount != 1:
                raise changed()


def changed() -> HTTPException:
    return HTTPException(409, "Draft changed or was removed. Reopen the draft list.")
