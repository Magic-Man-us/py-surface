"""Compose an immutable service and expose its typed FastAPI endpoints."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass
from json import dumps
from types import GenericAlias
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, PlainValidator
from starlette.concurrency import run_in_threadpool

from .base import Model, check_wire_numbers, name_of
from .bindings import ExtensionSpec, Operation, Source, Watch
from .components import Board, Definition
from .identity import (
    SESSION,
    IdentityResolver,
    Permission,
    identity_of,
    require,
    router_access,
    session,
)
from .layouts import BoardState, LayoutStore, apply_layout, initial_state
from .query import QueryRequest, QueryResult, validate_query
from .schema import Command, Manifest, Result
from .validate import validate, walk

PREFIX = "/api/pysurface"
VALIDATE = "/validate"
ROOT = "/"
DATA = "/data/{name}"
ACTION = "/actions/{name}"
QUERY = "/boards/{name}/query"
PREFERENCES = "/boards/{name}/layout"
EVENTS = "/events/{name}"


@dataclass(frozen=True, slots=True, kw_only=True)
class Service:
    """Compose typed sources and operations once. Include service.router(app) in FastAPI."""

    sources: tuple[Source, ...] = ()
    operations: tuple[Operation, ...] = ()
    extensions: tuple[ExtensionSpec, ...] = ()
    layouts: LayoutStore | None = None
    identity: IdentityResolver | None = None

    def __post_init__(self) -> None:
        # Freeze iterable inputs before deriving routes or validating names.
        object.__setattr__(self, "sources", tuple(self.sources))
        object.__setattr__(self, "operations", tuple(self.operations))
        object.__setattr__(self, "extensions", tuple(self.extensions))
        models = tuple(s.model for s in self.sources)
        for names in (
            tuple(m.__name__ for m in models),
            tuple(op.name for op in self.operations),
            tuple(e.name for e in self.extensions),
        ):
            if len(set(names)) != len(names):
                raise ValueError("Duplicate service binding")
        if any(op.model and op.model not in models for op in self.operations):
            raise ValueError("Operation needs a matching source")

    def compile(self, app: Definition | bytes) -> Manifest:
        """Check a Python declaration or serialized definition and isolate its manifest."""
        if isinstance(app, bytes):
            app = Definition.model_validate_json(app)
        else:
            # model_copy(update=...) skips validation. Check the wire shape, but keep
            # the Python classes so validate() can reject same-name DTOs.
            Definition.model_validate_json(app.model_dump_json(warnings="error"))
        result = Manifest(
            app=app,
            persistent_layouts=self.layouts is not None,
            sources={s.model.__name__: s.info for s in self.sources},
            operations={op.name: op.info for op in self.operations},
        ).model_copy(deep=True)
        manifest = validate(
            result,
            {e.name: e.props for e in self.extensions},
            {s.model.__name__: s.model for s in self.sources},
        )
        check_wire_numbers(manifest.model_dump(mode="json", warnings="error"))
        return manifest

    def router(
        self,
        app: Definition,
        *,
        prefix: str = PREFIX,
        read_manifest: Callable[[], Manifest] | None = None,
    ) -> APIRouter:
        """Build the typed routes, including the host identity check for embedded use."""
        return self._router(self.compile(app), prefix=prefix, read_manifest=read_manifest)

    def _router(
        self,
        manifest: Manifest,
        *,
        prefix: str = PREFIX,
        read_manifest: Callable[[], Manifest] | None = None,
        design: APIRouter | None = None,
    ) -> APIRouter:
        """Share one compiled snapshot or live builder reader with the isolated design tools."""
        app = manifest.app
        current = read_manifest or (lambda: manifest)
        router = APIRouter(
            prefix=prefix, tags=[app.title], dependencies=[Depends(router_access(self.identity))]
        )
        self._mount_design(router, current)
        if design is not None:
            self._mount_design(design, current)
        router.add_api_route(SESSION, session, methods=["GET"], name="pysurface_session")

        for source in self.sources:
            name = source.model.__name__
            router.add_api_route(
                DATA.format(name=name),
                _reader(source),
                methods=["GET"],
                name=f"read_{name}",
                response_model=GenericAlias(list, source.model),
            )
            if source.watch:
                router.add_api_route(
                    EVENTS.format(name=name),
                    _events(source.watch, self.identity),
                    methods=["GET"],
                    name=f"watch_{name}",
                    response_class=StreamingResponse,
                    responses={200: {"content": {"text/event-stream": {}}}},
                )
        for op in self.operations:
            name = op.name
            router.add_api_route(
                ACTION.format(name=name),
                _command(op, next((s for s in self.sources if s.model is op.model), None)),
                methods=["POST"],
                name=name,
                dependencies=[Depends(require(Permission.COMMAND))],
                response_model=Result,
            )
        if read_manifest or any(
            isinstance(n, Board) for route in app.navigation for n in walk(route.page.layout)
        ):
            _mount_boards(router, current, self.sources, self.layouts)
        return router

    def _mount_design(self, router: APIRouter, current: Callable[[], Manifest]) -> None:
        """Share the two definition-only handlers with the isolated design transport."""

        @router.get(
            "", response_model=Manifest, operation_id=_operation_id(router, "describe_pysurface")
        )
        @router.get(ROOT, response_model=Manifest, include_in_schema=False)
        def describe_pysurface(response: Response) -> Manifest:
            """Inspect the current interface, public field types and operation descriptions."""
            response.headers["Cache-Control"] = "private, no-store"
            return current()

        @router.post(VALIDATE, operation_id=_operation_id(router, "validate_pysurface"))
        def validate_pysurface(candidate: Definition) -> Manifest:
            """Check a proposed interface against the service without publishing it."""
            try:
                return self.compile(candidate)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc


def _operation_id(router: APIRouter, name: str) -> str | None:
    """Keep public MCP names on the standard mount. FastAPI namespaces other mounts."""
    return name if router.prefix == PREFIX else None


def _reader(source: Source) -> Callable[[Request], Awaitable[JSONResponse]]:
    async def read(request: Request) -> JSONResponse:
        # Already serialized by the declared TypeAdapter. Re-parsing as input
        # would reject computed fields and serialization-only aliases.
        return JSONResponse(
            await source.read(request), headers={"Cache-Control": "private, no-store"}
        )

    return read


def _events(
    watch: Watch, resolver: IdentityResolver | None
) -> Callable[[Request], Awaitable[StreamingResponse]]:
    async def events(request: Request) -> StreamingResponse:
        async def stream() -> AsyncIterator[str]:
            # Bounded protected streams reconnect through the normal auth boundary,
            # including when the host's credentials are fixed for a request.
            timeout = asyncio.timeout(60 if resolver else None)
            actor = identity_of(request)
            try:
                async with timeout, aclosing(watch(request)) as changes:
                    async for _ in changes:
                        if await request.is_disconnected():
                            break
                        if resolver and await resolver(request) != actor:
                            break
                        yield "data: refresh\n\n"
            except TimeoutError:
                if not timeout.expired():
                    raise

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    return events


def _command(
    op: Operation, source: Source | None
) -> Callable[[Request, Command[BaseModel]], Awaitable[Result]]:
    async def run(request: Request, command: Command[BaseModel]) -> Result:
        keys = command.keys
        if (
            len(set(keys)) != len(keys)
            or (source is None and keys)
            or (source and not keys)
            or (op.info.selection == "single" and len(keys) != 1)
        ):
            raise HTTPException(422, "Invalid record selection")
        if not await op.authorize(request, keys):
            raise HTTPException(403, "Action denied")
        if source:
            visible = {str(r[source.info.key]) for r in await source.read(request)}
            if not visible.issuperset(keys):
                raise HTTPException(409, "Selection changed. Refresh and try again.")
        return await op.invoke(request, keys, command.values)

    def parse_command(value: object) -> BaseModel:
        """Restore JSON semantics for strict DTOs after FastAPI decodes the request."""
        try:
            document = dumps(value, allow_nan=False)
        except TypeError as exc:
            # FastAPI supplies bytes for non-JSON content types.
            raise ValueError("Expected a JSON command") from exc
        return op.body.model_validate_json(document)

    # PlainValidator replaces Python-mode validation so DTO hooks run exactly once.
    # The concrete command remains the input schema for FastAPI and generated clients.
    run.__annotations__["command"] = Annotated[
        op.body, PlainValidator(parse_command, json_schema_input_type=op.body)
    ]
    return run


def _mount_boards(
    router: APIRouter,
    current: Callable[[], Manifest],
    sources: tuple[Source, ...],
    store: LayoutStore | None,
) -> None:
    def resolve_source(model: Model) -> Source:
        return next(s for s in sources if s.model.__name__ == name_of(model))

    def resolve(name: str) -> Board:
        for route in current().app.navigation:
            for node in walk(route.page.layout):
                if isinstance(node, Board) and node.name == name:
                    return node
        raise HTTPException(404, "Unknown board")

    def check(board: Board, state: BoardState) -> None:
        apply_layout(board, state)
        if board.model:
            validate_query(state.query, resolve_source(board.model).info)

    @router.post(QUERY, operation_id=_operation_id(router, "query_board"))
    async def query_rows(
        name: str, body: QueryRequest, request: Request, response: Response
    ) -> QueryResult:
        """Filter, sort and page the source attached to this board."""
        board = await run_in_threadpool(resolve, name)
        if not board.model:
            raise HTTPException(404, "Board has no query source")
        source = resolve_source(board.model)
        return await query_page(source, body, request, response)

    if store is not None:

        @router.get(PREFERENCES, operation_id=_operation_id(router, "read_layout"))
        async def layout(name: str, request: Request, response: Response) -> BoardState:
            """Load this principal’s view or the declared defaults."""
            board = await run_in_threadpool(resolve, name)
            response.headers["Cache-Control"] = "private, no-store"
            state = await store.load(request, board)
            if (state.name, state.edition) != (board.name, board.edition):
                raise HTTPException(503, "Layout storage returned the wrong board or edition.")
            try:
                check(board, state)
            except ValueError:
                # Older preferences can become incompatible with a changed board.
                # Leave them untouched until the user explicitly saves this view.
                return initial_state(board, revision=state.revision)
            return state

        @router.put(
            PREFERENCES,
            operation_id=_operation_id(router, "save_layout"),
            dependencies=[Depends(require(Permission.LAYOUT))],
        )
        async def save_layout(name: str, body: BoardState, request: Request) -> BoardState:
            """Persist validated presentation preferences at the expected revision."""
            board = await run_in_threadpool(resolve, name)
            if not board.editable:
                raise HTTPException(403, "Board is read-only")
            try:
                check(board, body)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            return await store.save(request, body)


async def query_page(
    source: Source, body: QueryRequest, request: Request, response: Response
) -> QueryResult:
    """Run the same scoped query for a saved board or an authoring session."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        validate_query(body.query, source.info)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return await source.page(request, body)
