import { useState, useEffect, useContext, useLayoutEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Settings2, Undo2, Redo2, Save, Braces } from "lucide-react";
import {
  validateRows,
  type BoardState,
  type QuerySpec,
  type Schema,
} from "./client.js";
import { BoardEdit, Context, usePySurface } from "./context.js";
import { WidgetGrid, type BoardProps } from "./widget-grid.js";
import { useHistory, same } from "./history.js";
import { QueryBuilder } from "./query-builder.js";

function defaults(board: Schema["Board"]): BoardState {
  return {
    name: board.name,
    edition: board.edition,
    revision: 0,
    query: board.query,
    layout: board.widgets.map(({ key, span, height, hidden, collapsed }) => ({
      key,
      span,
      height,
      hidden,
      collapsed,
    })),
  };
}

function download(view: BoardState) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([JSON.stringify(view, null, 2)], { type: "application/json" }),
  );
  link.download = view.name + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

export function Studio(props: BoardProps) {
  const { api, manifest } = usePySurface();
  const client = useQueryClient();
  const { board } = props;
  const active = useContext(BoardEdit)?.active;
  const enabled =
    manifest.persistent_layouts && board.editable && !!api.load && !!api.save;
  const key = ["layout", board.name, board.edition];
  const saved = useQuery({
    queryKey: key,
    enabled,
    queryFn: ({ signal }) => api.load!(board.name, signal),
  });
  const [error, report] = useState("");
  const [saving, busy] = useState(false);
  async function save(view: BoardState) {
    if (!enabled || saving) return;
    busy(true);
    try {
      const result = await api.save!(view);
      client.setQueryData(key, result);
      report("");
    } catch (e) {
      report(e instanceof Error ? e.message : "Could not save this view.");
    } finally {
      busy(false);
    }
  }
  if (enabled && !saved.data)
    return saved.error ? (
      <p role="alert">
        {saved.error.message}{" "}
        <button onClick={() => void saved.refetch()}>Retry</button>
      </p>
    ) : (
      <p role="status">Loading view…</p>
    );
  const blocked = saving || (!!active && active !== board.name);
  const initial = saved.data ?? defaults(board);
  return (
    <div className="pysurface-stack">
      {error && (
        <div role="alert" className="pysurface-message">
          {error}{" "}
          <button
            onClick={async () => {
              const fresh = await saved.refetch();
              report(fresh.error?.message ?? "");
            }}
          >
            Reload saved view
          </button>
        </div>
      )}
      <fieldset className="pysurface-editor" disabled={blocked}>
        <Editor
          {...props}
          initial={initial}
          blocked={blocked}
          save={enabled ? save : undefined}
        />
      </fieldset>
    </div>
  );
}

function Editor({
  initial,
  blocked,
  save,
  ...props
}: BoardProps & {
  initial: BoardState;
  blocked: boolean;
  save?: (s: BoardState) => Promise<void>;
}) {
  const { board } = props;
  const canvas = useContext(BoardEdit);
  const restored =
    canvas?.active === board.name ? canvas.checkpoint : undefined;
  const { current, push, undo, redo } = useHistory(
    restored?.state ?? initial,
    initial.revision,
  );
  function change(patch: Partial<BoardState>) {
    if (!blocked) push({ ...current, ...patch });
  }
  const [editing, edit] = useState(!!restored && board.editable);
  const [inspect, toggle] = useState(false);
  const parent = usePySurface();
  const { api, manifest, refreshMs } = parent;
  const model = board.model;
  const source = model ? manifest.sources[model] : undefined;
  const [offset, page] = useState(0);
  const [selection, choose] = useState<string[]>([]);
  const client = useQueryClient();
  const spec = current.query;
  const [draft, setDraft] = useState<QuerySpec | undefined>(
    restored?.pending ?? undefined,
  );
  const pending = !!draft && !same(draft, spec);
  const query = useQuery({
    queryKey: ["data", model, "board", board.name, spec, offset],
    enabled: !!source,
    refetchInterval: refreshMs,
    staleTime: 0,
    queryFn: async ({ signal }) => {
      if (!model || !source || !api.query)
        throw Error("A query transport is required.");
      const result = await api.query(board, source, spec, offset, signal);
      validateRows(model, source, result.rows);
      if (
        !Number.isSafeInteger(result.total) ||
        result.total < 0 ||
        result.rows.length !==
          Math.max(0, Math.min(spec.limit, result.total - offset))
      )
        throw Error("Invalid result window.");
      return result;
    },
  });
  useEffect(() => {
    if (model && source)
      return api.subscribe?.(
        model,
        () => void client.invalidateQueries({ queryKey: ["data", model] }),
        source.live,
      );
  }, [model, source, api, client]);
  useEffect(() => {
    if (query.data && offset && offset >= query.data.total) page(0);
  }, [query.data, offset]);
  const rows = query.data?.rows ?? [];
  const total = query.data?.total ?? 0;
  const keys = selection.filter((key) =>
    rows.some((row) => String(row[source!.key]) === key),
  );
  function navigate(offset: number) {
    page(offset);
  }
  function run(next: QuerySpec) {
    setDraft(undefined);
    if (!offset && same(next, spec)) void query.refetch();
    navigate(0);
    change({ query: next });
  }
  const dirty = !same(current, initial);
  const cannotSave =
    !dirty ||
    pending ||
    query.isError ||
    (!!source && (query.isPending || query.isFetching));
  const applyLayout = canvas?.applyLayout ?? api.applyLayout;
  useLayoutEffect(() => {
    if (!canvas || blocked) return;
    const next: Schema["BoardEdit"] | undefined =
      pending || dirty
        ? {
            kind: "board",
            state: current,
            pending: pending && draft ? draft : null,
          }
        : undefined;
    if (!same(next, canvas.checkpoint)) canvas.set(next);
  }, [canvas, pending, dirty, current, draft, blocked]);
  return (
    <div className="pysurface-stack">
      <div className="pysurface-bar">
        <div className="pysurface-tools">
          {board.editable && (
            <button aria-pressed={editing} onClick={() => edit(!editing)}>
              <Settings2 size={16} />
              {editing ? "Done editing" : "Edit layout"}
            </button>
          )}
          <button
            aria-label="Undo"
            disabled={!undo}
            onClick={() => {
              navigate(0);
              setDraft(undefined);
              undo?.();
            }}
          >
            <Undo2 size={16} />
          </button>
          <button
            aria-label="Redo"
            disabled={!redo}
            onClick={() => {
              navigate(0);
              setDraft(undefined);
              redo?.();
            }}
          >
            <Redo2 size={16} />
          </button>
          <button
            onClick={() => {
              navigate(0);
              setDraft(undefined);
              change({ ...defaults(board), revision: initial.revision });
            }}
          >
            Reset
          </button>
          {(dirty || pending) && (
            <button
              onClick={() => {
                navigate(0);
                setDraft(undefined);
                change(initial);
              }}
            >
              Discard
            </button>
          )}
        </div>
        <div className="pysurface-tools">
          <small role="status">
            {pending || dirty
              ? "Unsaved changes"
              : initial.revision
                ? "Saved revision " + initial.revision
                : "Default view"}
          </small>
          <button onClick={() => toggle(!inspect)} aria-expanded={inspect}>
            <Braces size={16} />
            Inspect JSON
          </button>
          <button disabled={pending} onClick={() => download(current)}>
            <Download size={16} />
            Export JSON
          </button>
          {applyLayout && (
            <button disabled={cannotSave} onClick={() => applyLayout(current)}>
              Use layout in definition
            </button>
          )}
          {save && (
            <button
              className="primary"
              disabled={cannotSave}
              onClick={() => void save(current)}
            >
              <Save size={15} />
              Save view
            </button>
          )}
        </div>
      </div>
      {inspect && (
        <pre tabIndex={0} className="pysurface-card">
          {JSON.stringify(current, null, 2)}
        </pre>
      )}
      {source && (
        <>
          <QueryBuilder
            draft={draft ?? spec}
            set={setDraft}
            pending={pending}
            source={source}
            value={spec}
            apply={run}
          />
          <div className="pysurface-bar">
            <span role="status">
              {query.isFetching
                ? "Loading…"
                : query.isError && !query.data
                  ? "Results unavailable"
                  : total === 1
                    ? "1 result"
                    : total
                      ? offset +
                        1 +
                        "–" +
                        (offset + rows.length) +
                        " of " +
                        total +
                        " results"
                      : "No results"}
            </span>
            <div className="pysurface-tools">
              <button
                disabled={!offset}
                onClick={() => navigate(Math.max(0, offset - spec.limit))}
              >
                Previous page
              </button>
              <button
                disabled={offset + spec.limit >= total}
                onClick={() => navigate(offset + spec.limit)}
              >
                Next page
              </button>
            </div>
          </div>
        </>
      )}
      {query.error && (
        <div role="alert">
          {query.error.message}{" "}
          <button onClick={() => void query.refetch()}>Retry</button>
        </div>
      )}
      {(!query.error || query.data) && (
        <Context.Provider
          value={
            model
              ? {
                  ...parent,
                  pending: parent.pending || query.isError,
                  data: { ...parent.data, [model]: rows },
                  selected: { ...parent.selected, [model]: keys },
                  choose: (name, ids) =>
                    name === model ? choose(ids) : parent.choose(name, ids),
                  run: (op, values) =>
                    query.isError
                      ? Promise.resolve(false)
                      : parent.run(
                          op,
                          values,
                          manifest.operations[op]?.model === model
                            ? keys
                            : undefined,
                        ),
                }
              : parent
          }
        >
          <WidgetGrid
            {...props}
            editing={editing && !blocked}
            layout={current.layout}
            change={(layout) => change({ layout })}
          />
        </Context.Provider>
      )}
    </div>
  );
}
