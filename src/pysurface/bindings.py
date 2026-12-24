"""Build immutable service dependencies from generic, typed callables."""

from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from fastapi import Request
from pydantic import BaseModel, TypeAdapter
from starlette.concurrency import run_in_threadpool

from .base import Contract, Name, check_wire_numbers
from .query import QueryRequest, QueryResult, Row, evaluate
from .schema import Command, OperationInfo, Result, SourceInfo, describe

type Reader[T: BaseModel] = Callable[[Request], Awaitable[Sequence[T]]]
type Handler[T: BaseModel] = Callable[[Request, tuple[str, ...], T], Awaitable[Result]]
type Policy = Callable[[Request, tuple[str, ...]], Awaitable[bool]]
type Watch = Callable[[Request], AsyncGenerator[None]]
type ReadRows = Callable[[Request], Awaitable[list[Row]]]


@dataclass(frozen=True, slots=True)
class Window[T: BaseModel]:
    """A page of already scoped DTOs and its total before applying offset and limit."""

    rows: Sequence[T]
    total: int


type PageReader[T: BaseModel] = Callable[[Request, QueryRequest], Awaitable[Window[T]]]


@dataclass(frozen=True, slots=True)
class Source:
    """A prepared reader. Use source(Model, read) to infer and check the row type."""

    model: type[BaseModel]
    info: SourceInfo
    read: ReadRows
    watch: Watch | None
    page: Callable[[Request, QueryRequest], Awaitable[QueryResult]]


@dataclass(frozen=True, slots=True)
class Operation:
    """A prepared command. Use operation() to bind its validated input and policy."""

    name: str
    model: type[BaseModel] | None
    info: OperationInfo
    body: type[BaseModel]
    authorize: Policy
    invoke: Callable[[Request, tuple[str, ...], BaseModel], Awaitable[Result]]


@dataclass(frozen=True, slots=True)
class ExtensionSpec:
    """Describe a custom component's accepted properties."""

    name: str
    props: type[Contract]


def source[T: BaseModel](
    model: type[T],
    reader: Reader[T],
    *,
    key: str = "id",
    watch: Watch | None = None,
    page: PageReader[T] | None = None,
) -> Source:
    """Bind a request-scoped reader. Pass page= to delegate board queries to a database.

    Both callables must enforce the same visibility rules. Ordinary reads and command
    selection checks always use reader. A page returns one window with an exact total.
    """
    name = model.__name__
    TypeAdapter(Name).validate_python(name)
    info = SourceInfo(key=key, live=watch is not None, fields=describe(model, output=True))
    if key not in {f.name for f in info.fields}:
        raise ValueError(f"{name} has no key {key}")
    adapter = TypeAdapter(model)

    def serialize(items: Sequence[T]) -> list[Row]:
        seen = set[str]()
        rows = []
        for item in items:
            # Serialize through the declared DTO, including when given a subclass.
            row: Row = adapter.dump_python(
                adapter.validate_python(item), mode="json", by_alias=True, warnings="error"
            )
            value = row.get(key)
            if type(value) not in (str, int) or not str(value) or str(value) in seen:
                raise ValueError(f"{name} requires unique nonempty string or integer keys")
            check_wire_numbers(row)
            seen.add(str(value))
            rows.append(row)
        return rows

    async def read(request: Request) -> list[Row]:
        return await run_in_threadpool(serialize, await reader(request))

    async def query(request: Request, body: QueryRequest) -> QueryResult:
        if page is None:
            return await run_in_threadpool(evaluate, info, await read(request), body)
        window = await page(request, body)
        expected = max(0, min(body.query.limit, window.total - body.offset))
        if len(window.rows) != expected:
            raise ValueError("Page reader returned an inconsistent window")
        return QueryResult(rows=serialize(window.rows), total=window.total)

    return Source(model, info, read, watch, query)


def operation[T: BaseModel](
    name: str,
    inputs: type[T],
    handler: Handler[T],
    *,
    authorize: Policy,
    model: type[BaseModel] | None = None,
    bulk: bool = False,
) -> Operation:
    """Define one authorized command. Supply model for selection-bound actions."""
    TypeAdapter(Name).validate_python(name)
    if inputs.model_config.get("extra") != "forbid":
        raise ValueError("Command input must forbid extra fields")
    if bulk and model is None:
        raise ValueError("Bulk commands require a model")
    selection: Literal["none", "single", "multiple"] = (
        "multiple" if bulk else "single" if model else "none"
    )
    info = OperationInfo(
        model=model.__name__ if model else None,
        selection=selection,
        fields=describe(inputs, output=False),
    )

    async def invoke(request: Request, keys: tuple[str, ...], values: BaseModel) -> Result:
        if not isinstance(values, inputs):
            raise TypeError("Command body did not match the endpoint")
        return await handler(request, keys, values)

    return Operation(name, model, info, Command[inputs], authorize, invoke)  # type: ignore[valid-type]
