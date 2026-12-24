"""Exercise host-driven session changes against the installed builder and SQLite store."""

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi import Request

from pysurface import Identity, Permission, Service


async def resolve(_: Request) -> Identity | None:
    """The test host controls identity independently of the browser."""
    subject = Path("current.txt").read_text().strip()
    if subject == "offline":
        raise OSError("Provider unavailable")
    if not subject:
        return None
    return Identity(
        subject=subject,
        tenant="test",
        workspace="review",
        permissions=frozenset({Permission.READ, Permission.EDIT}),
    )


service = Service(identity=resolve)


def main() -> None:
    from playwright.sync_api import expect, sync_playwright

    from scripts.browser import launch
    from scripts.recovery_browser import button, checkpoint

    with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, PYTHONPATH=root):
        path = Path(root) / "project.json"
        path.with_name("acceptance.py").write_bytes(Path(__file__).read_bytes())
        subject = path.with_name("current.txt")
        subject.write_text("first")
        with launch("builder", path, require_identity=True) as url, sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            page = browser.new_page(viewport={"width": 1600, "height": 1050})
            page.set_default_timeout(8500)
            page.goto(url + "/builder")
            button(page, "Site settings").click()
            initial = path.read_bytes()
            title = page.locator(".pysurface-builder-inspector [name=title]")
            with checkpoint(page, "Unpublished"):
                title.fill("Unpublished")
            subject.write_text("offline")
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(page.get_by_role("alert")).to_contain_text("Session check unavailable")
            expect(title).to_be_hidden()
            subject.write_text("first")
            button(page, "Retry").click()
            expect(title).to_be_visible()
            expect(title).to_have_value("Unpublished")
            subject.write_text("second")
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(page.get_by_role("alert")).to_contain_text("session changed")
            expect(title).to_have_count(0)
            with page.expect_response("**/api/builder/drafts") as response:
                page.reload()
            assert response.value.json() == []
            expect(button(page, "Recover draft")).to_have_count(0)
            subject.write_text("first")
            page.reload()
            button(page, "Recover draft").click()
            expect(title).to_have_value("Unpublished")
            button(page, "Apply changes").click()
            expect(button(page, "Save file")).to_be_enabled()
            expect(page.get_by_text("Draft saved locally", exact=True)).to_be_visible()
            subject.write_text("second")
            button(page, "Save file").click()
            expect(page.get_by_role("alert")).to_contain_text("session changed")
            assert path.read_bytes() == initial
            page.reload()
            expect(button(page, "Site settings")).to_be_visible()
            subject.write_text("")
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(page.get_by_role("alert")).to_contain_text("session changed")
            expect(title).to_have_count(0)
            browser.close()
    print("PASS host identity, outage retry, draft isolation, stale save rejection and sign-out")


if __name__ == "__main__":
    main()
