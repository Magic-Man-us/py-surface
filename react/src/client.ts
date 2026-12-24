import routes from "./generated/endpoints.js";
import { localPage } from "./local-query.js";
import createClient from "openapi-fetch";
import type { components, paths } from "./generated/api.js";
import check from "./generated/check.js";
type Wire = components["schemas"];
/** Short component names always describe validated responses, including required defaults. */
export type Schema = Wire & {
  [K in keyof Wire as K extends `${infer Name}-Output` ? Name : never]: Wire[K];
};
export type Manifest = Schema["Manifest"];
export type Node = Schema["Component"];
export type Row = Schema["Payload"]["values"];
export type Dataset = Record<string, Row[]>;
export type BoardState = Schema["BoardState-Output"];
export type QuerySpec = Schema["Query-Output"];
/** Reject numbers that would change when a browser writes them back to Python. */
export function checkNumber(value: number): number {
  if (
    !Number.isFinite(value) ||
    (Number.isInteger(value) && !Number.isSafeInteger(value))
  )
    throw Error("Use a string for integers outside the browser's safe range.");
  return value;
}
function checkNumbers(value: unknown): void {
  if (typeof value === "number") checkNumber(value);
  else if (Array.isArray(value)) value.forEach(checkNumbers);
  else if (isRow(value)) Object.values(value).forEach(checkNumbers);
}
export function parseJson(text: string): unknown {
  const data: unknown = JSON.parse(text);
  checkNumbers(data);
  return data;
}

/** Let the browser start reading the JSON before releasing its object URL. */
export function downloadJson(filename: string, value: unknown) {
  const link = document.createElement("a");
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
  );
  link.href = url;
  link.download = filename;
  try {
    link.click();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export function validateRows(
  name: string,
  source: Schema["SourceInfo"] | undefined,
  rows: Row[],
) {
  if (
    !source ||
    !Array.isArray(rows) ||
    !rows.every(
      (row) =>
        isRow(row) &&
        Object.hasOwn(row, source.key) &&
        ((typeof row[source.key] === "string" && row[source.key] !== "") ||
          Number.isSafeInteger(row[source.key])),
    )
  )
    throw Error("Invalid dataset for " + name);
  if (new Set(rows.map((row) => String(row[source.key]))).size !== rows.length)
    throw Error("Duplicate keys in " + name);
  checkNumbers(rows);
}
export type Transport = {
  applyLayout?: (state: BoardState) => void;
  query?: (
    board: Schema["Board"],
    source: Schema["SourceInfo"],
    query: QuerySpec,
    offset: number,
    signal: AbortSignal,
  ) => Promise<Schema["QueryResult"]>;
  load?: (name: string, signal: AbortSignal) => Promise<BoardState>;
  save?: (state: BoardState) => Promise<BoardState>;

  manifest: (signal: AbortSignal) => Promise<Manifest>;
  read: (name: string, signal: AbortSignal) => Promise<Row[]>;
  execute: (
    name: string,
    command: Schema["Payload"],
  ) => Promise<Schema["Result"]>;
  subscribe?: (name: string, refresh: () => void, live: boolean) => () => void;
};
/** Reject dangling references before starting network subscriptions. */
export function dependencies(
  n: Node,
  m: Manifest,
  names = new Set<string>(),
): Set<string> {
  if (n.kind === "board") {
    const local = new Set<string>();
    if (n.model && !Object.hasOwn(m.sources, n.model))
      throw Error("Unknown board source");
    for (const tile of n.widgets) dependencies(tile.content, m, local);
    for (const name of local) if (name !== n.model) names.add(name);
    return names;
  }
  if ("model" in n && n.model) {
    names.add(n.model);
    const source = m.sources[n.model];
    if (!source || !Object.hasOwn(m.sources, n.model))
      throw Error("Unknown data source " + n.model);
    if (
      "columns" in n &&
      n.columns.some((c) => !source.fields.some((f) => f.name === c.field))
    )
      throw Error("Unknown column in " + n.model);
  }
  const operations =
    n.kind === "form"
      ? [n.operation]
      : "actions" in n
        ? n.actions.map((a) => a.operation)
        : [];
  for (const name of operations) {
    const op = m.operations[name];
    if (
      !op ||
      !Object.hasOwn(m.operations, name) ||
      (op.model && !Object.hasOwn(m.sources, op.model))
    )
      throw Error("Unknown binding for " + name);
    if (op.model) names.add(op.model);
    if (n.kind === "form") {
      const fields = new Set(op.fields.map((f) => f.name));
      if (
        n.steps.some((step) => step.fields.some((field) => !fields.has(field)))
      )
        throw Error("Unknown form field in " + name);
    }
  }
  if (n.kind === "layout")
    for (const child of n.children) dependencies(child, m, names);
  return names;
}
export function parseManifest(value: unknown): Manifest {
  if (!check(value))
    throw Error(
      "Invalid interface definition or unsupported protocol version.",
    );
  checkNumbers(value);
  for (const route of value.app.navigation)
    dependencies(route.page.layout, value);
  return value;
}
export function isRow(value: unknown): value is Row {
  return !!value && typeof value === "object" && !Array.isArray(value);
}
export function failure(error: unknown): Error {
  if (isRow(error)) {
    if (typeof error.detail === "string") return Error(error.detail);
    if (Array.isArray(error.detail))
      return Error(
        error.detail
          .filter(isRow)
          .map((item) =>
            [
              Array.isArray(item.loc)
                ? item.loc.slice(item.loc[0] === "body" ? 1 : 0).join(".")
                : "",
              item.msg,
            ].join(" "),
          )
          .join(". "),
      );
  }
  return Error("The request failed. Please try again.");
}
export function http(
  endpoint: string,
  request: typeof fetch = fetch,
  scope?: string,
): Transport {
  const target = endpoint.replace(/\/$/, "");
  const client = createClient<paths>({
    fetch: request,
    baseUrl: new URL(target, globalThis.location?.href).href,
  });
  return {
    async query(board, _source, query, offset, signal) {
      const { data, error } = await client.POST(routes.boardQuery, {
        params: { path: { name: board.name } },
        body: { query, offset },
        signal,
      });
      if (!data) throw failure(error);
      return data;
    },
    async load(name, signal) {
      const { data, error } = await client.GET(routes.preferences, {
        params: { path: { name } },
        signal,
      });
      if (!data) throw failure(error);
      return data;
    },
    async save(body) {
      const { data, error } = await client.PUT(routes.preferences, {
        params: { path: { name: body.name } },
        body,
      });
      if (!data) throw failure(error);
      return data;
    },
    subscribe(name, refresh, live) {
      if (!live) return () => {};
      const stream = new EventSource(
        target +
          routes.events.replace("{name}", encodeURIComponent(name)) +
          (scope
            ? "?" + new URLSearchParams({ [routes.scopeParam]: scope })
            : ""),
        { withCredentials: true },
      );
      stream.onmessage = refresh;
      stream.onerror = refresh;
      return () => stream.close();
    },
    async manifest(signal) {
      const { data, error } = await client.GET(routes.manifest, { signal });
      if (!data) throw failure(error);
      return data;
    },
    async read(name, signal) {
      const { data, error } = await client.GET(routes.data, {
        params: { path: { name } },
        signal,
      });
      if (!data) throw failure(error);
      return data;
    },
    async execute(name, body) {
      const { data, error } = await client.POST(routes.action, {
        params: { path: { name } },
        body,
      });
      if (!data || typeof data.message !== "string") throw failure(error);
      return data;
    },
  };
}
/** Bind an existing browser store without copying its synchronization lifecycle. */
export interface Replica {
  snapshot: (name: string, signal: AbortSignal) => Promise<readonly Row[]>;
  watch: (name: string, changed: () => void) => () => void;
}
export function withReplica(remote: Transport, replica: Replica): Transport {
  return {
    ...remote,
    query: async (board, source, spec, offset, signal) =>
      localPage(
        source,
        await replica.snapshot(board.model!, signal),
        spec,
        offset,
      ),
    read: async (name, signal) => [...(await replica.snapshot(name, signal))],
    subscribe: (name, refresh) => replica.watch(name, refresh),
  };
}
