import { useState } from "react";
import schema from "../generated/schema.json";
import limits from "../generated/limits.json";
import { parseJson, type Manifest } from "../client";
import { useInspectorDraft, type InspectorRecovery } from "./inspector-draft";
import { chartYFields, human } from "./fields";

// HTML patterns use Unicode sets, where a trailing class hyphen needs escaping.
const namePattern = schema.$defs.Name.pattern.replace("-]", "\\-]");
const types = schema.$defs.Component.discriminator.mapping;
type Kind = keyof typeof types;
const kinds = Object.keys(types).filter((key): key is Kind =>
  Object.hasOwn(types, key),
);
type Props = InspectorRecovery & {
  manifest: Manifest;
  widget: boolean;
  insideWidget: boolean;
  add: (node: unknown, key: string, title: string) => void;
  cancel: () => void;
};
const requiredSource: Kind[] = [
  "chart",
  "collection",
  "table",
  "metric",
  "inspector",
];

/** Each insertion starts with required content. Python supplies presentation defaults. */
export function Insert({
  manifest,
  widget,
  insideWidget,
  add,
  cancel,
  recovered,
  capture,
}: Props) {
  const draft = useInspectorDraft({ recovered, capture });
  const kind = kinds.find((k) => k === draft.values.kind) ?? "text";
  const models = Object.keys(manifest.sources);
  const operations = Object.keys(manifest.operations);
  const buttons = operations.filter(
    (name) =>
      !manifest.operations[name]!.fields.some((field) => field.required),
  );
  const needModel = requiredSource.includes(kind);
  const requested = draft.text("model", models[0] ?? "");
  const model = needModel && !requested ? (models[0] ?? "") : requested;
  const fields = manifest.sources[model]?.fields ?? [];
  const chart = draft.text(
    "chart",
    schema.$defs.Chart.properties.variant.enum[0],
  );
  const yFields = chartYFields(fields, chart);
  const variant = draft.text("variant", "paragraph");
  const [error, report] = useState("");
  const needOperation = kind === "form" || kind === "buttons";
  const titleRequired =
    widget ||
    kind === "metric" ||
    kind === "chart" ||
    kind === "progress" ||
    kind === "buttons";
  const empty = { kind: "layout", variant: "stack", children: [] };
  return (
    <form
      className="pysurface-builder-fields"
      onSubmit={(e) => {
        e.preventDefault();
        const data = new FormData(e.currentTarget);
        const get = (k: string) => String(data.get(k) ?? "");
        const title = get("title").trim(),
          key = get("key");
        const label = title ? { title } : {};
        const value = get("value");
        const operation = get("operation");
        function create(): unknown {
          switch (kind) {
            case "text":
              return { kind, value, variant };
            case "layout": {
              const style = get("layout");
              const two = ["split", "sidebar"].includes(style);
              const panels = ["tabs", "accordion"].includes(style);
              return {
                kind,
                ...label,
                variant: style,
                children:
                  style === "stack" ? [] : two ? [empty, empty] : [empty],
                labels: panels ? [get("panel") || title || "1"] : [],
              };
            }
            case "board":
              return {
                kind,
                name: key,
                ...(model
                  ? {
                      model,
                      widgets: [
                        {
                          key: "results",
                          title: model,
                          span: 8,
                          content: {
                            kind: "table",
                            model,
                            searchable: false,
                            sortable: false,
                            filters: [],
                            pagination: limits.limit,
                          },
                        },
                        {
                          key: "details",
                          title: "Details",
                          span: 4,
                          content: { kind: "inspector", model, title: "" },
                        },
                      ],
                    }
                  : {
                      widgets: [
                        { key: "content", title, span: 12, content: empty },
                      ],
                    }),
              };
            case "chart":
              return {
                kind,
                model,
                title,
                x: get("x"),
                y: get("y"),
                variant: get("chart"),
              };
            case "collection":
              return {
                kind,
                model,
                ...label,
                variant: "list",
                primary: get("primary"),
              };
            case "table":
            case "inspector":
            case "metric":
              return { kind, model, ...label };
            case "form":
              return { kind, ...label, operation };
            case "buttons":
              return {
                kind,
                actions: [
                  {
                    operation,
                    label: title,
                    bulk:
                      manifest.operations[operation]?.selection === "multiple",
                  },
                ],
              };
            case "progress":
              return { kind, title, value: Number(value) };
            case "workflow":
              return {
                kind,
                ...label,
                steps: value.split("\n").filter(Boolean),
                current: 0,
              };
            case "viewer":
              return { kind, variant: "code", value, ...label };
            case "navigation":
              return {
                kind,
                ...label,
                links: manifest.app.navigation.map((r) => ({
                  label: r.page.title,
                  path: r.path,
                })),
              };
            case "extension":
              return { kind, name: get("extension"), props: parseJson(value) };
            default:
              return kind satisfies never;
          }
        }
        try {
          add(create(), key, title);
        } catch {
          report("Check the property JSON.");
        }
      }}
    >
      <label>
        Component
        <select {...draft.input("kind", kind)}>
          {kinds.map((k) => (
            <option
              key={k}
              value={k}
              disabled={
                ((widget || insideWidget) && k === "board") ||
                (requiredSource.includes(k) && !models.length) ||
                (k === "form" && !operations.length) ||
                (k === "buttons" && !buttons.length)
              }
            >
              {human(k)}
            </option>
          ))}
        </select>
      </label>
      {kind === "text" && (
        <label>
          Format
          <select {...draft.input("variant", variant)}>
            {schema.$defs.TextVariant.enum.map((item) => (
              <option key={item} value={item}>
                {human(item)}
              </option>
            ))}
          </select>
        </label>
      )}
      {(widget || kind === "board") && (
        <label>
          {widget ? "Widget key" : "Board name"}
          <input required {...draft.input("key")} pattern={namePattern} />
        </label>
      )}
      {(needModel || kind === "board") && (
        <label>
          Source
          <select {...draft.input("model")} value={model} required={needModel}>
            {kind === "board" && <option value="">No data binding</option>}
            {models.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </label>
      )}
      {(titleRequired ||
        (kind !== "text" &&
          kind !== "extension" &&
          !(kind === "board" && model))) && (
        <label>
          {kind === "buttons"
            ? "Button label"
            : kind === "board"
              ? "First widget title"
              : "Title"}
          <input
            {...draft.input("title")}
            required={titleRequired || kind === "board"}
          />
        </label>
      )}
      {kind === "layout" && (
        <>
          <label>
            Arrangement
            <select {...draft.input("layout")}>
              {schema.$defs.Layout.properties.variant.enum.map((v) => (
                <option key={v} value={v}>
                  {human(v)}
                </option>
              ))}
            </select>
          </label>
          <label>
            First panel label
            <input {...draft.input("panel")} />
          </label>
        </>
      )}
      {kind === "chart" && (
        <label>
          Chart type
          <select {...draft.input("chart", chart)}>
            {schema.$defs.Chart.properties.variant.enum.map((v) => (
              <option key={v} value={v}>
                {human(v)}
              </option>
            ))}
          </select>
        </label>
      )}
      {(kind === "chart"
        ? ["x", "y"]
        : kind === "collection"
          ? ["primary"]
          : []
      ).map((name) => (
        <label key={name}>
          {human(name)} field
          <select {...draft.input(name)} required>
            {(name === "y" ? yFields : fields).map((f) => (
              <option key={f.name} value={f.name}>
                {f.label}
              </option>
            ))}
          </select>
        </label>
      ))}
      {kind === "chart" && !yFields.length && (
        <small role="alert">
          Choose a source with a numeric Y field or switch to a graph.
        </small>
      )}
      {needOperation && (
        <label>
          Operation
          <select {...draft.input("operation")} required>
            {(kind === "buttons" ? buttons : operations).map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
      )}
      {kind === "extension" && (
        <label>
          Extension name
          <input {...draft.input("extension")} required />
        </label>
      )}
      {kind === "progress" && (
        <label>
          Completion
          <input
            type="number"
            min={0}
            max={100}
            {...draft.input("value")}
            required
          />
        </label>
      )}
      {["text", "viewer", "workflow", "extension"].includes(kind) && (
        <label>
          {kind === "workflow"
            ? "Steps, one per line"
            : kind === "extension"
              ? "Properties JSON"
              : "Content"}
          <textarea
            rows={6}
            {...draft.input("value")}
            required={
              kind !== "text" ||
              (variant !== "divider" && variant !== "skeleton")
            }
          />
        </label>
      )}
      {error && <p role="alert">{error}</p>}
      {!models.length && (
        <small>Connect a service to enable data components.</small>
      )}
      <div className="pysurface-builder-actions">
        <button
          className="pysurface-builder-primary"
          disabled={kind === "chart" && !yFields.length}
        >
          Insert component
        </button>
        <button type="button" onClick={cancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
