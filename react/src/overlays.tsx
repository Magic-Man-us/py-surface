import { useEffect, useRef, useState, type ReactNode } from "react";
import { X } from "lucide-react";
import type { Schema } from "./client.js";
export function Modal({
  title,
  close,
  children,
  drawer = false,
  open = true,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  drawer?: boolean;
  open?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!open) return;
    const d = ref.current;
    const trigger = document.activeElement;
    d?.showModal();
    d?.querySelector("input")?.focus();
    return () => {
      d?.close();
      if (trigger instanceof HTMLElement && trigger.isConnected)
        trigger.focus();
    };
  }, [open]);
  return (
    <dialog
      className={drawer ? "drawer" : ""}
      aria-label={title}
      ref={ref}
      onCancel={close}
    >
      <div className="pysurface-bar">
        <h2>{title}</h2>
        <button aria-label="Close" onClick={close}>
          <X size={16} />
        </button>
      </div>
      {children}
    </dialog>
  );
}
export function Palette({
  links,
  close,
}: {
  links: Schema["Link"][];
  close: () => void;
}) {
  const [q, set] = useState("");
  const matches = links.filter((l) =>
    l.label.toLowerCase().includes(q.toLowerCase()),
  );
  return (
    <Modal title="Go to page" close={close}>
      <input
        aria-label="Find page"
        placeholder="Find a page…"
        value={q}
        onChange={(e) => set(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && matches[0]) {
            location.hash = matches[0].path;
            close();
          }
        }}
      />
      <nav>
        {matches.map((l) => (
          <a key={l.path} href={"#" + l.path} onClick={close}>
            {l.label}
          </a>
        ))}
      </nav>
    </Modal>
  );
}
