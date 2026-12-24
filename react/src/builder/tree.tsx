import schema from "../generated/schema.json";
import {
  ArrowDown,
  ArrowUp,
  ChevronRight,
  Copy,
  Layers,
  Plus,
  Trash2,
} from "lucide-react";
import type { Node } from "../client";
import { same } from "../history";
import { label, move, type Path } from "./project";
import { human } from "./fields";

type TreeProps = {
  node: Node;
  path: Path;
  selected: Path;
  pick: (path: Path, type: string) => void;
  insert: (path: Path) => void;
  replace: (path: Path, value: Node) => void;
};
function containsBoard(node: Node): boolean {
  return (
    node.kind === "board" ||
    (node.kind === "layout" && node.children.some(containsBoard))
  );
}

export function canInsert(node: Node) {
  return node.kind === "layout"
    ? !["split", "sidebar"].includes(node.variant)
    : node.kind === "board" &&
        node.widgets.length < schema.$defs.Board.properties.widgets.maxItems;
}
export function Tree(props: TreeProps) {
  const { node, path, selected, pick, insert, replace } = props;
  const container = node.kind === "layout" || node.kind === "board";
  const children =
    node.kind === "layout"
      ? node.children
      : node.kind === "board"
        ? node.widgets.map((w) => w.content)
        : [];
  function edit(i: number, action: "delete" | "copy" | number) {
    function transform<T>(items: T[]): T[] {
      if (typeof action === "number") return move(items, i, i + action);
      if (action === "delete") return items.filter((_, j) => i !== j);
      return [...items.slice(0, i + 1), items[i]!, ...items.slice(i + 1)];
    }
    if (node.kind === "layout") {
      const labels = node.labels.length ? transform(node.labels) : [];
      replace(path, { ...node, labels, children: transform(node.children) });
    }
    if (node.kind === "board")
      replace(path, { ...node, widgets: transform(node.widgets) });
  }
  return (
    <div className="pysurface-builder-tree">
      <div className="pysurface-builder-row">
        <button
          className="pysurface-builder-item"
          aria-pressed={same(path, selected)}
          onClick={() => pick(path, node.kind)}
        >
          {container ? <Layers size={15} /> : <ChevronRight size={15} />}
          <span>{human(label(node))}</span>
        </button>
        {canInsert(node) && (
          <button
            title="Insert here"
            aria-label={"Add to " + label(node)}
            onClick={() => insert(path)}
          >
            <Plus size={15} />
          </button>
        )}
      </div>
      {children.map((child, i) => {
        const widget = node.kind === "board" ? node.widgets[i] : undefined;
        const wrapper: Path = [...path, widget ? "widgets" : "children", i];
        const childPath = widget ? [...wrapper, "content"] : wrapper;
        const current = same(selected, childPath) || same(wrapper, selected);
        return (
          <div key={i} className="pysurface-builder-branch">
            {widget && (
              <button
                className="pysurface-builder-item"
                aria-pressed={same(wrapper, selected)}
                onClick={() => pick(wrapper, "Tile")}
              >
                {widget.title} · {widget.span}/12
              </button>
            )}
            <Tree {...props} node={child} path={childPath} />
            {current && (
              <div className="pysurface-builder-actions">
                <button
                  aria-label="Move up"
                  disabled={!i}
                  onClick={() => edit(i, -1)}
                >
                  <ArrowUp size={14} />
                </button>
                <button
                  aria-label="Move down"
                  disabled={i === children.length - 1}
                  onClick={() => edit(i, 1)}
                >
                  <ArrowDown size={14} />
                </button>
                {!widget && canInsert(node) && !containsBoard(child) && (
                  <button
                    aria-label="Duplicate component"
                    onClick={() => edit(i, "copy")}
                  >
                    <Copy size={14} />
                  </button>
                )}
                <button
                  aria-label="Remove component"
                  disabled={
                    node.kind === "layout"
                      ? !canInsert(node) ||
                        (node.variant !== "stack" && children.length === 1)
                      : children.length === 1
                  }
                  onClick={() => edit(i, "delete")}
                >
                  <Trash2 size={14} />
                </button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
