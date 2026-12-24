import { useState } from "react";

export const same = (a: unknown, b: unknown) =>
  JSON.stringify(a) === JSON.stringify(b);

/** Keep the last fifty accepted snapshots. A new baseline clears only the history. */
export function useHistory<T>(initial: T, baseline = 0) {
  const start = () => ({ baseline, items: [initial], index: 0, revision: 0 });
  const [history, set] = useState(start);
  if (history.baseline !== baseline) set(start());
  const { items, index, revision } = history;
  const current = items[index]!;
  function seek(next: number) {
    set({ ...history, index: next, revision: revision + 1 });
    return items[next]!;
  }
  function push(next: T) {
    if (same(current, next)) return;
    const stack = [...items.slice(0, index + 1).slice(-49), next];
    set({
      baseline,
      items: stack,
      index: stack.length - 1,
      revision: revision + 1,
    });
  }
  return {
    current,
    revision,
    push,
    undo: index ? () => seek(index - 1) : undefined,
    redo: index + 1 < items.length ? () => seek(index + 1) : undefined,
  };
}
