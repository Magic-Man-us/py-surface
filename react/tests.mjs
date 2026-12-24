import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import Ajv from "ajv/dist/2020.js";
import validate from "./src/generated/check.js";
import { withReplica, parseManifest, http } from "./dist/index.js";

const visual = {
  text_size: null,
  title_size: null,
  align: null,
  spacing: null,
  theme: null,
  radius: null,
  accent: null,
};
const shell = {
  persistent_layouts: false,
  version: 5,
  app: {
    version: 1,
    header: true,
    breadcrumbs: false,
    page_titles: true,
    theme_switch: false,
    title: "Test",
    defaults: {
      theme: "system",
      accent: "blue",
      radius: "soft",
      text_size: "md",
      title_size: null,
      spacing: "normal",
      align: "start",
    },
    navigation: [
      {
        path: "/",
        page: {
          ...visual,
          title: "Page",
          description: "",
          layout: {
            ...visual,
            kind: "text",
            variant: "heading",
            tone: "neutral",
            value: "Welcome",
          },
        },
      },
    ],
  },
  sources: {},
  operations: {},
};
test("checked runtime schema accepts the generated format", () => {
  assert.equal(parseManifest(shell), shell);
});
test("the optimized validator agrees with the original schema on inherited fields", () => {
  const schema = JSON.parse(
    readFileSync(
      new URL("./src/generated/schema.json", import.meta.url),
      "utf8",
    ),
  );
  const reference = new Ajv({ strict: false }).compile(schema);
  for (const field of Object.keys(visual)) {
    for (const value of [
      null,
      shell.app.defaults[field],
      "invalid",
      false,
      {},
      undefined,
    ]) {
      const candidate = structuredClone(shell);
      const page = candidate.app.navigation[0].page;
      for (const node of [page, page.layout]) {
        if (value === undefined) delete node[field];
        else node[field] = value;
        assert.equal(
          validate(candidate),
          reference(candidate),
          field + " · " + String(value),
        );
        node[field] = null;
      }
    }
  }
});
test("reject an unsupported version and unknown fields", () => {
  assert.throws(() => parseManifest({ ...shell, version: 4 }));
  assert.throws(() => parseManifest({ ...shell, version: 99 }));
  assert.throws(() => parseManifest({ ...shell, unrecognized: true }));
});
test("reject unsafe integers in nested JSON before an edit can round them", () => {
  const copy = structuredClone(shell);
  copy.app.navigation[0].page.layout = {
    ...visual,
    kind: "extension",
    name: "limits",
    props: { values: [Number.MAX_SAFE_INTEGER + 1] },
  };
  assert.throws(() => parseManifest(copy), /safe range/);
});
test("dangling action bindings fail before rendering", () => {
  const copy = structuredClone(shell);
  copy.app.navigation[0].page.layout = {
    ...visual,
    kind: "form",
    operation: "missing",
    title: "Form",
    submit: "Send",
    steps: [],
    controls: [],
    prefill: false,
    confirm: null,
  };
  assert.throws(() => parseManifest(copy), /Unknown binding/);
});
test("a local replica owns reads and disposes its own subscription", async () => {
  let listeners = new Set();
  let value = 1,
    changes = 0;
  const local = withReplica(
    {
      execute: async () => {
        throw Error("Read-only");
      },
    },
    {
      snapshot: async (name) => [{ name, id: value }],
      watch: (_, changed) => {
        listeners.add(changed);
        return () => listeners.delete(changed);
      },
    },
  );
  const stop = local.subscribe(
    "Rows",
    () => {
      changes++;
    },
    false,
  );
  const signal = new AbortController().signal;
  assert.deepEqual(await local.read("Rows", signal), [{ name: "Rows", id: 1 }]);
  value++;
  listeners.forEach((cb) => cb());
  assert.equal(changes, 1);
  assert.deepEqual(await local.read("Rows", signal), [{ name: "Rows", id: 2 }]);
  stop();
  assert.equal(listeners.size, 0);
  await assert.rejects(
    local.execute("write", { keys: [], values: {} }),
    /Read-only/,
  );
});
test("HTTP adapter preserves prefixes and passes cancellation to fetch", async () => {
  const controller = new AbortController();
  const calls = [];
  const transport = http(
    "https://example.org/deep/prefix/",
    async (request) => {
      calls.push(request.url);
      if (request.method === "POST") {
        assert.deepEqual(await request.json(), {
          keys: ["a"],
          values: { title: "Go" },
        });
        return Response.json({ message: "Done" });
      }
      return Response.json(request.url.endsWith("/") ? shell : []);
    },
  );
  assert.deepEqual(await transport.manifest(controller.signal), shell);
  await transport.read("Ticket", controller.signal);
  await transport.execute("edit", { keys: ["a"], values: { title: "Go" } });
  assert.deepEqual(calls, [
    "https://example.org/deep/prefix/",
    "https://example.org/deep/prefix/data/Ticket",
    "https://example.org/deep/prefix/actions/edit",
  ]);
  const cancelled = http("https://example.org", async (request) => {
    request.signal.throwIfAborted();
    throw Error("Signal was ignored");
  });
  controller.abort();
  await assert.rejects(cancelled.manifest(controller.signal), {
    name: "AbortError",
  });
});
test("a form referencing a nonexistent wizard field is rejected", () => {
  const copy = structuredClone(shell);
  copy.app.navigation[0].page.layout = {
    ...visual,
    kind: "form",
    operation: "change",
    title: "Form",
    submit: "Send",
    steps: [{ title: "Change", fields: ["unknown"] }],
    controls: [],
    prefill: false,
    confirm: null,
  };
  copy.operations.change = { model: null, selection: "none", fields: [] };
  assert.throws(() => parseManifest(copy), /Unknown form field/);
});

const board = { name: "desk", model: "Ticket" };
const source = {
  key: "id",
  fields: [
    { name: "id", display: "text" },
    { name: "label", display: "text" },
    { name: "count", display: "number" },
    { name: "time", display: "timestamp" },
  ],
};
const rows = [
  { id: "c", label: "Gate", count: 5, time: "2026-01-01T00:00:00Z" },
  { id: "a", label: "gateway", count: 5, time: "2025-12-31T19:00:00-05:00" },
  { id: "d", label: "Docs", count: 2, time: "2025-12-31T00:00:00Z" },
  { id: "b", label: "Cache", count: null, time: "2026-01-02T00:00:00Z" },
];
const spec = {
  match: "all",
  groups: [
    {
      match: "any",
      rules: [
        { field: "label", op: "contains", value: "ATE" },
        { field: "count", op: "is_null", value: null },
      ],
    },
  ],
  sort: [{ field: "count", descending: true }],
  limit: 2,
};
test("replica queries group rules, break ties by key and keep nulls last", async () => {
  const client = withReplica(
    {},
    {
      snapshot: async () => rows,
      watch: () => () => {},
    },
  );
  const signal = new AbortController().signal;
  {
    assert.deepEqual(await client.query(board, source, spec, 0, signal), {
      total: 3,
      rows: [rows[1], rows[0]],
    });
    assert.deepEqual(await client.query(board, source, spec, 2, signal), {
      total: 3,
      rows: [rows[3]],
    });
    const time = {
      ...spec,
      groups: [
        {
          match: "all",
          rules: [{ field: "time", op: "eq", value: "2026-01-01T00:00:00Z" }],
        },
      ],
    };
    assert.deepEqual(await client.query(board, source, time, 0, signal), {
      total: 2,
      rows: [rows[1], rows[0]],
    });
  }
  assert.deepEqual(
    rows.map((r) => r.id),
    ["c", "a", "d", "b"],
  );
});
test("board transport forwards pagination and surfaces a stale revision", async () => {
  const api = http("https://example.org/custom", async (req) => {
    if (req.method === "PUT")
      return Response.json({ detail: "Reload first" }, { status: 409 });
    assert.equal(req.url, "https://example.org/custom/boards/desk/query");
    assert.deepEqual(await req.json(), { query: spec, offset: 2 });
    return Response.json({ rows: [rows[3]], total: 3 });
  });
  assert.equal(
    (await api.query(board, source, spec, 2, new AbortController().signal))
      .total,
    3,
  );
  await assert.rejects(api.save({ name: "desk", revision: 1 }), /Reload first/);
});

test("browser and Python queries share exact timestamp and Unicode ordering", async () => {
  const corpus = JSON.parse(
    readFileSync(
      new URL("../tests/query-parity.json", import.meta.url),
      "utf8",
    ),
  );
  const replica = withReplica(
    {},
    { snapshot: async () => corpus.rows, watch: () => () => {} },
  );
  const info = {
    ...source,
    fields: [
      ...source.fields,
      { name: "changed", display: "timestamp", format: "date-time" },
    ],
  };
  for (const { field, op, value, ids } of corpus.cases) {
    const query = {
      ...spec,
      limit: 50,
      groups: op ? [{ match: "all", rules: [{ field, op, value }] }] : [],
      sort: [{ field, descending: false }],
    };
    const result = await replica.query(
      board,
      info,
      query,
      0,
      new AbortController().signal,
    );
    assert.deepEqual(
      result.rows.map((row) => row.id),
      ids,
    );
  }
  for (const value of corpus.invalidTimestamps) {
    const rule = { field: "changed", op: "eq", value };
    await assert.rejects(
      replica.query(
        board,
        info,
        { ...spec, groups: [{ match: "all", rules: [rule] }] },
        0,
        new AbortController().signal,
      ),
      /ISO date and time/,
    );
  }
});
