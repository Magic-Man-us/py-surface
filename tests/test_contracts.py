"""Regression cases for malformed bindings, command policy and DTO fidelity."""

import asyncio
from collections.abc import AsyncGenerator
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal
from unittest import IsolatedAsyncioTestCase
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI, Request
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    ValidationError,
    computed_field,
    field_validator,
)

import pysurface
from pysurface.base import MAX_SAFE_INTEGER
from pysurface.components import Widget
from pysurface.query import evaluate, validate_query
from pysurface.schema import SourceInfo, describe


class State(StrEnum):
    LIVE = "active"
    DONE = "done"


class Contact(pysurface.Contract):
    address: str


class Record(pysurface.Contract):
    id: str
    title: str
    cost: int = 5


class SecretRecord(Record):
    private_note: str


class Inputs(pysurface.Contract):
    title: str = Field(min_length=3, max_length=10)
    state: State = State.LIVE
    priority: int = Field(default=3, ge=1, le=5)
    status: bool = False
    when: datetime | None = None
    website: HttpUrl | None = None
    contact: Contact | None = None
    tags: list[str] = Field(default_factory=list)
    labels: list[Literal["one", "two"]] = Field(default_factory=list)
    ids: list[int] = Field(default_factory=list)
    key: UUID | None = None


async def read(request: Request) -> list[Record]:
    return [SecretRecord(id="R1", title="Build", private_note="internal")]


async def permit(request: Request, keys: tuple[str, ...]) -> bool:
    return request.headers.get("x-role") == "editor"


async def no_op(
    request: Request, keys: tuple[str, ...], values: pysurface.Empty
) -> pysurface.Result:
    return pysurface.Result()


async def submit(request: Request, keys: tuple[str, ...], values: Inputs) -> pysurface.Result:
    return pysurface.Result(message=values.title)


def app_of(node: pysurface.Component) -> pysurface.Definition:
    return pysurface.Definition(
        title="Test",
        navigation=(pysurface.Route(path="/", page=pysurface.Page(title="Records", layout=node)),),
    )


def service(*extensions: pysurface.ExtensionSpec) -> pysurface.Service:
    return pysurface.Service(
        sources=(pysurface.source(Record, read),),
        operations=(
            pysurface.operation("submit", Inputs, submit, authorize=permit),
            pysurface.operation("archive", pysurface.Empty, no_op, authorize=permit, model=Record),
            pysurface.operation(
                "bulk", pysurface.Empty, no_op, authorize=permit, model=Record, bulk=True
            ),
        ),
        extensions=extensions,
    )


def test_inference() -> None:
    fields = {f.name: f for f in describe(Inputs, output=False)}
    assert fields["title"].required and fields["title"].min_length == 3
    assert fields["title"].max_length == 10
    assert fields["state"].choices == ("active", "done")
    assert fields["state"].default == "active"
    assert fields["priority"].minimum == 1 and fields["priority"].maximum == 5
    assert fields["status"].widget == "switch"
    assert fields["when"].nullable and fields["when"].widget == "datetime"
    assert fields["website"].display == "link"
    assert fields["contact"].children[0].name == "address"
    assert fields["tags"].widget == "tags"
    assert fields["labels"].widget == "multiselect"
    assert fields["ids"].widget == "editor"
    assert fields["key"].display == "identifier"
    assert fields["key"].widgets == ("auto", "input")


def test_custom_number_format_still_sorts_numerically() -> None:
    class Counts(pysurface.Contract):
        id: str
        total: int = Field(json_schema_extra={"format": "int32"})

    source = SourceInfo(key="id", fields=describe(Counts, output=True), live=False)
    assert source.fields[1].widget == "number"
    query = pysurface.Query(sort=(pysurface.Sort(field="total"),))
    validate_query(query, source)
    result = evaluate(
        source,
        [{"id": "a", "total": 10}, {"id": "b", "total": 2}],
        pysurface.QueryRequest(query=query),
    )
    assert result.rows[0]["id"] == "b"


def test_control_compatibility_comes_from_inferred_shape() -> None:
    fields = describe(Inputs, output=False)
    assert all(f.widget in f.widgets and "auto" in f.widgets for f in fields)
    backend = service()
    for field in fields:
        for widget in field.widgets:
            control = pysurface.Control(field=field.name, widget=widget)
            backend.compile(app_of(pysurface.Form(operation="submit", controls=(control,))))


@pytest.mark.parametrize(
    ("field", "widget"),
    [
        ("state", "multiselect"),
        ("labels", "radio"),
        ("title", "switch"),
        ("priority", "input"),
        ("contact", "tags"),
        ("status", "textarea"),
    ],
)
def test_incompatible_widget(field: str, widget: Widget) -> None:
    control = pysurface.Control(field=field, widget=widget)
    with pytest.raises(ValueError, match="incompatible"):
        service().compile(app_of(pysurface.Form(operation="submit", controls=(control,))))


def test_literal_queries_are_comparable_and_null_aware() -> None:
    class Choices(pysurface.Contract):
        id: str
        mixed: Literal["pending", 42]
        state: Literal["live", None]  # noqa: PYI061 - exercise enum null, not anyOf null
        tags: list[Literal["one"]]

    source = SourceInfo(key="id", fields=describe(Choices, output=True), live=False)
    fields = {f.name: f for f in source.fields}
    assert fields["tags"].widget == "multiselect"
    assert fields["tags"].choices == ("one",)
    assert fields["mixed"].choices == ("pending", 42)
    assert fields["mixed"].operators == ()
    with pytest.raises(ValueError, match="Unsupported sort"):
        validate_query(pysurface.Query(sort=(pysurface.Sort(field="mixed"),)), source)
    state = fields["state"]
    assert state.nullable and state.choices == ("live",)
    rule = pysurface.Rule(field="state", op="is_null")
    query = pysurface.Query(groups=(pysurface.Group(rules=(rule,)),))
    validate_query(query, source)
    result = evaluate(
        source,
        [{"id": "a", "state": None}, {"id": "b", "state": "live"}],
        pysurface.QueryRequest(query=query),
    )
    assert result.rows == [{"id": "a", "state": None}]


def test_extension_props_round_trip_in_nested_tiles() -> None:
    class Props(pysurface.Contract):
        count: int = Field(alias="total")
        visible: bool = True

    extension = pysurface.Extension(name="Card", props={"total": "7"})
    tile = pysurface.Tile(key="first", title="Card", content=extension)
    board = pysurface.Board(name="main", widgets=(tile,))
    app = app_of(pysurface.Layout(variant="stack", children=(board,)))
    backend = service(pysurface.ExtensionSpec("Card", Props))
    result = backend.compile(app)
    layout = result.app.navigation[0].page.layout
    assert isinstance(layout, pysurface.Layout)
    child = layout.children[0]
    assert isinstance(child, pysurface.Board)
    normalized = child.widgets[0].content
    assert isinstance(normalized, pysurface.Extension)
    assert normalized.props == {"total": 7, "visible": True}
    assert extension.props == {"total": "7"}
    assert backend.compile(result.app) == result


def test_extension_must_stabilize_even_if_true_equals_one_in_python() -> None:
    class Unstable(pysurface.Contract):
        value: bool | int

        @field_validator("value")
        @classmethod
        def alternate(cls, value: bool | int) -> int | bool:
            return 1 if isinstance(value, bool) else True

    backend = service(pysurface.ExtensionSpec("Card", Unstable))
    with pytest.raises(ValueError, match="Unstable extension properties"):
        backend.compile(app_of(pysurface.Extension(name="Card", props={"value": True})))


def test_strict_extension_uses_json_semantics() -> None:
    class StrictProps(pysurface.Contract):
        model_config = ConfigDict(strict=True)
        when: date
        tags: tuple[str, ...]

    props = pysurface.Extension(name="Event", props={"when": "2026-01-01", "tags": ["one"]})
    backend = service(pysurface.ExtensionSpec("Event", StrictProps))
    assert backend.compile(app_of(props)).app.navigation[0].page.layout == props


def test_layout_accepts_only_placement_values_from_python_tiles() -> None:
    original = pysurface.Tile(key="a", title="Original", content=pysurface.Text(value="One"))
    board = pysurface.Board(name="main", widgets=(original,))
    edited = pysurface.Tile(
        key="a", title="Edited", content=pysurface.Text(value="Two"), locked=True, span=9
    )
    state = pysurface.BoardState(
        name="main", edition=1, revision=0, layout=(edited,), query=board.query
    )
    wire = pysurface.BoardState.model_validate_json(state.model_dump_json())
    actual = pysurface.apply_layout(board, state)
    assert actual == pysurface.apply_layout(board, wire)
    assert actual.widgets == (original.model_copy(update={"span": 9}),)


def test_layout_counters_round_trip_in_javascript() -> None:
    tile = pysurface.Tile(key="a", title="Original", content=pysurface.Text(value="One"))
    board = pysurface.Board(name="main", widgets=(tile,), edition=MAX_SAFE_INTEGER)
    with pytest.raises(ValidationError):
        pysurface.Board(name="main", widgets=(tile,), edition=MAX_SAFE_INTEGER + 1)
    state = pysurface.initial_state(board).model_dump()
    for name in ("edition", "revision"):
        with pytest.raises(ValidationError):
            pysurface.BoardState.model_validate({**state, name: MAX_SAFE_INTEGER + 1})


def test_repeated_compilation() -> None:
    backend = service(pysurface.ExtensionSpec("Address", Contact))
    node = pysurface.Layout(
        variant="stack",
        children=(
            pysurface.Text(variant="heading", value="Records"),
            pysurface.Text(variant="alert", value="Ready"),
            pysurface.Layout(
                variant="tabs",
                labels=("Records", "More"),
                children=(
                    pysurface.Table(
                        model=Record,
                        columns=(pysurface.Column(field="title", display="badge"),),
                    ),
                    pysurface.Layout(
                        variant="card",
                        title="Extras",
                        children=(pysurface.Extension(name="Address", props={"address": "Here"}),),
                    ),
                ),
            ),
            pysurface.Layout(
                variant="grid",
                children=(
                    pysurface.Metric(title="Total", model=Record),
                    pysurface.Chart(title="Cost", model=Record, x="title", y="cost", variant="bar"),
                ),
            ),
        ),
    )
    app = app_of(node)
    expected = backend.compile(app).model_dump(mode="json")
    assert (
        backend.compile(pysurface.Definition.model_validate_json(app.model_dump_json())).model_dump(
            mode="json"
        )
        == expected
    )
    assert pysurface.Manifest.model_validate(expected).model_dump(mode="json") == expected


@pytest.mark.parametrize(
    "node",
    [
        pysurface.Table(model=Record, columns=(pysurface.Column(field="absent"),)),
        pysurface.Table(model=Record, filters=("na",)),
        pysurface.Inspector(
            model=Record,
            columns=(pysurface.Column(field="id"), pysurface.Column(field="id")),
        ),
        pysurface.Table(model=Contact),
        pysurface.Form(operation="unknown"),
        pysurface.Form(
            operation="submit", controls=(pysurface.Control(field="priority", widget="select"),)
        ),
        pysurface.Form(
            operation="submit", controls=(pysurface.Control(field="state", widget="number"),)
        ),
        pysurface.Form(operation="submit", steps=(pysurface.Step(title="A", fields=("title",)),)),
        pysurface.Form(operation="submit", prefill=True),
        pysurface.Buttons(actions=(pysurface.Action(label="Wrong", operation="submit"),)),
        pysurface.Buttons(actions=(pysurface.Action(label="Gone", operation="missing"),)),
        pysurface.Buttons(actions=(pysurface.Action(label="Mismatch", operation="bulk"),)),
        pysurface.Table(
            model=Record,
            actions=(pysurface.Action(label="Wrong", operation="bulk", bulk=True),),
        ),
        pysurface.Collection(model=Record, variant="timeline", primary="absent"),
        pysurface.Viewer(variant="json", model=Record, field="absent"),
        pysurface.Chart(model=Record, variant="line", title="Wrong", x="id", y="title"),
        pysurface.Navigation(links=(pysurface.Link(label="Wrong", path="/missing"),)),
        pysurface.Extension(name="Unknown", props={}),
    ],
)
def test_invalid_definitions(node: pysurface.Component) -> None:
    with pytest.raises(ValueError):
        service().compile(app_of(node))


@pytest.mark.parametrize(
    "data",
    [
        {"kind": "unknown"},
        {"kind": "text", "value": "Hi", "onclick": "x"},
        {"kind": "layout", "variant": "tabs", "children": [{"kind": "text", "value": "Hi"}]},
        {"kind": "layout", "variant": "dialog", "children": [{"kind": "text", "value": "Hi"}]},
        {"kind": "layout", "variant": "split", "children": [{"kind": "text", "value": "Hi"}]},
        {"kind": "workflow", "steps": ["a"], "current": 1},
        {"kind": "progress", "value": 101, "title": "X"},
        {"kind": "collection", "model": "Record", "primary": "id", "variant": "tree"},
        {"kind": "viewer", "model": "Record", "variant": "code"},
        {"kind": "metric", "title": "X", "model": "Record", "aggregate": "mean"},
        {
            "kind": "metric",
            "title": "X",
            "model": "Record",
            "aggregate": "sum",
            "field": "id",
            "equals": "X",
        },
        {"kind": "table", "model": "Record", "pagination": 0},
    ],
)
def test_bad_nodes(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        pysurface.Page.model_validate({"title": "Bad", "layout": data})


def test_registration_conflicts() -> None:
    backend = service()
    with pytest.raises(ValueError):
        pysurface.Service(sources=backend.sources * 2)
    with pytest.raises(ValueError):
        pysurface.source(Record, read, key="absent")
    with pytest.raises(ValueError):
        pysurface.operation("wrong", pysurface.Empty, no_op, authorize=permit, bulk=True)
    with pytest.raises(ValueError):
        pysurface.Service(
            operations=(
                pysurface.operation(
                    "wrong", pysurface.Empty, no_op, authorize=permit, model=Contact
                ),
            )
        )
    with pytest.raises(ValueError):
        pysurface.operation("bad", BaseModel, untyped_input, authorize=permit)
    app = app_of(pysurface.Text(value="ok"))
    with pytest.raises(ValidationError):
        pysurface.Definition(title="duplicate", navigation=app.navigation * 2)


async def untyped_input(
    request: Request, keys: tuple[str, ...], values: BaseModel
) -> pysurface.Result:
    return pysurface.Result()


def client(backend: pysurface.Service) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(backend.router(app_of(pysurface.Text(value="Test")), prefix="/custom"))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/custom/")


class Computed(pysurface.Contract):
    key: str = Field(serialization_alias="id")

    @computed_field
    def label(self) -> str:
        return self.key.upper()


class TransportTests(IsolatedAsyncioTestCase):
    async def test_commands(self) -> None:
        async with client(service()) as api:
            assert (await api.get("")).json()["version"] == 5
            result = await api.get("data/Record")
            assert result.json() == [{"id": "R1", "title": "Build", "cost": 5}]
            assert "no-store" in result.headers["cache-control"]
            data = {"keys": ["R1"], "values": {}}
            assert (await api.post("actions/archive", json=data)).status_code == 403
            api.headers["x-role"] = "editor"
            assert (await api.post("actions/archive", json=data)).status_code == 200
            for ids, status in [([], 422), (["R1", "R1"], 422), (["stale"], 409)]:
                assert (
                    await api.post("actions/bulk", json={"keys": ids, "values": {}})
                ).status_code == status
            assert (await api.post("actions/missing", json=data)).status_code == 404
            for values in [
                {"title": "x"},
                {"title": "good", "extra": True},
                {"title": "good", "priority": 8},
            ]:
                assert (
                    await api.post("actions/submit", json={"values": values})
                ).status_code == 422
            assert (
                await api.post("actions/submit", json={"values": {"title": "Ready"}})
            ).json() == {"message": "Ready"}

    async def test_serialization_and_stream(self) -> None:
        closed = []

        async def items(request: Request) -> list[Computed]:
            return [Computed(key="a")]

        async def changes(request: Request) -> AsyncGenerator[None]:
            try:
                yield None
            finally:
                closed.append(True)

        backend = pysurface.Service(sources=(pysurface.source(Computed, items, watch=changes),))
        async with client(backend) as api:
            assert (await api.get("data/Computed")).json() == [{"id": "a", "label": "A"}]
            assert (await api.get("events/Computed")).text == "data: refresh\n\n"
        assert closed == [True]

    async def test_duplicate_keys(self) -> None:
        async def duplicates(request: Request) -> list[Record]:
            return [Record(id="one", title="Title")] * 2

        backend = pysurface.Service(sources=(pysurface.source(Record, duplicates),))
        async with client(backend) as api:
            with pytest.raises(ValueError, match="unique"):
                await api.get("data/Record")


def test_host_and_generated_api(tmp_path: Path) -> None:
    backend = service()
    app = app_of(
        pysurface.Layout(
            variant="stack",
            children=(
                pysurface.Form(operation="submit"),
                pysurface.Table(
                    model=Record,
                    columns=(pysurface.Column(field="title", display="timestamp"),),
                ),
            ),
        )
    )
    with pytest.raises(FileNotFoundError):
        pysurface.web_app(backend, app, directory=tmp_path)
    (tmp_path / "index.html").write_text("<title>Test</title>")
    schema = pysurface.web_app(backend, app, directory=tmp_path).openapi()
    # FastAPI versions may give input and output schemas different names.
    models = schema["components"]["schemas"]
    response = schema["paths"]["/api/pysurface/data/Record"]["get"]["responses"]["200"]
    rows = response["content"]["application/json"]["schema"]
    assert rows["type"] == "array"
    record = models[rows["items"]["$ref"].rsplit("/", 1)[-1]]
    assert set(record["properties"]) == set(Record.model_fields)
    assert set(record["required"]) == set(Record.model_fields)
    body = schema["paths"]["/api/pysurface/actions/submit"]["post"]["requestBody"]
    assert body["required"]
    envelope = models[body["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]]
    inputs = models[envelope["properties"]["values"]["$ref"].rsplit("/", 1)[-1]]
    assert set(inputs["properties"]) == set(Inputs.model_fields)
    backend.compile(
        pysurface.Definition(
            title="Records",
            navigation=(
                pysurface.Route(
                    path="/",
                    page=pysurface.Page(title="Records", layout=pysurface.Table(model=Record)),
                ),
            ),
        )
    )


def test_recursive_input() -> None:
    class Node(pysurface.Contract):
        name: str
        parent: "Node|None" = None

    assert describe(Node, output=False)[1].children == ()


def test_large_numeric_keys() -> None:
    class Numbered(pysurface.Contract):
        id: int

    async def read_numbers(request: Request) -> list[Numbered]:
        return [Numbered(id=2**53)]

    async def verify() -> None:
        backend = pysurface.Service(sources=(pysurface.source(Numbered, read_numbers),))
        async with client(backend) as api:
            with pytest.raises(ValueError, match="Large integer"):
                await api.get("data/Numbered")

    asyncio.run(verify())


def test_nested_non_key_integers_are_checked_before_delivery() -> None:
    class Numbered(pysurface.Contract):
        id: str
        counts: dict[str, list[int]]

    async def numbers(request: Request) -> list[Numbered]:
        return [Numbered(id="x", counts={"totals": [MAX_SAFE_INTEGER + 2]})]

    async def verify() -> None:
        backend = pysurface.Service(sources=(pysurface.source(Numbered, numbers),))
        async with client(backend) as api:
            with pytest.raises(ValueError, match="Large integers"):
                await api.get("data/Numbered")

    asyncio.run(verify())


def test_manifest_checks_implicit_defaults_and_extension_output() -> None:
    class Large(pysurface.Contract):
        id: str = "id"
        count: int = MAX_SAFE_INTEGER + 1

    async def empty(request: Request) -> list[Large]:
        return []

    backend = pysurface.Service(sources=(pysurface.source(Large, empty),))
    with pytest.raises(ValueError, match="Large integers"):
        backend.compile(pysurface.Definition.empty("Empty"))

    extensions = service(pysurface.ExtensionSpec("Large", Large))
    with pytest.raises(ValueError, match="Large integers"):
        extensions.compile(app_of(pysurface.Extension(name="Large", props={})))

    value = pysurface.Viewer(variant="json", value=[{"count": str(MAX_SAFE_INTEGER + 1)}])
    assert service().compile(app_of(value)).app.navigation[0].page.layout == value


@pytest.mark.parametrize("value", [2**53, -(2**53 + 1), float(2**53), 1e30])
def test_rule_integers_cannot_fall_back_to_unsafe_floats(value: float) -> None:
    with pytest.raises(ValidationError, match="Large integers"):
        pysurface.Rule(field="count", value=value)
    with pytest.raises(ValidationError, match="Large integers"):
        pysurface.Rule.model_validate_json(f'{{"field":"count","value":{value}}}')


def test_query_counters_fit_in_javascript() -> None:
    assert pysurface.Rule(field="count", value=MAX_SAFE_INTEGER).value == MAX_SAFE_INTEGER
    with pytest.raises(ValidationError):
        pysurface.QueryResult(rows=[], total=MAX_SAFE_INTEGER + 1)
