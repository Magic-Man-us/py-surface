import createClient from "openapi-fetch";
import type { paths } from "../generated/api";
import { checkpoints } from "./checkpoints";
import type { Connection } from "../session";
import {
  failure,
  http,
  isRow,
  parseManifest,
  type Manifest,
  type Schema,
  type Transport,
  type BoardState,
  type Node,
} from "../client";
import routes from "../generated/endpoints.js";

export type Snapshot = Schema["Snapshot"];
export type Definition = Manifest["app"];
export type Path = (string | number)[];

export function builderClient(connection: Connection) {
  const api = createClient<paths>({
    baseUrl: location.origin,
    fetch: connection.request,
  });

  /** An unfinished JSON edit can have any shape. Only the server can promote it to a manifest. */
  async function validate(value: unknown, state?: BoardState) {
    const response = await connection.request(
      state ? routes.layout : routes.validate,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(state ? { definition: value, state } : value),
      },
    );
    const body: unknown = await response.json();
    if (!response.ok) throw failure(body);
    return parseManifest(body);
  }

  async function project(save?: {
    definition: Definition;
    revision: string;
  }): Promise<Snapshot> {
    const { data, error } = save
      ? await api.PUT(routes.editor, {
          body: save.definition,
          params: { header: { "if-match": save.revision } },
        })
      : await api.GET(routes.editor);
    if (!data) throw failure(error);
    if (
      !isRow(data) ||
      typeof data.filename !== "string" ||
      typeof data.revision !== "string"
    )
      throw Error("Invalid response from builder.");
    parseManifest(data.manifest);
    return data;
  }

  /** The canvas reads real sources. Running a command requires opening the saved application. */
  function canvas(manifest: Manifest): Transport {
    return {
      ...http(routes.api, connection.request, connection.scope),
      manifest: async () => ({ ...manifest, persistent_layouts: false }),
      async execute() {
        throw Error("Open the saved application to run a command.");
      },
      async query(board, _source, query, offset, signal) {
        if (!board.model)
          throw Error("Select a source before running a query.");
        const { data, error } = await api.POST(routes.editorQuery, {
          params: { path: { model: board.model } },
          body: { query, offset },
          signal,
        });
        if (!data) throw failure(error);
        return data;
      },
    };
  }

  return { project, validate, canvas, store: checkpoints(api) };
}
export type BuilderClient = ReturnType<typeof builderClient>;

export function at(value: unknown, path: Path): unknown {
  for (const key of path) {
    if (Array.isArray(value) && typeof key === "number") value = value[key];
    else if (isRow(value) && Object.hasOwn(value, key)) value = value[key];
    else throw Error("Select an existing block.");
  }
  return value;
}

/** Only validated documents enter history. Intermediate edits may be incomplete. */
export function replace(value: unknown, path: Path, next: unknown): unknown {
  if (!path.length) return next;
  const [key, ...rest] = path;
  if (typeof key === "number" && Array.isArray(value))
    return value.map((item, i) =>
      i === key ? replace(item, rest, next) : item,
    );
  if (typeof key === "string" && isRow(value))
    return { ...value, [key]: replace(value[key], rest, next) };
  throw Error("Invalid selection.");
}
export function move<T>(list: T[], from: number, to: number) {
  const items = [...list];
  if (to >= 0 && to < list.length)
    items.splice(to, 0, ...items.splice(from, 1));
  return items;
}
export const rootPath = (page: number): Path => [
  "navigation",
  page,
  "page",
  "layout",
];
export function label(node: Node): string {
  if (node.kind === "text")
    return node.value.trim().slice(0, 38) || node.variant;
  if ("title" in node && node.title) return node.title;
  if ("name" in node) return node.name;
  return "variant" in node ? node.variant : node.kind;
}

/** Change a route and its declared navigation links in one validation request. */
export function renameRoute(
  app: Definition,
  previous: string,
  path: string,
): Definition {
  function visit(node: Node): Node {
    switch (node.kind) {
      case "navigation":
        return {
          ...node,
          links: node.links.map((link) =>
            link.path === previous ? { ...link, path } : link,
          ),
        };
      case "layout":
        return { ...node, children: node.children.map(visit) };
      case "board":
        return {
          ...node,
          widgets: node.widgets.map((widget) => ({
            ...widget,
            content: visit(widget.content),
          })),
        };
      default:
        return node;
    }
  }
  return {
    ...app,
    navigation: app.navigation.map((route) => ({
      ...route,
      path: route.path === previous ? path : route.path,
      page: { ...route.page, layout: visit(route.page.layout) },
    })),
  };
}
