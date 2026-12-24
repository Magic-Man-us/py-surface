"""Black-box acceptance of the real CLI, persisted file, editor and serving process."""

import json
import os
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Page, Route, expect, sync_playwright

from pysurface import Definition


@contextmanager
def launch(
    mode: str, path: Path, *, crash: bool = False, require_identity: bool = False
) -> Iterator[str]:
    """Start an isolated process bound to a temporary working directory."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    command = [
        os.environ.get("PYSURFACE_CLI", "pysurface"),
        mode,
        str(path),
        "--port",
        str(port),
    ]
    if mode in {"builder", "serve"}:
        command += ["--service", "acceptance:service"]
    if require_identity:
        command.append("--require-identity")
    proc = subprocess.Popen(command, cwd=path.parent, stdout=subprocess.DEVNULL)
    try:
        for _ in range(200):
            if proc.poll() is not None:
                raise RuntimeError(f"CLI exited {proc.returncode}")
            try:
                with socket.create_connection(("127.0.0.1", port), 0.3):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise TimeoutError("CLI startup failed")
        yield f"http://127.0.0.1:{port}"
    finally:
        if crash:
            proc.kill()
        else:
            proc.terminate()
        proc.wait(10)


def audit(page: Page) -> None:
    page.add_script_tag(path="react/node_modules/axe-core/axe.min.js")
    errors = page.evaluate("""async () => (await axe.run(document, {
      runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}
    })).violations.map(v=>[v.id,v.nodes.map(n=>n.target).slice(0,4)])""")
    assert not errors, errors


def edit(page: Page, url: str, path: Path) -> None:
    """Start from an empty file. Only the browser may change the deployment."""

    def click(name: str) -> None:
        page.get_by_role("button", name=name, exact=True).click()

    inspector = page.locator(".pysurface-builder-inspector")
    page.goto(url + "/builder")
    expect(page.get_by_role("button", name="Add first component")).to_be_visible()
    initial = path.read_bytes()
    audit(page)
    other = page.context.new_page()
    other.goto(url + "/builder")
    expect(other.locator(".pysurface-builder-fields")).to_be_visible()
    inspector.get_by_role("combobox", name="Theme", exact=True).select_option("dark")
    inspector.get_by_role("combobox", name="Text size", exact=True).select_option("lg")
    inspector.get_by_role("combobox", name="Title size", exact=True).select_option("2xl")
    click("Apply changes")
    expect(page.locator(".pysurface")).to_have_attribute("data-theme", "dark")
    expect(page.locator(".pysurface")).to_have_css("font-size", "16px")
    expect(page.locator(".pysurface h1")).to_have_css("font-size", "24px")
    click("Add first component")
    inspector.get_by_label("Format").select_option("markdown")
    inspector.get_by_label("Content").fill("**Revision**")
    click("Insert component")
    expect(page.locator(".pysurface-markdown strong")).to_have_text("Revision")
    page.get_by_text("Appearance overrides", exact=True).click()
    inspector.get_by_role("combobox", name="Text size", exact=True).select_option("sm")
    click("Apply changes")
    expect(page.locator(".pysurface-markdown")).to_have_css("font-size", "13px")
    click("Add component")
    inspector.get_by_label("Content").fill("Inherited")
    click("Insert component")
    expect(page.locator(".pysurface main p").last).to_have_css("font-size", "16px")
    click("Move up")
    expect(page.locator(".pysurface main p").first).to_have_text("Inherited")
    click("Undo change")
    expect(page.locator(".pysurface main p").first).to_have_text("Revision")
    click("Redo change")
    expect(page.locator(".pysurface main p").first).to_have_text("Inherited")
    click("Add page")
    inspector.get_by_label("Page title").fill("Records")
    inspector.get_by_label("Path").fill("/records")
    click("Create page")
    expect(page.locator(".pysurface main h1")).to_have_text("Records")
    click("Add first component")
    inspector.get_by_label("Component").select_option("board")
    board_name = inspector.get_by_label("Board name")
    board_name.fill("invalid name")
    assert board_name.evaluate("el => el.validity.patternMismatch")
    board_name.fill("file-list")
    assert board_name.evaluate("el => el.checkValidity()")
    board_name.fill("files")
    click("Insert component")
    expect(page.locator(".pysurface tbody")).to_contain_text(path.name)
    # Query controls inside the canvas must not inherit the full-height editor shell.
    expect(page.locator(".pysurface-builder")).to_have_count(1)
    query = page.locator(".pysurface-query-builder")
    expect(query).to_be_visible()
    assert query.evaluate("form => form.offsetHeight < window.innerHeight")
    click("Add filter")
    header = page.locator(".pysurface-builder-header")
    expect(header.get_by_text("Editing board files")).to_be_visible()
    expect(header.get_by_text("Save file")).to_be_disabled()
    expect(header.get_by_text("Export")).to_be_disabled()
    expect(inspector.get_by_text("Apply changes")).to_be_disabled()
    page.evaluate("location.hash = '/'")
    expect(page).to_have_url(url + "/builder#/records")
    page.get_by_label("Filter field").select_option("id")
    page.get_by_label("Comparison").select_option("eq")
    page.get_by_label("Filter value").fill(path.name)
    # Hold the real query until the canvas has had a chance to offer the transfer.
    requests: list[Route] = []
    page.route("**/api/builder/query/*", requests.append, times=1)
    transfer = page.get_by_role("button", name="Use layout in definition")
    with page.expect_request("**/api/builder/query/*"):
        click("Run query")
    expect(page.get_by_text("Loading…", exact=True)).to_be_visible()
    expect(transfer).to_be_disabled()
    requests[0].continue_()
    expect(page.get_by_text("1 result", exact=True)).to_be_visible()
    expect(transfer).to_be_enabled()
    click("Edit layout")
    page.get_by_label("Document width").select_option("7")
    page.get_by_role("button", name="Move Details earlier").press("Enter")
    expect(page.locator("[data-tile]").first).to_have_attribute("data-tile", "details")
    start = page.locator('[data-tile="results"] .pysurface-grip')
    start.scroll_into_view_if_needed()
    origin = start.bounding_box()
    end = page.locator('[data-tile="details"]').bounding_box()
    assert origin and end
    page.mouse.move(origin["x"] + 8, origin["y"] + 8)
    page.mouse.down()
    page.mouse.move(end["x"] + 20, end["y"] + 20, steps=10)
    page.mouse.up()
    expect(page.locator("[data-tile]").first).to_have_attribute("data-tile", "results")
    click("Use layout in definition")
    expect(inspector.get_by_text("Defaults", exact=True)).to_be_visible()
    assert initial == path.read_bytes()
    click("Save file")
    expect(page.get_by_text("Saved to disk")).to_be_visible()
    data = Definition.model_validate_json(path.read_bytes())
    with page.expect_download() as export:
        header.get_by_role("button", name="Export", exact=True).click()
    assert export.value.suggested_filename == path.name
    assert Definition.model_validate_json(export.value.path().read_bytes()) == data
    assert data.defaults.text_size == "lg" and len(data.navigation) == 2
    assert "text_size" not in data.navigation[0].page.layout.model_fields_set
    assert '"span": 7' in path.read_text()
    saved = path.read_bytes()
    other.locator(".pysurface-builder-inspector").get_by_role(
        "combobox", name="Accent", exact=True
    ).select_option("rose")
    other.get_by_text("Apply changes").click()
    other.get_by_text("Save file").click()
    expect(other.get_by_role("alert")).to_contain_text("changed on disk")
    assert saved == path.read_bytes()
    other.close()
    page.reload()
    expect(page.locator(".pysurface tbody")).to_contain_text(path.name)
    expect(page.get_by_label("Filter value")).to_have_value(path.name)
    click("Edit layout")
    expect(page.get_by_label("Document width")).to_have_value("7")
    page.get_by_label("Document width").select_option("8")
    expect(header.get_by_text("Saved to disk")).not_to_be_visible()
    click("Discard")
    expect(header.get_by_text("Saved to disk")).to_be_visible()
    expect(page.get_by_label("Document width")).to_have_value("7")
    click("Done editing")
    click("JSON")
    editor = inspector.get_by_label("Configuration JSON")
    # Changing another property must preserve the distinction between "" and null.
    candidate = json.loads(editor.input_value())
    children = candidate["navigation"][1]["page"]["layout"]["children"]
    children.extend(
        [
            {
                "kind": "metric",
                "title": "Empty names",
                "model": "Document",
                "field": "id",
                "equals": "",
            },
            {"kind": "viewer", "variant": "code", "title": "Selected field"},
        ]
    )
    editor.fill(json.dumps(candidate))
    click("Apply JSON")
    click("Empty names")
    inspector.locator('[name="title"]').fill("Blank names")
    click("Apply changes")
    click("Selected field")
    inspector.locator('[name="model"]').select_option("Document")
    inspector.locator('[name="field"]').select_option("size")
    click("Apply changes")
    click("JSON")
    properties = json.loads(editor.input_value())["navigation"][1]["page"]["layout"]["children"]
    assert properties[-2]["equals"] == "" and properties[-2]["title"] == "Blank names"
    assert properties[-1]["field"] == "size" and properties[-1]["model"] == "Document"
    editor.fill('{"title":9007199254740993}')
    click("Apply JSON")
    expect(inspector.get_by_role("alert")).to_contain_text("safe range")
    editor.fill('{"version":999}')
    click("Apply JSON")
    expect(page.locator(".pysurface-builder-error")).to_be_visible()
    assert saved == path.read_bytes()
    click("Cancel")
    print(
        "PASS CLI editor, inherited defaults, Markdown, page tree, live file query, keyboard and pointer movement, save, reload, conflicts and invalid edits"
    )


def main() -> None:
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder)
        path = root / "project.json"
        module = Path(__file__).with_name("acceptance.py")
        (root / module.name).write_bytes(module.read_bytes())
        os.environ["PYTHONPATH"] = str(root)
        errors: list[str] = []
        browser = driver.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        try:
            context = browser.new_context(viewport={"width": 1600, "height": 1050})
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(4500)
            with launch("builder", path) as url:
                edit(page, url, path)
            cli = os.environ.get("PYSURFACE_CLI", "pysurface")
            subprocess.run(
                [cli, "check", str(path), "--service", "acceptance:service"], cwd=root, check=True
            )
            with launch("serve", path) as url:
                page.goto(url)
                expect(page.locator(".pysurface-markdown")).to_have_css("font-size", "13px")
                expect(page.locator(".pysurface")).to_have_attribute("data-theme", "dark")
                assert page.request.get(url + "/api/builder").status == 404
                assert page.request.get(url + "/builder").status == 404
                audit(page)
                page.set_viewport_size({"width": 375, "height": 812})
                page.get_by_role("link", name="Records").click()
                expect(page.locator(".pysurface tbody")).to_contain_text(path.name)
                toggle = page.get_by_role("button", name="Query builder")
                expect(toggle).to_have_attribute("aria-expanded", "false")
                run = page.get_by_role("button", name="Run query")
                expect(run).to_be_hidden()
                toggle.press("Enter")
                expect(run).to_be_visible()
                limit = page.get_by_role("spinbutton", name="Rows")
                limit.fill("13")
                toggle.click()
                expect(run).to_be_hidden()
                expect(page.get_by_text("Run the query to apply", exact=False)).to_be_visible()
                toggle.click()
                expect(limit).to_have_value("13")
                run.click()
                expect(page.get_by_text("1 result", exact=True)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                audit(page)
                assert not errors, errors
                print(
                    "PASS separate serve process, persisted styles, real queries, no editing routes, mobile and axe checks"
                )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
