import { useCheckpoint } from "./use-checkpoint";
import type { Checkpoints, Resume } from "./checkpoints";
import type { InspectorValues } from "./inspector-draft";
import { useState, useEffect, useMemo } from "react";
import { same, useHistory } from "../history";
import { isRow, type BoardState, type Schema } from "../client";
import {
  at,
  type BuilderClient,
  replace,
  rootPath,
  type Snapshot,
  type Path,
} from "./project";

type Target = { path: Path; type: string };
const defaults: Target = { path: ["defaults"], type: "Defaults" };
export const errorText = (error: unknown) =>
  error instanceof Error ? error.message : "Request failed.";

export function useEditor(
  initial: Snapshot,
  client: BuilderClient,
  store: Checkpoints,
  resume?: Resume,
) {
  const recovery = resume?.recovery;
  const inspector =
    recovery?.edit?.kind === "inspector" ? recovery.edit : undefined;
  const [inputs, capture] = useState<InspectorValues>(inspector?.values ?? {});
  const [saved, setSaved] = useState(initial);
  const {
    current: manifest,
    revision,
    push,
    undo,
    redo,
  } = useHistory(recovery?.manifest ?? initial.manifest);
  const app = manifest.app;
  const [target, select] = useState<Target>(
    inspector ? { path: inspector.path, type: inspector.panel } : defaults,
  );
  const [view, setView] = useState(recovery?.route ?? location.hash.slice(1));
  const [error, report] = useState("");
  const [busy, wait] = useState(false);
  const [draft, pending] = useState(!!inspector);
  const [session, reset] = useState(0);
  const [staged, setBoard] = useState<Schema["BoardEdit"] | undefined>(
    recovery?.edit?.kind === "board" ? recovery.edit : undefined,
  );
  const board = staged?.state.name;
  const locked = busy || draft || !!board;
  const dirty = !same(app, saved.manifest.app);
  const page = Math.max(
    0,
    app.navigation.findIndex((r) => r.path === view),
  );
  const route = app.navigation[page]!;
  const root = rootPath(page);
  const selected = at(app, target.path);
  const transport = useMemo(() => client.canvas(manifest), [client, manifest]);
  const workingDraft = useMemo<Schema["Draft"] | null>(() => {
    if (!dirty && !staged && (!draft || !Object.keys(inputs).length))
      return null;
    return {
      version: 1,
      revision: saved.revision,
      base: saved.manifest.app,
      definition: app,
      route: route.path,
      edit:
        staged ??
        (draft
          ? {
              kind: "inspector",
              path: target.path,
              panel: target.type,
              values: inputs,
            }
          : null),
    };
  }, [dirty, staged, draft, inputs, saved, app, route.path, target]);
  const checkpoint = useCheckpoint(store, resume?.receipt, workingDraft);

  function pick(path: Path, type: string) {
    capture({});
    select({ path, type });
    reset((s) => s + 1);
    pending(type === "Insert" || type === "New page");
    report("");
  }
  function navigate(path: string) {
    setView(path);
    if (location.hash.slice(1) !== path)
      window.history.pushState(null, "", "#" + path);
  }
  useEffect(() => {
    function changed() {
      const next = location.hash.slice(1);
      if (next === view) return;
      if (locked) {
        window.history.replaceState(
          null,
          "",
          view ? "#" + view : location.pathname + location.search,
        );
        return;
      }
      setView(next);
      pick(defaults.path, defaults.type);
    }
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, [view, locked]);
  useEffect(() => {
    if (!dirty && !draft && !board) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty, draft, board]);

  function restore(previous: Snapshot["manifest"]) {
    const pages = previous.app.navigation;
    navigate(pages.find((r) => r.path === view)?.path ?? pages[0]!.path);
    pick(defaults.path, defaults.type);
  }
  async function accept(
    candidate: unknown,
    next: Target = target,
    activePage = page,
    layout?: BoardState,
  ) {
    wait(true);
    report("");
    try {
      const updated = await client.validate(candidate, layout);
      setBoard(undefined);
      push(updated);
      navigate(
        (updated.app.navigation[activePage] ?? updated.app.navigation[0]!).path,
      );
      pick(next.path, next.type);
    } catch (e) {
      report(errorText(e));
    } finally {
      wait(false);
    }
  }
  function insert(node: unknown, key: string, title: string) {
    if (!isRow(selected) || !isRow(node)) return;
    const board = selected.kind === "board";
    const field = board ? "widgets" : "children";
    const items = selected[field];
    if (!Array.isArray(items)) return;
    const path = [
      ...target.path,
      field,
      items.length,
      ...(board ? ["content"] : []),
    ];
    const parent: Record<string, unknown> = {
      ...selected,
      [field]: [...items, board ? { key, title, content: node } : node],
    };
    if (
      (selected.variant === "tabs" || selected.variant === "accordion") &&
      Array.isArray(selected.labels)
    )
      parent.labels = [...selected.labels, title || String(items.length + 1)];
    void accept(replace(app, target.path, parent), {
      path,
      type: String(node.kind),
    });
  }
  function applyLayout(state: BoardState) {
    if (!busy && !draft && board === state.name)
      void accept(app, defaults, page, state);
  }
  function exportFile() {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(app, null, 2)], { type: "application/json" }),
    );
    a.download = saved.filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  async function save() {
    wait(true);
    try {
      const result = await client.project({
        definition: app,
        revision: saved.revision,
      });
      setSaved(result);
      report("");
    } catch (e) {
      report(errorText(e));
    } finally {
      wait(false);
    }
  }
  function showPage(i: number) {
    navigate(app.navigation[i]!.path);
    pick(["navigation", i, "page"], "Page");
  }
  function cancel() {
    const next = ["Insert", "New page"].includes(target.type)
      ? defaults
      : target;
    pick(next.path, next.type);
  }
  return {
    app,
    manifest,
    revision,
    defaults,
    saved,
    route,
    page,
    root,
    transport,
    boardEdit: {
      path: route.path,
      active: board,
      checkpoint: staged,
      set: setBoard,
      applyLayout,
    },
    checkpoint,
    inspector: { recovered: inputs, capture },
    session,
    target,
    selected,
    error,
    busy,
    draft,
    dirty,
    locked,
    undo: undo && (() => restore(undo())),
    redo: redo && (() => restore(redo())),
    save,
    exportFile,
    pick,
    pending,
    accept,
    insert,
    showPage,
    cancel,
  };
}
