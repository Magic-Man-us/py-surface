"""Exercise selection and form state through the installed renderer and HTTP commands."""

import os
import tempfile
from datetime import date, time
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

from fastapi import Request
from pydantic import AwareDatetime, Field

import pysurface as ps

if TYPE_CHECKING:
    from playwright.sync_api import Page


# A valid model name that would collide with an inherited JavaScript property.
class constructor(ps.Contract):
    id: str
    title: str
    day: date = date(2026, 4, 1)


class Contact(ps.Contract):
    address: str


class Submission(ps.Contract):
    note: str
    scheduled: AwareDatetime
    cutoff: time
    amount: int = Field(ge=10, le=40)
    color: str
    contact: Contact | None = None


async def records(request: Request) -> list[constructor]:
    return [constructor(id="a", title="First"), constructor(id="b", title="Second")]


async def allow(request: Request, keys: tuple[str, ...]) -> bool:
    return True


async def select(request: Request, keys: tuple[str, ...], values: ps.Empty) -> ps.Result:
    return ps.Result(message=f"Selected {keys[0]}")


async def submit(request: Request, keys: tuple[str, ...], values: Submission) -> ps.Result:
    return ps.Result(message=values.model_dump_json())


async def principal(request: Request) -> str:
    return "runtime-check"


# Only the CLI loads the isolated copy as acceptance:service.
if __name__ == "acceptance":
    service = ps.Service(
        layouts=ps.SQLiteLayouts(Path("layouts.sqlite"), principal=principal),
        sources=(ps.source(constructor, records),),
        operations=(
            ps.operation("select", ps.Empty, select, model=constructor, authorize=allow),
            ps.operation("submit", Submission, submit, authorize=allow),
        ),
    )


def definition() -> ps.Definition:
    """Two views share a source, while an unrelated command edits its own draft."""
    form = ps.Form(
        operation="submit",
        controls=(
            ps.Control(field="amount", widget="range"),
            ps.Control(field="color", widget="color"),
        ),
    )
    layout = ps.Layout(
        variant="stack",
        children=(
            ps.Text(variant="paragraph", theme=ps.Theme.DARK, value="Theme override"),
            ps.Table(
                model=constructor,
                pagination=1,
                actions=(ps.Action(label="Choose", operation="select"),),
            ),
            ps.Collection(model=constructor, variant="list", primary="title"),
            ps.Inspector(model=constructor),
            form,
        ),
    )
    boards = ps.Layout(
        variant="stack",
        children=(
            ps.Board(
                name="notes",
                widgets=(
                    ps.Tile(key="draft", title="Draft", content=form),
                    ps.Tile(
                        key="guide",
                        title="Guide",
                        content=ps.Text(variant="paragraph", value="Guide"),
                    ),
                ),
            ),
            ps.Board(
                name="summary",
                model=constructor,
                query=ps.Query(groups=(ps.Group(rules=(ps.Rule(field="day", value="20260401"),)),)),
                widgets=tuple(
                    ps.Tile(key=name, title=name, content=ps.Text(variant="paragraph", value=name))
                    for name in ("First", "Second")
                ),
            ),
        ),
    )
    return ps.Definition(
        title="Runtime",
        defaults=ps.Defaults(theme=ps.Theme.LIGHT),
        navigation=(
            ps.Route(path="/", page=ps.Page(title="Records", layout=layout)),
            ps.Route(path="/other", page=ps.Page(title="Other", layout=boards)),
        ),
    )


def check_personal_layout(page: "Page") -> None:
    """A layout save changes preferences only. Form state belongs to the mounted widget."""
    from playwright.sync_api import expect

    board = page.locator(".pysurface-editor").first
    note = board.get_by_label("Note", exact=True)
    note.fill("Unsaved note")
    board.get_by_role("button", name="Edit layout").click()
    board.get_by_role("button", name="Hide Draft").click()
    expect(note).not_to_be_visible()
    board.get_by_role("button", name="Show Draft").click()
    expect(note).to_have_value("Unsaved note")
    width = board.get_by_label("Draft width")
    width.select_option("7")
    board.get_by_role("button", name="Save view").click()
    expect(board.get_by_text("Saved revision 1")).to_be_visible()
    expect(note).to_have_value("Unsaved note")
    page.reload()
    expect(board.get_by_text("Saved revision 1")).to_be_visible()
    board.get_by_role("button", name="Edit layout").click()
    expect(width).to_have_value("7")


def check_sibling_lock(page: "Page") -> None:
    """Both grids start in edit mode. Only one can own an uncommitted change."""
    from playwright.sync_api import expect

    first, second = page.locator(".pysurface-editor").first, page.locator(".pysurface-editor").last
    for board in (first, second):
        board.get_by_role("button", name="Edit layout").click()
    handle = second.locator('[data-tile="First"] .pysurface-grip')
    expect(handle).to_be_visible()
    first.get_by_label("Draft width").select_option("7")
    expect(page.locator(".pysurface-builder-header")).to_contain_text("Editing board notes")
    expect(handle).not_to_be_visible()
    expect(second.get_by_role("button", name="Undo", exact=True)).to_be_disabled()
    first.get_by_role("button", name="Discard").click()

    # Verify that the same grip works once the lock is released.
    handle.scroll_into_view_if_needed()
    origin = handle.bounding_box()
    target = second.locator('[data-tile="Second"]').bounding_box()
    assert origin and target
    page.mouse.move(origin["x"] + 8, origin["y"] + 8)
    page.mouse.down()
    page.mouse.move(target["x"] + 18, target["y"] + 18, steps=10)
    page.mouse.up()
    expect(second.locator("[data-tile]").first).to_have_attribute("data-tile", "Second")
    expect(page.locator(".pysurface-builder-header")).to_contain_text("Editing board summary")
    expect(first.locator(".pysurface-grip")).to_have_count(0)
    second.get_by_role("button", name="Discard").click()
    expect(first.get_by_label("Draft width")).to_have_value("6")


def main() -> None:
    # The isolated CLI imports this file as its service without browser dependencies.
    from playwright.sync_api import Route, expect, sync_playwright

    from scripts.browser import audit, launch

    def compact_dates(route: Route) -> None:
        """An unzoned date stays on its calendar day even west of UTC."""
        response = route.fetch()
        rows = response.json()
        for row in rows:
            row["day"] = row["day"].replace("-", "")
        route.fulfill(response=response, json=rows)

    with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, PYTHONPATH=root):
        path = Path(root) / "project.json"
        path.write_text(definition().model_dump_json(), encoding="utf-8")
        path.with_name("acceptance.py").write_bytes(Path(__file__).read_bytes())
        with sync_playwright() as driver, launch("serve", path) as url:
            browser = driver.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            page = browser.new_page(timezone_id="America/New_York")
            page.route("**/data/constructor", compact_dates, times=1)
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            details = page.locator("aside")
            choose = page.get_by_role("button", name="Choose", exact=True)
            expect(details).to_contain_text("First")
            expect(details.locator("time")).to_have_text("2026-04-01")
            expect(details.locator("time")).to_have_attribute("datetime", "2026-04-01")
            page.get_by_role("link", name="Records").click()
            expect(page).to_have_url(url + "/#/")
            expect(details).to_contain_text("First")
            page.get_by_role("button", name="Second").click()
            expect(details).to_contain_text("Second")
            expect(choose).to_be_disabled()
            page.get_by_role("button", name="Next").click()
            choose.click()
            expect(page.get_by_text("Selected b", exact=True)).to_be_visible()
            expect(choose).to_be_enabled()

            note = page.get_by_label("Note", exact=True)
            note.fill("Draft")
            scheduled = "2026-12-24T16:00:23.123456-05:00"
            when = page.get_by_label("Scheduled", exact=True)
            when.fill(scheduled)
            expect(when).to_have_value(scheduled)
            cutoff = "17:30:45.987654+05:30"
            clock = page.get_by_label("Cutoff", exact=True)
            clock.fill(cutoff)
            expect(clock).to_have_value(cutoff)
            page.route(
                "**/data/constructor",
                lambda route: route.fulfill(status=503, json={"detail": "Offline"}),
                times=1,
            )
            page.get_by_role("button", name="Refresh data").click()
            expect(page.get_by_role("alert")).to_contain_text("Offline")
            expect(choose).to_be_disabled()
            page.get_by_role("button", name="Retry").click()
            expect(choose).to_be_enabled()
            expect(note).to_have_value("Draft")
            expect(details).to_contain_text("Second")
            expect(page.get_by_role("slider")).to_have_value("25")
            include = page.get_by_label("Include Contact")
            include.check()
            expect(page.get_by_label("Address")).to_have_attribute("required", "")
            audit(page)
            include.uncheck()
            expect(page.get_by_label("Address")).to_have_count(0)
            pending: list[Route] = []
            page.route("**/actions/submit", pending.append, times=1)
            page.get_by_role("button", name="Save").click()
            expect(note).to_be_disabled()
            expect(note).to_have_value("Draft")
            pending.pop().continue_()
            sent = Submission.model_validate(
                {
                    "note": "Draft",
                    "amount": 25,
                    "color": "#000000",
                    "scheduled": scheduled,
                    "cutoff": cutoff,
                }
            )
            expect(page.get_by_text(sent.model_dump_json(), exact=True)).to_be_visible()
            expect(note).to_be_enabled()
            expect(note).to_have_value("")
            page.get_by_role("link", name="Other").click()
            expect(details).to_have_count(0)
            expect(page.get_by_label("Filter value")).to_have_value("2026-04-01")
            expect(page.get_by_text("1–2 of 2 results")).to_be_visible()
            check_personal_layout(page)
            page.get_by_role("link", name="Records").click()
            expect(details).to_contain_text("First")
            with launch("builder", path) as builder:
                page.set_viewport_size({"width": 1800, "height": 1300})
                page.goto(builder + "/builder#/other")
                check_sibling_lock(page)
            assert not errors, errors
            browser.close()
            print(
                "PASS selection scope, same-route navigation, retries, typed controls, contrast, sibling drag locks and layout saves"
            )


if __name__ == "__main__":
    main()
