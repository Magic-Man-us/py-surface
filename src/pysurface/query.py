"""Bounded, typed predicates over already scoped rows. No executable expressions."""

import re
from datetime import UTC, date, datetime, timedelta
from operator import eq, ge, gt, le, lt, ne
from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import (
    Field,
    JsonValue,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from .base import MAX_SAFE_INTEGER, Contract, Name, check_wire_numbers, same_json

if TYPE_CHECKING:
    from .schema import FieldInfo, SourceInfo

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 250

# Shared with the browser replica. Python's fromisoformat also accepts week dates,
# arbitrary time separators and overflowing offset minutes, which browsers reject.
CALENDAR_PATTERN = (
    r"^([0-9]{4})(-?)([0-9]{2})\2([0-9]{2})"
    r"(?:[Tt ]([01][0-9]|2[0-3])(?:(:?)([0-5][0-9])(?:\6([0-5][0-9]))?)?"
    r"(?:[.,]([0-9]+))?(Z|[+-](?:[01][0-9]|2[0-3])(?::?[0-5][0-9])?)?)?$"
)
_CALENDAR = re.compile(CALENDAR_PATTERN)

type Operator = Literal[
    "eq", "ne", "gt", "gte", "lt", "lte", "contains", "starts_with", "is_null", "not_null"
]
type Match = Literal["all", "any"]
type Scalar = (
    Annotated[StrictStr, Field(max_length=512)] | StrictInt | StrictFloat | StrictBool | None
)
type Row = dict[str, JsonValue]


class Rule(Contract):
    """Test one public field. Supply a typed value except for null tests."""

    field: Name
    op: Operator = "eq"
    value: Scalar = None

    @model_validator(mode="after")
    def check_value(self) -> Self:
        check_wire_numbers(self.value)
        if (self.op in {"is_null", "not_null"}) != (self.value is None):
            raise ValueError("Only null tests omit a value")
        return self


class Group(Contract):
    """Combine predicates with all or any. A group requires at least one rule."""

    match: Match = "all"
    rules: tuple[Rule, ...] = Field(min_length=1, max_length=12)


class Sort(Contract):
    """Order by a public field. Ascending is the default."""

    field: Name
    descending: StrictBool = False


class Query(Contract):
    """Combine groups with AND or OR. Offset is a request concern, outside the saved view."""

    match: Match = "all"
    groups: tuple[Group, ...] = Field(default=(), max_length=8)
    sort: tuple[Sort, ...] = Field(default=(), max_length=4)
    limit: StrictInt = Field(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if len({s.field for s in self.sort}) != len(self.sort):
            raise ValueError("Only one direction per sort field")
        return self


class QueryRequest(Contract):
    """Apply a reusable query at a transient, zero-based row offset."""

    query: Query
    offset: StrictInt = Field(default=0, ge=0, le=10_000_000)


class QueryResult(Contract):
    """Return one sorted window and the total number of filtered records."""

    rows: list[Row]
    total: StrictInt = Field(ge=0, le=MAX_SAFE_INTEGER)


def operators_for(
    display: str, nullable: bool, choices: tuple[JsonValue, ...] = ()
) -> tuple[Operator, ...]:
    """Expose only fields that support consistent comparisons in Python and JavaScript."""
    if display in {"tags", "json"}:
        return ()
    if choices:
        kinds = {type(value) for value in choices}
        if len(kinds) != 1 or not kinds <= {int, float, str, bool}:
            return ()
    ops: list[Operator] = ["eq", "ne"]
    if display in {"text", "link", "identifier"}:
        ops.extend(("contains", "starts_with"))
    if display in {"number", "timestamp"}:
        ops.extend(("gt", "gte", "lt", "lte"))
    if nullable:
        ops.extend(("is_null", "not_null"))
    return tuple(ops)


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)


def _value(value: object, info: "FieldInfo") -> str | float | int | bool:
    if info.choices and not any(same_json(value, v) for v in info.choices):
        raise ValueError(f"Unknown choice for {info.label}")
    if info.display == "timestamp" and isinstance(value, str):
        if not _CALENDAR.fullmatch(value):
            raise ValueError(f"Expected an ISO calendar value for {info.label}")
        if info.format == "date":
            return date.fromisoformat(value).toordinal()
        dt = datetime.fromisoformat(value)
        instant = dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        return (instant - _EPOCH) // _MICROSECOND
    if info.display == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
        if info.integer and isinstance(value, float) and not value.is_integer():
            raise ValueError("Expected an integer")
        return value
    if info.display == "boolean" and isinstance(value, bool):
        return value
    if info.choices and isinstance(value, (int, float, bool, str)):
        return value
    if info.display not in {"number", "boolean", "timestamp"} and isinstance(value, str):
        return value
    raise ValueError(f"Invalid value for {info.label}")


def validate_query(query: Query, source: "SourceInfo", *, pending: bool = False) -> None:
    """Check bindings and values. A restored pending edit may contain incomplete input."""
    fields = {f.name: f for f in source.fields if f.operators}
    for sort in query.sort:
        if sort.field not in fields:
            raise ValueError(f"Unsupported sort field {sort.field}")
    for group in query.groups:
        for rule in group.rules:
            info = fields.get(rule.field)
            if not info or rule.op not in info.operators:
                raise ValueError(f"Unsupported comparison on {rule.field}")
            if not pending and rule.value is not None:
                _value(rule.value, info)


_COMPARE = {"eq": eq, "ne": ne, "gt": gt, "gte": ge, "lt": lt, "lte": le}


def evaluate(source: "SourceInfo", rows: list[Row], request: QueryRequest) -> QueryResult:
    """Execute an already validated query on finite rows. Break ties by ID and put nulls last."""
    query = request.query
    fields = {f.name: f for f in source.fields}

    def test(row: Row, rule: Rule) -> bool:
        actual = row.get(rule.field)
        if rule.op == "is_null":
            return actual is None
        if rule.op == "not_null":
            return actual is not None
        if actual is None:
            return False
        info = fields[rule.field]
        a, b = _value(actual, info), _value(rule.value, info)
        if rule.op == "contains":
            return str(b).lower() in str(a).lower()
        if rule.op == "starts_with":
            return str(a).lower().startswith(str(b).lower())
        return bool(_COMPARE[rule.op](a, b))

    def accept(row: Row) -> bool:
        return not query.groups or (all if query.match == "all" else any)(
            (all if group.match == "all" else any)(test(row, r) for r in group.rules)
            for group in query.groups
        )

    result = [r for r in rows if accept(r)]
    if query.sort:
        result.sort(key=lambda r: str(r[source.key]))
    for sort in reversed(query.sort):
        present = [r for r in result if r.get(sort.field) is not None]
        missing = [r for r in result if r.get(sort.field) is None]
        present.sort(
            key=lambda r: _value(r[sort.field], fields[sort.field]), reverse=sort.descending
        )
        result = present + missing
    return QueryResult(
        total=len(result), rows=result[request.offset : request.offset + query.limit]
    )
