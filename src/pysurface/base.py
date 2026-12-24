"""Wire primitives shared by components, queries and layout feedback."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, TypeAdapter, WithJsonSchema

MAX_SAFE_INTEGER = 2**53 - 1


def same_json(left: object, right: object) -> bool:
    """Compare nested JSON with one number type and distinct boolean values."""
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(same_json(v, right[k]) for k, v in left.items())
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            same_json(a, b) for a, b in zip(left, right, strict=True)
        )
    return left == right


def check_wire_numbers(value: object) -> None:
    """Reject JSON integers that a browser could silently round during an edit."""
    if isinstance(value, dict):
        for child in value.values():
            check_wire_numbers(child)
    elif isinstance(value, (tuple, list)):
        for child in value:
            check_wire_numbers(child)
    elif isinstance(value, (int, float)) and abs(value) > MAX_SAFE_INTEGER:
        # Floats this large are also integers in JavaScript, including exponent notation.
        raise ValueError("Large integers must be represented as strings")


class Contract(BaseModel):
    """Base for immutable wire models. Declare operation inputs as subclasses."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
        json_schema_serialization_defaults_required=True,
    )


_NAME_PATTERN = r"^[A-Za-z_][A-Za-z0-9_-]*$"
type Name = Annotated[str, Field(pattern=_NAME_PATTERN)]
NAME = TypeAdapter(Name)
PORT = TypeAdapter(Annotated[int, Field(strict=True, ge=1, le=65535)])
type Label = Annotated[str, Field(min_length=1, pattern=r"\S")]
type Path = Annotated[str, Field(pattern=r"^/[a-zA-Z0-9_/-]*$")]
type Tone = Literal["neutral", "positive", "warning", "danger", "info"]


def name_of(value: type[BaseModel] | str) -> str:
    """Use the public model name for Python declarations and serialized references alike."""
    return value if isinstance(value, str) else value.__name__


Model = Annotated[
    type[BaseModel] | Name,
    PlainSerializer(name_of, return_type=str),
    WithJsonSchema({"type": "string", "pattern": _NAME_PATTERN}),
]


type Size = Literal["xs", "sm", "md", "lg", "xl", "2xl", "3xl"]


type Alignment = Literal["start", "center", "end"]
type Spacing = Literal["tight", "normal", "airy"]


class Theme(StrEnum):
    """Choose a light or dark palette, or follow the operating system."""

    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


type Accent = Literal["blue", "violet", "teal", "amber", "rose"]
type Radius = Literal["square", "soft", "round"]


class Visual(Contract):
    """Each unset override inherits from its nearest styled parent."""

    text_size: Size | None = None
    title_size: Size | None = None
    align: Alignment | None = None
    spacing: Spacing | None = None

    theme: Theme | None = None
    accent: Accent | None = None
    radius: Radius | None = None


class Defaults(Contract):
    """Effective design policy at the root. A null title size uses the typographic scale."""

    theme: Theme = Theme.SYSTEM
    accent: Accent = "blue"
    radius: Radius = "soft"
    text_size: Size = "md"
    title_size: Size | None = None
    align: Alignment = "start"
    spacing: Spacing = "normal"

    def resolve(self, override: Visual) -> "Defaults":
        """Resolve only settings from this page or component against the parent policy."""
        return self.model_copy(
            update=override.model_dump(
                include=set(Defaults.model_fields), exclude_none=True, mode="python"
            )
        )
