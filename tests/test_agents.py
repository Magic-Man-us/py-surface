"""Drive native Pydantic AI tool calls over HTTP against a temporary builder."""

import asyncio
import json
import socket
import tempfile
import tomllib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.resources import files
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, SkipTest, TestCase
from unittest.mock import patch

import uvicorn
from fastapi import Request

try:
    import httpx2
    from pydantic_ai import Agent
    from pydantic_ai.models.function import AgentInfo, FunctionModel
except ModuleNotFoundError as exc:
    if exc.name not in {"httpx2", "pydantic_ai"}:
        raise
    raise SkipTest("Install py-surface[agents] to run agent integration tests") from exc

from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)

from pysurface import Identity, Permission, Service, builder_app
from pysurface.agents import PySurface, build_agent, build_toolset, endpoint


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

    def test_port_override_is_local_and_per_agent(self) -> None:
        original = endpoint()
        self.assertEqual(endpoint(port=8765), "http://127.0.0.1:8765/mcp/")
        for invalid in (0, -1, 65536, True):
            with self.subTest(port=invalid), self.assertRaises(ValueError):
                endpoint(port=invalid)
        self.assertEqual(endpoint(), original)

    def test_mismatched_profile_fails_before_connecting(self) -> None:
        from pysurface import agents

        with tempfile.TemporaryDirectory() as folder:
            profiles = Path(folder) / ".codex" / "agents"
            profiles.mkdir(parents=True)
            author = agents._ROOT / ".codex" / "agents" / "pysurface-author.toml"
            (profiles / "pysurface-reviewer.toml").write_bytes(author.read_bytes())
            with (
                patch.object(agents, "_ROOT", Path(folder)),
                self.assertRaisesRegex(ValueError, "role"),
            ):
                build_agent("reviewer", "test")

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
        self.assertEqual(project["name"], "py-surface")
        self.assertEqual(plugin.name, manifest["name"])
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
        self, *, drafts: bool = False, service: Service | None = None
    ) -> AsyncIterator[tuple[httpx2.AsyncClient, Path]]:
        """Serve the real MCP routes on one bound socket, independent of compiled assets."""
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
            directory = None
            if not files("pysurface").joinpath("static/index.html").is_file():
                # MCP is independent of the renderer in a fresh source checkout.
                directory = Path(tmp) / "static"
                directory.mkdir()
                (directory / "index.html").touch()
            file = Path(tmp) / "review.json"
            app = builder_app(
                file, service=service, directory=directory, mcp=True, mcp_drafts=drafts
            )
            server = uvicorn.Server(
                uvicorn.Config(app, log_config=None, access_log=False, ws="none")
            )
            running = asyncio.create_task(server.serve(sockets=[sock]))
            try:
                async with asyncio.timeout(20):
                    while not server.started:
                        if running.done():
                            self.fail("The builder exited before it was ready")
                        await asyncio.sleep(0.01)
                async with httpx2.AsyncClient(base_url=origin, trust_env=False) as http:
                    yield http, file
            finally:
                server.should_exit = True
                await asyncio.wait_for(running, timeout=5)

    async def test_existing_host(self) -> None:
        """A run can borrow one role without changing host tools or future runs."""
        subjects: set[str] = set()

        async def resolve(request: Request) -> Identity | None:
            subject = "builder"
            if request.url.path.startswith("/mcp"):
                subject = request.headers.get("X-Test-Subject", "")
                if not subject:
                    return None
                subjects.add(subject)
            return Identity(
                subject=subject, tenant="test", workspace="local", permissions=frozenset(Permission)
            )

        service = Service(identity=resolve)
        async with self.builder(drafts=True, service=service) as (http, file):
            port = http.base_url.port
            saved = (await http.get("/api/builder")).json()
            original = file.read_bytes()
            read = {"inspect_project", "describe_pysurface", "validate_pysurface"}
            write = read | {"propose_pysurface"}
            instructions = "Existing host instructions"
            seen: list[tuple[set[str], str]] = []

            async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
                names = {t.name for t in info.function_tools}
                if len(messages) == 1:
                    seen.append((names, info.instructions or ""))
                    if "inspect_project" in names:
                        return ModelResponse(parts=[ToolCallPart("inspect_project", {})])
                else:
                    part = messages[-1].parts[-1]
                    assert isinstance(part, ToolReturnPart)
                    value: object = part.content
                    assert isinstance(value, dict)
                    self.assertEqual(value["revision"], saved["revision"])
                return ModelResponse(parts=[TextPart("Checked")])

            host = Agent(FunctionModel(respond), deps_type=str, instructions=instructions)

            @host.tool_plain
            def host_info() -> str:
                return "Host tool"

            def check(subject: str, tools: set[str], skill: str = "") -> None:
                self.assertEqual(subjects, {subject} if subject else set())
                subjects.clear()
                names, prompt = seen.pop()
                self.assertEqual(names, tools | {"host_info"})
                self.assertEqual(prompt.count(instructions), 1)
                for title in ("Author", "Review"):
                    self.assertEqual(prompt.count(f"# {title} an interface"), int(skill == title))
                self.assertEqual(prompt.count("Builder origin:"), int(bool(skill)))
                if not skill:
                    self.assertEqual(prompt, instructions)

            await host.run(
                "Inspect",
                deps="a",
                capabilities=[PySurface.author(port=port, headers={"X-Test-Subject": "a"})],
            )
            check("a", write, "Author")
            await host.run(
                "Inspect",
                deps="b",
                capabilities=[PySurface.reviewer(port=port, headers={"X-Test-Subject": "b"})],
            )
            check("b", read, "Review")
            await host.run(
                "Inspect",
                deps="c",
                toolsets=[build_toolset("author", port=port, headers={"X-Test-Subject": "c"})],
            )
            check("c", write)
            await host.run(
                "Inspect",
                deps="d",
                toolsets=[build_toolset("reviewer", port=port, headers={"X-Test-Subject": "d"})],
            )
            check("d", read)
            await host.run("Continue", deps="e")
            check("", set())
            self.assertEqual(original, file.read_bytes())
            self.assertEqual((await http.get("/api/builder/drafts")).json(), [])

    async def test_review_only(self) -> None:
        """The reviewer must work with the production two-tool surface."""
        async with self.builder() as (http, file):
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

            result = await build_agent(
                "reviewer", FunctionModel(review), port=http.base_url.port
            ).run("Review the saved site.")
            self.assertEqual(result.output, "Verified")
            self.assertEqual(file.read_bytes(), original)
            self.assertEqual((await http.get("/api/builder/drafts")).json(), [])

    async def test_review_and_propose(self) -> None:
        """Exercise both roles with a deterministic model and an actual disposable project."""
        async with self.builder(drafts=True) as (http, file):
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
                self.assertIn(
                    f"Builder origin: {str(http.base_url).rstrip('/')}", info.instructions or ""
                )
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

            agent = build_agent(
                "author" if author else "reviewer", FunctionModel(respond), port=http.base_url.port
            )
            result = await agent.run("Check this edit." if not author else "Stage this edit.")
            self.assertEqual(result.output, "Checked")
            rows = (await http.get("/api/builder/drafts")).json()
            self.assertEqual(rows, [receipt] if author else [])
            self.assertEqual(original, file.read_bytes())
        review = await http.post(
            f"/api/builder/drafts/{receipt['id']}?sequence={receipt['sequence']}"
        )
        self.assertEqual(review.json()["manifest"]["app"]["title"], "Revised")
