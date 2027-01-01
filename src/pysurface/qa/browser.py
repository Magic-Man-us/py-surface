"""One disposable Chromium page for a trusted local app, with a fixed set of QA operations.

No tool takes a script, CDP method, browser profile, executable or arbitrary URL. The
operator chooses a single loopback origin and may set CHROMIUM_PATH before startup.
"""

import asyncio
import os
import re
import socket
from collections import Counter, deque
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Literal, get_args
from urllib.parse import urlsplit

from playwright.async_api import CDPSession, Error, Locator, Page, Response, Route, async_playwright

from ..base import PORT, Contract

_NAME_LIMIT = 256
_CONTROL_LIMIT = 120

Role = Literal[
    "button",
    "link",
    "checkbox",
    "combobox",
    "listbox",
    "option",
    "menuitem",
    "radio",
    "searchbox",
    "slider",
    "spinbutton",
    "switch",
    "tab",
    "textbox",
    "treeitem",
]
Key = Literal[
    "ArrowUp",
    "ArrowRight",
    "ArrowDown",
    "ArrowLeft",
    "Enter",
    "Escape",
    "Tab",
    "Space",
    "Home",
    "End",
    "Backspace",
    "Shift",
    "Delete",
    "PageUp",
    "PageDown",
]
PointerAction = Literal["move", "down", "up", "click"]


class Control(Contract):
    """Match by exact accessible role and name, using index for repeated labels."""

    role: Role
    name: str
    index: int
    disabled: bool
    options: tuple[str, ...] = ()


class Snapshot(Contract):
    """A bounded inventory. Form values, query strings and hidden nodes are omitted."""

    path: str
    title: str
    width: int
    height: int
    controls: tuple[Control, ...]
    visible_text: str
    pointer_down: bool
    truncated: bool


class LogEntry(Contract):
    """One console or page error message from this temporary browser."""

    level: str
    text: str


class NetworkSummary(Contract):
    """Aggregate Chromium data since navigation, with no URLs, headers or bodies."""

    response_statuses: dict[str, int]
    failed_loads: int
    completed_loads: int
    encoded_bytes: int


class Metrics(Contract):
    """Chromium process counters sampled from the page's DevTools session."""

    documents: int
    nodes: int
    listeners: int
    heap_used_bytes: int
    layout_count: int
    script_ms: float
    task_ms: float


# Observe the rendered interface after input handlers have had a frame to update it.
_OBSERVE = r"""async afterInput => {
  if (afterInput && !document.hidden) {
    await new Promise(resolve => requestAnimationFrame(() => resolve()));
  }
  const visible = el => el.checkVisibility({opacityProperty: true, visibilityProperty: true});
  const intersects = r => r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0 &&
      r.top < innerHeight && r.left < innerWidth;
  let truncated = false;
  const texts = document.createTreeWalker(document.body || document, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  let visible_text = "";
  let visited = 0;
  while (texts.nextNode()) {
    if (++visited > 5000) { truncated = true; break; }
    const node = texts.currentNode;
    const el = node.parentElement;
    if (!el || el.isContentEditable || el.closest(
      'input,textarea,select,option,canvas,script,style,[role="textbox"],[role="searchbox"]'
    ) || !visible(el)) continue;
    const value = node.data.trim().replace(/\s+/g, " ");
    if (!value) continue;
    range.selectNodeContents(node);
    if (![...range.getClientRects()].some(intersects)) continue;
    visible_text += (visible_text ? " " : "") + value;
    if (visible_text.length > 4096) {
      visible_text = visible_text.slice(0, 4096).replace(/[\uD800-\uDBFF]$/, "");
      truncated = true;
      break;
    }
  }
  return {visible_text, truncated};
}"""


@dataclass(slots=True)
class _Tab:
    """The browser lock gives one operation exclusive ownership of the active pointer."""

    page: Page
    devtools: CDPSession
    pointer_down: bool = False

    async def release_pointer(self) -> None:
        if self.pointer_down:
            await self.page.mouse.up()
            self.pointer_down = False

    async def snapshot(self, *, after_input: bool = False) -> Snapshot:
        view: dict[str, object] = await self.page.evaluate(_OBSERVE, after_input)
        tree = await self.devtools.send("Accessibility.getFullAXTree")
        counts: Counter[tuple[Role, str]] = Counter()
        controls: list[Control] = []
        # Chromium returns breadth-first nodes. Playwright indexes repeated
        # controls in document order, so traverse the tree in pre-order.
        nodes = {item["nodeId"]: item for item in tree["nodes"]}
        pending: list[tuple[str, int | None]] = [
            (key, None) for key, node in nodes.items() if node.get("parentId") not in nodes
        ]
        choices: dict[int, list[str]] = {}
        truncated = False
        while pending:
            key, combo = pending.pop()
            node = nodes.pop(key)
            role = node.get("role", {}).get("value")
            name = node.get("name", {}).get("value", "")
            supported = not node.get("ignored") and role in get_args(Role)
            # Truncating a label would turn an exact locator into a different control.
            if supported and len(name) > _NAME_LIMIT:
                truncated = True
                continue
            if supported and role == "combobox":
                combo = len(controls)
            pending.extend(
                (key, combo) for key in reversed(node.get("childIds", ())) if key in nodes
            )
            if not supported:
                continue
            if role == "option" and combo is not None:
                # Native options are chosen by label rather than clicked like visible controls.
                labels = choices.setdefault(combo, [])
                if len(labels) < 32:
                    labels.append(name)
                else:
                    truncated = True
                continue
            if len(controls) == _CONTROL_LIMIT:
                truncated = True
                break
            disabled = any(
                item["name"] == "disabled" and item["value"].get("value")
                for item in node.get("properties", ())
            )
            controls.append(
                Control(role=role, name=name, index=counts[role, name], disabled=disabled)
            )
            counts[role, name] += 1
        for index, labels in choices.items():
            controls[index] = controls[index].model_copy(update={"options": tuple(labels)})
        viewport = self.page.viewport_size
        assert viewport is not None
        return Snapshot.model_validate(
            {
                **view,
                **viewport,
                "path": urlsplit(self.page.url).path[:512],
                "title": (await self.page.title())[:256],
                "controls": controls,
                "pointer_down": self.pointer_down,
                "truncated": truncated or view["truncated"],
            }
        )

    def target(self, role: Role, name: str, index: int | None) -> Locator:
        if role not in get_args(Role) or len(name) > _NAME_LIMIT:
            raise ValueError(
                f"Choose a supported role and an accessible name of up to {_NAME_LIMIT} characters"
            )
        locator = self.page.get_by_role(role, name=name, exact=True)
        if index is None:
            return locator
        if not 0 <= index < _CONTROL_LIMIT:
            raise ValueError(f"Control index must be between 0 and {_CONTROL_LIMIT - 1}")
        return locator.nth(index)


def local_origin(origin: str) -> str:
    """Validate and normalize the same loopback origin during setup and launch."""
    match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/?", origin)
    if not match:
        raise ValueError("Choose a local origin of the form http://127.0.0.1:PORT")
    PORT.validate_python(int(match[1]))
    return origin.rstrip("/")


class BrowserSession:
    """Own one temporary browser. Start once, navigate explicitly, close on shutdown."""

    def __init__(self, origin: str) -> None:
        self._origin = local_origin(origin).removesuffix(":80")
        self._lock = asyncio.Lock()
        self._resources = AsyncExitStack()
        self._tab: _Tab | None = None
        self._entries: deque[LogEntry] = deque(maxlen=50)
        self._statuses: Counter[str] = Counter()
        self._reset_network()

    def _reset_network(self) -> None:
        self._statuses.clear()
        self._failed = self._completed = self._bytes = 0

    def _response(self, event: dict[str, dict[str, int]]) -> None:
        self._statuses[str(event["response"]["status"])] += 1

    def _finished(self, event: dict[str, int]) -> None:
        self._completed += 1
        self._bytes += int(event["encodedDataLength"])

    def _failure(self, _: object) -> None:
        self._failed += 1

    def _log(self, level: str, text: str) -> None:
        self._entries.append(LogEntry(level=level, text=text[:512]))

    async def _route(self, route: Route) -> None:
        if route.request.url.startswith(self._origin + "/"):
            await route.continue_()
        else:
            self._log("blocked", "Off-origin request")
            await route.abort("blockedbyclient")

    async def start(self) -> None:
        """Launch Chromium with an empty context and no imported credentials."""
        async with self._lock:
            if self._tab is not None:
                return
            async with AsyncExitStack() as stack:
                driver = await stack.enter_async_context(async_playwright())
                # Interception alone does not cover every redirect. Reserve a non-listening
                # local socket as Chromium's fallback proxy, bypassing only the app port.
                sink = stack.enter_context(socket.socket())
                sink.bind(("127.0.0.1", 0))
                host = self._origin.removeprefix("http://")
                if ":" not in host:
                    host += ":80"
                browser = await driver.chromium.launch(
                    executable_path=os.environ.get("CHROMIUM_PATH"),
                    args=[
                        f"--proxy-server=http://127.0.0.1:{sink.getsockname()[1]}",
                        f"--proxy-bypass-list=<-loopback>;{host}",
                    ],
                )
                stack.push_async_callback(browser.close)
                context = await browser.new_context(
                    accept_downloads=False,
                    service_workers="block",
                    viewport={"width": 1280, "height": 800},
                )
                stack.push_async_callback(context.close)
                context.set_default_timeout(5000)
                await context.route("**/*", self._route)
                page = await context.new_page()
                page.on("console", lambda msg: self._log(msg.type, msg.text))
                page.on("pageerror", lambda exc: self._log("pageerror", str(exc)))
                page.on("popup", lambda popup: popup.close())
                devtools = await context.new_cdp_session(page)
                devtools.on("Network.responseReceived", self._response)
                devtools.on("Network.loadingFinished", self._finished)
                devtools.on("Network.loadingFailed", self._failure)
                await devtools.send("Network.enable")
                await devtools.send("Performance.enable")
                self._tab = _Tab(page, devtools)
                self._resources = stack.pop_all()

    async def close(self) -> None:
        """Release all resources, including the Playwright driver and local log."""
        async with self._lock:
            self._tab = None
            try:
                await self._resources.aclose()
            finally:
                self._entries.clear()

    @asynccontextmanager
    async def _use(
        self, *, navigating: bool = False, idle_pointer: bool = False
    ) -> AsyncIterator[_Tab]:
        async with self._lock:
            if self._tab is None:
                raise RuntimeError("Start the browser first")
            if not navigating and not self._tab.page.url.startswith(self._origin + "/"):
                raise RuntimeError("Navigate to a local page first")
            try:
                async with asyncio.timeout(10):
                    if navigating:
                        await self._tab.release_pointer()
                    if idle_pointer and self._tab.pointer_down:
                        raise ValueError("Finish the active pointer drag before this action")
                    yield self._tab
            except BaseException:
                # Failed or cancelled actions must not carry a held drag into the next step.
                await self._tab.release_pointer()
                raise

    async def navigate(self, path: str = "/") -> Snapshot:
        """Open an origin-relative path and wait for the document load event."""
        if (
            not path.startswith("/")
            or path.startswith("//")
            or "\\" in path
            or len(path) > 2048
            or not path.isprintable()
        ):
            raise ValueError("Use a local path starting with a single slash")
        async with self._use(navigating=True) as tab:
            self._reset_network()
            # Chromium can abort an empty HTTP error document before goto returns.
            status: int | None = None

            def capture(response: Response) -> None:
                nonlocal status
                if (
                    response.request.is_navigation_request()
                    and response.frame == tab.page.main_frame
                ):
                    status = response.status

            tab.page.on("response", capture)
            try:
                response = await tab.page.goto(self._origin + path)
            except Error as exc:
                if (
                    status is not None
                    and status >= 400
                    and "ERR_HTTP_RESPONSE_CODE_FAILURE" in str(exc)
                ):
                    # Let the internal error document finish before the next navigation.
                    await tab.page.wait_for_url("chrome-error://chromewebdata/")
                    raise ValueError(f"The application returned HTTP {status}") from exc
                raise
            finally:
                tab.page.remove_listener("response", capture)
            if not tab.page.url.startswith(self._origin + "/"):
                raise ValueError("Navigation left the configured application")
            if response and not response.ok:
                raise ValueError(f"The application returned HTTP {response.status}")
            return await tab.snapshot()

    async def snapshot(self) -> Snapshot:
        """Inspect accessible controls, visible text and pointer state."""
        async with self._use() as tab:
            return await tab.snapshot()

    async def wait_for(self, role: Role, name: str, index: int | None = None) -> Snapshot:
        """Wait up to five seconds for a control to become visible as the app renders."""
        async with self._use() as tab:
            await tab.target(role, name, index).wait_for(state="visible")
            return await tab.snapshot()

    async def wait_text(self, text: str) -> Snapshot:
        """Wait for one visible exact text match, such as an acknowledgement after a save."""
        if not text.strip() or len(text) > 256:
            raise ValueError("Choose an exact text label up to 256 characters")
        async with self._use() as tab:
            await tab.page.get_by_text(text, exact=True).wait_for(state="visible")
            return await tab.snapshot()

    async def network(self) -> NetworkSummary:
        """Count responses, loading failures and encoded bytes since the last explicit open."""
        async with self._use():
            return NetworkSummary(
                response_statuses=dict(self._statuses),
                failed_loads=self._failed,
                completed_loads=self._completed,
                encoded_bytes=self._bytes,
            )

    async def click(self, role: Role, name: str, index: int | None = None) -> Snapshot:
        """Activate one accessible control. Pass an index only for repeated labels."""
        async with self._use(idle_pointer=True) as tab:
            await tab.target(role, name, index).click()
            return await tab.snapshot(after_input=True)

    async def fill(self, role: Role, name: str, value: str, index: int | None = None) -> Snapshot:
        """Replace the contents of a visible text or number control."""
        if len(value) > 8192:
            raise ValueError("Input exceeds 8192 characters")
        async with self._use(idle_pointer=True) as tab:
            await tab.target(role, name, index).fill(value)
            return await tab.snapshot(after_input=True)

    async def select(self, name: str, label: str, index: int | None = None) -> Snapshot:
        """Choose an option by visible label in a native single-select control."""
        async with self._use(idle_pointer=True) as tab:
            await tab.target("combobox", name, index).select_option(label=label)
            return await tab.snapshot(after_input=True)

    async def screenshot(self) -> bytes:
        """Capture the current viewport as PNG without saving to disk."""
        async with self._use() as tab:
            return await tab.page.screenshot(
                type="png", mask=[tab.page.locator("input[type=password]")]
            )

    async def console(self) -> tuple[LogEntry, ...]:
        """Return the latest 50 console and error messages, each capped at 512 characters."""
        async with self._use():
            return tuple(self._entries)

    async def metrics(self) -> Metrics:
        """Read a fixed set of browser counters. Durations are cumulative milliseconds."""
        async with self._use() as tab:
            counters = await tab.devtools.send("Memory.getDOMCounters")
            report = await tab.devtools.send("Performance.getMetrics")
            values = {m["name"]: m["value"] for m in report["metrics"]}
            return Metrics(
                documents=counters["documents"],
                nodes=counters["nodes"],
                listeners=counters["jsEventListeners"],
                heap_used_bytes=int(values["JSHeapUsedSize"]),
                layout_count=int(values["LayoutCount"]),
                script_ms=values["ScriptDuration"] * 1000,
                task_ms=values["TaskDuration"] * 1000,
            )

    async def viewport(self, width: int, height: int) -> Snapshot:
        """Resize the page in CSS pixels for responsive layout checks."""
        if not (240 <= width <= 2560 and 240 <= height <= 2560):
            raise ValueError("Each dimension must be between 240 and 2560 CSS pixels")
        async with self._use(idle_pointer=True) as tab:
            await tab.page.set_viewport_size({"width": width, "height": height})
            return await tab.snapshot(after_input=True)

    async def press(self, key: Key, duration_ms: int = 0) -> Snapshot:
        """Send a bounded keyboard input and release it even on cancellation."""
        if key not in get_args(Key) or not 0 <= duration_ms <= 3000:
            raise ValueError("Choose a supported key and a duration from 0 to 3000 ms")
        async with self._use() as tab:
            try:
                await tab.page.keyboard.down(key)
                await asyncio.sleep(duration_ms / 1000)
            finally:
                await tab.page.keyboard.up(key)
            return await tab.snapshot(after_input=True)

    async def pointer(self, x: int, y: int, action: PointerAction = "click") -> Snapshot:
        """Move, drag or click within the visible viewport using CSS pixel coordinates."""
        async with self._use() as tab:
            size = tab.page.viewport_size
            assert size is not None
            if action not in get_args(PointerAction) or not (
                0 <= x < size["width"] and 0 <= y < size["height"]
            ):
                raise ValueError("Choose a supported pointer action and a visible coordinate")
            if action == "up" and not tab.pointer_down:
                raise ValueError("No pointer drag is active")
            if action in ("click", "down") and tab.pointer_down:
                raise ValueError("A pointer drag is already active")
            mouse = tab.page.mouse
            await mouse.move(x, y, steps=1 if action == "click" else 8)
            if action in ("down", "click"):
                tab.pointer_down = True
                await mouse.down()
            if action in ("up", "click"):
                await tab.release_pointer()
            return await tab.snapshot(after_input=True)
