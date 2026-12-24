"""Exercise draft persistence and three-way recovery through the builder's real HTTP routes."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from uuid import uuid4

from fastapi import Request
from httpx import ASGITransport, AsyncClient, Response

import pysurface as ps
from pysurface.authoring import DRAFTS, EDITOR, PROPOSALS
from pysurface.base import MAX_SAFE_INTEGER
from pysurface.drafts import BoardEdit, Draft, DraftStore, InspectorEdit, PendingQuery, Receipt
from pysurface.project import Snapshot
from pysurface.recovery import Recovery

CHECKPOINTS = EDITOR + DRAFTS


class Entry(ps.Contract):
    id: str


async def read(request: Request) -> list[Entry]:
    raise AssertionError("Restoring a draft must never execute a data query")


def site(
    title: str = "Site", *, value: bool | int = True, span: int = 6, max_span: int = 12
) -> ps.Definition:
    tile = ps.Tile(
        key="a",
        title="Item",
        span=span,
        max_span=max_span,
        content=ps.Viewer(variant="json", value=value),
    )
    board = ps.Board(name="desk", widgets=(tile,), model="Entry")
    page = ps.Page(title="Records", layout=board)
    return ps.Definition(title=title, navigation=(ps.Route(path="/", page=page),))


def board_of(app: ps.Definition) -> ps.Board:
    board = app.navigation[0].page.layout
    assert isinstance(board, ps.Board)
    return board


class DraftTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "index.html").touch()
        self.path = self.root / "site.json"
        self.path.write_text(site().model_dump_json())
        self.service = ps.Service(sources=(ps.source(Entry, read),))
        app = ps.builder_app(self.path, service=self.service, directory=self.root)
        self.api = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.api.aclose)
        self.saved = Snapshot.model_validate_json((await self.api.get(EDITOR)).content)
        self.url = f"{CHECKPOINTS}/{uuid4()}"
        self.db = DraftStore(self.path, "local").database

    def draft(
        self, mine: ps.Definition, edit: BoardEdit | InspectorEdit | None = None, route: str = "/"
    ) -> Draft:
        return Draft(
            revision=self.saved.revision,
            base=self.saved.manifest.app,
            definition=mine,
            route=route,
            edit=edit,
        )

    async def write(self, draft: Draft, sequence: int = 0) -> Response:
        return await self.api.put(
            self.url, params={"sequence": sequence}, json=draft.model_dump(mode="json")
        )

    async def review(self, draft: Draft, disk: ps.Definition) -> Recovery:
        assert (await self.write(draft)).is_success
        before = disk.model_dump_json().encode()
        self.path.write_bytes(before)
        response = await self.api.post(self.url, params={"sequence": 1})
        assert response.is_success, response.text
        assert self.path.read_bytes() == before
        return Recovery.model_validate_json(response.content)

    async def test_checkpoint_lifecycle_and_publication_boundary(self) -> None:
        before = self.path.read_bytes()
        edit = InspectorEdit(
            kind="inspector", path=(), panel="JSON", values={"document": '{"unfinished":'}
        )
        candidate = self.draft(site("Draft"), edit)
        first = await self.write(candidate)
        assert first.is_success and "no-store" in first.headers["cache-control"]
        receipt = Receipt.model_validate_json(first.content)
        assert receipt.sequence == 1 and receipt.title == "Draft"
        assert (await self.api.get(CHECKPOINTS)).json() == [first.json()]
        url = self.url + "?sequence=1"
        assert (await self.api.get(url)).json() == candidate.model_dump(mode="json")
        review = Recovery.model_validate_json((await self.api.post(url)).content)
        assert review.edit == edit and not review.conflicts
        assert review.manifest.app == candidate.definition and review.saved == self.saved
        assert self.path.read_bytes() == before

        other = ps.builder_app(self.root / "other.json", directory=self.root)
        runtime = ps.create_api(self.service, self.path)
        for app, status in ((other, 409), (runtime, 404)):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                assert (await client.get(url)).status_code == status

    async def test_simultaneous_updates_cannot_overwrite_or_resurrect(self) -> None:
        first, second = self.draft(site("A")), self.draft(site("B"))
        for sequence in (0, 1):
            replies = await asyncio.gather(
                self.write(first, sequence), self.write(second, sequence)
            )
            assert sorted(r.status_code for r in replies) == [200, 409]
            winner = next(r.json() for r in replies if r.is_success)
            assert winner["sequence"] == sequence + 1
            assert (await self.api.get(CHECKPOINTS)).json() == [winner]
        stale = self.url + "?sequence=1"
        for method in ("GET", "POST", "DELETE"):
            assert (await self.api.request(method, stale)).status_code == 409
        assert (await self.api.delete(self.url, params={"sequence": 2})).status_code == 204
        assert (await self.write(first, 2)).status_code == 409
        assert (await self.api.get(CHECKPOINTS)).json() == []

    async def test_delete_and_write_cannot_both_win(self) -> None:
        original, edited = self.draft(site()), self.draft(site("New"))
        assert (await self.write(original)).is_success
        remove, update = await asyncio.gather(
            self.api.delete(self.url, params={"sequence": 1}), self.write(edited, 1)
        )
        assert (remove.status_code, update.status_code) in {(204, 409), (409, 200)}
        expected = [update.json()] if update.is_success else []
        assert (await self.api.get(CHECKPOINTS)).json() == expected

    async def test_invalid_envelopes_rejected_before_storage(self) -> None:
        body = self.draft(site()).model_dump(mode="json")
        assert (await self.api.put(self.url, json=body)).status_code == 422
        assert (await self.write(self.draft(site()), -1)).status_code == 422
        for patch in ({"version": 2}, {"edit": {"kind": "unknown"}}, {"revision": "bad"}):
            response = await self.api.put(self.url, params={"sequence": 0}, json={**body, **patch})
            assert response.status_code == 422
        assert (await self.api.get(CHECKPOINTS)).json() == []

    async def test_checkpoint_rejects_lossy_numbers_in_either_document(self) -> None:
        body = self.draft(site()).model_dump(mode="json")
        unsafe = site(value=MAX_SAFE_INTEGER + 1).model_dump(mode="json")
        for field in ("base", "definition"):
            result = await self.api.put(
                self.url, params={"sequence": 0}, json={**body, field: unsafe}
            )
            assert result.status_code == 422
            assert "Large integers" in result.text
        assert (await self.api.get(CHECKPOINTS)).json() == []

    async def test_proposal_distinguishes_nested_integer_from_boolean(self) -> None:
        before = self.path.read_bytes()
        result = await self.api.post(
            EDITOR + PROPOSALS,
            json={
                "revision": self.saved.revision,
                "definition": site(value=1).model_dump(mode="json"),
            },
        )
        assert result.status_code == 200, result.text
        receipt = result.json()
        draft = await self.api.get(f"{CHECKPOINTS}/{receipt['id']}?sequence={receipt['sequence']}")
        item = Draft.model_validate_json(draft.content)
        viewer = board_of(item.definition).widgets[0].content
        assert isinstance(viewer, ps.Viewer) and type(viewer.value) is int
        assert self.path.read_bytes() == before

    async def test_rebase_disjoint_widget_edits_and_require_new_file_revision(self) -> None:
        result = await self.review(self.draft(site(span=8)), site(value=3))
        assert not result.conflicts
        assert result.manifest.app == site(span=8, value=3)
        body = result.manifest.app.model_dump(mode="json")
        stale = await self.api.put(EDITOR, json=body, headers={"If-Match": self.saved.revision})
        assert stale.status_code == 409
        saved = await self.api.put(EDITOR, json=body, headers={"If-Match": result.saved.revision})
        assert (
            saved.is_success
            and ps.Definition.model_validate_json(self.path.read_bytes()) == result.manifest.app
        )

    async def test_boolean_to_integer_is_an_external_change(self) -> None:
        result = await self.review(self.draft(site("Title")), site(value=1))
        viewer = board_of(result.manifest.app).widgets[0].content
        assert isinstance(viewer, ps.Viewer)
        assert not result.conflicts and result.manifest.app.title == "Title"
        assert type(viewer.value) is int and viewer.value == 1

    async def test_identical_change_is_already_resolved(self) -> None:
        site_edit = site("Both")
        result = await self.review(self.draft(site_edit), site_edit)
        assert not result.conflicts and result.manifest.app == result.saved.manifest.app

    async def test_same_field_conflict_keeps_both_versions(self) -> None:
        result = await self.review(self.draft(site("Mine")), site("Disk"))
        assert result.conflicts == ("definition.title",)
        assert result.manifest.app.title == "Mine" and result.saved.manifest.app.title == "Disk"

    async def test_individually_valid_edits_can_make_an_invalid_merge(self) -> None:
        result = await self.review(self.draft(site(span=10)), site(max_span=7))
        assert result.conflicts and result.manifest.app == site(span=10)
        assert result.saved.manifest.app == site(max_span=7)

    async def test_unfinished_page_edit_keeps_unrelated_site_changes(self) -> None:
        edit = InspectorEdit(
            kind="inspector", path=("navigation", 0, "page"), panel="Page", values={"title": ""}
        )
        result = await self.review(self.draft(site(), edit), site("External"))
        assert not result.conflicts and result.edit == edit
        assert result.manifest.app == site("External")

    async def test_unfinished_settings_rebase_only_untouched_fields(self) -> None:
        edit = InspectorEdit(
            kind="inspector", path=(), panel="Definition", values={"title": "Draft"}
        )
        result = await self.review(self.draft(site(), edit), site(span=10))
        assert not result.conflicts and result.manifest.app == site(span=10)

    async def test_unfinished_settings_conflict_retains_both_versions(self) -> None:
        edit = InspectorEdit(
            kind="inspector", path=(), panel="Definition", values={"title": "Draft"}
        )
        result = await self.review(self.draft(site(), edit), site("External"))
        assert result.conflicts and result.edit == edit
        assert result.manifest.app == site() and result.saved.manifest.app == site("External")

    async def test_unfinished_page_cannot_move_to_another_route(self) -> None:
        edit = InspectorEdit(
            kind="inspector",
            path=("navigation", 0, "page"),
            panel="Page",
            values={"title": "Draft"},
        )
        before = site()
        other = ps.Route(path="/other", page=ps.Definition.empty("Records").navigation[0].page)
        disk = before.model_copy(update={"navigation": (other, *before.navigation)})
        result = await self.review(self.draft(before, edit), disk)
        assert result.conflicts and result.manifest.app == before
        assert result.saved.manifest.app == disk

    async def test_unfinished_board_rebases_onto_unrelated_page_edit(self) -> None:
        state = ps.initial_state(board_of(site(span=9)))
        edit = BoardEdit(kind="board", state=state)
        result = await self.review(self.draft(site(), edit), site("External"))
        assert not result.conflicts and result.edit == edit
        assert result.manifest.app == site("External")

    async def test_unfinished_board_query_is_separate_from_applied_query(self) -> None:
        state = ps.initial_state(board_of(site(span=9)))
        edit = BoardEdit(kind="board", state=state, pending=PendingQuery(limit=0))
        result = await self.review(self.draft(site(), edit), site())
        assert result.edit == edit and not result.conflicts
        assert result.manifest.app == site()

    async def test_obsolete_edits_remain_exportable(self) -> None:
        state = ps.initial_state(board_of(site()))
        inspector = InspectorEdit(kind="inspector", path=("navigation", 5), panel="Page", values={})
        obsolete_query = ps.Query(groups=(ps.Group(rules=(ps.Rule(field="id", value=123),)),))
        unsupported = PendingQuery(
            groups=(ps.Group(rules=(ps.Rule(field="id", op="gt", value="X"),)),)
        )
        static_board = board_of(site()).model_copy(update={"model": None})
        static_page = ps.Page(title="Static", layout=static_board)
        static_site = ps.Definition(
            title="Site", navigation=(ps.Route(path="/", page=static_page),)
        )
        obsolete = (
            self.draft(static_site, BoardEdit(kind="board", state=state, pending=PendingQuery())),
            self.draft(
                site(),
                BoardEdit(kind="board", state=state.model_copy(update={"query": obsolete_query})),
            ),
            self.draft(site(), BoardEdit(kind="board", state=state, pending=unsupported)),
            self.draft(site(), inspector),
            self.draft(site(), inspector.model_copy(update={"path": ("title",)})),
            self.draft(site(), inspector, route="/missing"),
            self.draft(ps.Definition.empty("Gone"), BoardEdit(kind="board", state=state)),
            self.draft(
                site(), BoardEdit(kind="board", state=state.model_copy(update={"edition": 9}))
            ),
            self.draft(
                site(),
                BoardEdit(
                    kind="board", state=state, pending=PendingQuery(sort=(ps.Sort(field="gone"),))
                ),
            ),
        )
        for i, draft in enumerate(obsolete):
            assert (await self.write(draft, i)).is_success
            url = self.url + f"?sequence={i + 1}"
            assert (await self.api.post(url)).status_code == 422
            assert (await self.api.get(url)).json() == draft.model_dump(mode="json")

    async def test_malformed_checkpoint_does_not_block_other_drafts(self) -> None:
        assert (await self.write(self.draft(site()))).is_success
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE drafts SET document=?", ("{",))
        url = self.url + "?sequence=1"
        assert (await self.api.get(url)).status_code == 409
        self.url = f"{CHECKPOINTS}/{uuid4()}"
        assert (await self.write(self.draft(site("Second")))).is_success
        assert len((await self.api.get(CHECKPOINTS)).json()) == 2
        assert (await self.api.delete(url)).status_code == 204
        assert (await self.api.post(self.url, params={"sequence": 1})).is_success

    async def test_invalid_metadata_does_not_hide_healthy_rows(self) -> None:
        assert (await self.write(self.draft(site()))).is_success
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE drafts SET updated='unreadable'")
        self.url = f"{CHECKPOINTS}/{uuid4()}"
        assert (await self.write(self.draft(site("Healthy")))).is_success
        rows = (await self.api.get(CHECKPOINTS)).json()
        assert [row["title"] for row in rows] == ["Healthy"]

    async def test_damaged_database_is_reported_without_replacement(self) -> None:
        self.db.parent.mkdir(exist_ok=True)
        before = self.path.read_bytes()
        damaged = b"Not a SQLite document"
        self.db.write_bytes(damaged)
        assert (await self.api.get(CHECKPOINTS)).status_code == 503
        assert (await self.write(self.draft(site()))).status_code == 503
        assert self.path.read_bytes() == before and self.db.read_bytes() == damaged

    async def test_unavailable_storage_allows_file_save_and_recovery_retry(self) -> None:
        self.db.parent.write_text("unavailable")
        candidate = self.draft(site("Working"))
        assert (await self.api.get(CHECKPOINTS)).status_code == 503
        assert (await self.write(candidate)).status_code == 503
        result = await self.api.put(
            EDITOR,
            json=candidate.definition.model_dump(mode="json"),
            headers={"If-Match": self.saved.revision},
        )
        assert result.is_success
        self.db.parent.unlink()
        assert (await self.write(candidate)).is_success
        assert (await self.api.post(self.url, params={"sequence": 1})).is_success
