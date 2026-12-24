import { useState } from "react";
import limits from "./generated/limits.json";

import {
  ChevronDown,
  ChevronUp,
  Filter,
  Plus,
  ArrowDownUp,
  X,
} from "lucide-react";
import type { QuerySpec, Schema } from "./client.js";
import { timestamp } from "./timestamp.js";
type Field = Schema["FieldInfo"];
type Rule = Schema["Rule-Output"];
type Group = Schema["Group-Output"];
type Op = Schema["Operator"];
const labels: Record<Op, string> = {
  eq: "equals",
  ne: "does not equal",
  contains: "contains",
  starts_with: "starts with",
  gt: "greater than",
  gte: "at least",
  lt: "less than",
  lte: "at most",
  is_null: "is empty",
  not_null: "is present",
};
function choices(f: Field) {
  return f.choices.filter(
    (x): x is string | number | boolean =>
      typeof x === "string" || typeof x === "number" || typeof x === "boolean",
  );
}
function ruleFor(
  f: Field,
  op: Op = f.operators.includes("contains") ? "contains" : "eq",
): Rule {
  const value =
    op === "is_null" || op === "not_null"
      ? null
      : (choices(f)[0] ??
        (f.display === "boolean" ? false : f.display === "number" ? 0 : ""));
  return { field: f.name, op, value };
}
function FieldPicker({
  fields,
  name,
  label,
  choose,
}: {
  fields: Field[];
  name: string;
  label: string;
  choose: (field: Field) => void;
}) {
  return (
    <select
      aria-label={label}
      value={name}
      onChange={(e) => choose(fields[e.target.selectedIndex]!)}
    >
      {fields.map((f) => (
        <option key={f.name} value={f.name}>
          {f.label}
        </option>
      ))}
    </select>
  );
}
function Match({
  value,
  change,
  label,
}: {
  value: Schema["Match"];
  change: (v: Schema["Match"]) => void;
  label: string;
}) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(e) => change(e.target.value === "all" ? "all" : "any")}
    >
      <option value="all">Match all</option>
      <option value="any">Match any</option>
    </select>
  );
}
function Predicate({
  rule,
  fields,
  change,
  remove,
}: {
  rule: Rule;
  fields: Field[];
  change: (v: Rule) => void;
  remove: () => void;
}) {
  const field = fields.find((f) => f.name === rule.field)!;
  const values = field.display === "boolean" ? [true, false] : choices(field);
  const numeric = field.display === "number";
  const date = field.format === "date";
  // Native date inputs require separators even when the saved query omits them.
  const text = String(rule.value);
  const value = date ? (timestamp(text, true)?.date ?? text) : text;
  const update = (value: Rule["value"]) => change({ ...rule, value });
  return (
    <div className="pysurface-tools pysurface-predicate">
      <FieldPicker
        fields={fields}
        name={rule.field}
        label="Filter field"
        choose={(f) => change(ruleFor(f))}
      />
      <select
        aria-label="Comparison"
        value={rule.op}
        onChange={(e) =>
          change(ruleFor(field, field.operators[e.target.selectedIndex]!))
        }
      >
        {field.operators.map((op) => (
          <option value={op} key={op}>
            {labels[op]}
          </option>
        ))}
      </select>
      {rule.value !== null &&
        (values.length ? (
          <select
            aria-label="Filter value"
            value={values.indexOf(rule.value)}
            onChange={(e) => update(values[e.target.selectedIndex]!)}
          >
            {values.map((v, i) => (
              <option key={i} value={i}>
                {String(v)}
              </option>
            ))}
          </select>
        ) : (
          <input
            aria-label="Filter value"
            required={numeric || field.display === "timestamp"}
            type={numeric ? "number" : date ? "date" : "text"}
            min={numeric ? Number.MIN_SAFE_INTEGER : undefined}
            max={numeric ? Number.MAX_SAFE_INTEGER : undefined}
            maxLength={limits.text}
            step={field.integer ? 1 : "any"}
            placeholder={
              field.display === "timestamp"
                ? "ISO date and time"
                : "Type a value"
            }
            value={value}
            onChange={(e) =>
              update(
                numeric && e.target.value !== ""
                  ? e.target.valueAsNumber
                  : e.target.value,
              )
            }
          />
        ))}
      <button type="button" aria-label="Remove filter" onClick={remove}>
        <X size={15} />
      </button>
    </div>
  );
}
const replace = <T,>(list: T[], index: number, next: T) =>
  list.map((v, i) => (i === index ? next : v));
const omit = <T,>(list: T[], index: number) =>
  list.filter((_, i) => i !== index);

/** Draft predicates never trigger a network read until the form is submitted. */
export function QueryBuilder({
  source,
  draft,
  set,
  pending,
  value,
  apply,
}: {
  source: Schema["SourceInfo"];
  value: QuerySpec;
  draft: QuerySpec;
  set: (draft: QuerySpec) => void;
  pending: boolean;
  apply: (q: QuerySpec) => void;
}) {
  // Start compact on phones. Never hide a recovered edit or reset it on resize.
  const [expanded, expand] = useState(
    () =>
      pending ||
      typeof window === "undefined" ||
      !window.matchMedia?.("(max-width: 640px)").matches,
  );
  const filters = value.groups.reduce(
    (total, group) => total + group.rules.length,
    0,
  );
  const fields = source.fields.filter((f) => f.operators.length);
  const first = fields.find((f) => f.name !== source.key) ?? fields[0];
  const unused = fields.filter(
    (f) => !draft.sort.some((s) => s.field === f.name),
  );
  const update = (props: Partial<QuerySpec>) => set({ ...draft, ...props });
  function group(index: number, g: Group) {
    update({
      groups: g.rules.length
        ? replace(draft.groups, index, g)
        : omit(draft.groups, index),
    });
  }
  return (
    <form
      className="pysurface-card pysurface-query-builder"
      onSubmit={(e) => {
        e.preventDefault();
        apply(draft);
      }}
    >
      <div className="pysurface-bar">
        <div className="pysurface-tools">
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => expand(!expanded)}
          >
            <Filter size={17} />
            <strong>Query builder</strong>
            {expanded ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
          </button>
          {!expanded && (
            <small>
              {filters === 1 ? "1 filter" : filters + " filters"} ·{" "}
              {value.sort.length} sort{" "}
              {value.sort.length === 1 ? "key" : "keys"}
            </small>
          )}
          {pending && (
            <small role="status">
              Run the query to apply pending changes before saving or exporting.
            </small>
          )}
          {expanded && draft.groups.length > 1 && (
            <Match
              label="Combine groups"
              value={draft.match}
              change={(match) => update({ match })}
            />
          )}
        </div>
        <div className="pysurface-tools" hidden={!expanded}>
          <button
            type="button"
            disabled={!first || draft.groups.length >= limits.groups}
            onClick={() =>
              first &&
              update({
                groups: [
                  ...draft.groups,
                  { match: "all", rules: [ruleFor(first)] },
                ],
              })
            }
          >
            <Plus size={15} />
            {draft.groups.length ? "Add group" : "Add filter"}
          </button>
          <button
            type="button"
            disabled={!unused.length || draft.sort.length >= limits.sort}
            onClick={() =>
              update({
                sort: [
                  ...draft.sort,
                  { field: unused[0]!.name, descending: false },
                ],
              })
            }
          >
            <ArrowDownUp size={14} />
            Add sort
          </button>
        </div>
      </div>
      {draft.groups.map((g, i) => (
        <fieldset key={i} className="pysurface-stack" hidden={!expanded}>
          <legend>Group {i + 1}</legend>
          <div className="pysurface-tools">
            <Match
              value={g.match}
              label="Combine filters"
              change={(match) => group(i, { ...g, match })}
            />
            <button
              type="button"
              disabled={g.rules.length >= limits.rules}
              onClick={() =>
                group(i, { ...g, rules: [...g.rules, ruleFor(first!)] })
              }
            >
              Add condition
            </button>
            <button
              type="button"
              onClick={() => update({ groups: omit(draft.groups, i) })}
            >
              Remove group
            </button>
          </div>
          {g.rules.map((r, j) => (
            <Predicate
              key={j}
              fields={fields}
              rule={r}
              change={(next) =>
                group(i, { ...g, rules: replace(g.rules, j, next) })
              }
              remove={() => group(i, { ...g, rules: omit(g.rules, j) })}
            />
          ))}
        </fieldset>
      ))}
      <div className="pysurface-bar" hidden={!expanded}>
        <div className="pysurface-tools">
          {draft.sort.map((s, i) => (
            <div className="pysurface-tools" key={s.field}>
              <small>{i ? "Then" : "Sort by"}</small>
              <FieldPicker
                label="Sort field"
                name={s.field}
                fields={fields.filter(
                  (f) => f.name === s.field || unused.includes(f),
                )}
                choose={(f) =>
                  update({
                    sort: replace(draft.sort, i, { ...s, field: f.name }),
                  })
                }
              />
              <select
                aria-label="Sort direction"
                value={s.descending ? "desc" : "asc"}
                onChange={(e) =>
                  update({
                    sort: replace(draft.sort, i, {
                      ...s,
                      descending: e.target.value === "desc",
                    }),
                  })
                }
              >
                <option value="asc">Ascending</option>
                <option value="desc">Descending</option>
              </select>
              <button
                type="button"
                aria-label="Remove sort"
                onClick={() => update({ sort: omit(draft.sort, i) })}
              >
                <X size={15} />
              </button>
            </div>
          ))}
        </div>
        <div className="pysurface-tools">
          <label>
            Rows{" "}
            <input
              type="number"
              required
              min={1}
              max={limits.limit}
              value={draft.limit || ""}
              onChange={(e) => update({ limit: Number(e.target.value) })}
            />
          </label>
          <button
            type="button"
            onClick={() =>
              set({ ...value, groups: [], sort: [], match: "all" })
            }
          >
            Clear
          </button>
          <button className="primary">Run query</button>
        </div>
      </div>
    </form>
  );
}
