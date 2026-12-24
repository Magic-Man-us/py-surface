"""Verify SQLite recovery across fresh CLI processes and isolated browser contexts."""

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urljoin

from playwright.sync_api import Browser, Locator, Page, Request, expect, sync_playwright

from pysurface import Board, Definition, Layout
from pysurface.drafts import Draft, InspectorEdit
from scripts.browser import launch


def button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


@contextmanager
def session(browser: Browser, path: Path, *, recover: bool = False) -> Iterator[Page]:
    """Start without cookies, local storage, in-memory history or a route fragment."""
    with (
        browser.new_context(viewport={"width": 1600, "height": 1050}) as context,
        launch("builder", path, crash=True) as url,
    ):
        page = context.new_page()
        page.set_default_timeout(6500)
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url + "/builder")
        if recover:
            button(page, "Recover draft").click()
        yield page
        assert not errors, errors


@contextmanager
def checkpoint(page: Page, marker: str) -> Iterator[None]:
    """Wait for the latest edit, even when an earlier autosave is still in flight."""
    with page.expect_response(
        lambda response: (
            response.ok
            and response.request.method in {"PUT", "POST"}
            and "/draft" in response.url
            and marker in (response.request.post_data or "")
        )
    ):
        yield
    expect(page.get_by_text("Draft saved locally", exact=True)).to_be_visible()


def verify(browser: Browser, path: Path) -> None:
    with session(browser, path) as page:
        button(page, "Site settings").click()
        initial = path.read_bytes()
        page.locator(".pysurface-builder-inspector [name=page_titles]").uncheck()
        with checkpoint(page, "Recovered workspace"):
            page.locator(".pysurface-builder-inspector [name=title]").fill("Recovered workspace")

    with session(browser, path, recover=True) as page:
        inspector = page.locator(".pysurface-builder-inspector")
        expect(inspector.locator("[name=title]")).to_have_value("Recovered workspace")
        expect(inspector.locator("[name=page_titles]")).not_to_be_checked()
        button(page, "Apply changes").click()
        button(page, "Add first component").click()
        inspector.get_by_label("Format").select_option("markdown")
        with checkpoint(page, "Retained"):
            inspector.get_by_label("Content").fill("**Retained**")

    with session(browser, path, recover=True) as page:
        inspector = page.locator(".pysurface-builder-inspector")
        expect(inspector.get_by_label("Format")).to_have_value("markdown")
        expect(inspector.get_by_label("Content")).to_have_value("**Retained**")
        button(page, "Insert component").click()
        expect(page.locator(".pysurface-markdown strong")).to_have_text("Retained")
        button(page, "Add page").click()
        inspector.get_by_label("Page title").fill("Files")
        inspector.get_by_label("Path").fill("/files")
        button(page, "Create page").click()
        button(page, "Add first component").click()
        inspector.get_by_label("Component").select_option("board")
        inspector.get_by_label("Board name").fill("documents")
        button(page, "Insert component").click()
        expect(page.locator(".pysurface tbody")).to_contain_text(path.name)
        button(page, "Edit layout").click()
        page.get_by_label("Document width").select_option("7")
        button(page, "Add filter").click()
        page.get_by_label("Filter field").select_option("id")
        page.get_by_label("Comparison").select_option("eq")
        with checkpoint(page, path.name):
            page.get_by_label("Filter value").fill(path.name)
        assert path.read_bytes() == initial

    with session(browser, path, recover=True) as page:
        expect(page.get_by_label("Document width")).to_have_value("7")
        expect(page.get_by_label("Filter value")).to_have_value(path.name)
        expect(page.locator(".pysurface tbody")).to_contain_text("acceptance.py")
        expect(button(page, "Use layout in definition")).to_be_disabled()
        expect(button(page, "Save file")).to_be_disabled()
        button(page, "Run query").click()
        expect(page.get_by_text("1 result", exact=True)).to_be_visible()
        button(page, "Use layout in definition").click()
        expect(button(page, "Save file")).to_be_enabled()
        assert path.read_bytes() == initial
        button(page, "Save file").click()
        expect(page.get_by_text("Saved to disk")).to_be_visible()
        saved = path.read_bytes()
        document = Definition.model_validate_json(saved)
        assert document.title == "Recovered workspace" and not document.page_titles
        layout = document.navigation[1].page.layout
        assert isinstance(layout, Layout)
        board = layout.children[0]
        assert isinstance(board, Board) and board.widgets[0].span == 7
        assert board.query.groups[0].rules[0].value == path.name

    incomplete = '{"unfinished":'
    with session(browser, path) as page:
        button(page, "JSON").click()
        expect(button(page, "Recover draft")).to_have_count(0)
        with checkpoint(page, "unfinished"):
            page.get_by_label("Configuration JSON").fill(incomplete)

    with session(browser, path, recover=True) as page:
        expect(page.get_by_label("Configuration JSON")).to_have_value(incomplete)
        expect(button(page, "Save file")).to_be_disabled()
        assert path.read_bytes() == saved

    with session(browser, path) as page:
        page.on("dialog", lambda dialog: dialog.accept())
        button(page, "Discard draft").click()
        expect(button(page, "Recover draft")).to_have_count(0)
        page.reload()
        expect(page.locator(".pysurface-markdown strong")).to_have_text("Retained")
        expect(button(page, "Recover draft")).to_have_count(0)
        assert path.read_bytes() == saved


def verify_parallel(browser: Browser, path: Path) -> None:
    """Two tabs reopening one checkpoint must preserve both sets of edits."""
    with session(browser, path) as page:
        button(page, "Site settings").click()
        with checkpoint(page, "Initial"):
            page.locator(".pysurface-builder-inspector [name=title]").fill("Initial")
    with session(browser, path, recover=True) as page:
        other = page.context.new_page()
        other.goto(page.url)
        button(other, "Recover draft").click()
        for tab, name in ((page, "Left"), (other, "Right")):
            field = tab.locator(".pysurface-builder-inspector [name=title]")
            expect(field).to_have_value("Initial")
            with checkpoint(tab, name):
                field.fill(name)
    with session(browser, path) as page:
        expect(button(page, "Recover draft")).to_have_count(2)
        rows = page.request.get(urljoin(page.url, "/api/builder/drafts")).json()
        titles = set()
        for row in rows:
            endpoint = f"/api/builder/drafts/{row['id']}?sequence={row['sequence']}"
            result = page.request.get(urljoin(page.url, endpoint)).json()
            titles.add(result["edit"]["values"]["title"])
        assert titles == {"Left", "Right"}


def verify_controls(browser: Browser, path: Path) -> None:
    """Sustained typing should checkpoint, and generated controls must stay valid."""
    with session(browser, path) as page:
        button(page, "Site settings").click()
        inspector = page.locator(".pysurface-builder-inspector")
        title = inspector.locator("[name=title]")
        typed = "0123456789" * 6
        title.fill("")

        def intermediate(request: Request) -> bool:
            if request.method != "PUT" or "/drafts/" not in request.url or not request.post_data:
                return False
            edit = Draft.model_validate_json(request.post_data).edit
            if not isinstance(edit, InspectorEdit):
                return False
            fragment = edit.values.get("title")
            return isinstance(fragment, str) and 0 < len(fragment) < len(typed)

        with page.expect_request(intermediate):
            title.press_sequentially(typed, delay=28)
        expect(page.get_by_text("Draft saved locally", exact=True)).to_be_visible()

    # An unrelated file edit should survive recovery of the unfinished title.
    original = Definition.model_validate_json(path.read_bytes())
    path.write_text(original.model_copy(update={"breadcrumbs": True}).model_dump_json())
    with session(browser, path, recover=True) as page:
        inspector = page.locator(".pysurface-builder-inspector")
        expect(inspector.locator("[name=title]")).to_have_value(typed)
        expect(inspector.locator("[name=breadcrumbs]")).to_be_checked()
        button(page, "Apply changes").click()
        button(page, "Add first component").click()
        inspector.get_by_label("Component").select_option("chart")
        inspector.get_by_label("Title").fill("Values")
        y = inspector.get_by_label("Y field")
        expect(y).to_have_value("size")
        inspector.get_by_label("Chart type").select_option("graph")
        y.select_option("id")
        inspector.get_by_label("Chart type").select_option("line")
        expect(y).to_have_value("size")
        button(page, "Insert component").click()
        y = inspector.locator("[name=y]")
        variant = inspector.locator("[name=variant]")
        expect(y.locator("option")).to_have_count(1)
        expect(y).to_have_value("size")
        variant.select_option("graph")
        y.select_option("id")
        variant.select_option("bar")
        expect(y).to_have_value("size")
        button(page, "Apply changes").click()
        expect(variant).to_have_value("bar")
        button(page, "Add component").click()
        inspector.get_by_label("Component").select_option("navigation")
        button(page, "Insert component").click()
        page.locator(".pysurface-builder-left .pysurface-builder-item").filter(
            has_text=path.stem
        ).click()
        button(page, "Edit path").click()
        inspector.get_by_label("Path").fill("/changed")
        button(page, "Apply changes").click()
        expect(page).to_have_url(urljoin(page.url, "#/changed"))
        button(page, "Save file").click()
        expect(page.get_by_text("Saved to disk")).to_be_visible()
        saved = Definition.model_validate_json(path.read_bytes())
        assert saved.title == typed and saved.breadcrumbs
        route = saved.navigation[0]
        assert route.path == "/changed" and isinstance(route.page.layout, Layout)
        chart, links = route.page.layout.children
        assert chart.kind == "chart" and chart.y == "size" and chart.variant == "bar"
        assert links.kind == "navigation" and links.links[0].path == route.path


def verify_proposal(browser: Browser, path: Path) -> None:
    """Check linked review, explicit acceptance and persistence in the installed editor."""
    with session(browser, path) as page:
        root = urljoin(page.url, "/api/builder")
        snapshot = page.request.get(root).json()
        original = path.read_bytes()
        candidate = snapshot["manifest"]["app"] | {"title": "Reviewed title"}
        receipt = page.request.post(
            root + "/proposals",
            data={"revision": snapshot["revision"], "definition": candidate},
        )
        assert receipt.ok, receipt.text()
        builder = page.url.split("#")[0]
        page.goto(builder + "?draft=missing")
        expect(page.get_by_role("status").filter(has_text="unavailable")).to_be_visible()
        expect(button(page, "Recover draft")).to_have_count(0)
        page.goto(builder + "?draft=" + receipt.json()["id"])
        button(page, "Review changes").click()
        expect(page.get_by_label("Definition changes")).to_contain_text("Reviewed title")
        expect(button(page, "Save file")).to_be_disabled()
        button(page, "Open in editor").click()
        expect(button(page, "Save file")).to_be_enabled()
        assert "draft=" not in page.url and path.read_bytes() == original
        button(page, "Save file").click()
        expect(page.get_by_text("Saved to disk")).to_be_visible()
        assert page.request.get(root).json()["manifest"]["app"] == candidate


def main() -> None:
    with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, PYTHONPATH=root):
        path = Path(root) / "project.json"
        service = Path(__file__).with_name("acceptance.py")
        path.with_name(service.name).write_bytes(service.read_bytes())
        with sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                verify_controls(browser, path.with_name("controls.json"))
                verify_proposal(browser, path.with_name("proposal.json"))
                verify(browser, path)
                verify_parallel(browser, path.with_name("parallel.json"))
            finally:
                browser.close()
    print("PASS SQLite recovery, sustained typing, linked routes, chart defaults and parallel tabs")


if __name__ == "__main__":
    main()
