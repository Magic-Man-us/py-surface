"""Drive the wheel's actual project-configured stdio server against a temporary builder."""

import asyncio
import os
import tempfile
import tomllib
from pathlib import Path
from unittest.mock import patch

from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from mcp.types import ImageContent

from pysurface import Definition
from scripts.browser import launch


async def check(path: Path, url: str) -> None:
    cli = Path(os.environ["PYSURFACE_CLI"]).with_name("pysurface-qa")
    setup = await asyncio.create_subprocess_exec(cli, "--configure", path.parent, "--origin", url)
    assert await setup.wait() == 0
    config = tomllib.loads((path.parent / ".codex/config.toml").read_text())
    settings = config["mcp_servers"]["pysurface_qa"]
    env = {"CHROMIUM_PATH": os.environ["CHROMIUM_PATH"]} if "CHROMIUM_PATH" in os.environ else {}
    transport = StdioTransport(settings["command"], settings["args"], env=env, cwd=str(path.parent))
    async with Client(transport, timeout=25) as client:
        tools = await client.list_tools()
        assert all(t.description for t in tools)
        assert {tool.name for tool in tools} == {
            "playwright_open",
            "playwright_close",
            "playwright_wait_for",
            "playwright_wait_text",
            "playwright_viewport",
            "playwright_click",
            "playwright_fill",
            "playwright_select",
            "playwright_press",
            "playwright_pointer",
            "playwright_snapshot",
            "playwright_screenshot",
            "devtools_metrics",
            "devtools_network",
            "devtools_console",
        }
        await client.call_tool("playwright_open", {"path": "/builder"})
        await client.call_tool("playwright_wait_for", {"role": "combobox", "name": "Theme"})
        await client.call_tool("playwright_viewport", {"width": 1440, "height": 900})
        await client.call_tool("playwright_select", {"name": "Theme", "label": "Dark"})

        async def click(name: str) -> None:
            await client.call_tool("playwright_click", {"role": "button", "name": name})

        async def wait(text: str) -> None:
            await client.call_tool("playwright_wait_text", {"text": text})

        await click("Apply changes")
        await click("Site settings")
        title = "Local QA"
        await client.call_tool(
            "playwright_fill", {"role": "textbox", "name": "Title", "value": title}
        )
        await client.call_tool("playwright_press", {"key": "Tab"})
        await wait("Draft saved locally")
        await click("Apply changes")
        await click("Save file")
        await wait("Saved to disk")
        await client.call_tool("playwright_pointer", {"action": "move", "x": 10, "y": 10})
        assert (await client.call_tool("playwright_snapshot")).data
        capture = await client.call_tool("playwright_screenshot")
        assert (
            isinstance(capture.content[0], ImageContent)
            and capture.content[0].mime_type == "image/png"
        )
        counters = await client.call_tool("devtools_metrics")
        assert counters.structured_content and counters.structured_content["nodes"] > 0
        net = await client.call_tool("devtools_network")
        assert net.structured_content and net.structured_content["response_statuses"]["200"] > 0
        logs = await client.call_tool("devtools_console")
        assert logs.structured_content and not any(
            e["level"] in ("error", "pageerror") for e in logs.structured_content["result"]
        )
        await client.call_tool("playwright_close")
        await client.call_tool("playwright_open", {"path": "/builder"})
        await client.call_tool("playwright_wait_for", {"role": "button", "name": "Site settings"})
        assert Definition.model_validate_json(path.read_bytes()).title == title
        assert Definition.model_validate_json(path.read_bytes()).defaults.theme.value == "dark"


def main() -> None:
    with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, PYTHONPATH=root):
        site = Path(root) / "site.json"
        site.with_name("acceptance.py").write_bytes(
            Path(__file__).with_name("acceptance.py").read_bytes()
        )
        with launch("builder", site) as url:
            asyncio.run(check(site, url))
    print("PASS private QA MCP, real builder write, fresh browser and DevTools")


if __name__ == "__main__":
    main()
