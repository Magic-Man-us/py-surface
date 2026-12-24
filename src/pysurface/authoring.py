"""File editing endpoints. Mounted only when the local builder is explicitly selected."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi import Query as Parameter

from .api import query_page
from .base import MAX_SAFE_INTEGER, Contract, Path, same_json
from .components import Board, Component, Definition
from .drafts import Draft, DraftStore, Receipt, Revision
from .identity import storage_scope
from .layouts import BoardState, apply_layout
from .project import Changed, Project, Snapshot
from .query import QueryRequest, QueryResult
from .recovery import Recovery, recover
from .schema import Manifest
from .validate import transform

EDITOR = "/api/builder"
DRAFTS = "/drafts"
DRAFT_ITEM = "/{key}"
PROPOSALS = "/proposals"
SequenceNumber = Annotated[int, Parameter(ge=0, le=MAX_SAFE_INTEGER)]
LAYOUT = "/layout"
EDITOR_QUERY = "/query/{model}"


def read_snapshot(project: Project) -> Snapshot:
    """Translate external file changes consistently for editor and runtime requests."""
    try:
        return project.read()
    except (ValueError, OSError) as exc:
        raise HTTPException(
            409, "The configuration cannot be loaded. Check the file on disk."
        ) from exc


class Proposal(Contract):
    """A complete replacement to review against an exact saved revision."""

    revision: Revision
    definition: Definition
    route: Path | None = None


def _draft_store(project: Project) -> Callable[[Response, str], DraftStore]:
    """Resolve the same private store for HTTP checkpoints and MCP proposals."""

    def store(response: Response, partition: Annotated[str, Depends(storage_scope)]) -> DraftStore:
        response.headers["Cache-Control"] = "private, no-store"
        return DraftStore(project.path.resolve(), partition)

    return store


def proposal_router(project: Project) -> APIRouter:
    """Share inspection and create-only proposals without exposing file or draft management."""
    router = APIRouter(prefix=EDITOR)
    store = Depends(_draft_store(project))

    @router.get("", operation_id="inspect_project")
    def open_definition(response: Response) -> Snapshot:
        """Load the file and its current revision."""
        response.headers["Cache-Control"] = "no-store"
        return read_snapshot(project)

    @router.post(PROPOSALS, operation_id="propose_pysurface")
    def propose(
        proposal: Proposal,
        drafts: Annotated[DraftStore, store],
    ) -> Receipt:
        """Stage a private draft for review in /builder?draft=<id>. Never save the project."""
        saved = read_snapshot(project)
        if saved.revision != proposal.revision:
            raise HTTPException(
                409, "The file changed. Inspect the latest revision before editing."
            )
        try:
            definition = project.service.compile(proposal.definition).app
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if same_json(
            definition.model_dump(mode="json"), saved.manifest.app.model_dump(mode="json")
        ):
            raise HTTPException(422, "The proposed definition is unchanged.")
        route = proposal.route or definition.navigation[0].path
        if not any(item.path == route for item in definition.navigation):
            raise HTTPException(422, "Choose a page in the proposed navigation.")
        draft = Draft(
            revision=saved.revision, base=saved.manifest.app, definition=definition, route=route
        )
        return drafts.write(uuid4(), 0, draft)

    return router


def authoring_router(project: Project) -> APIRouter:
    """Expose a fixed file chosen by the host. The browser cannot select filesystem paths."""
    router = APIRouter(tags=["Builder"])
    router.include_router(proposal_router(project))

    @router.put(EDITOR)
    def save_definition(candidate: Definition, if_match: str = Header()) -> Snapshot:
        """Replace the configuration only when the revision still matches."""
        try:
            return project.save(candidate, if_match)
        except Changed as exc:
            raise HTTPException(
                409, "The file changed on disk. Export your draft before reloading."
            ) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(
                503, "Could not save this file. Check permissions and retry."
            ) from exc

    @router.post(EDITOR + EDITOR_QUERY)
    async def query(
        model: str, body: QueryRequest, request: Request, response: Response
    ) -> QueryResult:
        """Query an attached public source before a new board is saved."""
        for source in project.service.sources:
            if source.model.__name__ == model:
                return await query_page(source, body, request, response)
        raise HTTPException(404, "Unknown data source")

    @router.post(EDITOR + LAYOUT)
    def transfer(definition: Definition, state: BoardState) -> Manifest:
        """Apply a board edit to a draft with the same rules as personal preferences."""
        found = False

        def update(node: Component) -> Component:
            nonlocal found
            if isinstance(node, Board) and node.name == state.name:
                found = True
                return apply_layout(node, state)
            return node

        try:
            draft = transform(definition, update)
            if not found:
                raise ValueError("Unknown board")
            return project.service.compile(draft)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    router.include_router(draft_router(project), prefix=EDITOR)
    return router


def draft_router(project: Project) -> APIRouter:
    """Only the builder exposes checkpoints. The authenticated host supplies the partition."""
    router = APIRouter(prefix=DRAFTS)

    store = Depends(_draft_store(project))

    @router.get("")
    def list_drafts(drafts: Annotated[DraftStore, store]) -> list[Receipt]:
        return drafts.list()

    @router.put(DRAFT_ITEM)
    def checkpoint(
        key: UUID, sequence: SequenceNumber, draft: Draft, drafts: Annotated[DraftStore, store]
    ) -> Receipt:
        """Checkpoint an independent tab. A stale sequence never replaces another edit."""
        return drafts.write(key, sequence, draft)

    @router.delete(DRAFT_ITEM, status_code=204)
    def discard(key: UUID, sequence: SequenceNumber, drafts: Annotated[DraftStore, store]) -> None:
        drafts.remove(key, sequence)

    @router.get(DRAFT_ITEM)
    def export_draft(
        key: UUID, sequence: SequenceNumber, drafts: Annotated[DraftStore, store]
    ) -> Draft:
        """Export an unmerged draft even if its former service bindings no longer exist."""
        return drafts.read(key, sequence)

    @router.post(DRAFT_ITEM)
    def review_draft(
        key: UUID, sequence: SequenceNumber, drafts: Annotated[DraftStore, store]
    ) -> Recovery:
        """Review a reconciled candidate. Saving it still requires If-Match."""
        draft = drafts.read(key, sequence)
        try:
            return recover(project, read_snapshot(project), draft)
        except ValueError as exc:
            raise HTTPException(
                422, "Cannot restore with these bindings. Export the draft for review."
            ) from exc

    return router
