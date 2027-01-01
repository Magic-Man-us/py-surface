"""Compose the serving host and a separate local editing mode."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import PREFIX, Service
from .authoring import authoring_router, read_snapshot
from .components import Definition
from .identity import Permission, require
from .project import Project
from .schema import Manifest
from .telemetry import Observer, RequestMiddleware, log_request


def create_api(
    service: Service,
    definition: Definition | Path,
    *,
    mcp: bool = False,
    observe: Observer = log_request,
) -> FastAPI:
    """Load a checked definition once and mount only the runtime API."""
    site = service.compile(definition.read_bytes() if isinstance(definition, Path) else definition)
    return _host(service, site, mcp, observe)


def _host(
    service: Service,
    site: Manifest,
    mcp: bool,
    observe: Observer,
    project: Project | None = None,
    *,
    mcp_drafts: bool = False,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if mcp:
            async with tools.lifespan(app):
                yield
        else:
            yield

    app = FastAPI(title=site.app.title, lifespan=lifespan)
    app.add_middleware(RequestMiddleware, observe=observe, identity=service.identity)
    current = (lambda: read_snapshot(project).manifest) if project else None
    design = APIRouter(prefix=PREFIX) if mcp else None
    app.include_router(service._router(site, read_manifest=current, design=design))
    if project:
        app.include_router(
            authoring_router(project), dependencies=[Depends(require(Permission.EDIT))]
        )
    if design is not None:
        from .mcp import design_tools, guarded_mount

        # The internal client gets only selected handlers, never caller credentials.
        internal = FastAPI(title=site.app.title)
        internal.add_middleware(RequestMiddleware, observe=observe)
        internal.include_router(design)
        tools = design_tools(internal, project=project if mcp_drafts else None).http_app(
            path="/", stateless_http=True
        )
        app.mount("/mcp", guarded_mount(tools, drafts=mcp_drafts))
    return app


def _bundle(directory: Path | None) -> Path:
    bundle = directory or Path(__file__).with_name("static")
    if not (bundle / "index.html").is_file():
        raise FileNotFoundError(
            "Build the renderer with npm --prefix react run build, or pass directory= containing its output."
        )
    return bundle


def web_app(
    service: Service,
    definition: Definition | Path,
    *,
    directory: Path | None = None,
    mcp: bool = False,
    observe: Observer = log_request,
) -> FastAPI:
    """Serve a snapshot of the deployment file without editor routes."""
    bundle = _bundle(directory)
    app = create_api(service, definition, mcp=mcp, observe=observe)
    app.mount("/", StaticFiles(directory=bundle, html=True))
    return app


def builder_app(
    path: Path,
    *,
    service: Service | None = None,
    mcp_drafts: bool = False,
    directory: Path | None = None,
    mcp: bool = False,
    observe: Observer = log_request,
) -> FastAPI:
    """Open one local project. Use only on loopback. The editor can replace this file."""
    bundle = _bundle(directory)
    service = service or Service()
    if mcp or mcp_drafts:
        # Check the optional imports before creating a new project on disk.
        try:
            from . import mcp as _design  # noqa: F401
        except ModuleNotFoundError as exc:
            raise ImportError(f"Missing {exc.name}. Install 'py-surface[mcp]'.") from exc
    project = Project(path.resolve(), service)
    initial = project.initialize()
    app = _host(
        service, initial.manifest, mcp or mcp_drafts, observe, project, mcp_drafts=mcp_drafts
    )

    @app.get("/builder", include_in_schema=False, dependencies=[Depends(require(Permission.EDIT))])
    def editor() -> FileResponse:
        return FileResponse(bundle / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/", StaticFiles(directory=bundle, html=True))
    return app
