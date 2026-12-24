import { useRef, useEffect, useState, type ReactNode } from "react";
import { isRow, type Schema } from "./client.js";
import routes from "./generated/endpoints.js";

export type Connection = { request: typeof fetch; scope: string };

class AccessDenied extends Error {}

async function session(
  endpoint: string,
  signal: AbortSignal,
): Promise<Schema["Session"]> {
  const response = await fetch(endpoint.replace(/\/$/, "") + routes.session, {
    credentials: "include",
    cache: "no-store",
    signal,
  });
  if (response.status === 401 || response.status === 403)
    throw new AccessDenied("Check your sign-in and workspace access.");
  if (!response.ok)
    throw Error("Unable to open this session. Check your sign-in and access.");
  const data: unknown = await response.json();
  if (
    !isRow(data) ||
    typeof data.scope !== "string" ||
    !data.scope ||
    typeof data.authenticated !== "boolean"
  )
    throw Error("Invalid session response.");
  return { scope: data.scope, authenticated: data.authenticated };
}

/** Pin all requests to one server-confirmed session and unmount its entire tree on change. */
export function SessionGate({
  endpoint,
  children,
}: {
  endpoint: string;
  children: (c: Connection) => ReactNode;
}) {
  const [connection, set] = useState<Connection>();
  const [error, report] = useState("");
  const [paused, pause] = useState(false);
  const retry = useRef<() => void>(() => {});
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let scope: string | undefined;
    let busy = false;
    let timer: number | undefined;
    function expire() {
      if (signal.aborted) return;
      controller.abort();
      set(undefined);
      report("Your session changed. Reload to open your current workspace.");
    }
    async function check() {
      if (busy || signal.aborted) return;
      busy = true;
      try {
        const current = await session(endpoint, signal);
        if (signal.aborted) return;
        pause(false);
        report("");
        if (scope !== undefined) {
          if (current.scope !== scope) expire();
          return;
        }
        scope = current.scope;
        const request: typeof fetch = async (input, init) => {
          const original = new Request(input, init);
          const headers = new Headers(original.headers);
          headers.set(routes.scopeHeader, current.scope);
          const response = await fetch(original, {
            headers,
            credentials: "include",
            signal: AbortSignal.any([signal, original.signal]),
          });
          const observed = response.headers.get(routes.scopeHeader);
          if (
            response.status === 401 ||
            (response.status === 403 && observed === null) ||
            (observed !== null && observed !== current.scope)
          ) {
            expire();
            throw Error("Session changed");
          }
          return response;
        };
        set({ request, scope });
        if (current.authenticated) timer = window.setInterval(check, 30000);
      } catch (e) {
        if (signal.aborted) return;
        if (scope && e instanceof AccessDenied) expire();
        else if (scope) pause(true);
        else report(e instanceof Error ? e.message : "Unable to open session.");
      } finally {
        busy = false;
      }
    }
    const visible = () => {
      if (!document.hidden) void check();
    };
    retry.current = visible;
    window.addEventListener("focus", visible);
    window.addEventListener("pageshow", visible);
    document.addEventListener("visibilitychange", visible);
    void check();
    return () => {
      controller.abort();
      window.clearInterval(timer);
      window.removeEventListener("focus", visible);
      window.removeEventListener("pageshow", visible);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [endpoint]);
  if (error)
    return (
      <main className="pysurface" role="alert">
        {error} <button onClick={() => location.reload()}>Reload</button>
      </main>
    );
  return connection ? (
    <>
      {paused && (
        <main role="alert">
          Session check unavailable.{" "}
          <button onClick={() => retry.current()}>Retry</button>
        </main>
      )}
      <div style={{ display: paused ? "none" : "contents" }}>
        {children(connection)}
      </div>
    </>
  ) : (
    <div role="status">Opening workspace…</div>
  );
}
