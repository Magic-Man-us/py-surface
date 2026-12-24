import { SessionGate, type Connection } from "./session.js";
import routes from "./generated/endpoints.js";
import { appearance, visual } from "./appearance.js";
import {
  BoardEdit,
  Context,
  type ExtensionRenderer,
  type Selections,
} from "./context.js";
import { Palette } from "./overlays.js";
import { useContext, useEffect, useMemo, useState, useRef } from "react";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
  useQueries,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import {
  Layers,
  Search,
  Sun,
  Moon,
  Monitor,
  RotateCw,
  X,
  ChevronRight,
} from "lucide-react";
import {
  http,
  validateRows,
  parseManifest,
  type Dataset,
  type Manifest,
  type Row,
  type Schema,
  type Transport,
  dependencies,
} from "./client.js";
import { Render } from "./render.js";

function problem(e: unknown) {
  return e instanceof Error ? e.message : "Unable to load the interface.";
}
function Retry({ error, retry }: { error: unknown; retry: () => void }) {
  return (
    <div className="pysurface-message" role="alert">
      {problem(error)} <button onClick={retry}>Retry</button>
    </div>
  );
}
export type ApplicationProps = {
  endpoint?: string;
  transport?: Transport;
  extension?: ExtensionRenderer;
  scope?: string;
  refreshMs?: number;
};
export function Application({
  endpoint = routes.api,
  transport,
  scope = "",
  ...props
}: ApplicationProps) {
  const key = JSON.stringify([endpoint, scope]);
  if (transport) return <Mount key={key} api={transport} {...props} />;
  return (
    <SessionGate key={key} endpoint={endpoint}>
      {(connection) => (
        <Connected endpoint={endpoint} connection={connection} {...props} />
      )}
    </SessionGate>
  );
}
function Connected({
  endpoint,
  connection,
  ...props
}: Omit<Props, "api"> & { endpoint: string; connection: Connection }) {
  const api = useMemo(
    () => http(endpoint, connection.request, connection.scope),
    [connection, endpoint],
  );
  return <Mount api={api} {...props} />;
}
type Props = Pick<ApplicationProps, "extension" | "refreshMs"> & {
  api: Transport;
};
function Mount(props: Props) {
  const client = useMemo(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: false,
            refetchOnWindowFocus: false,
            staleTime: Infinity,
          },
        },
      }),
    [props.api],
  );
  return (
    <QueryClientProvider client={client}>
      <Shell {...props} />
    </QueryClientProvider>
  );
}
function Shell(props: Props) {
  const query = useQuery({
    queryKey: ["manifest"],
    queryFn: async ({ signal }) =>
      parseManifest(await props.api.manifest(signal)),
  });
  if (query.error)
    return (
      <div className="pysurface">
        <Retry error={query.error} retry={() => void query.refetch()} />
      </div>
    );
  if (!query.data) return <div role="status">Loading interface…</div>;
  return <Workspace {...props} manifest={query.data} />;
}
function Workspace({
  api,
  manifest,
  extension,
  refreshMs,
}: Props & { manifest: Manifest }) {
  const { app } = manifest;
  const editorPath = useContext(BoardEdit)?.path;
  useEffect(() => {
    document.title = app.title;
  }, [app.title]);
  function currentRoute() {
    return (
      app.navigation.find(
        (r) => r.path === (editorPath ?? location.hash.slice(1)),
      ) ?? app.navigation[0]!
    );
  }
  const [route, go] = useState(currentRoute);
  const [palette, open] = useState(false);
  const [notice, notify] = useState<{ message: string; error: boolean }>();
  const [theme, change] = useState<Schema["Theme"]>(app.defaults.theme);
  // Model names can coincide with Object properties, including constructor.
  const [selection, update] = useState<ReadonlyMap<string, string[]>>(
    () => new Map(),
  );
  const client = useQueryClient();
  const names = useMemo(() => {
    return [...dependencies(route.page.layout, manifest)];
  }, [route, manifest]);
  const refresh = () => client.invalidateQueries({ queryKey: ["data"] });
  useEffect(() => {
    const hash = () => {
      if (editorPath !== undefined) return;
      const next = currentRoute();
      if (next.path === route.path) return;
      go(next);
      update(new Map());
      notify(undefined);
    };
    function shortcut(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key === "k") {
        event.preventDefault();
        open((p) => !p);
      }
    }
    window.addEventListener("hashchange", hash);
    window.addEventListener("keydown", shortcut);
    return () => {
      window.removeEventListener("hashchange", hash);
      window.removeEventListener("keydown", shortcut);
    };
  }, [app, route, editorPath]);
  useEffect(() => {
    const stop = names.map((name) =>
      api.subscribe?.(
        name,
        () => void client.invalidateQueries({ queryKey: ["data", name] }),
        manifest.sources[name]!.live,
      ),
    );
    return () => stop.forEach((dispose) => dispose?.());
  }, [api, names, client, manifest]);
  useEffect(() => {
    if (notice && !notice.error) {
      const timer = setTimeout(() => notify(undefined), 4000);
      return () => clearTimeout(timer);
    }
  }, [notice]);
  const queries = useQueries({
    queries: names.map((name) => ({
      queryKey: ["data", name],
      staleTime: 0,
      refetchInterval: refreshMs,
      queryFn: async ({ signal }: { signal: AbortSignal }) => {
        const rows = await api.read(name, signal);
        validateRows(name, manifest.sources[name], rows);
        return rows;
      },
    })),
  });
  const data: Dataset = Object.fromEntries(
    names.map((name, i) => [name, queries[i]?.data ?? []]),
  );
  const selected: Selections = Object.fromEntries(
    names.map((name) => {
      const key = manifest.sources[name]!.key;
      const rows = data[name]!;
      const present = new Set(rows.map((row) => String(row[key])));
      const keys = (selection.get(name) ?? []).filter((k) => present.has(k));
      return [name, keys];
    }),
  );
  const error = queries.find((q) => q.error)?.error;
  const ready = queries.every((q) => q.data !== undefined);
  const lock = useRef(false);
  const [busy, setBusy] = useState(false);
  const mutation = useMutation({
    mutationFn: ({ name, body }: { name: string; body: Schema["Payload"] }) =>
      api.execute(name, body),
  });
  async function run(name: string, values: Row, explicit?: string[]) {
    if (error || lock.current) return false;
    const op = manifest.operations[name];
    if (!op) return false;
    const keys = op.model ? (explicit ?? selected[op.model] ?? []) : [];
    lock.current = true;
    setBusy(true);
    try {
      const result = await mutation.mutateAsync({
        name,
        body: { keys, values },
      });
      notify({ message: result.message, error: false });
      await refresh();
      return true;
    } catch (error) {
      notify({ message: problem(error), error: true });
      return false;
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  const links = app.navigation.map((r) => ({
    path: r.path,
    label: r.page.title,
  }));
  const ThemeIcon = theme === "dark" ? Moon : theme === "light" ? Sun : Monitor;
  return (
    <div
      className="pysurface"
      data-theme={theme}
      data-accent={app.defaults.accent}
      data-radius={app.defaults.radius}
      style={appearance(app.defaults)}
    >
      {app.header && (
        <header className="pysurface-header">
          <strong>
            <Layers size={21} />
            {app.title}
          </strong>
          {links.length > 1 && (
            <nav aria-label="Pages">
              {links.map((l) => (
                <a
                  key={l.path}
                  aria-current={route.path === l.path ? "page" : undefined}
                  href={"#" + l.path}
                >
                  {l.label}
                </a>
              ))}
            </nav>
          )}
          <div className="pysurface-tools">
            {links.length > 1 && (
              <button
                aria-label="Command palette ⌘ K"
                aria-keyshortcuts="Meta+k Control+k"
                onClick={() => open(true)}
              >
                <Search size={16} />
                <kbd aria-hidden="true">⌘ K</kbd>
              </button>
            )}
            {Object.keys(manifest.sources).length > 0 && (
              <button aria-label="Refresh data" onClick={() => void refresh()}>
                <RotateCw size={16} />
              </button>
            )}
            {app.theme_switch && (
              <label className="pysurface-theme">
                <ThemeIcon size={16} />
                <select
                  aria-label="Theme"
                  value={theme}
                  onChange={(e) => {
                    const next = e.target.value;
                    if (
                      next === "light" ||
                      next === "dark" ||
                      next === "system"
                    ) {
                      change(next);
                    }
                  }}
                >
                  <option value="system">System</option>
                  <option value="light">Light</option>
                  <option value="dark">Dark</option>
                </select>
              </label>
            )}
          </div>
        </header>
      )}
      <main {...visual(route.page)}>
        {app.breadcrumbs && (
          <small className="pysurface-crumb">
            {app.title} <ChevronRight size={13} /> {route.page.title}
          </small>
        )}
        {app.page_titles && <h1>{route.page.title}</h1>}
        {route.page.description && (
          <p className={app.page_titles ? "pysurface-description" : "muted"}>
            {route.page.description}
          </p>
        )}
        {error && <Retry error={error} retry={() => void refresh()} />}
        {!ready && !error && (
          <div role="status" className="pysurface-skeleton">
            Loading records…
          </div>
        )}
        {ready && (
          <Context.Provider
            value={{
              manifest,
              api,
              refreshMs,
              data,
              selected,
              choose: (name, keys) =>
                update((prev) => new Map(prev).set(name, keys)),
              run,
              pending: busy || !!error,
              extension,
            }}
          >
            <Render key={route.path} node={route.page.layout} />
          </Context.Provider>
        )}
      </main>
      {palette && <Palette links={links} close={() => open(false)} />}
      {notice && (
        <div
          className="pysurface-toast"
          role={notice.error ? "alert" : "status"}
          data-tone={notice.error ? "danger" : "positive"}
        >
          {notice.message}
          <button aria-label="Dismiss" onClick={() => notify(undefined)}>
            <X size={14} />
          </button>
        </div>
      )}
    </div>
  );
}
