"""Translate public Pydantic schemas into data and input descriptions."""

from typing import Any, Literal

from pydantic import BaseModel, JsonValue

from .base import Contract, Name
from .components import Definition, Display, Widget
from .query import Operator, operators_for


class FieldInfo(Contract):
    """Describe one public field, its available predicates and inferred control."""

    operators: tuple[Operator, ...]
    format: str
    name: Name
    label: str
    display: Display
    widget: Widget
    widgets: tuple[Widget, ...]
    required: bool
    nullable: bool
    description: str
    default: JsonValue
    choices: tuple[JsonValue, ...]
    minimum: float | None
    maximum: float | None
    min_length: int | None
    max_length: int | None
    children: tuple["FieldInfo", ...]
    integer: bool


class SourceInfo(Contract):
    """Describe row identity, live refresh capability and public fields."""

    live: bool
    key: Name
    fields: tuple[FieldInfo, ...]


class OperationInfo(Contract):
    """Describe required inputs and selection cardinality for a command."""

    model: str | None
    fields: tuple[FieldInfo, ...]
    selection: Literal["none", "single", "multiple"]


class Manifest(Contract):
    """Versioned contract consumed by the stock renderer or a custom client."""

    version: Literal[5] = 5
    persistent_layouts: bool = False
    app: Definition
    sources: dict[str, SourceInfo]
    operations: dict[str, OperationInfo]


class Result(Contract):
    """Return user-facing feedback after a successful command."""

    message: str = "Saved"


class Empty(Contract):
    """Input for a command with no form values."""


class Command[T: BaseModel](Contract):
    """Pair selected record keys with a validated operation input."""

    keys: tuple[str, ...] = ()
    values: T


type Schema = dict[str, Any]


def _presentation(kind: str, fmt: str) -> tuple[Display, Widget]:
    """Preserve the JSON type even when a model supplies a custom format."""
    match kind:
        case "boolean":
            return "boolean", "switch"
        case "number" | "integer":
            return "number", "number"
        case "array":
            return "tags", "tags"
        case "string":
            match fmt:
                case "uuid":
                    return "identifier", "input"
                case "uri":
                    return "link", "url"
                case "email" | "password" | "time":
                    return "text", fmt
                case "date-time":
                    return "timestamp", "datetime"
                case "date":
                    return "timestamp", "date"
                case _:
                    return "text", "input"
        case _:
            return "json", "object"


def _widgets(widget: Widget, fmt: str) -> tuple[Widget, ...]:
    """Offer only controls that emit the inferred field's JSON shape."""
    match widget:
        case "select":
            return ("auto", "select", "radio")
        case "number":
            return ("auto", "number", "range")
        case "switch":
            return ("auto", "switch", "checkbox")
        case "object":
            return ("auto", "object", "editor")
        case "input" if fmt == "string":
            return (
                "auto",
                "input",
                "textarea",
                "editor",
                "password",
                "email",
                "url",
                "color",
                "date",
                "datetime",
                "time",
            )
        case "password" | "email" | "url" | "date" | "datetime" | "time":
            return ("auto", widget, "input")
        case _:
            return ("auto", widget)


def _choices(node: Schema) -> tuple[JsonValue, ...]:
    """Pydantic emits const for a single literal and enum for multiple literals."""
    return (node["const"],) if "const" in node else tuple(node.get("enum", ()))


def describe(model: type[BaseModel], *, output: bool) -> tuple[FieldInfo, ...]:
    """Describe wire names. Stop expanding recursive models at a JSON editor."""
    schema = model.model_json_schema(mode="serialization" if output else "validation")
    defs: Schema = schema.get("$defs", {})

    def resolve(part: Schema) -> Schema:
        if "$ref" in part:
            return {**defs[part["$ref"].split("/")[-1]], **part}
        return part

    def fields(parent: Schema, ancestors: tuple[str, ...]) -> tuple[FieldInfo, ...]:
        parent = resolve(parent)
        ref = parent.get("$ref")
        if ref and ref in ancestors:
            return ()
        names = (*ancestors, ref) if ref else ancestors
        result = []
        for name, spec in parent.get("properties", {}).items():
            variants = [p for p in spec.get("anyOf", []) if p.get("type") != "null"]
            nullable = len(variants) != len(spec.get("anyOf", []))
            node = resolve({**(variants[0] if len(variants) == 1 else {}), **spec})
            choices = _choices(node)
            if None in choices:
                nullable = True
                choices = tuple(v for v in choices if v is not None)
            kind = node.get("type", "object")
            fmt = str(node.get("format", kind))
            if fmt.startswith("uuid"):
                fmt = "uuid"
            display, widget = _presentation(kind, fmt)
            if choices:
                display, widget = "badge", "select"
            elif kind == "array":
                items = resolve(node.get("items", {}))
                if choices := _choices(items):
                    display, widget = "tags", "multiselect"
                elif items.get("type") != "string":
                    display, widget = "json", "editor"
            result.append(
                FieldInfo(
                    name=name,
                    operators=operators_for(display, nullable, choices),
                    format=fmt,
                    label=spec.get("title") or name.replace("_", " ").capitalize(),
                    display=display,
                    widget=widget,
                    widgets=_widgets(widget, fmt),
                    required=name in parent.get("required", []),
                    nullable=nullable,
                    description=node.get("description", ""),
                    default=node.get("default"),
                    choices=choices,
                    minimum=node.get("minimum"),
                    maximum=node.get("maximum"),
                    min_length=node.get("minLength"),
                    max_length=node.get("maxLength"),
                    children=fields(node, names),
                    integer=kind == "integer",
                )
            )
        return tuple(result)

    return fields(schema, ())
