"""Versioned layout preferences. Python remains the authority for widget definitions."""

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol

from fastapi import HTTPException, Request
from pydantic import Field, StrictInt
from starlette.concurrency import run_in_threadpool

from .base import MAX_SAFE_INTEGER, Contract, Name
from .components import Board, Placement
from .identity import identity_of
from .query import Query
from .storage import transaction

type LayoutScope = Callable[[Request], Awaitable[str | None]]


class BoardState(Contract):
    """Portable preferences. Parse exported JSON with BoardState.model_validate_json()."""

    name: Name
    edition: StrictInt = Field(ge=1, le=MAX_SAFE_INTEGER)
    revision: StrictInt = Field(ge=0, le=MAX_SAFE_INTEGER)
    layout: tuple[Placement, ...] = Field(min_length=1, max_length=64)
    query: Query


class LayoutStore(Protocol):
    """Implement scoped load and atomic revision-checked save for a custom store."""

    async def load(self, request: Request, board: Board) -> BoardState: ...
    async def save(self, request: Request, state: BoardState) -> BoardState: ...


def placement(tile: Placement) -> Placement:
    """Extract only the properties a user can edit."""
    return Placement(
        key=tile.key,
        span=tile.span,
        height=tile.height,
        hidden=tile.hidden,
        collapsed=tile.collapsed,
    )


def initial_state(board: Board, *, revision: int = 0) -> BoardState:
    """Use declared defaults and preserve the revision when recovering a saved view."""
    return BoardState(
        name=board.name,
        edition=board.edition,
        revision=revision,
        layout=tuple(placement(tile) for tile in board.widgets),
        query=board.query,
    )


def apply_layout(board: Board, state: BoardState) -> Board:
    """Restore an exported document without accepting new components or callbacks."""
    if state.name != board.name or state.edition != board.edition:
        raise ValueError("The board definition changed")
    widgets = {t.key: t for t in board.widgets}
    if len(state.layout) != len(widgets) or {p.key for p in state.layout} != widgets.keys():
        raise ValueError("Every declared widget must appear exactly once")
    result = []
    for index, entry in enumerate(state.layout):
        # Python callers may pass a Tile subclass. Only copy editable placement values.
        position = placement(entry)
        widget = widgets[position.key]
        if widget.locked and (
            board.widgets[index].key != widget.key or placement(widget) != position
        ):
            raise ValueError("Locked widget cannot be changed")
        if not widget.min_span <= position.span <= widget.max_span:
            raise ValueError("Width out of bounds")
        result.append(widget.model_copy(update=position.model_dump()))
    if all(t.hidden for t in result):
        raise ValueError("Keep at least one widget visible")
    if board.model is None and state.query != board.query:
        raise ValueError("No data source on this board")
    return board.model_copy(update={"widgets": tuple(result), "query": state.query})


class SQLiteLayouts:
    """Partition layouts by the verified service identity.

    Anonymous hosts must supply a principal callback. In protected mode a callback
    can narrow the identity's namespace but cannot collapse it across users.
    """

    def __init__(self, path: Path, *, principal: LayoutScope | None = None) -> None:
        self.path = path
        self.principal = principal
        if str(path) == ":memory:":
            raise ValueError("Use a SQLite file for persistent layouts")
        with transaction(path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS pysurface_layouts (
                scope TEXT NOT NULL, board TEXT NOT NULL, edition INTEGER NOT NULL,
                revision INTEGER NOT NULL, document TEXT NOT NULL,
                PRIMARY KEY(scope, board, edition))""")

    async def _scope(self, request: Request) -> str:
        actor = identity_of(request)
        if self.principal is None:
            if actor is None:
                raise HTTPException(403, "Layout access needs a verified identity")
            return actor.storage_scope
        scope = await self.principal(request)
        if not scope:
            raise HTTPException(403, "Layout access denied")
        return scope if actor is None else f"{actor.storage_scope}:{scope}"

    def _load(self, scope: str, board: Board) -> BoardState:
        with transaction(self.path) as db:
            record = db.execute(
                """SELECT revision, document FROM pysurface_layouts
                   WHERE scope=? AND board=? AND edition=?""",
                (scope, board.name, board.edition),
            ).fetchone()
        if record is None:
            return initial_state(board)
        revision, document = record
        if not isinstance(revision, int) or not 1 <= revision <= MAX_SAFE_INTEGER:
            raise HTTPException(503, "Stored layout has an invalid revision.")
        try:
            state = BoardState.model_validate_json(document)
        except ValueError:
            # Older documents may no longer match the current layout contract.
            return initial_state(board, revision=revision)
        if (state.name, state.edition, state.revision) != (board.name, board.edition, revision):
            raise HTTPException(503, "Stored layout metadata is inconsistent.")
        return state

    def _save(self, scope: str, state: BoardState) -> BoardState:
        if state.revision >= MAX_SAFE_INTEGER:
            raise HTTPException(409, "Layout revision limit reached. Start a new board edition.")
        saved = state.model_copy(update={"revision": state.revision + 1})
        identity = (scope, state.name, state.edition)
        with transaction(self.path) as db:
            if state.revision == 0:
                cursor = db.execute(
                    "INSERT INTO pysurface_layouts VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
                    (*identity, saved.revision, saved.model_dump_json()),
                )
            else:
                cursor = db.execute(
                    """UPDATE pysurface_layouts SET revision=?,document=?
                  WHERE scope=? AND board=? AND edition=? AND revision=?""",
                    (saved.revision, saved.model_dump_json(), *identity, state.revision),
                )
            if cursor.rowcount != 1:
                raise HTTPException(409, "A newer layout was saved. Reload before saving again.")
        return saved

    async def load(self, request: Request, board: Board) -> BoardState:
        return await run_in_threadpool(self._load, await self._scope(request), board)

    async def save(self, request: Request, state: BoardState) -> BoardState:
        return await run_in_threadpool(self._save, await self._scope(request), state)
