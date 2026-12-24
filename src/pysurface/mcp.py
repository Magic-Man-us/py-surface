"""Optional design tools derived directly from the FastAPI OpenAPI document."""

from contextvars import ContextVar
from re import escape

import httpx2
from fastapi import FastAPI, Request
from fastmcp import FastMCP
from fastmcp.server.providers.openapi import MCPType, RouteMap
from starlette.types import ASGIApp, Receive, Scope, Send

from .api import PREFIX, VALIDATE
from .authoring import EDITOR, PROPOSALS, proposal_router
from .identity import Permission, require, storage_scope
from .project import Project

# No default. Calls outside the authorized HTTP request cannot acquire a partition.
_partition: ContextVar[str] = ContextVar("pysurface.partition")


def _authorized_partition() -> str:
    return _partition.get()


async def _isolate(request: httpx2.Request) -> None:
    """Keep HTTP framing only. FastMCP copies incoming headers into its internal client."""
    for header in tuple(request.headers):
        if header not in {"host", "content-type", "content-length", "transfer-encoding"}:
            del request.headers[header]


def design_tools(app: FastAPI, *, prefix: str = PREFIX, project: Project | None = None) -> FastMCP:
    """Expose design operations. Supply a project only on a dedicated, guarded internal app."""
    extra: list[RouteMap] = []
    if project is not None:
        app.include_router(proposal_router(project))
        app.dependency_overrides[storage_scope] = _authorized_partition
        extra = [
            RouteMap(methods=["GET"], pattern=f"^{EDITOR}$", mcp_type=MCPType.TOOL),
            RouteMap(methods=["POST"], pattern=f"^{EDITOR}{PROPOSALS}$", mcp_type=MCPType.TOOL),
        ]
    return FastMCP.from_fastapi(
        app,
        name=app.title,
        httpx_client_kwargs={"event_hooks": {"request": [_isolate]}},
        route_maps=[
            RouteMap(methods=["GET"], pattern=f"^{escape(prefix)}$", mcp_type=MCPType.TOOL),
            RouteMap(
                methods=["POST"], pattern=f"^{escape(prefix + VALIDATE)}$", mcp_type=MCPType.TOOL
            ),
            *extra,
            RouteMap(mcp_type=MCPType.EXCLUDE),
        ],
    )


def guarded_mount(tools: ASGIApp, *, drafts: bool = False) -> ASGIApp:
    """Authorize every MCP request before forwarding it to the stateless transport."""
    check = require(Permission.MCP)
    edit = require(Permission.EDIT)

    async def dispatch(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await tools(scope, receive, send)
        request = Request(scope)
        await check(request)
        if not drafts:
            return await tools(scope, receive, send)
        await edit(request)
        token = _partition.set(storage_scope(request))
        try:
            await tools(scope, receive, send)
        finally:
            _partition.reset(token)

    return dispatch
