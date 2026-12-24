"""Opt-in bridge to an application-owned Projection Kit workspace."""

from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing

from fastapi import HTTPException, Request
from projection_kit.contracts.errors import WorkspaceUnavailable
from projection_kit.query.models import View
from projection_kit.workspace.client import LocalRepository
from pydantic import BaseModel

from .bindings import Source, source


def projection_source[T: BaseModel](
    model: type[T],
    repository: Callable[[Request], LocalRepository[T]],
    *,
    view: View,
    key: str = "id",
    live: bool = True,
) -> Source:
    """Expose exactly one explicit, bounded view. The application owns tenant routing.

    Read committed values only. Subscription loss rejects a read instead of silently
    mixing an offline snapshot with active commands. No client is created per request.
    """

    async def read(request: Request) -> list[T]:
        try:
            return [row.value for row in await repository(request).read(view, require_ready=True)]
        except WorkspaceUnavailable as exc:
            raise HTTPException(503, "Workspace is catching up. Try again.") from exc

    async def watch(request: Request) -> AsyncGenerator[None]:
        try:
            async with aclosing(repository(request).watch(view)) as pages:
                async for _ in pages:
                    yield None
        except WorkspaceUnavailable:
            # Refresh removes unavailable data. EventSource reconnects on stream close.
            yield None

    return source(model, read, key=key, watch=watch if live else None)
