"""Declarative, JSON-only controls. Every node has a stable discriminator."""

from typing import Annotated, Literal, Self

from pydantic import (
    Field,
    JsonValue,
    model_validator,
)

from .base import MAX_SAFE_INTEGER, Contract, Defaults, Label, Model, Name, Path, Size, Tone, Visual
from .query import Query

type Display = Literal[
    "auto",
    "text",
    "number",
    "badge",
    "timestamp",
    "link",
    "tags",
    "boolean",
    "identifier",
    "markdown",
    "json",
    "progress",
    "code",
]
type Widget = Literal[
    "auto",
    "input",
    "textarea",
    "editor",
    "select",
    "radio",
    "multiselect",
    "time",
    "checkbox",
    "switch",
    "number",
    "date",
    "datetime",
    "tags",
    "url",
    "email",
    "password",
    "range",
    "color",
    "object",
]


class Column(Contract):
    """Customize a public field’s label, size, formatter and value tones."""

    text_size: Size | None = None
    field: Name
    label: Label | None = None
    display: Display = "auto"
    tones: dict[str, Tone] = Field(default_factory=dict)


class Control(Contract):
    """Customize one input. Its required status and constraints come from the command DTO."""

    field: Name
    widget: Widget = "auto"
    label: Label | None = None
    placeholder: str = ""
    help: str = ""


class Action(Contract):
    """Bind an intent to a declared operation. Selection comes from the model."""

    label: Label
    operation: Name
    confirm: Label | None = None
    tone: Tone = "neutral"
    bulk: bool = False


class Link(Contract):
    """Point to a declared local page by path."""

    label: Label
    path: Path


class Layout(Visual):
    """Arrange children with a typed layout variant. Prefer stack, grid or split for common cases."""

    kind: Literal["layout"] = "layout"
    variant: Literal[
        "stack",
        "grid",
        "split",
        "container",
        "sidebar",
        "tabs",
        "accordion",
        "row",
        "dialog",
        "drawer",
        "card",
    ]
    children: tuple["Component", ...] = ()
    title: str = ""
    labels: tuple[Label, ...] = ()
    columns: int = Field(default=2, ge=1, le=12)

    @model_validator(mode="after")
    def check_slots(self) -> Self:
        if not self.children and self.variant != "stack":
            raise ValueError("Only a stack may be empty")
        if self.variant in {"tabs", "accordion"} and len(self.labels) != len(self.children):
            raise ValueError("Each panel needs a label")
        if self.variant in {"dialog", "drawer"} and not self.title:
            raise ValueError("Provide the trigger label as title")
        if self.variant in {"split", "sidebar"} and len(self.children) != 2:
            raise ValueError("This layout needs exactly two panels")
        return self


type TextVariant = Literal[
    "markdown",
    "heading",
    "paragraph",
    "caption",
    "badge",
    "quote",
    "divider",
    "alert",
    "toast",
    "skeleton",
    "avatar",
]


class Text(Visual):
    """Present a literal value as a paragraph, heading, Markdown or another text variant."""

    kind: Literal["text"] = "text"
    value: str
    variant: TextVariant = "paragraph"
    tone: Tone = "neutral"


class Navigation(Visual):
    """Link to named local routes using the selected navigation style."""

    kind: Literal["navigation"] = "navigation"
    variant: Literal["breadcrumbs", "menu", "sidebar", "palette", "links"] = "links"
    links: tuple[Link, ...] = Field(min_length=1)
    title: Label = "Navigate"


class Table(Visual):
    """Show rows of one model. Use columns to limit fields or override their formatting."""

    kind: Literal["table"] = "table"
    model: Model
    title: str = ""
    columns: tuple[Column, ...] = ()
    filters: tuple[Name, ...] | Literal["auto"] = "auto"
    searchable: bool = True
    sortable: bool = True
    selection: Literal["single", "multiple", "none"] = "single"
    pagination: int = Field(default=25, ge=1, le=500)
    density: Literal["normal", "compact"] = "normal"
    actions: tuple[Action, ...] = ()


class Inspector(Visual):
    """Present the selected record and any available record commands."""

    kind: Literal["inspector"] = "inspector"
    model: Model
    title: str = "Details"
    columns: tuple[Column, ...] = ()
    actions: tuple[Action, ...] = ()


class Buttons(Visual):
    """Render command triggers in a toolbar, approval panel or button group."""

    kind: Literal["buttons"] = "buttons"
    actions: tuple[Action, ...] = Field(min_length=1)
    variant: Literal["buttons", "dropdown", "approval"] = "buttons"
    title: Label = "Actions"


class Step(Contract):
    """Group form fields into a named stage of a wizard."""

    title: Label
    fields: tuple[Name, ...] = Field(min_length=1)


class Form(Visual):
    """The operation input supplies the default controls and constraints."""

    kind: Literal["form"] = "form"
    operation: Name
    title: str = ""
    submit: Label = "Save"
    controls: tuple[Control, ...] = ()
    steps: tuple[Step, ...] = ()
    confirm: Label | None = None
    prefill: bool = False


type CollectionVariant = Literal[
    "list", "tree", "timeline", "kanban", "chat", "logs", "tool-calls", "history"
]


class Collection(Visual):
    """Project records into cards, a list, a timeline or a grouped view."""

    kind: Literal["collection"] = "collection"
    model: Model
    variant: CollectionVariant
    primary: Name
    secondary: Name | None = None
    group: Name | None = None
    title: str = ""

    @model_validator(mode="after")
    def check_group(self) -> Self:
        if self.variant in {"tree", "kanban"} and not self.group:
            raise ValueError("Choose a parent key or grouping field")
        return self


class Chart(Visual):
    """Plot fields from one model. Graph variants interpret x and y as endpoints."""

    kind: Literal["chart"] = "chart"
    variant: Literal["line", "bar", "pie", "heatmap", "graph", "agent-graph"]
    model: Model
    title: Label
    x: Name
    y: Name
    series: Name | None = None


class Metric(Visual):
    kind: Literal["metric"] = "metric"
    title: Label
    model: Model
    aggregate: Literal["count", "sum", "mean", "min", "max"] = "count"
    field: Name | None = None
    equals: str | None = None
    unit: str = ""
    tone: Tone = "neutral"

    @model_validator(mode="after")
    def check_measure(self) -> Self:
        if (self.aggregate != "count" or self.equals is not None) and not self.field:
            raise ValueError("Provide a field for this metric")
        if self.aggregate != "count" and self.equals is not None:
            raise ValueError("Only count accepts equals")
        return self


class Viewer(Visual):
    """Display static content or bind to a selected record."""

    kind: Literal["viewer"] = "viewer"
    variant: Literal["code", "json", "diff", "terminal", "summary", "tool-call", "logs"]
    title: str = ""
    model: Model | None = None
    field: Name | None = None
    value: JsonValue = None
    before: str = ""

    @model_validator(mode="after")
    def check_binding(self) -> Self:
        if (self.model is None) != (self.field is None):
            raise ValueError("Supply both model and field")
        return self


class Progress(Visual):
    """Represent a labeled completion percentage."""

    kind: Literal["progress"] = "progress"
    title: Label
    value: float = Field(ge=0, le=100)


class Workflow(Visual):
    """Show the current position in an ordered set of steps."""

    kind: Literal["workflow"] = "workflow"
    variant: Literal["stepper", "pipeline"] = "stepper"
    steps: tuple[Label, ...] = Field(min_length=1)
    current: int = Field(ge=0)
    title: str = ""

    @model_validator(mode="after")
    def check_position(self) -> Self:
        if self.current >= len(self.steps):
            raise ValueError("Current step is outside this workflow")
        return self


class Extension(Visual):
    """Pass typed JSON properties to the host’s optional React extension renderer."""

    kind: Literal["extension"] = "extension"
    name: Name
    props: dict[str, JsonValue]


class Placement(Contract):
    """User-editable widget position and visibility. Tuple order determines flow."""

    key: Name
    span: int = Field(default=6, ge=1, le=12, strict=True)
    height: int = Field(default=1, ge=1, le=8, strict=True)
    collapsed: bool = Field(default=False, strict=True)
    hidden: bool = Field(default=False, strict=True)


class Tile(Placement):
    """Pair component content with an initial placement and immutable editing bounds."""

    title: Label
    content: "Component"
    locked: bool = False
    min_span: int = Field(default=1, ge=1, le=12)
    max_span: int = Field(default=12, ge=1, le=12)

    @model_validator(mode="after")
    def check_span(self) -> Self:
        if not self.min_span <= self.span <= self.max_span:
            raise ValueError("Widget span is outside its allowed range")
        return self


class Board(Visual):
    """A named set of widgets with optional server queries and personal layout."""

    kind: Literal["board"] = "board"
    name: Name
    widgets: tuple[Tile, ...] = Field(min_length=1, max_length=64)
    model: Model | None = None
    query: Query = Field(default_factory=Query)
    editable: bool = True
    edition: int = Field(default=1, ge=1, le=MAX_SAFE_INTEGER, strict=True)

    @model_validator(mode="after")
    def check_widgets(self) -> Self:
        if len({t.key for t in self.widgets}) != len(self.widgets):
            raise ValueError("Duplicate widget key")
        if all(t.hidden for t in self.widgets):
            raise ValueError("Keep at least one widget visible")
        if self.model is None and self.query != Query():
            raise ValueError("Set a model to run a query")
        return self


type Component = Annotated[
    Board
    | Layout
    | Text
    | Navigation
    | Table
    | Inspector
    | Buttons
    | Form
    | Collection
    | Chart
    | Metric
    | Viewer
    | Progress
    | Workflow
    | Extension,
    Field(discriminator="kind"),
]
Layout.model_rebuild()
Tile.model_rebuild()
Board.model_rebuild()


class Page(Visual):
    """Set a page heading, optional description and root component."""

    title: Label
    layout: Component
    description: str = ""


class Route(Contract):
    """Assign a unique local path to a page."""

    path: Path
    page: Page


class Definition(Contract):
    """A deployable site. Visual policies live in defaults. Only local overrides belong on nodes."""

    version: Literal[1] = 1
    title: Label
    defaults: Defaults = Field(default_factory=Defaults)
    header: bool = True
    breadcrumbs: bool = False
    page_titles: bool = True
    theme_switch: bool = False
    navigation: tuple[Route, ...] = Field(min_length=1)

    @classmethod
    def empty(cls, title: str) -> Self:
        """Initialize one empty root page without inserting any user content."""
        return cls(
            title=title,
            navigation=(Route(path="/", page=Page(title=title, layout=Layout(variant="stack"))),),
        )

    @model_validator(mode="after")
    def unique_paths(self) -> Self:
        paths = [route.path for route in self.navigation]
        if len(paths) != len(set(paths)) or any(path.startswith("//") for path in paths):
            raise ValueError("Use unique local paths")
        return self
