"""Cross-check references only the assembled application can resolve."""

from collections.abc import Callable, Iterator

from pydantic import BaseModel, JsonValue, TypeAdapter

from .base import Contract, name_of, same_json
from .components import (
    Action,
    Board,
    Buttons,
    Chart,
    Collection,
    Component,
    Definition,
    Extension,
    Form,
    Inspector,
    Layout,
    Metric,
    Navigation,
    Table,
    Viewer,
)
from .query import validate_query
from .schema import FieldInfo, Manifest

_PROPS = TypeAdapter(dict[str, JsonValue])


def walk(node: Component) -> Iterator[Component]:
    """Traverse the component tree, including the content of every board widget."""
    yield node
    if isinstance(node, Board):
        for widget in node.widgets:
            yield from walk(widget.content)
    if isinstance(node, Layout):
        for child in node.children:
            yield from walk(child)


def transform(app: Definition, change: Callable[[Component], Component]) -> Definition:
    """Apply a typed change once per component, visiting children before their parent."""

    def visit(node: Component) -> Component:
        if isinstance(node, Layout):
            children = tuple(visit(child) for child in node.children)
            node = node.model_copy(update={"children": children})
        elif isinstance(node, Board):
            widgets = tuple(
                tile.model_copy(update={"content": visit(tile.content)}) for tile in node.widgets
            )
            node = node.model_copy(update={"widgets": widgets})
        return change(node)

    routes = []
    for route in app.navigation:
        page = route.page.model_copy(update={"layout": visit(route.page.layout)})
        routes.append(route.model_copy(update={"page": page}))
    return app.model_copy(update={"navigation": tuple(routes)})


def _normalize(node: Extension, model: type[Contract]) -> Extension:
    """Return validated JSON props that survive saving and compiling the definition again."""

    def canonical(props: dict[str, JsonValue]) -> dict[str, JsonValue]:
        validated = model.model_validate_json(_PROPS.dump_json(props))
        result = validated.model_dump(mode="json", round_trip=True, by_alias=True)
        return _PROPS.validate_python(result)

    props = canonical(node.props)
    if not same_json(props, node.props) and not same_json(canonical(props), props):
        raise ValueError(f"Unstable extension properties for {node.name}")
    return node.model_copy(update={"props": props})


def _unique(names: list[str], allowed: set[str]) -> None:
    if len(names) != len(set(names)):
        raise ValueError(f"Duplicate field in {names}")
    if unknown := set(names) - allowed:
        raise ValueError(f"Unknown fields {sorted(unknown)}")


def validate(
    manifest: Manifest, extensions: dict[str, type[Contract]], models: dict[str, type[BaseModel]]
) -> Manifest:
    """Validate bindings and return a compiled manifest with normalized extension props."""
    paths = {r.path for r in manifest.app.navigation}

    def action(a: Action, model: str | None = None) -> None:
        op = manifest.operations.get(a.operation)
        if not op:
            raise ValueError(f"Unknown operation {a.operation}")
        if model and op.model and op.model != model:
            raise ValueError(f"{a.operation} requires {op.model}")
        if a.bulk != (op.selection == "multiple"):
            raise ValueError(f"Selection mismatch for {a.operation}")
        if any(f.required for f in op.fields):
            raise ValueError(f"Use a form for {a.operation}")

    seen = set[str]()

    def check(node: Component) -> Component:
        if isinstance(node, Board):
            if node.name in seen:
                raise ValueError(f"Duplicate board {node.name}")
            seen.add(node.name)
            if any(
                isinstance(child, Board)
                for widget in node.widgets
                for child in walk(widget.content)
            ):
                raise ValueError("Use sibling boards instead of nested boards")
            if node.model:
                model_name = name_of(node.model)
                if model_name not in models or (
                    isinstance(node.model, type) and models[model_name] is not node.model
                ):
                    raise ValueError("Unknown board model")
                validate_query(node.query, manifest.sources[model_name])
        if isinstance(node, Extension):
            if node.name not in extensions:
                raise ValueError(f"Unknown extension {node.name}")
            return _normalize(node, extensions[node.name])
        if isinstance(node, Navigation) and any(link.path not in paths for link in node.links):
            raise ValueError("Unknown navigation path")
        if isinstance(node, Buttons):
            for button in node.actions:
                action(button)
        if isinstance(node, Form):
            op = manifest.operations.get(node.operation)
            if not op:
                raise ValueError(f"Unknown operation {node.operation}")
            allowed = {field.name for field in op.fields}
            _unique([c.field for c in node.controls], allowed)
            inputs = {f.name: f for f in op.fields}
            for control in node.controls:
                info = inputs[control.field]
                if control.widget not in info.widgets:
                    raise ValueError(f"{control.widget} is incompatible with {control.field}")
            steps = [field for step in node.steps for field in step.fields]
            _unique(steps, allowed)
            if node.steps and set(steps) != allowed:
                raise ValueError("Wizard steps must cover every input exactly once")
            if node.prefill and op.selection != "single":
                raise ValueError("Prefill requires one selected record")
        if (
            not isinstance(node, (Table, Inspector, Metric, Chart, Collection, Viewer))
            or node.model is None
        ):
            return node
        name = name_of(node.model)
        if name not in manifest.sources:
            raise ValueError(f"Unknown source {name}")
        if isinstance(node.model, type) and models[name] is not node.model:
            raise ValueError("Different DTOs share a model name")
        fields = {f.name: f for f in manifest.sources[name].fields}
        check_bindings(node, fields)
        if isinstance(node, (Table, Inspector)):
            for button in node.actions:
                action(button, name)
                if isinstance(node, Table) and button.bulk and node.selection != "multiple":
                    raise ValueError("Bulk actions need multiple selection")
        return node

    return manifest.model_copy(update={"app": transform(manifest.app, check)})


def check_bindings(
    node: Table | Inspector | Chart | Collection | Viewer | Metric, fields: dict[str, FieldInfo]
) -> None:
    """Verify that the source can supply this component’s referenced fields."""
    refs: list[str | None]
    numeric = None
    if isinstance(node, (Table, Inspector)):
        _unique([c.field for c in node.columns], set(fields))
        if isinstance(node, Table) and node.filters != "auto":
            _unique(list(node.filters), set(fields))
        return
    if isinstance(node, Chart):
        refs = [node.x, node.y, node.series]
        if node.variant not in {"graph", "agent-graph"}:
            numeric = node.y
    elif isinstance(node, Collection):
        refs = [node.primary, node.secondary, node.group]
    else:
        refs = [node.field]
        if isinstance(node, Metric) and node.aggregate != "count":
            numeric = node.field
    _unique(sorted({r for r in refs if r}), set(fields))
    if numeric and fields[numeric].display != "number":
        raise ValueError(f"{numeric} must be numeric")
