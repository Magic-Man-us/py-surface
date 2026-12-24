"""Reconcile checked definitions without ever publishing during recovery."""

from pydantic import JsonValue

from .base import Contract, name_of, same_json
from .components import Board, Definition
from .drafts import BoardEdit, Draft, InspectorEdit
from .layouts import apply_layout
from .project import Project, Snapshot
from .schema import Manifest
from .validate import walk


class Recovery(Contract):
    """The latest saved snapshot and a separately validated candidate for review."""

    saved: Snapshot
    manifest: Manifest
    route: str
    edit: InspectorEdit | BoardEdit | None
    conflicts: tuple[str, ...]


def _merge(
    base: JsonValue, mine: JsonValue, disk: JsonValue, conflicts: list[str], path: str
) -> JsonValue:
    """Combine disjoint changes. Do not infer identity from position in an unkeyed list."""
    if same_json(mine, base):
        return disk
    if same_json(disk, base) or same_json(mine, disk):
        return mine
    if (
        isinstance(base, dict)
        and isinstance(mine, dict)
        and isinstance(disk, dict)
        and base.keys() == mine.keys() == disk.keys()
        and base.get("kind") == mine.get("kind") == disk.get("kind")
    ):
        return {k: _merge(v, mine[k], disk[k], conflicts, f"{path}.{k}") for k, v in base.items()}
    if isinstance(base, list) and isinstance(mine, list) and isinstance(disk, list):
        for key in ("path", "key"):
            if all(
                isinstance(v, dict) and isinstance(v.get(key), str)
                for seq in (base, mine, disk)
                for v in seq
            ):
                identities = [
                    [v[key] for v in seq if isinstance(v, dict)] for seq in (base, mine, disk)
                ]
                if identities[0] == identities[1] == identities[2] and len(
                    set(identities[0])
                ) == len(base):
                    return [
                        _merge(a, b, c, conflicts, f"{path}[{i}]")
                        for i, (a, b, c) in enumerate(zip(base, mine, disk, strict=True))
                    ]
    conflicts.append(path)
    return mine


def _edit_target(draft: Draft, manifest: Manifest) -> dict[str, JsonValue] | None:
    """Validate and identify what an unfinished edit would replace on application."""
    edit = draft.edit
    if edit is None:
        return None
    routes = manifest.app.navigation
    index = next((i for i, route in enumerate(routes) if route.path == draft.route), None)
    if index is None:
        raise ValueError("The edited page no longer exists")
    if isinstance(edit, InspectorEdit):
        # Paths in the editor use positions. Never apply a saved input to a
        # different route just because its controls happen to be identical.
        if edit.path[:1] == ("navigation",) and edit.path[1:2] != (index,):
            raise ValueError("The edited page moved")
        target: object = manifest.app.model_dump(mode="json")
        for part in edit.path:
            if isinstance(target, dict) and isinstance(part, str) and part in target:
                target = target[part]
                continue
            if isinstance(target, list) and isinstance(part, int) and part < len(target):
                target = target[part]
                continue
            raise ValueError("Unknown inspector target")
        if not isinstance(target, dict) or not edit.panel.strip():
            raise ValueError("Invalid inspector target")
        # Site settings and defaults update individual fields. Other inspector
        # panels can replace a whole node, including a positional child.
        if edit.panel in {"Definition", "Defaults"}:
            target = {key: target.get(key) for key in edit.values}
        return target
    board = next(
        (
            n
            for n in walk(routes[index].page.layout)
            if isinstance(n, Board) and n.name == edit.state.name
        ),
        None,
    )
    if not board:
        raise ValueError("The edited board no longer exists")
    apply_layout(board, edit.state)
    if board.model:
        source = manifest.sources[name_of(board.model)]
        fields = {f.name for f in source.fields if f.operators}
        for query in (edit.state.query, edit.pending):
            if query and (
                any(rule.field not in fields for group in query.groups for rule in group.rules)
                or any(sort.field not in fields for sort in query.sort)
            ):
                raise ValueError("The draft references a missing query field")
    return board.model_dump(mode="json")


def recover(project: Project, saved: Snapshot, draft: Draft) -> Recovery:
    """Preserve unfinished input and flag changes that require an explicit decision."""
    conflicts: list[str] = []
    manifest = project.service.compile(draft.definition) if draft.edit else None
    target = _edit_target(draft, manifest) if manifest else None
    disk = saved.manifest.app
    if saved.revision != draft.revision:
        merged = _merge(
            draft.base.model_dump(mode="json"),
            draft.definition.model_dump(mode="json"),
            disk.model_dump(mode="json"),
            conflicts,
            "definition",
        )
        try:
            candidate = project.service.compile(Definition.model_validate(merged))
            if same_json(target, _edit_target(draft, candidate)):
                manifest = candidate
            else:
                conflicts.append("Unfinished edit overlaps file changes. Restore the whole draft.")
        except ValueError:
            conflicts.append("Combined changes are incompatible. Restore the whole draft.")
    return Recovery(
        saved=saved,
        manifest=manifest or project.service.compile(draft.definition),
        route=draft.route,
        edit=draft.edit,
        conflicts=tuple(conflicts),
    )
