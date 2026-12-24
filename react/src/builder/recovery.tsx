import { Fragment, lazy, Suspense, useState, useEffect, useRef } from "react";
import type { Schema } from "../client";
import type { Checkpoints, Resume } from "./checkpoints";
import { errorText } from "./use-editor";

const Changes = lazy(() => import("../changes.js"));

export function RecoveryShelf({
  store,
  recover,
}: {
  store: Checkpoints;
  recover: (v: Resume) => void;
}) {
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [items, set] = useState<Schema["Receipt"][]>();
  const [review, show] = useState<Resume>();
  const linked = new URLSearchParams(location.search).get("draft");
  const [busy, wait] = useState(false);
  const [error, report] = useState("");
  const [attempt, retry] = useState(0);
  useEffect(() => {
    if (busy) return;
    let active = true;
    const refresh = () => retry((n) => n + 1);
    window.addEventListener("focus", refresh);
    store
      .list()
      .then((rows) => {
        if (!active) return;
        set(rows);
        report("");
        show((open) =>
          rows.some(
            (r) =>
              r.id === open?.receipt.id && r.sequence === open.receipt.sequence,
          )
            ? open
            : undefined,
        );
      })
      .catch((e) => {
        if (active) report(errorText(e));
      });
    return () => {
      active = false;
      window.removeEventListener("focus", refresh);
    };
  }, [store, attempt, busy]);
  async function act(
    receipt: Schema["Receipt"],
    action: "review" | "open" | "remove" | "export",
  ) {
    wait(true);
    try {
      if (action === "open" || action === "review") {
        const result = await store.load(receipt);
        if (!mounted.current) return;
        if (action === "review") return show(result);
        const conflicts = result.recovery.conflicts;
        if (
          conflicts.length &&
          !window.confirm(
            "The saved file changed. Recovering favors the draft for these conflicts. Review before saving.\n\n" +
              conflicts.join("\n"),
          )
        )
          return;
        recover(result);
      } else if (action === "remove") {
        if (
          !window.confirm(
            "Discard this checkpoint permanently? Your saved file will stay unchanged.",
          )
        )
          return;
        await store.discard(receipt);
        set((rows) => rows?.filter((i) => i.id !== receipt.id));
      } else {
        const data = await store.download(receipt);
        const link = document.createElement("a");
        link.href = URL.createObjectURL(
          new Blob([JSON.stringify(data, null, 2)], {
            type: "application/json",
          }),
        );
        link.download = receipt.id + ".draft.json";
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      }
    } catch (e) {
      report(errorText(e));
    } finally {
      wait(false);
    }
  }
  if (error)
    return (
      <div className="pysurface-builder-error" role="alert">
        {error}{" "}
        <button
          onClick={() => {
            report("");
            retry((n) => n + 1);
          }}
        >
          Refresh drafts
        </button>
      </div>
    );
  if (!items) return null;
  const selected = items.find((r) => r.id === linked);
  const rows = selected ? [selected] : linked ? [] : items;
  return rows.length || linked ? (
    <div className="pysurface-builder-recovery" aria-label="Local drafts">
      {linked && !selected && (
        <div className="pysurface-builder-header" role="status">
          This draft is unavailable in this workspace.{" "}
          <a href="/builder">All drafts</a>
        </div>
      )}
      {rows.map((item) => {
        const open =
          review?.receipt.id === item.id &&
          review.receipt.sequence === item.sequence
            ? review.recovery
            : undefined;
        return (
          <Fragment key={item.id}>
            <div className="pysurface-builder-header">
              <strong>{item.title}</strong>
              <span>Unsaved · {new Date(item.updated).toLocaleString()}</span>
              {!open && (
                <button
                  className={linked ? "pysurface-builder-primary" : undefined}
                  disabled={busy}
                  onClick={() => void act(item, "review")}
                >
                  Review changes
                </button>
              )}
              {(open || !linked) && (
                <button
                  className="pysurface-builder-primary"
                  disabled={busy}
                  onClick={() => void act(item, "open")}
                >
                  {open ? "Open in editor" : "Recover draft"}
                </button>
              )}
              <button disabled={busy} onClick={() => void act(item, "export")}>
                Export draft
              </button>
              <button disabled={busy} onClick={() => void act(item, "remove")}>
                Discard draft
              </button>
              {linked && <a href="/builder">All drafts</a>}
            </div>
            {open && (
              <section className="pysurface-builder-review" aria-label="Definition changes">
                <strong>Saved file → draft</strong> · Opening a draft leaves the
                saved file unchanged.
                {!!open.conflicts.length && (
                  <p role="alert">
                    Conflicting edits in {open.conflicts.join(", ")}
                  </p>
                )}
                <div className="pysurface-builder-diff">
                  <Suspense fallback="Comparing…">
                    <Changes
                      before={JSON.stringify(open.saved.manifest.app, null, 2)}
                      text={JSON.stringify(open.manifest.app, null, 2)}
                    />
                  </Suspense>
                </div>
              </section>
            )}
          </Fragment>
        );
      })}
    </div>
  ) : null;
}
