import { useState, type FormEvent } from "react";
import {
  checkNumber,
  parseJson,
  isRow,
  type Manifest,
  type Schema,
} from "../client";
import {
  useInspectorDraft,
  type InspectorRecovery,
  type InspectorValues,
} from "./inspector-draft";
import schema from "../generated/schema.json";

type Property = {
  oneOf?: unknown;
  const?: unknown;
  type?: string;
  enum?: readonly string[];
  anyOf?: readonly Property[];
  $ref?: string;
  minimum?: number;
  maximum?: number;
  properties?: Record<string, Property>;
};
const defs: Record<string, Property> = schema.$defs;
const mapping: Record<string, string> =
  schema.$defs.Component.discriminator.mapping;
const dereference = (spec: Property) =>
  spec.$ref ? (defs[spec.$ref.split("/").at(-1)!] ?? spec) : spec;
export const designFields = Object.keys(schema.$defs.Defaults.properties);
export const human = (key: string) =>
  key.replace(/_/g, " ").replace(/^./, (x) => x.toUpperCase());
/** Graph endpoints accept identifiers. Other charts plot a numeric measure. */
export function chartYFields(fields: Schema["FieldInfo"][], variant: string) {
  return variant === "graph" || variant === "agent-graph"
    ? fields
    : fields.filter((field) => field.display === "number");
}

const bindings = new Set([
  "primary",
  "secondary",
  "field",
  "group",
  "series",
  "x",
  "y",
]);
function describe(raw: Property) {
  const nullable = raw.anyOf?.some((p) => p.type === "null");
  const field = dereference(raw.anyOf?.find((p) => p.type !== "null") ?? raw);
  return { nullable, field };
}
function properties(type: string) {
  const name = mapping[type]?.split("/").at(-1) ?? type;
  return defs[name]?.properties ?? {};
}
type Props = InspectorRecovery & {
  type: string;
  item: Record<string, unknown>;
  manifest: Manifest;
  apply: (value: Record<string, unknown>) => void;
  pending: (changed: boolean) => void;
  cancel: () => void;
};
const nested = [
  "kind",
  "children",
  "widgets",
  "content",
  "navigation",
  "version",
  "defaults",
  "layout",
  "page",
];
/** Derive property inputs and enum choices directly from the Python JSON Schema. */
export function Fields({
  type,
  item,
  manifest,
  apply,
  pending,
  cancel,
  recovered,
  capture,
}: Props) {
  const [error, report] = useState("");
  const spec = properties(type);
  const draft = useInspectorDraft({ recovered, capture });
  const model = draft.text("model", String(item.model ?? ""));
  const variant = draft.text("variant", String(item.variant ?? ""));
  const operation = draft.text("operation", String(item.operation ?? ""));
  const json = new Set<string>();
  const fields = Object.keys(spec).filter((k) => !nested.includes(k));
  function choices(key: string, source = model, style = variant) {
    const available = manifest.sources[source]?.fields ?? [];
    const allowed = key === "y" ? chartYFields(available, style) : available;
    return allowed.map((field) => field.name);
  }
  const missingY = type === "chart" && !choices("y").length;
  function rebind(keyChanged: string, next: string) {
    // Preserve the source or variant and all dependent selectors in one checkpoint.
    const patch: InspectorValues = { [keyChanged]: next };
    for (const key of fields) {
      if (!bindings.has(key)) continue;
      const options = choices(
        key,
        keyChanged === "model" ? next : model,
        keyChanged === "variant" ? next : variant,
      );
      const previous = draft.text(key, String(item[key] ?? ""));
      patch[key] = options.includes(previous)
        ? previous
        : describe(spec[key]!).nullable
          ? ""
          : (options[0] ?? "");
    }
    draft.update(patch);
  }
  function control(key: string) {
    const { field, nullable } = describe(spec[key]!);
    const options =
      key === "model"
        ? Object.keys(manifest.sources)
        : key === "operation"
          ? Object.keys(manifest.operations)
          : bindings.has(key)
            ? choices(key)
            : field.enum;
    const value = item[key];
    const props = draft.input(key, value == null ? "" : String(value));
    const title = human(key);
    if (field.type === "boolean")
      return (
        <label key={key} className="pysurface-builder-check">
          <input
            name={key}
            type="checkbox"
            checked={(draft.values[key] ?? value) === true}
            onChange={(e) => draft.update({ [key]: e.currentTarget.checked })}
          />
          {title}
        </label>
      );
    let input;
    if (options)
      input = (
        <select
          {...props}
          onChange={
            key === "model" || (type === "chart" && key === "variant")
              ? (event) => rebind(key, event.currentTarget.value)
              : props.onChange
          }
          required={!nullable}
        >
          {nullable && (
            <option value="">
              {type === "Defaults"
                ? "Auto"
                : designFields.includes(key)
                  ? "Inherit"
                  : "None"}
            </option>
          )}
          {options.map((v) => (
            <option key={v} value={v}>
              {human(v)}
            </option>
          ))}
        </select>
      );
    else if (field.type === "number" || field.type === "integer")
      input = (
        <input
          {...props}
          type="number"
          min={field.minimum}
          max={field.maximum}
          step={field.type === "integer" ? 1 : "any"}
          required={!nullable}
        />
      );
    else if (field.type === "string" && key !== "filters")
      input =
        key === "value" || key === "description" || key === "before" ? (
          <textarea {...props} rows={key === "value" ? 6 : 3} />
        ) : (
          <input {...props} />
        );
    else {
      json.add(key);
      input = (
        <textarea
          className="pysurface-builder-code"
          spellCheck={false}
          {...draft.input(key, JSON.stringify(value, null, 2))}
          rows={4}
        />
      );
    }
    return (
      <label key={key}>
        {title}
        {json.has(key) ? " · JSON" : ""}
        {input}
      </label>
    );
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const out = { ...item };
    const form = new FormData(e.currentTarget);
    for (const key of fields) {
      if (!Object.hasOwn(draft.values, key)) continue;
      const {
        nullable,
        field: { type: t },
      } = describe(spec[key]!);
      // Recovered drafts may predate the current source's allowed bindings.
      const text = bindings.has(key)
        ? String(form.get(key) ?? "")
        : draft.text(key);
      try {
        out[key] = json.has(key)
          ? parseJson(text)
          : t === "boolean"
            ? draft.values[key]
            : !text && nullable
              ? null
              : t === "number" || t === "integer"
                ? checkNumber(Number(text))
                : text;
      } catch (err) {
        report(
          human(key) +
            " · " +
            (err instanceof Error ? err.message : "Invalid value"),
        );
        return;
      }
    }
    report("");
    apply(out);
  }
  return (
    <form
      className="pysurface-builder-fields"
      onSubmit={submit}
      onChange={() => pending(true)}
    >
      {fields.filter((key) => !designFields.includes(key)).map(control)}
      {type === "form" && (
        <details>
          <summary>Compatible widgets</summary>
          {manifest.operations[operation]?.fields.map((field) => (
            <p key={field.name}>
              <strong>{field.name}</strong> · {field.widgets.join(", ")}
            </p>
          ))}
        </details>
      )}
      {fields.some((key) => designFields.includes(key)) && (
        <details open={type === "Defaults"}>
          <summary>
            {type === "Defaults" ? "Appearance" : "Appearance overrides"}
          </summary>
          {fields.filter((key) => designFields.includes(key)).map(control)}
        </details>
      )}
      {missingY && (
        <small role="alert">
          Choose a source with a numeric Y field or switch to a graph.
        </small>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="pysurface-builder-actions">
        <button className="pysurface-builder-primary" disabled={missingY}>
          Apply changes
        </button>
        <button type="button" onClick={cancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

export function DocumentEditor({
  value,
  apply,
  pending,
  cancel,
  capture,
  recovered,
}: InspectorRecovery & {
  value: unknown;
  apply: (next: unknown) => void;
  pending: (v: boolean) => void;
  cancel: () => void;
}) {
  const [text, set] = useState(() =>
    typeof recovered?.document === "string"
      ? recovered.document
      : JSON.stringify(value, null, 2),
  );
  const [error, report] = useState("");
  return (
    <form
      className="pysurface-builder-fields"
      onSubmit={(e) => {
        e.preventDefault();
        try {
          const next = parseJson(text);
          if (!isRow(next)) throw Error("A definition must be a JSON object.");
          report("");
          apply(next);
        } catch (e) {
          report(String(e));
        }
      }}
    >
      <label>
        Configuration JSON
        <textarea
          className="pysurface-builder-code"
          spellCheck={false}
          name="document"
          rows={24}
          value={text}
          onChange={(e) => {
            set(e.target.value);
            capture({ document: e.target.value });
            pending(true);
          }}
        />
      </label>
      {error && <p role="alert">{error}</p>}
      <div className="pysurface-builder-actions">
        <button className="pysurface-builder-primary">Apply JSON</button>
        <button type="button" onClick={cancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
