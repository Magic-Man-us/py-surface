"""Check the QA driver against two disposable local HTTP listeners in real Chromium."""

import asyncio
import os
from contextlib import suppress
from pathlib import Path
from unittest import IsolatedAsyncioTestCase

import pytest

pytest.importorskip("playwright")

from playwright.async_api import Error, async_playwright

from pysurface.qa.browser import BrowserSession


def origin(server: asyncio.Server) -> str:
    return f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"


class BrowserTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        async with async_playwright() as driver:
            if not Path(os.environ.get("CHROMIUM_PATH", driver.chromium.executable_path)).exists():
                self.skipTest("Set CHROMIUM_PATH or install Chromium with Playwright")
        self.other_requests = 0
        self.key_down = asyncio.Event()
        secondary = await asyncio.start_server(self.other, "127.0.0.1", 0)
        await self.enterAsyncContext(secondary)
        self.other_origin = origin(secondary)
        app = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        await self.enterAsyncContext(app)
        self.origin = origin(app)
        self.browser = BrowserSession(self.origin)
        self.addAsyncCleanup(self.browser.close)
        await self.browser.start()

    async def other(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """A second local service must receive no requests from this session."""
        if await reader.read(1024):
            self.other_requests += 1
            writer.write(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n")
        writer.close()

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Serve deterministic native controls and local subresources without external assets."""
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            path = request.split(b" ")[1]
            status = "200 OK"
            body = """
                <!DOCTYPE html><title>QA</title>
                <label>Title <input id="titleField"></label>
                <label>Theme <select id="theme"><option>Dark</option><option>Light</option></select></label>
                <button onclick="document.title=titleField.value + theme.value">Apply</button>
                <button disabled>Apply</button><button style="display:none">Hidden</button>
                <canvas id="target" onclick="document.title='Canvas'"></canvas>
                <script>
                document.addEventListener("keyup", event => document.title = event.key);
                for (let i = 0; i < 56; ++i) console.log(i);
                console.warn("X".repeat(1024));
                throw new Error("Expected test error");
                </script>
            """
            if path == b"/board":
                body = """
                    <!DOCTYPE html><title>Board</title>
                    <style>
                      body { margin: 0; }
                      canvas { position: absolute; left: -40px; top: 100px;
                               width: 200px; height: 80px; }
                    </style>
                    <div id="feedback" role="status">Rows <b>15</b></div>
                    <div hidden>Hidden menu</div><div style="opacity:0">Invisible</div>
                    <div style="position:absolute;top:1500px">Below fold</div>
                    <input value="initial"><textarea>draft</textarea>
                    <div contenteditable>typing</div>
                    <canvas>Fallback</canvas>
                    <canvas hidden></canvas><canvas style="top:1800px"></canvas>
                    <script>
                      const feedback = document.getElementById('feedback');
                      document.addEventListener('keydown', e => {
                        if (e.key === 'Shift') fetch('/held');
                        feedback.textContent = 'Holding ' + e.key;
                      });
                      document.addEventListener('keyup', e => requestAnimationFrame(() => {
                        feedback.textContent = 'Released ' + e.key;
                      }));
                      document.addEventListener('pointerdown', () => feedback.textContent = 'Dragging');
                      document.addEventListener('pointerup', () => feedback.textContent = 'Dropped');
                      document.querySelector('canvas').addEventListener('pointermove', e => {
                        feedback.textContent = e.buttons ? 'Dragging' : 'Free';
                      });
                    </script>
                """
            elif path == b"/held":
                self.key_down.set()
                status, body = "204 No Content", ""
            elif path == b"/bounded":
                body = "<div>" + "x" * 5000 + "</div>"
            elif path == b"/assets":
                body = f'<img src="{self.other_origin}/image"><img src="/jump">'
            elif path == b"/jump":
                status = f"302 Found\r\nLocation: {self.other_origin}/destination"
                body = ""
            elif path == b"/missing":
                status, body = "404 Not Found", ""
            elif path == b"/long-label":
                prefix = "X" * 256
                body = (
                    f'<button aria-label="{prefix} suffix">Long</button>'
                    f'<button aria-label="{prefix}">Exact</button>'
                )
            elif path == b"/many":
                body = "<button>Repeat</button>" * 200
            elif path == b"/favicon.ico":
                status, body = "204 No Content", ""
            writer.write(
                f"HTTP/1.1 {status}\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n{body}".encode()
            )
            await writer.drain()
        except asyncio.IncompleteReadError:
            pass
        finally:
            writer.close()
            with suppress(ConnectionResetError):
                await writer.wait_closed()

    async def test_interactions_and_instrumentation(self) -> None:
        tab = self.browser
        await tab.start()
        with self.assertRaises(RuntimeError):
            await tab.snapshot()
        page = await tab.navigate("/?private=1")
        assert page.path == "/" and page.title == "QA"
        assert [control.name for control in page.controls] == ["Title", "Theme", "Apply", "Apply"]
        assert page.controls[1].options == ("Dark", "Light")
        assert await tab.wait_for("button", "Apply", 0) == page
        assert page.controls[-1].disabled and page.controls[-1].index == 1
        logs = await tab.console()
        assert len(logs) == 50 and all(len(entry.text) <= 512 for entry in logs)
        assert any(
            entry.level == "pageerror" and "Expected test error" in entry.text for entry in logs
        )
        assert any(entry.level == "warning" and len(entry.text) == 512 for entry in logs)
        filled = await tab.fill("textbox", "Title", "Edited")
        assert "Edited" not in filled.model_dump_json()
        await tab.select("Theme", "Light")
        with self.assertRaises(Error):
            await tab.click("button", "Apply")
        assert (await tab.click("button", "Apply", index=0)).title == "EditedLight"
        assert (await tab.press("Shift", 10)).title == "Shift"
        viewport = await tab.viewport(960, 600)
        assert (viewport.width, viewport.height) == (960, 600)
        assert (await tab.screenshot()).startswith(b"\x89PNG\r\n\x1a\n")
        await tab.pointer(20, 300, "down")
        await tab.pointer(25, 300, "move")
        await tab.pointer(25, 300, "up")
        assert (await tab.pointer(600, 80)).title == "Canvas"
        metrics = await tab.metrics()
        assert metrics.documents and metrics.nodes and metrics.listeners
        assert metrics.heap_used_bytes > 0 and metrics.task_ms >= 0
        # A clipped label could select another control with the same prefix.
        long_label = await tab.navigate("/long-label")
        assert long_label.truncated
        assert [(c.name, c.index) for c in long_label.controls] == [("X" * 256, 0)]
        crowded = await tab.navigate("/many")
        assert crowded.truncated and len(crowded.controls) == 120
        await tab.close()
        with self.assertRaises(RuntimeError):
            await tab.snapshot()

    async def test_visible_board_feedback(self) -> None:
        tab = self.browser
        page = await tab.navigate("/board")
        assert page.visible_text == "Rows 15"
        assert not page.pointer_down and not page.truncated
        for key in ("Home", "Enter", "Escape"):
            assert (await tab.press(key)).visible_text == f"Released {key}"
        clicked = await tab.pointer(80, 140)
        assert clicked.visible_text == "Dropped" and not clicked.pointer_down
        crowded = await tab.navigate("/bounded")
        assert crowded.truncated and len(crowded.visible_text) == 4096

    async def test_held_inputs_released_on_cancellation_error_or_navigation(self) -> None:
        tab = self.browser
        await tab.navigate("/board")
        held = asyncio.create_task(tab.press("Shift", 3000))
        await asyncio.wait_for(self.key_down.wait(), timeout=2)
        held.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await held
        await tab.wait_text("Released Shift")

        started = await tab.pointer(50, 140, "down")
        assert started.visible_text == "Dragging" and started.pointer_down
        assert (await tab.snapshot()).pointer_down
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.2):
                await tab.wait_text("Unavailable")
        assert (await tab.snapshot()).visible_text == "Dropped"
        assert not (await tab.snapshot()).pointer_down
        with self.assertRaises(ValueError):
            await tab.pointer(50, 140, "up")

        await tab.pointer(50, 140, "down")
        with self.assertRaises(ValueError):
            await tab.pointer(50, 140, "down")
        assert (await tab.pointer(55, 140, "move")).visible_text == "Free"

        await tab.pointer(50, 140, "down")
        await tab.navigate("/board")
        assert (await tab.pointer(60, 140, "move")).visible_text == "Free"

    async def test_local_boundary_and_limits(self) -> None:
        tab = self.browser
        for invalid in ("http://localhost:8000", self.origin + "/page", "http://127.0.0.1:88888"):
            with self.assertRaises(ValueError):
                BrowserSession(invalid)
        for path in ("//other", self.other_origin, "/\\host", "/path\n"):
            with self.assertRaises(ValueError):
                await tab.navigate(path)
        with self.assertRaisesRegex(ValueError, "404"):
            await tab.navigate("/missing")
        await tab.navigate("/assets")
        assert any(entry.level == "blocked" for entry in await tab.console())
        assert self.other_requests == 0
        with self.assertRaises(ValueError):
            await tab.viewport(10, 10)
        with self.assertRaises(ValueError):
            await tab.pointer(1280, 0)
        with self.assertRaises(ValueError):
            await tab.press("Tab", 3001)
        with self.assertRaises(ValueError):
            await tab.fill("textbox", "Title", "!" * 8193)
        with self.assertRaises(ValueError):
            await tab.click("button", "Unknown", index=-1)
        with self.assertRaises(ValueError):
            await tab.click("button", "x" * 257)
