import { timestamp } from "./timestamp.js";
import { appearance, RichText } from "./appearance.js";
import { useState, useLayoutEffect, useRef, useMemo } from "react";
import { ArrowDown, ArrowUp, ChevronsUpDown, Copy, Search } from "lucide-react";
import { isRow, type Schema, type Row } from "./client.js";
import { useRecords } from "./context.js";
import { Actions } from "./forms.js";

export function show(value: unknown): string {
  return value === null || value === undefined
    ? "—"
    : typeof value === "object"
      ? JSON.stringify(value)
      : String(value);
}
function Value({
  value,
  field,
  column,
}: {
  value: unknown;
  field: Schema["FieldInfo"];
  column?: Schema["Column"];
}) {
  const display =
    column && column.display !== "auto" ? column.display : field.display;
  if (value == null) return <span className="muted">—</span>;
  const s = show(value);
  switch (display) {
    case "markdown":
      return <RichText value={s} />;
    case "boolean":
      return (
        <span
          className="pysurface-pill"
          data-tone={value ? "positive" : "neutral"}
        >
          {value ? "Yes" : "No"}
        </span>
      );
    case "badge":
      return (
        <span
          className="pysurface-pill"
          data-tone={column?.tones[s] ?? "neutral"}
        >
          {s}
        </span>
      );
    case "identifier":
      return (
        <button
          title="Copy identifier"
          onClick={() => void navigator.clipboard?.writeText(s)}
        >
          <code>{s}</code>
          <Copy size={13} />
        </button>
      );
    case "link":
      if (/^https?:\/\//i.test(s))
        return (
          <a href={s} rel="noopener noreferrer" target="_blank">
            {s}
          </a>
        );
      break;
    case "timestamp": {
      const instant = timestamp(s);
      if (instant)
        return (
          <time dateTime={instant.dateOnly ? instant.date : s}>
            {instant.dateOnly
              ? instant.date
              : new Date(instant.milliseconds).toLocaleString()}
          </time>
        );
      break;
    }
    case "tags":
      if (Array.isArray(value))
        return (
          <div className="pysurface-tools">
            {value.map((v, i) => (
              <span className="pysurface-pill" key={i}>
                {show(v)}
              </span>
            ))}
          </div>
        );
      break;
    case "progress":
      return (
        <progress aria-label={field.label} value={Number(value)} max={100} />
      );
    case "number":
      return <span className="numeric">{Number(value).toLocaleString()}</span>;
    case "code":
      return <code>{s}</code>;
    case "json":
      return isRow(value) && field.children.length ? (
        <dl>
          {field.children.map((f) => (
            <div key={f.name}>
              <dt>{f.label}</dt>
              <dd>
                <Value field={f} value={value[f.name]} />
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <pre>{JSON.stringify(value, null, 2)}</pre>
      );
  }
  return <>{s}</>;
}
function columns(fields: Schema["FieldInfo"][], spec: Schema["Column"][]) {
  return spec.length
    ? spec.map((column) => ({
        field: fields.find((f) => f.name === column.field)!,
        column,
      }))
    : fields.map((field) => ({ field, column: undefined }));
}
export function Inspector({ node }: { node: Schema["Inspector"] }) {
  const { active, fields } = useRecords(node.model);
  return (
    <aside className="pysurface-card">
      {node.title && <h2>{node.title}</h2>}
      {active ? (
        <>
          <dl>
            {columns(fields, node.columns).map(({ field, column }) => (
              <div key={field.name}>
                <dt>{column?.label ?? field.label}</dt>
                <dd style={appearance(column ?? {})}>
                  <Value
                    field={field}
                    value={active[field.name]}
                    column={column}
                  />
                </dd>
              </div>
            ))}
          </dl>
          <Actions actions={node.actions} />
        </>
      ) : (
        <p>Select a record to see its details.</p>
      )}
    </aside>
  );
}
export function Table({ node }: { node: Schema["Table"] }) {
  const { fields, rows, key, select, keys } = useRecords(node.model);
  const [text, search] = useState("");
  const [filters, filter] = useState<Record<string, string>>({});
  const [order, sort] = useState({ name: "", direction: 1 });
  const [page, go] = useState(0);
  const cols = useMemo(
    () => columns(fields, node.columns),
    [fields, node.columns],
  );
  const options = fields.filter((f) =>
    node.filters === "auto"
      ? f.choices.length || f.display === "boolean"
      : node.filters.includes(f.name),
  );
  const visible = useMemo(() => {
    const needle = text.toLowerCase();
    const predicates = Object.entries(filters).filter(
      ([, value]) => value !== "",
    );
    const result = rows.filter(
      (row) =>
        (!needle ||
          cols.some(({ field }) =>
            show(row[field.name]).toLowerCase().includes(needle),
          )) &&
        predicates.every(([name, value]) => show(row[name]) === value),
    );
    if (order.name) {
      const collator = new Intl.Collator(undefined, { numeric: true });
      result.sort((a, b) => {
        const x = a[order.name],
          y = b[order.name];
        return (
          order.direction *
          (typeof x === "number" && typeof y === "number"
            ? x - y
            : collator.compare(show(x), show(y)))
        );
      });
    }
    return result;
  }, [rows, text, filters, order, cols]);
  const pages = Math.max(1, Math.ceil(visible.length / node.pagination)),
    current = Math.min(page, pages - 1);
  const shown = visible.slice(
    current * node.pagination,
    (current + 1) * node.pagination,
  );
  // A sibling view may select another row without changing this table's page.
  // Reconcile only on page changes and independently scope toolbar commands.
  const visibleKeys = new Set(shown.map(key));
  const lastWindow = useRef<string>("");
  useLayoutEffect(() => {
    const fingerprint = JSON.stringify([...visibleKeys]);
    if (node.selection === "none" || lastWindow.current === fingerprint) return;
    lastWindow.current = fingerprint;
    if (node.selection === "single") {
      const first = shown[0];
      if (keys.length !== 1 || !visibleKeys.has(keys[0]!)) {
        if (first || keys.length) select(first ? [key(first)] : []);
      }
    } else if (keys.some((k) => !visibleKeys.has(k)))
      select(keys.filter((k) => visibleKeys.has(k)));
  });
  const toggle = (id: string) => {
    if (node.selection === "multiple")
      select(keys.includes(id) ? keys.filter((k) => k !== id) : [...keys, id]);
    else if (node.selection === "single") select([id]);
  };
  return (
    <section className="pysurface-card pysurface-data">
      {node.title && <h2>{node.title}</h2>}
      <div className="pysurface-tools">
        {node.searchable && (
          <label className="pysurface-search">
            <Search size={16} />
            <input
              type="search"
              placeholder="Search records"
              aria-label={"Search " + node.model}
              value={text}
              onChange={(e) => {
                search(e.target.value);
                go(0);
              }}
            />
          </label>
        )}
        {options.map((f) => (
          <select
            key={f.name}
            aria-label={"Filter " + f.label}
            value={filters[f.name] ?? ""}
            onChange={(e) => {
              filter({ ...filters, [f.name]: e.target.value });
              go(0);
            }}
          >
            <option value="">All · {f.label}</option>
            {[...new Set(rows.map((row) => show(row[f.name])))]
              .sort()
              .map((s) => (
                <option key={s}>{s}</option>
              ))}
          </select>
        ))}
        {node.selection === "multiple" && (
          <button onClick={() => select([])}>
            {keys.length} selected · Clear
          </button>
        )}
        {node.actions.length > 0 && keys.some((k) => !visibleKeys.has(k)) && (
          <small role="status">
            Selection includes records outside this page.
          </small>
        )}
        <Actions actions={node.actions} visibleKeys={visibleKeys} />
      </div>
      <div
        className="pysurface-scroll"
        tabIndex={0}
        role="region"
        aria-label={(node.title || node.model) + " table"}
      >
        <table className={node.density} aria-label={node.title || node.model}>
          <thead>
            <tr>
              {node.selection === "multiple" && <th scope="col">Select</th>}
              {cols.map(({ field: f, column }) => {
                const current = order.name === f.name,
                  Icon = current
                    ? order.direction === 1
                      ? ArrowUp
                      : ArrowDown
                    : ChevronsUpDown;
                const label = column?.label ?? f.label;
                return (
                  <th
                    scope="col"
                    key={f.name}
                    aria-sort={
                      current
                        ? order.direction === 1
                          ? "ascending"
                          : "descending"
                        : undefined
                    }
                  >
                    {node.sortable ? (
                      <button
                        onClick={() => {
                          sort({
                            name: f.name,
                            direction: current ? -order.direction : 1,
                          });
                          go(0);
                        }}
                      >
                        {label}
                        <Icon size={13} />
                      </button>
                    ) : (
                      label
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => {
              const id = key(row),
                active = keys.includes(id);
              return (
                <tr
                  key={id}
                  aria-selected={node.selection === "none" ? undefined : active}
                  data-active={node.selection !== "none" && active}
                  tabIndex={node.selection === "none" ? undefined : 0}
                  onKeyDown={(e) => {
                    if (
                      e.target === e.currentTarget &&
                      (e.key === "Enter" || e.key === " ")
                    ) {
                      e.preventDefault();
                      toggle(id);
                    }
                  }}
                  onClick={(e) => {
                    if (
                      e.target instanceof Element &&
                      !e.target.closest("a,button,input")
                    )
                      toggle(id);
                  }}
                >
                  {node.selection === "multiple" && (
                    <td>
                      <input
                        type="checkbox"
                        aria-label={"Select " + id}
                        checked={active}
                        onChange={() => toggle(id)}
                      />
                    </td>
                  )}
                  {cols.map(({ field, column }) => (
                    <td key={field.name} style={appearance(column ?? {})}>
                      <Value
                        field={field}
                        value={row[field.name]}
                        column={column}
                      />
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {!shown.length && <p role="status">No matching records.</p>}
      {pages > 1 && (
        <footer className="pysurface-bar">
          <span>{visible.length} records</span>
          <div className="pysurface-tools">
            <button disabled={!current} onClick={() => go(current - 1)}>
              Previous
            </button>{" "}
            {current + 1} / {pages}{" "}
            <button
              disabled={current + 1 === pages}
              onClick={() => go(current + 1)}
            >
              Next
            </button>
          </div>
        </footer>
      )}
    </section>
  );
}

export function Collection({ node: n }: { node: Schema["Collection"] }) {
  const { rows, key, select, keys } = useRecords(n.model);
  const item = (row: Row) => (
    <button
      className="pysurface-item"
      key={key(row)}
      aria-pressed={keys.includes(key(row))}
      onClick={() => select([key(row)])}
    >
      <span>{show(row[n.primary])}</span>
      {n.secondary && <small>{show(row[n.secondary])}</small>}
    </button>
  );
  const groups = new Map<string, Row[]>();
  for (const row of rows) {
    const group = n.group ? show(row[n.group]) : "";
    const existing = groups.get(group);
    if (existing) existing.push(row);
    else groups.set(group, [row]);
  }
  const ids = new Set(rows.map(key));
  const visited = new Set<string>();
  function branch(row: Row, depth: number): React.ReactNode {
    const id = key(row);
    if (visited.has(id) || depth > 64) return null;
    visited.add(id);
    const children = groups.get(id);
    return children ? (
      <details open key={id}>
        <summary>{show(row[n.primary])}</summary>
        {item(row)}
        {children.map((child) => branch(child, depth + 1))}
      </details>
    ) : (
      item(row)
    );
  }
  const tree =
    n.variant === "tree"
      ? rows
          .filter((r) => r[n.group!] === null || !ids.has(show(r[n.group!])))
          .map((r) => branch(r, 0))
      : [];
  return (
    <section className={"pysurface-card pysurface-list " + n.variant}>
      {n.title && <h2>{n.title}</h2>}
      {n.variant === "tree" ? (
        <>
          {tree}
          {rows.filter((r) => !visited.has(key(r))).map(item)}
        </>
      ) : n.variant === "kanban" ? (
        <div className="pysurface-board">
          {[...groups].map(([label, items]) => (
            <section key={label}>
              <h3>
                {label} · {items.length}
              </h3>
              {items.map(item)}
            </section>
          ))}
        </div>
      ) : (
        rows.map(item)
      )}
      {!rows.length && <p>No records.</p>}
    </section>
  );
}
