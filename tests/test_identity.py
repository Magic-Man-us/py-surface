"""End-to-end identity coverage through the host, embedded router and MCP mount."""

import json
from collections.abc import AsyncGenerator
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from starlette.authentication import AuthCredentials, AuthenticationBackend, BaseUser, SimpleUser
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.requests import HTTPConnection

import pysurface as ps
from pysurface.cli import main
from pysurface.identity import SCOPE_HEADER, SCOPE_PARAM, Permission


class Account(ps.Contract):
    id: str


async def accounts(request: Request) -> list[Account]:
    actor = ps.identity_of(request)
    assert actor is not None and ps.storage_scope(request) == actor.storage_scope
    return [Account(id=actor.subject)]


def client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


class TestIdentity(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.reader = ps.Identity(
            subject="person",
            tenant="tenant",
            workspace="workspace",
            permissions=frozenset({Permission.READ}),
        )
        self.actor: ps.Identity | None = self.reader
        self.calls = 0
        self.command_allowed = False
        self.issued = 0
        self.closes = 0
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "index.html").touch()
        self.layouts = ps.SQLiteLayouts(self.root / "layouts.db")
        self.service = ps.Service(
            identity=self.resolve,
            layouts=self.layouts,
            sources=(ps.source(Account, accounts, watch=self.watch),),
            operations=(ps.operation("submit", ps.Empty, self.execute, authorize=self.allow),),
        )
        board = ps.Board(
            name="desk",
            model=Account,
            widgets=(ps.Tile(key="rows", title="Rows", content=ps.Table(model=Account)),),
        )
        self.app = ps.Definition(
            title="Site",
            navigation=(ps.Route(path="/", page=ps.Page(title="Home", layout=board)),),
        )

    async def resolve(self, request: Request) -> ps.Identity | None:
        self.calls += 1
        return self.actor

    async def allow(self, request: Request, keys: tuple[str, ...]) -> bool:
        assert ps.identity_of(request) == self.actor
        return self.command_allowed

    async def execute(self, request: Request, keys: tuple[str, ...], values: ps.Empty) -> ps.Result:
        assert ps.identity_of(request) == self.actor
        self.issued += 1
        return ps.Result()

    async def watch(self, request: Request) -> AsyncGenerator[None]:
        try:
            yield
            self.actor = None
            yield
        finally:
            self.closes += 1

    def grant(self, *permissions: Permission) -> None:
        self.actor = replace(self.reader, permissions=frozenset({Permission.READ, *permissions}))

    async def test_host_gate(self) -> None:
        events: list[ps.RequestEvent] = []
        host = ps.builder_app(
            self.root / "app.json", service=self.service, directory=self.root, observe=events.append
        )
        async with client(host) as http:
            self.actor = None
            for path in (
                "/",
                "/builder",
                "/api/builder",
                "/docs",
                "/openapi.json",
                "/api/pysurface",
                "/api/pysurface/data/Account",
                "/api/pysurface/events/Account",
            ):
                response = await http.get(path)
                assert response.status_code == 401
                assert response.headers["x-request-id"] == events[-1].request_id
                assert events[-1].completed and events[-1].status == 401
            self.actor = replace(self.reader, permissions=frozenset())
            assert (await http.get("/api/pysurface")).status_code == 403
            self.actor = self.reader
            session = await http.get("/api/pysurface/session")
            assert session.json() == {"scope": self.reader.scope, "authenticated": True}
            assert session.headers[SCOPE_HEADER] == self.reader.scope
            assert session.headers["cache-control"] == "private, no-store"
            for path in ("/builder", "/api/builder"):
                assert (await http.get(path)).status_code == 403
            self.grant(Permission.EDIT)
            for path in ("/builder", "/api/builder"):
                assert (await http.get(path)).status_code == 200

    async def test_editor_drafts_follow_verified_actor(self) -> None:
        host = ps.builder_app(self.root / "app.json", service=self.service, directory=self.root)
        drafts = "/api/builder/drafts"
        address = f"{drafts}/{uuid4()}"
        async with client(host) as http:
            assert (await http.get(drafts)).status_code == 403
            self.grant(Permission.EDIT)
            original = self.actor
            assert original is not None
            snapshot = (await http.get("/api/builder")).json()
            document = snapshot["manifest"]["app"]
            draft = {
                "revision": snapshot["revision"],
                "base": document,
                "definition": document,
                "route": "/",
            }
            saved = await http.put(address, params={"sequence": 0}, json=draft)
            assert saved.status_code == 200
            for actor in (
                replace(original, subject="new"),
                replace(original, tenant="new"),
                replace(original, workspace="new"),
            ):
                self.actor = actor
                assert (await http.get(drafts)).json() == []
                for method in ("GET", "DELETE", "POST"):
                    assert (
                        await http.request(method, address, params={"sequence": 1})
                    ).status_code == 409
            self.actor = replace(original, session_revision="relogin")
            assert (await http.get(drafts)).json() == [saved.json()]

    async def test_stale_scope_precedes_mutation_and_policy(self) -> None:
        host = ps.create_api(self.service, self.app)
        async with client(host) as http:
            url = "/api/pysurface/actions/submit"
            body: dict[str, dict[str, str]] = {"values": {}}
            assert (await http.post(url, json=body)).status_code == 403
            self.grant(Permission.COMMAND)
            assert (await http.post(url, json=body)).status_code == 403
            self.command_allowed = True
            stale = await http.post(url, json=body, headers={SCOPE_HEADER: self.reader.scope})
            assert stale.status_code == 409 and self.issued == 0
            assert self.actor is not None
            assert stale.headers[SCOPE_HEADER] == self.actor.scope
            assert self.actor.storage_scope == self.reader.storage_scope
            assert (
                await http.post(url, json=body, headers={SCOPE_HEADER: self.actor.scope})
            ).status_code == 200
            assert self.calls == 4 and self.issued == 1

    async def test_identity_partitions_preferences(self) -> None:
        host = ps.create_api(self.service, self.app)
        async with client(host) as http:
            url = "/api/pysurface/boards/desk/layout"
            view = (await http.get(url)).json()
            view["layout"][0]["span"] = 8
            assert (await http.put(url, json=view)).status_code == 403
            self.grant(Permission.LAYOUT)
            assert (await http.put(url, json=view)).status_code == 200
            for other in (
                replace(self.reader, workspace="different"),
                replace(self.reader, tenant="different"),
                replace(self.reader, subject="different"),
            ):
                self.actor = other
                assert (await http.get(url)).json()["revision"] == 0
            self.actor = replace(self.reader, session_revision="2")
            assert self.actor.scope != self.reader.scope
            assert (await http.get(url)).json()["layout"][0]["span"] == 8

    async def test_embedded_router_and_stream_recheck(self) -> None:
        host = FastAPI()
        host.include_router(self.service.router(self.app, prefix="/custom"))
        async with client(host) as http:
            self.actor = None
            assert (await http.get("/custom")).status_code == 401
            self.actor = self.reader
            assert (await http.get("/custom/data/Account")).json() == [{"id": "person"}]
            assert (await http.post("/custom/boards/desk/query", json={"query": {}})).json()[
                "rows"
            ] == [{"id": "person"}]
            url = "/custom/events/Account"
            assert (await http.get(url, params={SCOPE_PARAM: "old"})).status_code == 409
            stream = await http.get(url, params={SCOPE_PARAM: self.reader.scope})
            assert stream.text == "data: refresh\n\n"
            assert self.closes == 1

    async def test_unavailable_provider(self) -> None:
        async def offline(request: Request) -> ps.Identity:
            raise RuntimeError("provider offline")

        async with client(ps.create_api(replace(self.service, identity=offline), self.app)) as http:
            reply = await http.get("/api/pysurface")
            assert reply.status_code == 503
            assert "provider offline" not in reply.text

    async def test_starlette_authentication(self) -> None:
        class Backend(AuthenticationBackend):
            async def authenticate(self, conn: HTTPConnection) -> tuple[AuthCredentials, BaseUser]:
                return AuthCredentials([Permission.READ]), SimpleUser("starlette")

        service = replace(
            self.service, identity=ps.StarletteIdentity(tenant="tenant", workspace="workspace")
        )
        async with client(ps.create_api(service, self.app)) as http:
            assert (await http.get("/api/pysurface")).status_code == 401
        app = ps.create_api(service, self.app)
        app.add_middleware(AuthenticationMiddleware, backend=Backend())
        async with client(app) as http:
            assert (await http.get("/api/pysurface/data/Account")).json() == [{"id": "starlette"}]

    async def test_authenticated_mcp(self) -> None:
        pytest.importorskip("fastmcp")
        app = ps.create_api(self.service, self.app, mcp=True)
        async with app.router.lifespan_context(app), client(app) as http:
            body = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "describe_pysurface", "arguments": {}},
            }
            headers = {"Accept": "application/json, text/event-stream"}
            self.actor = None
            assert (await http.post("/mcp/", json=body, headers=headers)).status_code == 401
            self.actor = self.reader
            assert (await http.post("/mcp/", json=body, headers=headers)).status_code == 403
            self.grant(Permission.MCP)
            assert self.actor is not None
            headers[SCOPE_HEADER] = self.actor.scope
            reply = await http.post("/mcp/", json=body, headers=headers)
            assert reply.status_code == 200
            result = json.loads(
                next(line[6:] for line in reply.text.splitlines() if line.startswith("data: "))
            )["result"]
            assert result["structuredContent"]["app"]["title"] == "Site"
            assert self.calls == 3


def test_invalid_identity_and_cli_guard() -> None:
    with pytest.raises(ValueError):
        ps.Identity(subject=" ", tenant="tenant", workspace="workspace")
    with (
        patch("sys.argv", ["pysurface", "serve", "file.json", "--require-identity"]),
        pytest.raises(SystemExit),
    ):
        main()
