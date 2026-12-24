"""Round trip through a loopback publisher, real workspace SQLite and browser API."""

import asyncio
import secrets
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request

import pysurface

pytest.importorskip("projection_kit")

from projection_kit import Observation, Row, Scope, open_projection
from projection_kit.query.models import View
from projection_kit.transport.api import create_multiplex_app
from projection_kit.transport.channels import channel
from projection_kit.workspace.client import ProjectionClient

from pysurface.projection import projection_source


class Ticket(pysurface.Contract):
    id: str
    title: str


class Selection(pysurface.Contract):
    pass


async def identity(request: Request) -> str:
    return "local"


async def grant(reader: str, selection: Selection) -> Scope:
    return Scope(reader=reader, policy_version="1", topics=frozenset({"test"}))


def change(version: int, title: str) -> Observation[Ticket]:
    ticket = Ticket(id="T1", title=title)
    return Observation[Ticket](
        key=ticket.id,
        revision=version,
        row=Row[Ticket](key=ticket.id, topics=frozenset({"test"}), value=ticket),
    )


@asynccontextmanager
async def serve(app: FastAPI) -> AsyncIterator[str]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        runner = uvicorn.Server(uvicorn.Config(app, log_level="error", timeout_graceful_shutdown=2))
        serving = asyncio.create_task(runner.serve(sockets=[sock]))
        try:
            while not runner.started:
                if serving.done():
                    await serving
                    raise RuntimeError("Local server exited before startup")
                await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            runner.should_exit = True
            await serving


class Integration(IsolatedAsyncioTestCase):
    async def test_real_replica(self) -> None:
        with TemporaryDirectory() as directory:
            async with asyncio.timeout(20), open_projection(Ticket) as writer:
                await writer.commit([change(1, "Before")])
                publisher = create_multiplex_app(
                    [channel("tickets", writer, Selection, grant)],
                    identify=identity,
                    signing_key=secrets.token_bytes(32),
                )
                async with serve(publisher) as host:
                    workspace = ProjectionClient(
                        host + "/v1/sync",
                        directory=Path(directory),
                        identity="test-app",
                        http_factory=lambda: httpx.AsyncClient(trust_env=False),
                    )
                    repo = workspace.subscribe("tickets", Ticket, Selection())
                    service = pysurface.Service(
                        sources=(
                            projection_source(Ticket, lambda request: repo, view=View(limit=25)),
                        )
                    )
                    api = FastAPI()
                    api.include_router(
                        service.router(
                            pysurface.Definition(
                                title="Live",
                                navigation=(
                                    pysurface.Route(
                                        path="/",
                                        page=pysurface.Page(
                                            title="Tickets",
                                            layout=pysurface.Table(model=Ticket),
                                        ),
                                    ),
                                ),
                            )
                        )
                    )
                    async with workspace:
                        await workspace.wait_until_ready()
                        async with (
                            serve(api) as address,
                            httpx.AsyncClient(
                                base_url=address + "/api/pysurface/", trust_env=False
                            ) as browser,
                        ):
                            assert (await browser.get("data/Ticket")).json() == [
                                {"id": "T1", "title": "Before"}
                            ]
                            async with browser.stream("GET", "events/Ticket") as response:
                                lines = response.aiter_lines()
                                assert await anext(lines) == "data: refresh"
                                assert await anext(lines) == ""
                                await writer.commit([change(2, "After")])
                                assert await anext(lines) == "data: refresh"
                                assert (await browser.get("data/Ticket")).json() == [
                                    {"id": "T1", "title": "After"}
                                ]
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=api), base_url="http://test"
                    ) as disconnected:
                        assert (
                            await disconnected.get("/api/pysurface/data/Ticket")
                        ).status_code == 503
