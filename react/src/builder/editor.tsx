import { useState, useMemo, useEffect } from "react";
import {
  ArrowUpRight,
  Braces,
  Download,
  FilePlus2,
  PanelsTopLeft,
  Redo2,
  Save,
  Settings2,
  Undo2,
  Plus,
  SlidersHorizontal,
} from "lucide-react";
import { BoardEdit } from "../context";
import { Application } from "../runtime";
import { isRow } from "../client";
import {
  builderClient,
  renameRoute,
  replace,
  type BuilderClient,
  type Snapshot,
} from "./project";
import type { Connection } from "../session";
import type { Checkpoints, Resume } from "./checkpoints";
import { RecoveryShelf } from "./recovery";
import { useInspectorDraft } from "./inspector-draft";
import { Fields, DocumentEditor, human } from "./fields";
import { Insert } from "./insert";
import { Tree, canInsert } from "./tree";
import { useEditor, errorText } from "./use-editor";
import "./style.css";

export function Editor({ connection }: { connection: Connection }) {
  const client = useMemo(() => builderClient(connection), [connection]);

  const [resume, recover] = useState<Resume>();
  const [initial, set] = useState<Snapshot>();
  const [error, report] = useState("");
  useEffect(() => {
    client
      .project()
      .then(set)
      .catch((e) => report(errorText(e)));
  }, [client]);
  return initial ? (
    <Workspace
      key={resume ? resume.receipt.id + resume.receipt.sequence : "editor"}
      initial={resume?.recovery.saved ?? initial}
      client={client}
      store={client.store}
      resume={resume}
      recover={(value) => {
        const route = value.recovery.route;
        const url = new URL(location.href);
        url.searchParams.delete("draft");
        url.hash = route;
        window.history.replaceState(null, "", url);
        recover(value);
      }}
    />
  ) : (
    <main className="pysurface-builder">
      {error ? (
        <p role="alert">{error}</p>
      ) : (
        <p role="status">Opening configuration…</p>
      )}
    </main>
  );
}

function Workspace({
  initial,
  client,
  store,
  resume,
  recover,
}: {
  initial: Snapshot;
  client: BuilderClient;
  store: Checkpoints;
  resume?: Resume;
  recover: (v: Resume) => void;
}) {
  const state = useEditor(initial, client, store, resume);
  const {
    saved,
    route,
    target,
    app,
    root,
    page,
    defaults,
    locked,
    busy,
    draft,
    dirty,
    undo,
    redo,
    save,
    exportFile,
    pick,
    accept,
    showPage,
  } = state;
  const [wide, expand] = useState(false);
  const empty =
    route.page.layout.kind === "layout" && !route.page.layout.children.length;
  return (
    <div
      className={"pysurface-builder" + (wide ? " pysurface-builder-wide" : "")}
    >
      <header className="pysurface-builder-header">
        <strong>
          <PanelsTopLeft size={20} />
          PySurface
        </strong>
        <span className="pysurface-builder-filename">{saved.filename}</span>
        <div className="pysurface-builder-actions">
          <button
            aria-label="Undo change"
            disabled={locked || !undo}
            onClick={undo}
          >
            <Undo2 size={16} />
          </button>
          <button
            aria-label="Redo change"
            disabled={locked || !redo}
            onClick={redo}
          >
            <Redo2 size={16} />
          </button>
        </div>
        <small role="status">
          {busy
            ? "Checking…"
            : draft
              ? "Editing properties"
              : state.boardEdit.active
                ? "Editing board " + state.boardEdit.active
                : dirty
                  ? "Unsaved changes"
                  : state.checkpoint.ready || state.checkpoint.error
                    ? "Saved to disk"
                    : "Finishing save…"}
        </small>
        {state.checkpoint.status && (
          <small role="status">{state.checkpoint.status}</small>
        )}
        <div className="pysurface-builder-actions">
          <button disabled={locked || wide} onClick={() => pick([], "JSON")}>
            <Braces size={16} />
            JSON
          </button>
          <button disabled={locked} onClick={exportFile}>
            <Download size={16} />
            Export
          </button>
          <a target="_blank" rel="noreferrer" href={"/#" + route.path}>
            Open saved site
            <ArrowUpRight size={15} />
          </a>
          <button
            className="pysurface-builder-primary"
            disabled={locked || !dirty}
            onClick={() => void save()}
          >
            <Save size={15} />
            Save file
          </button>
        </div>
      </header>
      {state.checkpoint.error && (
        <div className="pysurface-builder-error" role="alert">
          {state.checkpoint.error}{" "}
          <button onClick={state.checkpoint.retry}>Retry</button>
        </div>
      )}
      {!dirty && !locked && state.checkpoint.ready && (
        <RecoveryShelf store={store} recover={recover} />
      )}
      {state.error && (
        <div className="pysurface-builder-error" role="alert">
          {state.error}
        </div>
      )}
      <div className="pysurface-builder-workspace">
        <aside className="pysurface-builder-left">
          <fieldset disabled={locked}>
            <h2>Configuration</h2>
            <button
              className="pysurface-builder-item"
              aria-pressed={target.type === "Definition"}
              onClick={() => pick([], "Definition")}
            >
              <Settings2 size={16} />
              Site settings
            </button>
            <button
              className="pysurface-builder-item"
              aria-pressed={target.type === "Defaults"}
              onClick={() => pick(defaults.path, defaults.type)}
            >
              <SlidersHorizontal size={16} />
              Defaults
            </button>
            <div className="pysurface-builder-row">
              <h2>Pages</h2>
              <button
                aria-label="Add page"
                onClick={() => pick([], "New page")}
              >
                <FilePlus2 size={16} />
              </button>
            </div>
            {app.navigation.map((r, i) => (
              <button
                key={r.path}
                className="pysurface-builder-item"
                aria-pressed={page === i}
                onClick={() => showPage(i)}
              >
                <span>{r.page.title}</span>
                <small>{r.path}</small>
              </button>
            ))}
            <div className="pysurface-builder-row">
              <h2>Structure</h2>
              {route.page.layout.kind === "layout" &&
                canInsert(route.page.layout) && (
                  <button
                    aria-label="Add component"
                    onClick={() => pick(root, "Insert")}
                  >
                    <Plus size={17} />
                  </button>
                )}
            </div>
            <Tree
              node={route.page.layout}
              path={root}
              selected={target.path}
              pick={pick}
              insert={(p) => pick(p, "Insert")}
              replace={(p, n) =>
                void accept(replace(app, p, n), { path: p, type: n.kind })
              }
            />
          </fieldset>
        </aside>
        <section className="pysurface-builder-stage">
          <div className="pysurface-builder-row">
            <small>Canvas · {route.path}</small>
            <button disabled={locked} onClick={() => expand(!wide)}>
              {wide ? "Show panels" : "Hide panels"}
            </button>
          </div>
          <div className="pysurface-builder-canvas" inert={busy || draft}>
            <BoardEdit.Provider value={state.boardEdit}>
              <Application
                key={state.revision + "-" + route.path}
                transport={state.transport}
              />
            </BoardEdit.Provider>
            {empty && !wide && (
              <button
                className="pysurface-builder-add"
                disabled={locked}
                onClick={() => pick(root, "Insert")}
              >
                <Plus size={18} />
                Add first component
              </button>
            )}
          </div>
        </section>
        <aside className="pysurface-builder-inspector" key={state.session}>
          <fieldset disabled={busy || !!state.boardEdit.active}>
            <h2>
              {target.type === "JSON" ? "Definition" : human(target.type)}
            </h2>
            <Inspector state={state} />
          </fieldset>
        </aside>
      </div>
    </div>
  );
}
function Inspector({ state }: { state: ReturnType<typeof useEditor> }) {
  const {
    target,
    selected,
    manifest,
    app,
    page,
    pick,
    pending,
    draft,
    cancel,
    accept,
    insert,
    defaults,
  } = state;
  const pageDraft = useInspectorDraft(state.inspector);
  if (target.type === "New page")
    return (
      <form
        className="pysurface-builder-fields"
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          const next = {
            path: data.get("path"),
            page: {
              title: data.get("title"),
              layout: { kind: "layout", variant: "stack" },
            },
          };
          void accept(
            { ...app, navigation: [...app.navigation, next] },
            {
              path: ["navigation", app.navigation.length, "page"],
              type: "Page",
            },
            app.navigation.length,
          );
        }}
      >
        <label>
          Page title
          <input {...pageDraft.input("title")} required />
        </label>
        <label>
          Path
          <input {...pageDraft.input("path", "/")} required />
        </label>
        <div className="pysurface-builder-actions">
          <button className="pysurface-builder-primary">Create page</button>
          <button type="button" onClick={cancel}>
            Cancel
          </button>
        </div>
      </form>
    );
  if (target.type === "Insert")
    return (
      <Insert
        {...state.inspector}
        manifest={manifest}
        widget={isRow(selected) && selected.kind === "board"}
        insideWidget={target.path.includes("widgets")}
        add={insert}
        cancel={cancel}
      />
    );
  if (target.type === "JSON")
    return (
      <DocumentEditor
        {...state.inspector}
        value={app}
        apply={(value) => void accept(value, defaults)}
        pending={pending}
        cancel={cancel}
      />
    );
  if (!isRow(selected)) return null;
  return (
    <>
      {target.type === "Page" && (
        <div className="pysurface-builder-actions">
          <button
            disabled={draft}
            onClick={() => pick(["navigation", page], "Route")}
          >
            Edit path
          </button>
          <button
            disabled={draft || app.navigation.length === 1}
            onClick={() =>
              void accept(
                {
                  ...app,
                  navigation: app.navigation.filter((_, i) => i !== page),
                },
                defaults,
                0,
              )
            }
          >
            Remove page
          </button>
        </div>
      )}
      <Fields
        {...state.inspector}
        type={target.type}
        item={selected}
        manifest={manifest}
        pending={pending}
        cancel={cancel}
        apply={(item) =>
          void accept(
            target.type === "Route" && typeof item.path === "string"
              ? renameRoute(app, state.route.path, item.path)
              : replace(app, target.path, item),
          )
        }
      />
    </>
  );
}
