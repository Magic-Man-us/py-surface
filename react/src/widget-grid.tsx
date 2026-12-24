import limits from "./generated/limits.json";
import { useRef, useState, type ReactNode, type PointerEvent } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ChevronDown,
  ChevronUp,
  EyeOff,
  GripVertical,
  Maximize2,
  Minimize2,
  LockKeyhole,
} from "lucide-react";
import type { Schema, Node, BoardState } from "./client.js";

export type BoardProps = {
  board: Schema["Board"];
  render: (node: Node) => ReactNode;
};
type Layout = BoardState["layout"];
type Position = Layout[number];
type Drag = { key: string; pointer: number; target?: string };
function range(min: number, max: number) {
  return Array.from({ length: max - min + 1 }, (_, i) => min + i);
}

/** Reorder only visible, unlocked slots. Locked tiles retain their absolute indices. */
export function WidgetGrid({
  board,
  render,
  layout,
  change,
  editing,
}: BoardProps & {
  layout: Layout;
  change: (value: Layout) => void;
  editing: boolean;
}) {
  const [focus, zoom] = useState<string>();
  const [drag, setDrag] = useState<Drag>();
  const [notice, announce] = useState("");
  const grid = useRef<HTMLDivElement>(null);
  const tiles = new Map(board.widgets.map((tile) => [tile.key, tile]));
  const visible = layout.filter((p) => !p.hidden);
  const movable = visible.filter((p) => !tiles.get(p.key)!.locked);
  const expanded = visible.find((p) => p.key === focus);
  const edit = editing && !expanded;
  function patch(key: string, values: Partial<Position>) {
    change(layout.map((p) => (p.key === key ? { ...p, ...values } : p)));
  }
  function move(key: string, target?: string) {
    const from = movable.findIndex((p) => p.key === key),
      to = movable.findIndex((p) => p.key === target);
    if (from === to || from < 0 || to < 0) return;
    const order = [...movable];
    order.splice(to, 0, ...order.splice(from, 1));
    let i = 0;
    change(
      layout.map((p) =>
        p.hidden || tiles.get(p.key)!.locked ? p : order[i++]!,
      ),
    );
    announce(
      tiles.get(key)!.title +
        " moved to position " +
        (to + 1) +
        " among movable widgets.",
    );
  }
  function over(e: PointerEvent) {
    const target = document
      .elementFromPoint(e.clientX, e.clientY)
      ?.closest<HTMLElement>("[data-tile]");
    if (!target || target.parentElement !== grid.current) return;
    return movable.find((p) => p.key === target.dataset.tile)?.key;
  }
  return (
    <div
      className="pysurface-stack"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          zoom(undefined);
          setDrag(undefined);
        }
      }}
    >
      <span className="pysurface-sr" role="status">
        {notice}
      </span>
      {edit && (
        <div className="pysurface-tools">
          <small>
            Drag the grip or use the arrows to move widgets. Width uses a
            12-column grid.
          </small>
          {layout
            .filter((p) => p.hidden && !tiles.get(p.key)!.locked)
            .map((p) => (
              <button
                key={p.key}
                onClick={() => patch(p.key, { hidden: false })}
              >
                Show {tiles.get(p.key)!.title}
              </button>
            ))}
        </div>
      )}
      <div ref={grid} className="pysurface-widget-grid">
        {layout.map((p) => {
          const tile = tiles.get(p.key)!;
          const i = movable.indexOf(p);
          const active = p === expanded;
          const controls = edit && !tile.locked;
          const closed = p.collapsed && !active;
          return (
            <section
              key={p.key}
              data-tile={p.key}
              data-target={drag?.target === p.key}
              hidden={p.hidden || (!!expanded && !active)}
              className="pysurface-card pysurface-tile"
              aria-label={tile.title}
              style={{
                gridColumn: "span " + (active ? 12 : p.span),
                minHeight: closed ? undefined : (p.height - 1) * 90 + "px",
              }}
            >
              <div className="pysurface-bar">
                <div className="pysurface-tools">
                  {controls && (
                    <span
                      className="pysurface-grip"
                      aria-hidden="true"
                      onPointerDown={(e) => {
                        if (!e.isPrimary || e.button !== 0) return;
                        e.currentTarget.setPointerCapture(e.pointerId);
                        setDrag({ key: p.key, pointer: e.pointerId });
                      }}
                      onPointerMove={(e) => {
                        if (drag?.pointer === e.pointerId)
                          setDrag({ ...drag, target: over(e) });
                      }}
                      onPointerUp={(e) => {
                        if (drag?.pointer === e.pointerId)
                          move(drag.key, over(e));
                        setDrag(undefined);
                      }}
                      onLostPointerCapture={() => setDrag(undefined)}
                      onPointerCancel={() => setDrag(undefined)}
                    >
                      <GripVertical size={20} />
                    </span>
                  )}
                  {tile.locked && <LockKeyhole size={15} />}
                  <h2>{tile.title}</h2>
                </div>
                <div className="pysurface-tools">
                  {controls && (
                    <>
                      <button
                        disabled={i <= 0}
                        aria-label={"Move " + tile.title + " earlier"}
                        onClick={() => move(p.key, movable[i - 1]?.key)}
                      >
                        <ArrowLeft size={16} />
                      </button>
                      <button
                        disabled={i === movable.length - 1}
                        aria-label={"Move " + tile.title + " later"}
                        onClick={() => move(p.key, movable[i + 1]?.key)}
                      >
                        <ArrowRight size={16} />
                      </button>
                      <button
                        aria-label={"Hide " + tile.title}
                        disabled={visible.length === 1}
                        onClick={() => patch(p.key, { hidden: true })}
                      >
                        <EyeOff size={16} />
                      </button>
                    </>
                  )}
                  {board.editable && !tile.locked && !expanded && (
                    <button
                      aria-label={
                        (closed ? "Expand " : "Collapse ") + tile.title
                      }
                      aria-expanded={!closed}
                      onClick={() => patch(p.key, { collapsed: !p.collapsed })}
                    >
                      {closed ? (
                        <ChevronDown size={16} />
                      ) : (
                        <ChevronUp size={16} />
                      )}
                    </button>
                  )}
                  <button
                    aria-label={(active ? "Restore " : "Focus ") + tile.title}
                    onClick={() => zoom(active ? undefined : p.key)}
                  >
                    {active ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
                  </button>
                </div>
              </div>
              {controls && (
                <div className="pysurface-tools">
                  <label>
                    Width{" "}
                    <select
                      aria-label={tile.title + " width"}
                      value={p.span}
                      onChange={(e) =>
                        patch(p.key, { span: Number(e.target.value) })
                      }
                    >
                      {range(tile.min_span, tile.max_span).map((n) => (
                        <option key={n} value={n}>
                          {n} / 12
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Height{" "}
                    <select
                      aria-label={tile.title + " height"}
                      value={p.height}
                      onChange={(e) =>
                        patch(p.key, { height: Number(e.target.value) })
                      }
                    >
                      {range(1, limits.height).map((n) => (
                        <option key={n} value={n}>
                          {n === 1 ? "Auto" : n + " units"}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              )}
              <div hidden={closed} className="pysurface-tile-body">
                {render(tile.content)}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
