import { visual, RichText } from "./appearance.js";
import { Deferred } from "./deferred.js";
import { lazy, useState, useId, type ReactNode } from "react";
import type { Node, Schema } from "./client.js";
import { Metric, Chart } from "./charts.js";
import { Actions, Form } from "./forms.js";
import { Collection, Inspector, Table, show } from "./records.js";
import { Modal, Palette } from "./overlays.js";
import { usePySurface } from "./context.js";

const Studio = lazy(() =>
  import("./studio.js").then(({ Studio }) => ({ default: Studio })),
);
const Changes = lazy(() => import("./changes.js"));

function Layout({ node: n }: { node: Schema["Layout"] }) {
  const id = useId();
  const [tab, select] = useState(0);
  const [open, setOpen] = useState<boolean>();
  const children = n.children.map((node, i) => <Render node={node} key={i} />);
  if (n.variant === "tabs")
    return (
      <section className="pysurface-stack">
        {n.title && <h2>{n.title}</h2>}
        <div
          role="tablist"
          aria-label={n.title || "Sections"}
          className="pysurface-tools"
        >
          {n.labels.map((label, i) => (
            <button
              key={i}
              id={id + "-tab" + i}
              role="tab"
              aria-controls={id + "-panel" + i}
              tabIndex={tab === i ? 0 : -1}
              aria-selected={tab === i}
              onClick={() => select(i)}
              onKeyDown={(e) => {
                const count = n.labels.length;
                const next =
                  e.key === "ArrowLeft"
                    ? (i + count - 1) % count
                    : e.key === "ArrowRight"
                      ? (i + 1) % count
                      : e.key === "Home"
                        ? 0
                        : e.key === "End"
                          ? count - 1
                          : null;
                if (next !== null) {
                  e.preventDefault();
                  select(next);
                  document.getElementById(id + "-tab" + next)?.focus();
                }
              }}
            >
              {label}
            </button>
          ))}
        </div>
        {children.map((child, i) => (
          <div
            key={i}
            role="tabpanel"
            aria-labelledby={id + "-tab" + i}
            id={id + "-panel" + i}
            hidden={tab !== i}
            tabIndex={0}
          >
            {child}
          </div>
        ))}
      </section>
    );
  if (n.variant === "accordion")
    return (
      <section className="pysurface-card">
        {children.map((child, i) => (
          <details key={i}>
            <summary>{n.labels[i]}</summary>
            {child}
          </details>
        ))}
      </section>
    );
  if (n.variant === "dialog" || n.variant === "drawer")
    return (
      <div>
        <button onClick={() => setOpen(true)}>{n.title}</button>
        {open !== undefined && (
          <Modal
            open={open}
            drawer={n.variant === "drawer"}
            title={n.title}
            close={() => setOpen(false)}
          >
            {children}
          </Modal>
        )}
      </div>
    );
  return (
    <section
      className={"pysurface-stack pysurface-" + n.variant}
      style={
        n.variant === "grid"
          ? { gridTemplateColumns: "repeat(" + n.columns + ",minmax(0,1fr))" }
          : undefined
      }
    >
      {n.title && <h2>{n.title}</h2>}
      {children}
    </section>
  );
}
function Navigation({ node: n }: { node: Schema["Navigation"] }) {
  const [open, setOpen] = useState(false);
  const links = (
    <nav className={n.variant} aria-label={n.title}>
      {n.links.map((l) => (
        <a key={l.path} href={"#" + l.path}>
          {l.label}
        </a>
      ))}
    </nav>
  );
  if (n.variant === "menu")
    return (
      <details>
        <summary>{n.title}</summary>
        {links}
      </details>
    );
  if (n.variant === "palette")
    return (
      <>
        <button onClick={() => setOpen(true)}>{n.title}</button>
        {open && <Palette links={n.links} close={() => setOpen(false)} />}
      </>
    );
  return links;
}
function Viewer({ node: n }: { node: Schema["Viewer"] }) {
  const { data, manifest, selected } = usePySurface();
  const name = n.model;
  const value =
    name && n.field
      ? data[name]?.find(
          (r) => String(r[manifest.sources[name]!.key]) === selected[name]?.[0],
        )?.[n.field]
      : n.value;
  const text = show(value);
  return (
    <section className={"pysurface-card " + n.variant}>
      {n.title && <h2>{n.title}</h2>}
      {n.variant === "summary" ? (
        <p>{text}</p>
      ) : (
        <pre>
          {n.variant === "diff" ? (
            <Deferred label="changes">
              <Changes before={n.before} text={text} />
            </Deferred>
          ) : n.variant === "json" || n.variant === "tool-call" ? (
            JSON.stringify(value, null, 2)
          ) : (
            text
          )}
        </pre>
      )}
    </section>
  );
}
function Text({ node: n }: { node: Schema["Text"] }) {
  const [visible, set] = useState(true);
  switch (n.variant) {
    case "markdown":
      return <RichText value={n.value} />;
    case "divider":
      return <hr />;
    case "heading":
      return <h2>{n.value}</h2>;
    case "paragraph":
      return <p>{n.value}</p>;
    case "caption":
      return <small>{n.value}</small>;
    case "quote":
      return <blockquote>{n.value}</blockquote>;
    case "skeleton":
      return (
        <div className="pysurface-skeleton" role="status">
          {n.value}
        </div>
      );
    case "avatar":
    case "badge":
      return (
        <span className={"pysurface-pill " + n.variant} data-tone={n.tone}>
          {n.value}
        </span>
      );
    case "alert":
      return (
        <div role="alert" className="pysurface-message" data-tone={n.tone}>
          {n.value}
        </div>
      );
    case "toast":
      return visible ? (
        <div role="status" className="pysurface-toast" data-tone={n.tone}>
          {n.value}
          <button onClick={() => set(false)}>Dismiss</button>
        </div>
      ) : null;
  }
}
export function Render({ node: n }: { node: Node }): ReactNode {
  const child = <Content node={n} />;
  return n.theme ||
    n.radius ||
    n.accent ||
    n.text_size ||
    n.title_size ||
    n.align ||
    n.spacing ? (
    <div className="pysurface-inherit" {...visual(n)}>
      {child}
    </div>
  ) : (
    child
  );
}
function Content({ node: n }: { node: Node }): ReactNode {
  const { extension: Custom } = usePySurface();
  switch (n.kind) {
    case "board":
      return (
        <Deferred label="board">
          <Studio board={n} render={(node) => <Render node={node} />} />
        </Deferred>
      );
    case "layout":
      return <Layout node={n} />;
    case "metric":
      return <Metric node={n} />;
    case "chart":
      return <Chart node={n} />;
    case "viewer":
      return <Viewer node={n} />;
    case "form":
      return <Form node={n} />;
    case "inspector":
      return <Inspector node={n} />;
    case "table":
      return <Table node={n} />;
    case "collection":
      return <Collection node={n} />;
    case "navigation":
      return <Navigation node={n} />;
    case "text":
      return <Text node={n} />;
    case "progress":
      return (
        <label className="pysurface-card">
          {n.title} · {n.value}%<progress max="100" value={n.value} />
        </label>
      );
    case "workflow":
      return (
        <section className="pysurface-card">
          {n.title && <h2>{n.title}</h2>}
          <ol className={"pysurface-steps " + n.variant}>
            {n.steps.map((s, i) => (
              <li
                key={i}
                aria-current={n.current === i ? "step" : undefined}
                data-tone={
                  i < n.current
                    ? "positive"
                    : i === n.current
                      ? "info"
                      : "neutral"
                }
              >
                {i < n.current ? "✓" : i + 1} {s}
              </li>
            ))}
          </ol>
        </section>
      );
    case "buttons": {
      const buttons = <Actions actions={n.actions} />;
      return n.variant === "dropdown" ? (
        <details>
          <summary>{n.title}</summary>
          {buttons}
        </details>
      ) : n.variant === "approval" ? (
        <section className="pysurface-card">
          <h2>{n.title}</h2>
          {buttons}
        </section>
      ) : (
        buttons
      );
    }
    case "extension": {
      return Custom ? (
        <Custom {...n} />
      ) : (
        <p role="alert">Unavailable extension · {n.name}</p>
      );
    }
    default:
      return n satisfies never;
  }
}
