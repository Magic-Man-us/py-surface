"""One streaming-compatible ASGI boundary for request summaries."""

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from time import perf_counter_ns
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .identity import SCOPE_HEADER, IdentityResolver, authenticate, identity_of

logger = logging.getLogger("pysurface.http")


@dataclass(frozen=True, slots=True)
class RequestEvent:
    """HTTP completion metadata. Duration includes the full stream lifetime."""

    request_id: str
    method: str
    route: str
    status: int
    elapsed_us: int
    bytes_sent: int
    completed: bool


type Observer = Callable[[RequestEvent], None]


def log_request(event: RequestEvent) -> None:
    """Write structured extras to the host's logger without configuring handlers."""
    logger.info("pysurface.request", extra={"pysurface": asdict(event)})


class RequestMiddleware:
    """Attach a request ID and emit one summary. Supply a nonblocking observer for metrics."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        observe: Observer = log_request,
        identity: IdentityResolver | None = None,
    ) -> None:
        self.app = app
        self.observe = observe
        self.identity = identity

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = perf_counter_ns()
        request_id = uuid4().hex
        scope.setdefault("state", {})["pysurface_request_id"] = request_id
        request = Request(scope)
        status = 500
        size = 0
        complete = False

        async def forward(message: Message) -> None:
            nonlocal status, size, complete
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                if self.identity is not None:
                    headers["Cache-Control"] = "private, no-store"
                    if actor := identity_of(request):
                        headers[SCOPE_HEADER] = actor.scope
            await send(message)
            if message["type"] == "http.response.body":
                size += len(message.get("body", b""))
                complete = not message.get("more_body", False)

        try:
            try:
                await authenticate(request, self.identity)
            except HTTPException as exc:
                error = JSONResponse(
                    {"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers
                )
                await error(scope, receive, forward)
            else:
                await self.app(scope, receive, forward)
        finally:
            route = scope.get("route")
            event = RequestEvent(
                request_id,
                scope["method"],
                route.path if isinstance(route, Route) else "<other>",
                status,
                (perf_counter_ns() - start) // 1000,
                size,
                complete,
            )
            try:
                self.observe(event)
            except Exception:  # noqa: BLE001 - observer failures must not affect a completed response
                logger.warning("PySurface request observer failed")
