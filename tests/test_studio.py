"""Round-trip authoring, layout ownership, stale saves and typed query semantics."""

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from unittest import IsolatedAsyncioTestCase

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

import pysurface
from pysurface.base import MAX_SAFE_INTEGER
from pysurface.query import evaluate, validate_query


class Item(pysurface.Contract):
    id: str
    label: str
    status: Literal["up", "down"]
    weight: int | None = None
    active: bool = True
    added: date = date(2026, 1, 1)
    changed: datetime = datetime(2026, 1, 1, tzinfo=UTC)
    tags: tuple[str, ...] = ()


ITEMS = (
    Item(id="c", label="Gate", status="up", weight=5),
    Item(id="a", label="gateway", status="down", weight=5, active=False),
    Item(id="d", label="Docs", status="up", weight=2),
    Item(id="b", label="Cache", status="up"),
)


async def read(request: Request) -> tuple[Item, ...]:
    return ITEMS


async def identity(request: Request) -> str | None:
    return request.headers.get("test-scope")


SOURCE = pysurface.source(Item, read)
BOARD = pysurface.Board(
    name="desk",
    model=Item,
    widgets=(
        pysurface.Tile(key="rows", title="Rows", content=pysurface.Table(model=Item), min_span=3),
        pysurface.Tile(
            key="notes",
            title="Notes",
            content=pysurface.Text(variant="markdown", value="**note**"),
            locked=True,
        ),
        pysurface.Tile(key="detail", title="Detail", content=pysurface.Inspector(model=Item)),
    ),
)
DEFAULT = pysurface.initial_state(BOARD)


def document(title: str, node: pysurface.Component) -> pysurface.Definition:
    return pysurface.Definition(
        title=title,
        navigation=(pysurface.Route(path="/", page=pysurface.Page(title=title, layout=node)),),
    )


def test_style_and_authoring() -> None:
    root = pysurface.Defaults(text_size="lg", theme=pysurface.Theme.DARK)
    section = root.resolve(pysurface.Layout(variant="stack", title_size="xl", spacing="tight"))
    leaf = section.resolve(pysurface.Text(value="Body", text_size="xs"))
    assert leaf.title_size == "xl" and leaf.text_size == "xs" and leaf.theme == pysurface.Theme.DARK
    assert root.text_size == "lg" and root.title_size is None
    service = pysurface.Service(sources=(SOURCE,))
    spec = service.compile(document("Tasks", BOARD))
    assert spec.app.defaults.text_size == "md" and not spec.persistent_layouts
    assert pysurface.BoardState.model_validate_json(DEFAULT.model_dump_json()) == DEFAULT
    assert pysurface.apply_layout(BOARD, DEFAULT) == BOARD
    assert not hasattr(service, "__dict__")


def test_invalid_boards() -> None:
    one = BOARD.widgets[0]
    with pytest.raises(ValidationError):
        pysurface.Board(name="grid", widgets=(one, one))
    with pytest.raises(ValidationError):
        pysurface.Board(name="grid", widgets=(one.model_copy(update={"hidden": True}),))
    with pytest.raises(ValidationError):
        pysurface.Board(name="grid", widgets=(one,), query=pysurface.Query(limit=1))
    with pytest.raises(ValidationError):
        pysurface.Tile(key="x", title="X", content=one.content, span=3, max_span=1)
    with pytest.raises(ValueError):
        pysurface.SQLiteLayouts(Path(":memory:"), principal=identity)
    with pytest.raises(ValueError):
        pysurface.Service().compile(document("Desk", BOARD))
    service = pysurface.Service(sources=(SOURCE,))
    for node in (
        pysurface.Layout(variant="stack", children=(BOARD, BOARD)),
        pysurface.Board(
            name="parent", widgets=(pysurface.Tile(key="x", title="X", content=BOARD),)
        ),
    ):
        with pytest.raises(ValueError):
            service.compile(document("Desk", node))
    static = pysurface.Board(name="grid", widgets=(one,))
    with pytest.raises(ValueError):
        pysurface.apply_layout(
            static,
            pysurface.initial_state(static).model_copy(update={"query": pysurface.Query(limit=1)}),
        )
    with pytest.raises(ValueError):
        pysurface.apply_layout(
            static,
            pysurface.initial_state(static).model_copy(
                update={"layout": (pysurface.Placement(key="rows", hidden=True),)}
            ),
        )


@pytest.mark.parametrize(
    "rule,expected",
    [
        (pysurface.Rule(field="label", op="contains", value="ATE"), ["c", "a"]),
        (pysurface.Rule(field="label", op="starts_with", value="Ga"), ["c", "a"]),
        (pysurface.Rule(field="weight", op="is_null"), ["b"]),
        (pysurface.Rule(field="weight", op="not_null"), ["c", "a", "d"]),
        (pysurface.Rule(field="weight", op="lt", value=5), ["d"]),
        (pysurface.Rule(field="active", value=False), ["a"]),
        (pysurface.Rule(field="added", op="gte", value="2026-01-01"), ["c", "a", "d", "b"]),
        (
            pysurface.Rule(field="changed", value="2025-12-31T19:00:00-05:00"),
            ["c", "a", "d", "b"],
        ),
        (pysurface.Rule(field="status", op="ne", value="up"), ["a"]),
    ],
)
def test_comparisons(rule: pysurface.Rule, expected: list[str]) -> None:
    spec = pysurface.Query(groups=(pysurface.Group(rules=(rule,)),))
    result = evaluate(
        SOURCE.info,
        [r.model_dump(mode="json") for r in ITEMS],
        pysurface.QueryRequest(query=spec),
    )
    assert [row["id"] for row in result.rows] == expected


@pytest.mark.parametrize(
    "rule",
    [
        pysurface.Rule(field="weight", value=True),
        pysurface.Rule(field="weight", value=1.5),
        pysurface.Rule(field="weight", value="2"),
        pysurface.Rule(field="active", value=1),
        pysurface.Rule(field="status", value="missing"),
        pysurface.Rule(field="added", value="bad"),
        pysurface.Rule(field="label", op="gt", value="a"),
        pysurface.Rule(field="tags", value="missing"),
        pysurface.Rule(field="gone", value="a"),
    ],
)
def test_invalid_types(rule: pysurface.Rule) -> None:
    with pytest.raises(ValueError):
        validate_query(pysurface.Query(groups=(pysurface.Group(rules=(rule,)),)), SOURCE.info)


def test_limits() -> None:
    with pytest.raises(ValidationError):
        pysurface.Rule(field="label")
    with pytest.raises(ValidationError):
        pysurface.Query(limit=251)
    with pytest.raises(ValidationError):
        pysurface.Query(sort=(pysurface.Sort(field="id"),) * 2)
    with pytest.raises(ValidationError):
        pysurface.QueryRequest(query=pysurface.Query(), offset=-1)


class Studio(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "layout.sqlite"
        self.events: list[pysurface.RequestEvent] = []
        self.reads = 0

        async def counted(request: Request) -> tuple[Item, ...]:
            self.reads += 1
            return ITEMS

        self.service = pysurface.Service(
            sources=(pysurface.source(Item, counted),),
            layouts=pysurface.SQLiteLayouts(self.db, principal=identity),
        )
        self.definition = document(
            "Desk",
            pysurface.Layout(
                variant="stack",
                children=(
                    BOARD,
                    pysurface.Board(name="fixed", widgets=(BOARD.widgets[0],), editable=False),
                ),
            ),
        )
        app = pysurface.create_api(self.service, self.definition, observe=self.events.append)
        self.client = AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test/api/pysurface/"
        )
        self.addAsyncCleanup(self.client.aclose)
        self.path = "boards/desk/layout"

    async def test_validate_design(self) -> None:
        good = await self.client.post("validate", json=self.definition.model_dump(mode="json"))
        assert good.status_code == 200 and good.json() == (await self.client.get("")).json()
        bad = document("Unknown", pysurface.Table(model="Missing"))
        assert (
            await self.client.post("validate", json=bad.model_dump(mode="json"))
        ).status_code == 422
        assert self.reads == 0

    def test_multiple_routers_generate_distinct_operations(self) -> None:
        app = FastAPI()
        for prefix in ("/api/pysurface", "/a", "/b"):
            app.include_router(self.service.router(self.definition, prefix=prefix))
        operations = [
            endpoint["operationId"]
            for path in app.openapi()["paths"].values()
            for endpoint in path.values()
        ]
        assert len(operations) == len(set(operations))
        assert {"describe_pysurface", "validate_pysurface"}.issubset(operations)

    async def test_board_edit_recovers_preferences_without_overwriting_them(self) -> None:
        self.client.headers["test-scope"] = "A"
        original = (await self.client.get(self.path)).json()
        original["layout"][0]["collapsed"] = True
        saved = (await self.client.put(self.path, json=original)).json()
        file = self.db.with_suffix(".json")
        file.write_text(document("Desk", BOARD).model_dump_json())
        (file.parent / "index.html").touch()
        builder = pysurface.builder_app(file, service=self.service, directory=file.parent)
        async with AsyncClient(
            transport=ASGITransport(app=builder),
            base_url="http://test",
            headers={"test-scope": "A"},
        ) as editor:
            snapshot = (await editor.get("/api/builder")).json()
            site = snapshot["manifest"]["app"]
            site["navigation"][0]["page"]["layout"]["widgets"].pop()
            result = await editor.put(
                "/api/builder", json=site, headers={"If-Match": snapshot["revision"]}
            )
            assert result.status_code == 200
            path = "/api/pysurface/" + self.path
            recovered = (await editor.get(path)).json()
            assert recovered["revision"] == saved["revision"] == 1
            assert recovered["layout"] == DEFAULT.model_dump(mode="json")["layout"][:-1]
            assert (await self.client.get(self.path)).json() == saved
            assert (await editor.put(path, json=saved)).status_code == 422
            assert (await editor.put(path, json=recovered)).json()["revision"] == 2
            assert (await editor.put(path, json=recovered)).status_code == 409

    async def test_storage_failures_and_revision_recovery(self) -> None:
        self.client.headers["test-scope"] = "A"
        body = DEFAULT.model_dump(mode="json")
        exhausted = {**body, "revision": MAX_SAFE_INTEGER}
        assert (await self.client.put(self.path, json=exhausted)).status_code == 409
        assert (await self.client.put(self.path, json=body)).status_code == 200
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE pysurface_layouts SET document='{}'")
        recovered = (await self.client.get(self.path)).json()
        assert recovered == {**body, "revision": 1}
        assert (await self.client.put(self.path, json=recovered)).json()["revision"] == 2
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE pysurface_layouts SET revision=1")
        assert (await self.client.get(self.path)).status_code == 503
        self.db.unlink()
        assert (await self.client.get(self.path)).status_code == 503
        assert (await self.client.put(self.path, json=body)).status_code == 503

    async def test_groups_and_paging(self) -> None:
        query = pysurface.Query(
            groups=(
                pysurface.Group(
                    match="any",
                    rules=(
                        pysurface.Rule(field="label", op="contains", value="gate"),
                        pysurface.Rule(field="weight", op="is_null"),
                    ),
                ),
                pysurface.Group(rules=(pysurface.Rule(field="status", value="up"),)),
            ),
            sort=(pysurface.Sort(field="weight", descending=True),),
            limit=1,
        )
        reply = await self.client.post(
            "boards/desk/query?debug=private",
            json={"query": query.model_dump(mode="json"), "offset": 1},
        )
        assert reply.json() == {"total": 2, "rows": [ITEMS[3].model_dump(mode="json")]}
        (event,) = self.events
        assert event.request_id == reply.headers["X-Request-ID"] and event.status == 200
        assert event.completed and event.bytes_sent == len(reply.content)
        assert (
            event.route.endswith("{name}/query")
            and "private" not in repr(event)
            and "gate" not in repr(event)
        )
        reply = await self.client.post(
            "boards/desk/query", json={"query": {"sort": [{"field": "weight", "descending": True}]}}
        )
        assert [r["id"] for r in reply.json()["rows"]] == ["a", "c", "d", "b"]

    async def test_bad_queries_before_reads(self) -> None:
        for name, code in (("fixed", 404), ("unknown", 404), ("desk", 422)):
            reply = await self.client.post(
                f"boards/{name}/query", json={"query": {"sort": [{"field": "absent"}]}}
            )
            assert reply.status_code == code
        assert self.reads == 0

    async def test_race_and_reopen(self) -> None:
        assert (await self.client.get(self.path)).status_code == 403
        self.client.headers["test-scope"] = "A"
        original = (await self.client.get(self.path)).json()
        assert original == DEFAULT.model_dump(mode="json")
        original["layout"].reverse()
        original["layout"][0]["collapsed"] = True
        original["query"]["limit"] = 3
        responses = await asyncio.gather(
            *(self.client.put(self.path, json=original) for _ in range(2))
        )
        assert sorted(r.status_code for r in responses) == [200, 409]
        saved = (await self.client.get(self.path)).json()
        assert saved == {**original, "revision": 1}
        assert (await self.client.put(self.path, json=saved)).json()["revision"] == 2
        assert (await self.client.put(self.path, json=saved)).status_code == 409
        self.client.headers["test-scope"] = "B"
        assert (await self.client.get(self.path)).json()["revision"] == 0
        app = pysurface.create_api(
            pysurface.Service(
                sources=(SOURCE,), layouts=pysurface.SQLiteLayouts(self.db, principal=identity)
            ),
            self.definition,
        )
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url=self.client.base_url,
            headers={"test-scope": "A"},
        ) as second:
            restored = pysurface.BoardState.model_validate((await second.get(self.path)).json())
            assert restored.revision == 2
            assert pysurface.apply_layout(BOARD, restored).widgets[0].collapsed

    async def test_rejected_layouts(self) -> None:
        self.client.headers["test-scope"] = "A"
        doc = DEFAULT.model_dump(mode="json")
        one, two, three = doc["layout"]
        for layout in (
            [one, two],
            [two, one, three],
            [one, {**two, "hidden": True}, three],
            [{**one, "span": 2}, two, three],
            [one, two, one],
        ):
            assert (
                await self.client.put(self.path, json={**doc, "layout": layout})
            ).status_code == 422
        for patch in ({"edition": 2}, {"query": {"sort": [{"field": "gone"}]}}):
            assert (await self.client.put(self.path, json={**doc, **patch})).status_code == 422
        assert (await self.client.put("boards/fixed/layout", json=doc)).status_code == 403
        assert (await self.client.get(self.path)).json()["revision"] == 0


class NativeReader(IsolatedAsyncioTestCase):
    async def test_page_provider(self) -> None:
        async def no_full_read(request: Request) -> list[Item]:
            raise AssertionError("Unexpected full scan")

        async def page(request: Request, body: pysurface.QueryRequest) -> pysurface.Window[Item]:
            assert request.headers["test-scope"] == "a"
            assert body.query.limit == 1
            start = body.offset
            return pysurface.Window(rows=ITEMS[start : start + 1], total=len(ITEMS))

        service = pysurface.Service(sources=(pysurface.source(Item, no_full_read, page=page),))
        app = pysurface.create_api(service, document("Desk", BOARD))
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", headers={"test-scope": "a"}
        ) as c:
            result = await c.post(
                "/api/pysurface/boards/desk/query", json={"query": {"limit": 1}, "offset": 2}
            )
            assert result.json() == {"rows": [ITEMS[2].model_dump(mode="json")], "total": 4}


def test_replica_parity() -> None:
    """Run the same ordering and precision cases as the installed React renderer."""
    corpus = json.loads(Path(__file__).with_name("query-parity.json").read_text())
    for case in corpus["cases"]:
        field = case["field"]
        groups: tuple[pysurface.Group, ...] = ()
        if "op" in case:
            rule = pysurface.Rule(field=field, op=case["op"], value=case["value"])
            groups = (pysurface.Group(rules=(rule,)),)
        query = pysurface.Query(sort=(pysurface.Sort(field=field),), groups=groups)
        validate_query(query, SOURCE.info)
        page = evaluate(SOURCE.info, corpus["rows"], pysurface.QueryRequest(query=query))
        assert [row["id"] for row in page.rows] == case["ids"]
    for value in corpus["invalidTimestamps"]:
        rule = pysurface.Rule(field="changed", value=value)
        with pytest.raises(ValueError):
            validate_query(pysurface.Query(groups=(pysurface.Group(rules=(rule,)),)), SOURCE.info)


def test_json_integer_queries_accept_whole_numbers_only() -> None:
    def query_for(value: float | bool) -> pysurface.Query:
        rule = pysurface.Rule(field="weight", value=value)
        return pysurface.Query(groups=(pysurface.Group(rules=(rule,)),))

    validate_query(query_for(1.0), SOURCE.info)
    for invalid in (1.5, True):
        with pytest.raises(ValueError):
            validate_query(query_for(invalid), SOURCE.info)


def test_json_choice_identity() -> None:
    """An integral JSON number can represent a float enum but never a boolean."""
    from pysurface.schema import SourceInfo, describe

    class Rate(float, Enum):
        STANDARD = 1.0
        DISCOUNT = 0.5

    class Price(pysurface.Contract):
        id: str
        rate: Rate

    info = SourceInfo(key="id", live=False, fields=describe(Price, output=True))

    def query_for(value: int | bool) -> pysurface.Query:
        rule = pysurface.Rule(field="rate", value=value)
        return pysurface.Query(groups=(pysurface.Group(rules=(rule,)),))

    query = query_for(1)
    validate_query(query, info)
    assert (
        evaluate(info, [{"id": "x", "rate": 1.0}], pysurface.QueryRequest(query=query)).total == 1
    )
    with pytest.raises(ValueError, match="Unknown choice"):
        validate_query(query_for(True), info)


def test_layout_validates_nested_edits_and_preserves_model_classes() -> None:
    state = pysurface.initial_state(BOARD)
    restored = pysurface.apply_layout(BOARD, state)
    assert restored.model is Item
    table = restored.widgets[0].content
    assert isinstance(table, pysurface.Table) and table.model is Item
    # model_copy bypasses field validation. A draft must never publish an invalid query.
    invalid = state.query.model_copy(update={"limit": 0})
    with pytest.raises(ValidationError, match="limit"):
        pysurface.apply_layout(BOARD, state.model_copy(update={"query": invalid}))
    narrow = state.layout[0].model_copy(update={"span": 1})
    with pytest.raises(ValidationError, match="Widget span"):
        pysurface.apply_layout(
            BOARD, state.model_copy(update={"layout": (narrow, *state.layout[1:])})
        )
