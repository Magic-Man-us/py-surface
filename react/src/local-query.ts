import { timestamp } from "./timestamp.js";
import type { Row, Schema, QuerySpec } from "./client.js";
type Value = Schema["Scalar"] | bigint;

/** Match Python's Unicode code point ordering, including supplementary characters. */
function compare(a: Value, b: Value): number {
  if (a === b) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  if (typeof a === "string" && typeof b === "string") {
    for (let i = 0; i < Math.min(a.length, b.length); i++) {
      const difference = a.codePointAt(i)! - b.codePointAt(i)!;
      if (difference) return difference;
    }
    return a.length - b.length;
  }
  return a < b ? -1 : 1;
}

/** Evaluate a checked query against an already synchronized browser replica. */
export function localPage(
  source: Schema["SourceInfo"],
  rows: readonly Row[],
  spec: QuerySpec,
  offset: number,
): Schema["QueryResult"] {
  const fields = new Map(source.fields.map((f) => [f.name, f]));
  const instants = new Map<string, bigint>();
  function value(field: string, v: unknown): Value {
    if (v == null) return null;
    if (typeof v === "number" || typeof v === "boolean") return v;
    const text = String(v);
    const info = fields.get(field);
    if (info?.display !== "timestamp") return text;
    const key = info.format + ":" + text;
    const previous = instants.get(key);
    if (previous !== undefined) return previous;
    const parsed = timestamp(text, info.format === "date");
    if (!parsed) throw Error("Enter an ISO date and time.");
    const micros =
      BigInt(parsed.milliseconds) * 1000n + BigInt(parsed.remainder);
    instants.set(key, micros);
    return micros;
  }
  function match(row: Row, rule: Schema["Rule-Output"]) {
    const a = value(rule.field, row[rule.field]),
      b = value(rule.field, rule.value);
    if (rule.op === "is_null") return a == null;
    if (rule.op === "not_null") return a != null;
    if (a == null) return false;
    switch (rule.op) {
      case "contains":
        return String(a).toLowerCase().includes(String(b).toLowerCase());
      case "starts_with":
        return String(a).toLowerCase().startsWith(String(b).toLowerCase());
      case "eq":
        return a === b;
      case "ne":
        return a !== b;
      case "gt":
        return compare(a, b) > 0;
      case "gte":
        return compare(a, b) >= 0;
      case "lt":
        return compare(a, b) < 0;
      case "lte":
        return compare(a, b) <= 0;
    }
  }
  const list = rows.filter(
    (row) =>
      !spec.groups.length ||
      spec.groups[spec.match === "all" ? "every" : "some"]((g) =>
        g.rules[g.match === "all" ? "every" : "some"]((r) => match(row, r)),
      ),
  );
  if (spec.sort.length)
    list.sort((a, b) => {
      for (const sort of spec.sort) {
        const x = value(sort.field, a[sort.field]),
          y = value(sort.field, b[sort.field]);
        const order = compare(x, y);
        if (order)
          return x == null || y == null || !sort.descending ? order : -order;
      }
      return compare(String(a[source.key]), String(b[source.key]));
    });
  return { rows: list.slice(offset, offset + spec.limit), total: list.length };
}
