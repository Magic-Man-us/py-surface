"""Drive native Pydantic AI tool calls over HTTP against an installed builder."""

import asyncio
import json
import os
import socket
import tempfile
import tomllib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from unittest import IsolatedAsyncioTestCase, SkipTest, TestCase
from unittest.mock import patch

try:
    import httpx2
    from pydantic_ai.models.function import AgentInfo, FunctionModel
except ModuleNotFoundError as exc:
    if exc.name not in {"httpx2", "pydantic_ai"}:
        raise
    raise SkipTest("Install pysurface[agents] to run agent integration tests") from exc

from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)

from pysurface.agents import build_agent, endpoint


class PluginContract(TestCase):
    def test_connection_requires_a_local_builder(self) -> None:
        """Malformed manifests must fail before creating a transport."""
        with tempfile.TemporaryDirectory() as tmp, patch("pysurface.agents._PLUGIN", Path(tmp)):
            for entry in [
                {},
                {"type": "stdio", "url": "http://127.0.0.1:8000/mcp/"},
                {"type": "streamable-http", "url": "http://127.0.0.1:0/mcp/"},
                {"type": "streamable-http", "url": "http://127.0.0.1:8000/builder"},
                {"type": "streamable-http", "url": "https://example.org/mcp/"},
            ]:
                with self.subTest(entry=entry):
                    config = {"mcpServers": {"pysurface": entry}}
                    (Path(tmp) / "mcp.json").write_text(json.dumps(config), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        endpoint()

    def test_local_marketplace_and_skills(self) -> None:
        """Check project-local discovery without installing anything globally."""
        root = Path(__file__).resolve().parents[1]
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        catalog = json.loads((root / ".agents/plugins/marketplace.json").read_bytes())
        (entry,) = catalog["plugins"]
        plugin = root / entry["source"]["path"]
        manifest = json.loads((plugin / "plugin.json").read_bytes())
        self.assertEqual(entry["name"], manifest["name"])
        self.assertEqual(plugin.name, "pysurface")
        self.assertEqual(project["name"], manifest["name"])
        self.assertEqual(manifest["version"], project["version"])
        self.assertEqual(
            manifest["extensions"]["com.openai"]["interface"]["displayName"], "PySurface"
        )
        (server,) = json.loads((plugin / "mcp.json").read_bytes())["mcpServers"]
        self.assertEqual(server, manifest["name"])
        for role, action in (("author", "author"), ("reviewer", "review")):
            profile = root / ".codex/agents" / f"{plugin.name}-{role}.toml"
            agent = tomllib.loads(profile.read_text(encoding="utf-8"))
            self.assertEqual(agent["name"], f"{plugin.name}_{role}")
            self.assertIn(f"{plugin.name}@{catalog['name']}", agent["plugins"])
            skill = f"{action}-{plugin.name}"
            text = (plugin / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn(f"name: {skill}", text.split("---", 2)[1].splitlines())
            self.assertIn(skill, agent["developer_instructions"])


class Integration(IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def builder(
        self, mode: Literal["--mcp", "--mcp-drafts"]
    ) -> AsyncIterator[tuple[httpx2.AsyncClient, Path]]:
        """Start one CLI process for this test and close it even after a failure."""
        self.assertTrue(endpoint().endswith("/mcp/"))
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()
            origin = f"http://127.0.0.1:{port}"
            file = Path(tmp) / "review.json"
            command = [
                os.environ.get("PYSURFACE_CLI", "pysurface"),
                "builder",
                str(file),
                "--port",
                str(port),
                mode,
            ]
            server = await asyncio.create_subprocess_exec(
                *command, cwd=tmp, stdout=asyncio.subprocess.DEVNULL
            )
            try:
                async with httpx2.AsyncClient(base_url=origin, trust_env=False) as http:
                    for _ in range(200):
                        if server.returncode is not None:
                            self.fail("The builder exited before it was ready")
                        try:
                            if (await http.get("/api/builder")).is_success:
                                break
                        except httpx2.ConnectError:
                            pass
                        await asyncio.sleep(0.1)
                    else:
                        self.fail("The builder did not become ready")
                    with patch("pysurface.agents.endpoint", return_value=origin + "/mcp/"):
                        yield http, file
            finally:
                if server.returncode is None:
                    server.terminate()
                try:
                    await asyncio.wait_for(server.wait(), timeout=5)
                except TimeoutError:
                    server.kill()
                    await server.wait()

    async def test_review_only(self) -> None:
        """The reviewer must work with the production two-tool surface."""
        async with self.builder("--mcp") as (http, file):
            original = file.read_bytes()
            saved = (await http.get("/api/builder")).json()["manifest"]

            async def review(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
                self.assertEqual(
                    {t.name for t in info.function_tools},
                    {"describe_pysurface", "validate_pysurface"},
                )
                if len(messages) == 1:
                    return ModelResponse(parts=[ToolCallPart("describe_pysurface", {})])
                part = messages[-1].parts[-1]
                assert isinstance(part, ToolReturnPart)
                self.assertEqual(part.content, saved)
                if part.tool_name == "describe_pysurface":
                    return ModelResponse(parts=[ToolCallPart("validate_pysurface", saved["app"])])
                self.assertEqual(part.tool_name, "validate_pysurface")
                return ModelResponse(parts=[TextPart("Verified")])

            result = await build_agent("reviewer", FunctionModel(review)).run(
                "Review the saved site."
            )
            self.assertEqual(result.output, "Verified")
            self.assertEqual(file.read_bytes(), original)
            self.assertEqual((await http.get("/api/builder/drafts")).json(), [])

    async def test_review_and_propose(self) -> None:
        """Exercise both roles with a deterministic model and an actual disposable project."""
        async with self.builder("--mcp-drafts") as (http, file):
            await self.exercise_roles(http, file)

    async def exercise_roles(self, http: httpx2.AsyncClient, file: Path) -> None:
        original = file.read_bytes()
        saved = (await http.get("/api/builder")).json()
        read = {"inspect_project", "validate_pysurface", "describe_pysurface"}
        candidate = saved["manifest"]["app"] | {"title": "Revised"}
        candidate["navigation"][0]["page"]["layout"]["children"] = [
            {"kind": "text", "variant": "markdown", "value": "**Review**"}
        ]
        receipt: dict[str, object] = {}
        for role in ("reviewer", "author"):
            author = role == "author"

            async def respond(
                messages: list[ModelMessage], info: AgentInfo, *, can_stage: bool = author
            ) -> ModelResponse:
                names = {t.name for t in info.function_tools}
                self.assertEqual(names, read | {"propose_pysurface"} if can_stage else read)
                self.assertIn("inspect_project", info.instructions or "")
                part = messages[-1].parts[-1]
                if len(messages) == 1:
                    return ModelResponse(parts=[ToolCallPart("inspect_project", {})])
                assert isinstance(part, ToolReturnPart), str(part)[:600]
                value: object = part.content
                assert isinstance(value, dict), str(value)[:200]
                if part.tool_name == "inspect_project":
                    self.assertEqual(value["revision"], saved["revision"])
                    return ModelResponse(parts=[ToolCallPart("validate_pysurface", candidate)])
                if part.tool_name == "validate_pysurface":
                    self.assertEqual(value["app"]["title"], "Revised")
                    if can_stage:
                        return ModelResponse(
                            parts=[
                                ToolCallPart(
                                    "propose_pysurface",
                                    {
                                        "definition": value["app"],
                                        "revision": saved["revision"],
                                        "route": "/",
                                    },
                                )
                            ]
                        )
                else:
                    self.assertEqual(part.tool_name, "propose_pysurface")
                    receipt.update(value)
                return ModelResponse(parts=[TextPart("Checked")])

            agent = build_agent("author" if author else "reviewer", FunctionModel(respond))
            result = await agent.run("Check this edit." if not author else "Stage this edit.")
            self.assertEqual(result.output, "Checked")
            rows = (await http.get("/api/builder/drafts")).json()
            self.assertEqual(rows, [receipt] if author else [])
            self.assertEqual(original, file.read_bytes())
        review = await http.post(
            f"/api/builder/drafts/{receipt['id']}?sequence={receipt['sequence']}"
        )
        self.assertEqual(review.json()["manifest"]["app"]["title"], "Revised")
