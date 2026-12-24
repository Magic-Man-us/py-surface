"""Exercise MCP discovery and validation against an actual, changing builder project."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from unittest import IsolatedAsyncioTestCase

import pytest
from fastapi import FastAPI, Request

import pysurface as ps

if TYPE_CHECKING:
    from httpx2 import AsyncClient
    from mcp import ClientSession


@asynccontextmanager
async def connect(
    app: FastAPI, *, headers: dict[str, str] | None = None
) -> AsyncIterator[tuple["AsyncClient", "ClientSession"]]:
    """Exercise HTTP and MCP through the same ASGI lifespan and identity."""
    from httpx2 import ASGITransport, AsyncClient
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers=headers
        ) as http,
        streamable_http_client("http://test/mcp/", http_client=http) as (read, write),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        yield http, client


class DesignTools(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        pytest.importorskip("fastmcp")

    async def test_runtime_and_mcp_share_one_compiled_snapshot(self) -> None:
        class Card(ps.Contract):
            label: str

        node = ps.Extension(name="Card", props={"label": "Original"})
        site = ps.Definition(
            title="Site", navigation=(ps.Route(path="/", page=ps.Page(title="Page", layout=node)),)
        )
        service = ps.Service(extensions=(ps.ExtensionSpec("Card", Card),))
        app = ps.create_api(service, site, mcp=True)
        # Frozen Pydantic models can still contain mutable JSON properties.
        node.props["label"] = "Changed after mounting"
        async with connect(app) as (http, client):
            manifest = (await http.get("/api/pysurface")).json()
            assert (
                manifest["app"]["navigation"][0]["page"]["layout"]["props"]["label"] == "Original"
            )
            description = await client.call_tool("describe_pysurface", {})
            assert description.structured_content == manifest

    async def test_streamable_editor_tracks_disk_and_never_publishes(self) -> None:
        with TemporaryDirectory() as root:
            path = Path(root) / "site.json"
            (Path(root) / "index.html").touch()
            path.write_text(ps.Definition.empty("Original").model_dump_json())
            app = ps.builder_app(path, directory=Path(root), mcp=True)
            async with connect(app) as (http, client):
                names = {tool.name for tool in (await client.list_tools()).tools}
                assert names == {"describe_pysurface", "validate_pysurface"}
                initial = await client.call_tool("describe_pysurface", {})
                assert initial.structured_content == (await http.get("/api/pysurface")).json()
                assert initial.structured_content
                candidate = initial.structured_content["app"] | {"title": "Unpublished"}
                original = path.read_bytes()
                invalid = await client.call_tool(
                    "validate_pysurface", candidate | {"navigation": []}
                )
                assert invalid.is_error
                valid = await client.call_tool("validate_pysurface", candidate)
                assert not valid.is_error and valid.structured_content
                assert valid.structured_content["app"]["title"] == "Unpublished"
                assert path.read_bytes() == original
                path.write_text(ps.Definition.empty("Saved elsewhere").model_dump_json())
                latest = await client.call_tool("describe_pysurface", {})
                assert (
                    latest.structured_content
                    and latest.structured_content["app"]["title"] == "Saved elsewhere"
                )
                path.write_text("{")
                assert (await client.call_tool("describe_pysurface", {})).is_error
                assert path.read_text() == "{"

    async def test_create_only_proposals_use_the_authenticated_partition(self) -> None:

        async def actor(request: Request) -> ps.Identity:
            grants = {ps.Permission.READ, ps.Permission.MCP}
            subject = request.headers["subject"]
            if subject != "reader":
                grants.add(ps.Permission.EDIT)
            return ps.Identity(
                tenant="tenant",
                workspace="workspace",
                subject=subject,
                permissions=frozenset(grants),
            )

        with TemporaryDirectory() as root:
            path = Path(root) / "site.json"
            (Path(root) / "index.html").touch()
            app = ps.builder_app(
                path, directory=Path(root), service=ps.Service(identity=actor), mcp_drafts=True
            )
            original = path.read_bytes()
            async with connect(app, headers={"subject": "alice"}) as (http, client):
                tools = (await client.list_tools()).tools
                assert {tool.name for tool in tools} == {
                    "describe_pysurface",
                    "validate_pysurface",
                    "inspect_project",
                    "propose_pysurface",
                }
                snapshot = (await client.call_tool("inspect_project", {})).structured_content
                assert snapshot == (await http.get("/api/builder")).json() and snapshot
                base = snapshot["manifest"]["app"]
                proposal = {
                    "definition": base | {"title": "Edited"},
                    "revision": snapshot["revision"],
                }
                for invalid in (
                    {"revision": "a" * 64},
                    {"route": "/missing"},
                    {"definition": base},
                    {"definition": base | {"navigation": []}},
                    {"revision": "wrong"},
                ):
                    result = await client.call_tool("propose_pysurface", proposal | invalid)
                    assert result.is_error
                drafts = "/api/builder/drafts"
                assert (await http.get(drafts)).json() == []
                result = await client.call_tool("propose_pysurface", proposal)
                assert not result.is_error, result
                receipt = result.structured_content
                assert receipt and receipt["sequence"] == 1
                assert (await http.get(drafts)).json() == [receipt]
                assert (await http.get(drafts, headers={"subject": "bob"})).json() == []
                assert (await http.post("/mcp/", headers={"subject": "reader"})).status_code == 403
                review = await http.post(f"{drafts}/{receipt['id']}?sequence=1")
                assert review.json()["manifest"]["app"] == proposal["definition"]
                assert path.read_bytes() == original
