import { lazy } from "react";
import { Deferred } from "./deferred.js";
import type { Schema } from "./client.js";
import { useRecords } from "./context.js";
import { show } from "./records.js";

const GraphView = lazy(() => import("./graph.js"));

export function Metric({ node: n }: { node: Schema["Metric"] }) {
  const { rows } = useRecords(n.model);
  const numbers = rows
    .filter((r) => r[n.field ?? ""] != null)
    .map((r) => Number(r[n.field ?? ""]))
    .filter(Number.isFinite);
  const total = numbers.reduce((a, b) => a + b, 0);
  const result =
    n.aggregate === "count"
      ? n.equals === null
        ? rows.length
        : rows.filter((r) => show(r[n.field!]) === n.equals).length
      : !numbers.length
        ? null
        : n.aggregate === "sum"
          ? total
          : n.aggregate === "mean"
            ? total / numbers.length
            : numbers.reduce((a, b) =>
                n.aggregate === "max" ? Math.max(a, b) : Math.min(a, b),
              );
  return (
    <section className="pysurface-card pysurface-metric">
      <span>{n.title}</span>
      <strong data-tone={n.tone}>
        {result?.toLocaleString(undefined, { maximumFractionDigits: 2 }) ?? "—"}
        <small>{n.unit}</small>
      </strong>
    </section>
  );
}
const colors = [
  "var(--accent)",
  "#e7a346",
  "#2db694",
  "#db738d",
  "#719dee",
  "#ac88ea",
];
export function Chart({ node: n }: { node: Schema["Chart"] }) {
  const { rows, select, key } = useRecords(n.model);
  const graph = n.variant === "agent-graph" || n.variant === "graph";
  const points = rows
    .filter((r) => graph || typeof r[n.y] === "number")
    .map((row) => ({
      x: show(row[n.x]),
      y: show(row[n.y]),
      value: Number(row[n.y]),
      group: n.series ? show(row[n.series]) : "",
      id: key(row),
    }));
  const sum = points.reduce((s, p) => s + Math.max(0, p.value), 0);
  const max = points.reduce((s, p) => Math.max(s, p.value), 0);
  const min = points.reduce((s, p) => Math.min(s, p.value), 0);
  const y = (v: number) => 156 - (138 * (v - min)) / (max - min || 1);
  const width = 540 / (points.length || 1);
  const x = (i: number) => 30 + width * (i + 0.5);
  const series = [...new Set(points.map((p) => p.group))];
  const labels = [...new Set(points.map((p) => p.x))];
  const cells = new Map<string, typeof points>();
  if (n.variant === "heatmap")
    for (const p of points) {
      const cell = JSON.stringify([p.group, p.x]);
      const items = cells.get(cell);
      if (items) items.push(p);
      else cells.set(cell, [p]);
    }
  let slice = 0;
  const pie = points.map((p, i) => {
    const start = slice;
    slice += (Math.max(0, p.value) * 100) / (sum || 1);
    return colors[i % colors.length] + " " + start + "% " + slice + "%";
  });
  return (
    <section className="pysurface-card pysurface-chart">
      <h2>{n.title}</h2>
      {!points.length ? (
        <p>No observations.</p>
      ) : graph ? (
        <Deferred label="graph">
          <GraphView node={n} rows={rows} />
        </Deferred>
      ) : n.variant === "pie" ? (
        <div className="pysurface-pie">
          {sum > 0 ? (
            <div
              role="img"
              aria-label={n.title}
              style={{ background: "conic-gradient(" + pie.join(",") + ")" }}
            />
          ) : (
            <span>No positive values</span>
          )}
          <section>
            {points.map((p, i) => (
              <button key={p.id} onClick={() => select([p.id])}>
                <i style={{ background: colors[i % colors.length] }} />
                {p.x} · {p.y}
              </button>
            ))}
          </section>
        </div>
      ) : n.variant === "heatmap" ? (
        <div
          className="pysurface-scroll"
          role="region"
          aria-label={n.title + " matrix"}
          tabIndex={0}
        >
          <table className="pysurface-heatmap">
            <thead>
              <tr>
                <th scope="col">{n.series || n.x}</th>
                {labels.map((label) => (
                  <th key={label} scope="col">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {series.map((group) => (
                <tr key={group}>
                  <th scope="row">{group || n.title}</th>
                  {labels.map((label) => (
                    <td key={label}>
                      {cells.get(JSON.stringify([group, label]))?.map((p) => (
                        <button
                          key={p.id}
                          onClick={() => select([p.id])}
                          aria-label={p.group + " " + p.x + " " + p.y}
                          style={{
                            background:
                              "color-mix(in srgb,var(--accent) " +
                              (6 + (32 * (p.value - min)) / (max - min || 1)) +
                              "%,var(--surface))",
                          }}
                        >
                          {p.y}
                        </button>
                      )) ?? "—"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <svg viewBox="0 0 600 186" role="img" aria-label={n.title}>
          {[0, 0.5, 1].map((t) => (
            <g key={t}>
              <path
                d={"M30 " + y(min + (max - min) * t) + "h540"}
                stroke="var(--line)"
              />
              <text x={0} y={y(min + (max - min) * t) + 4}>
                {+(min + (max - min) * t).toFixed(1)}
              </text>
            </g>
          ))}
          {n.variant === "line" &&
            series.map((g, i) => (
              <polyline
                key={g}
                points={points
                  .map((p, k) => (p.group === g ? x(k) + "," + y(p.value) : ""))
                  .join(" ")}
                fill="none"
                stroke={colors[i % colors.length]}
                strokeWidth="3"
                strokeLinejoin="round"
              />
            ))}
          {points.map((p, i) => (
            <g
              key={p.id}
              onClick={() => select([p.id])}
              fill={colors[series.indexOf(p.group) % colors.length]}
            >
              <title>
                {p.group} {p.x} · {p.y}
              </title>
              {n.variant === "bar" ? (
                <rect
                  x={x(i) - width * 0.33}
                  width={width * 0.66}
                  rx={3}
                  y={Math.min(y(p.value), y(0))}
                  height={Math.abs(y(p.value) - y(0))}
                />
              ) : (
                <circle cx={x(i)} cy={y(p.value)} r={4} />
              )}
              {i % Math.ceil(points.length / 9) === 0 && (
                <text textAnchor="middle" x={x(i)} y={179}>
                  {p.x.slice(0, 9)}
                </text>
              )}
            </g>
          ))}
        </svg>
      )}
      {points.length > 0 && (
        <details>
          <summary>View data</summary>
          {points.map((p) => (
            <button key={p.id} onClick={() => select([p.id])}>
              {p.group} {p.x} · {p.y}
            </button>
          ))}
        </details>
      )}
    </section>
  );
}
