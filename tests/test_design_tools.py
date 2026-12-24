"""Exercise MCP discovery and validation against an actual, changing builder project."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

import pytest

import pysurface as ps


class DesignTools(IsolatedAsyncioTestCase):
    async def test_streamable_editor_tracks_disk_and_never_publishes(self) -> None:
        pytest.importorskip("fastmcp")
        from httpx2 import ASGITransport, AsyncClient
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        with TemporaryDirectory() as root:
            path = Path(root) / "site.json"
            (Path(root) / "index.html").touch()
            path.write_text(ps.Definition.empty("Original").model_dump_json())
            app = ps.builder_app(path, directory=Path(root), mcp=True)
            async with (
                app.router.lifespan_context(app),
                AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
                streamable_http_client("http://test/mcp/", http_client=http) as (read, write),
                ClientSession(read, write) as client,
            ):
                await client.initialize()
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
        pytest.importorskip("fastmcp")
        from fastapi import Request
        from httpx2 import ASGITransport, AsyncClient
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        from pysurface.identity import Permission

        async def actor(request: Request) -> ps.Identity:
            grants = {Permission.READ, Permission.MCP}
            subject = request.headers["subject"]
            if subject != "reader":
                grants.add(Permission.EDIT)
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
            async with (
                app.router.lifespan_context(app),
                AsyncClient(
                    transport=ASGITransport(app=app),
                    base_url="http://test",
                    headers={"subject": "alice"},
                ) as http,
                streamable_http_client("http://test/mcp/", http_client=http) as (read, write),
                ClientSession(read, write) as client,
            ):
                await client.initialize()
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
