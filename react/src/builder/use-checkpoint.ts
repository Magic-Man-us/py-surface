import { useEffect, useState, useRef } from "react";
import type { Schema } from "../client";
import type { Checkpoints } from "./checkpoints";

type Draft = Schema["Draft"] | null;
type Receipt = Schema["Receipt"];
const idleDelay = 160;
const maximumDelay = 1000;

/** Serialize updates and cleanup. A completed file save must follow any in-flight checkpoint. */
class Writer {
  private tail = Promise.resolve();
  private receipt?: Receipt;
  constructor(
    private readonly store: Checkpoints,
    receipt?: Receipt,
  ) {
    this.receipt = receipt;
  }
  enqueue(value: Draft) {
    const next = this.tail.then(async () => {
      if (value) this.receipt = await this.store.write(this.receipt, value);
      else if (this.receipt) {
        await this.store.discard(this.receipt, true);
        this.receipt = undefined;
      }
    });
    this.tail = next.catch(() => {});
    return next;
  }
}

export function useCheckpoint(
  store: Checkpoints,
  receipt: Receipt | undefined,
  draft: Draft,
) {
  const [writer] = useState(() => new Writer(store, receipt));
  const original = useRef(receipt && draft ? draft : undefined);
  const deadline = useRef<number | undefined>(undefined);
  const [resolved, set] = useState<Draft | undefined>(original.current);
  const [error, report] = useState("");
  const [attempt, retry] = useState(0);
  useEffect(() => {
    if (draft === original.current) return;
    original.current = undefined;
    let active = true,
      started = false;
    set(undefined);
    report("");
    function flush() {
      if (started) return;
      started = true;
      deadline.current = undefined;
      writer
        .enqueue(draft)
        .then(() => {
          if (active) set(draft);
        })
        .catch((e) => {
          if (active) {
            report(
              (draft ? "Draft not saved. " : "Draft cleanup failed. ") +
                (e instanceof Error ? e.message : "Storage unavailable."),
            );
          }
        });
    }
    // A steady stream of input should still reach SQLite while typing continues.
    const now = performance.now();
    deadline.current ??= now + maximumDelay;
    const delay = draft ? Math.min(idleDelay, deadline.current - now) : 0;
    const timer = setTimeout(flush, Math.max(0, delay));
    const hidden = () => {
      if (document.hidden) flush();
    };
    document.addEventListener("visibilitychange", hidden);
    return () => {
      active = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", hidden);
    };
  }, [writer, draft, attempt]);
  const ready = resolved === draft;
  const status =
    !draft || error ? "" : ready ? "Draft saved locally" : "Saving draft…";
  return { ready, status, error, retry: () => retry((n) => n + 1) };
}
