import { useState, useId } from "react";
import { parseJson, isRow, type Row, type Schema } from "./client.js";
import { calendarInput } from "./timestamp.js";
import { usePySurface } from "./context.js";

function useCommand(operation: string, visibleKeys?: ReadonlySet<string>) {
  const { manifest, selected, pending, run, data } = usePySurface();
  const op = manifest.operations[operation]!;
  const keys = op.model ? (selected[op.model] ?? []) : [];
  const disabled =
    pending ||
    (visibleKeys !== undefined && keys.some((key) => !visibleKeys.has(key))) ||
    (op.selection === "single" && keys.length !== 1) ||
    (op.selection === "multiple" && !keys.length);
  const model = op.model;
  const row = model
    ? data[model]?.find(
        (r) => String(r[manifest.sources[model]!.key]) === keys[0],
      )
    : undefined;
  return {
    op,
    pending,
    disabled,
    row,
    send: (values: Row, message?: string | null) =>
      !disabled && (!message || window.confirm(message))
        ? run(operation, values)
        : Promise.resolve(false),
  };
}
type ActionScope = { visibleKeys?: ReadonlySet<string> };
function Button({
  action: a,
  visibleKeys,
}: ActionScope & { action: Schema["Action"] }) {
  const { disabled, send } = useCommand(a.operation, visibleKeys);
  return (
    <button
      type="button"
      data-tone={a.tone}
      disabled={disabled}
      onClick={() => void send({}, a.confirm)}
    >
      {a.label}
    </button>
  );
}
export function Actions({
  actions,
  visibleKeys,
}: ActionScope & { actions: Schema["Action"][] }) {
  return actions.length ? (
    <div className="pysurface-tools">
      {actions.map((a, i) => (
        <Button key={i} action={a} visibleKeys={visibleKeys} />
      ))}
    </div>
  ) : null;
}
type Field = Schema["FieldInfo"];
type Control = Schema["Control"];
function widgetFor(field: Field, control?: Control) {
  return control && control.widget !== "auto" ? control.widget : field.widget;
}
/** Native range and color controls always display a value, even before input. */
function initialValue(field: Field, widget: Field["widget"]) {
  if (widget === "range") {
    const min = field.minimum ?? 0,
      max = field.maximum ?? 100;
    const midpoint = min / 2 + max / 2;
    return field.integer ? Math.round(midpoint) : midpoint;
  }
  if (widget === "color") return "#000000";
  if (widget === "object" && field.children.length)
    return defaults(field.children);
  if (field.display === "tags") return [];
  if (widget === "switch" || widget === "checkbox") return false;
  return undefined;
}
function defaults(
  fields: Field[],
  record?: Row,
  controls: Control[] = [],
): Row {
  return Object.fromEntries(
    fields.map((f) => {
      const value =
        record && Object.hasOwn(record, f.name) ? record[f.name] : f.default;
      if (value != null) return [f.name, value];
      if (f.nullable) return [f.name, null];
      const widget = widgetFor(
        f,
        controls.find((c) => c.field === f.name),
      );
      return [
        f.name,
        f.required || widget === "object" ? initialValue(f, widget) : undefined,
      ];
    }),
  );
}
function Input({
  field: f,
  control: c,
  value,
  set,
}: {
  field: Field;
  control?: Control;
  value: unknown;
  set: (value: unknown) => void;
}) {
  const id = useId();
  const widget = widgetFor(f, c);
  const label = c?.label ?? f.label;
  const hint = c?.help || f.description;
  const common = {
    id,
    "aria-label": label,
    "aria-describedby": hint ? id + "-help" : undefined,
  };
  const props = {
    ...common,
    required: f.required && !f.nullable,
    placeholder: c?.placeholder ?? "",
    minLength: f.min_length ?? undefined,
    maxLength: f.max_length ?? undefined,
  };
  const text = value == null ? "" : String(value);
  const update = (v: string) => set(!v && f.nullable ? null : v);
  const nested = widget === "object" && f.children.length > 0;
  const optional =
    f.nullable &&
    (nested ||
      widget === "range" ||
      widget === "color" ||
      widget === "checkbox" ||
      widget === "switch");
  let input: React.ReactNode;
  if (optional && value == null) {
    input = null;
  } else if (widget === "multiselect") {
    const selected = f.choices.flatMap((v, i) =>
      Array.isArray(value) && value.includes(v) ? [String(i)] : [],
    );
    input = (
      <select
        {...props}
        multiple
        value={selected}
        onChange={(e) =>
          set(
            [...e.target.selectedOptions].map(
              (o) => f.choices[Number(o.value)],
            ),
          )
        }
      >
        {f.choices.map((v, i) => (
          <option key={i} value={i}>
            {String(v)}
          </option>
        ))}
      </select>
    );
  } else if (widget === "select" || widget === "radio") {
    const selected = f.choices.findIndex((choice) => choice === value);
    input =
      widget === "radio" ? (
        <fieldset {...common} className="pysurface-tools">
          <legend>
            {label}
            {props.required ? " *" : ""}
          </legend>
          {f.nullable && (
            <label>
              <input
                type="radio"
                name={id}
                checked={value == null}
                onChange={() => set(null)}
              />
              None
            </label>
          )}
          {f.choices.map((choice, i) => (
            <label key={i}>
              <input
                type="radio"
                name={id}
                checked={selected === i}
                required={props.required}
                onChange={() => set(choice)}
              />
              {String(choice)}
            </label>
          ))}
        </fieldset>
      ) : (
        <select
          {...props}
          value={selected < 0 ? "" : String(selected)}
          onChange={(e) =>
            set(
              e.target.value === ""
                ? f.nullable
                  ? null
                  : undefined
                : f.choices[Number(e.target.value)],
            )
          }
        >
          <option value="">Choose…</option>
          {f.choices.map((v, i) => (
            <option key={i} value={i}>
              {String(v)}
            </option>
          ))}
        </select>
      );
  } else if (widget === "switch" || widget === "checkbox") {
    input = (
      <input
        type="checkbox"
        {...common}
        role={widget === "switch" ? "switch" : undefined}
        checked={value === true}
        onChange={(e) => set(e.target.checked)}
      />
    );
  } else if (widget === "number" || widget === "range") {
    input = (
      <input
        {...props}
        type={widget}
        min={
          f.minimum ??
          (widget === "number" ? Number.MIN_SAFE_INTEGER : undefined)
        }
        max={
          f.maximum ??
          (widget === "number" ? Number.MAX_SAFE_INTEGER : undefined)
        }
        step={f.integer ? 1 : "any"}
        value={text}
        onChange={(e) =>
          set(
            e.target.value === ""
              ? f.nullable
                ? null
                : undefined
              : e.target.valueAsNumber,
          )
        }
      />
    );
  } else if (nested) {
    const current = isRow(value) ? value : defaults(f.children);
    input = (
      <fieldset {...common}>
        <legend>{label}</legend>
        {f.children.map((child) => (
          <Input
            key={child.name}
            field={child}
            value={current[child.name]}
            set={(v) => set({ ...current, [child.name]: v })}
          />
        ))}
      </fieldset>
    );
  } else if (
    widget === "editor" ||
    widget === "textarea" ||
    widget === "object"
  ) {
    const json = f.display === "json";
    input = (
      <textarea
        {...props}
        className={widget === "textarea" ? "" : "mono"}
        rows={5}
        defaultValue={json ? JSON.stringify(value, null, 2) : text}
        onChange={(e) => {
          try {
            set(json ? parseJson(e.target.value) : e.target.value);
            e.target.setCustomValidity("");
          } catch (error) {
            e.target.setCustomValidity(
              error instanceof Error ? error.message : "Enter valid JSON.",
            );
          }
        }}
      />
    );
  } else if (widget === "tags") {
    input = (
      <input
        {...props}
        defaultValue={Array.isArray(value) ? value.join(", ") : ""}
        placeholder={props.placeholder || "Separate values with commas"}
        onChange={(e) =>
          set(
            e.target.value
              .split(",")
              .map((v) => v.trim())
              .filter(Boolean),
          )
        }
      />
    );
  } else {
    // Native time controls can strip offsets and reject seconds or microseconds.
    const temporal = widget === "datetime" || widget === "time";
    const type = temporal || widget === "input" ? "text" : widget;
    input = (
      <input
        {...props}
        type={type}
        placeholder={
          props.placeholder ||
          (widget === "datetime"
            ? "ISO date and time with optional UTC offset"
            : widget === "time"
              ? "ISO time with optional UTC offset"
              : "")
        }
        value={widget === "date" ? calendarInput(text) : text}
        onChange={(e) => update(e.target.value)}
      />
    );
  }
  return (
    <div className="pysurface-field">
      {optional && (
        <label>
          <input
            type="checkbox"
            checked={value != null}
            onChange={(e) =>
              set(e.target.checked ? initialValue(f, widget) : null)
            }
          />
          Include {label}
        </label>
      )}
      {input && !nested && widget !== "radio" && (
        <label htmlFor={id}>
          {label}
          {props.required ? " *" : ""}
        </label>
      )}
      {input}
      {hint && <small id={id + "-help"}>{hint}</small>}
    </div>
  );
}
export function Form({ node }: { node: Schema["Form"] }) {
  const command = useCommand(node.operation);
  const { selected } = usePySurface();
  return (
    <Editor
      key={JSON.stringify(command.op.model ? selected[command.op.model] : [])}
      node={node}
      command={command}
    />
  );
}
function Editor({
  node: n,
  command,
}: {
  node: Schema["Form"];
  command: ReturnType<typeof useCommand>;
}) {
  const { op, disabled, row, send } = command;
  const [step, go] = useState(0);
  const initial = () =>
    defaults(op.fields, n.prefill ? row : undefined, n.controls);
  const [draft, set] = useState(initial);
  const [changed, edit] = useState(false);
  const baseline = JSON.stringify(initial());
  const [original, snapshot] = useState(baseline);
  const stale = n.prefill && original !== baseline;
  function resetDraft() {
    set(initial());
    snapshot(baseline);
    edit(false);
    clear((v) => v + 1);
    go(0);
  }
  const [reset, clear] = useState(0);
  const part = n.steps[step];
  const final = step >= n.steps.length - 1;
  return (
    <form
      className="pysurface-card pysurface-form"
      onSubmit={async (e) => {
        e.preventDefault();
        if (stale) return;
        if (!final) {
          go(step + 1);
          return;
        }
        if (await send(draft, n.confirm)) {
          go(0);
          if (!n.prefill) {
            resetDraft();
          } else {
            edit(false);
            snapshot(JSON.stringify(draft));
          }
        }
      }}
    >
      <fieldset
        className="pysurface-editor pysurface-stack"
        disabled={command.pending}
      >
        {n.title && <h2>{n.title}</h2>}
        {stale && (
          <div role="alert">
            This record changed.{" "}
            <button type="button" onClick={resetDraft}>
              Load latest
            </button>
          </div>
        )}
        {part && (
          <h3>
            {step + 1} / {n.steps.length} · {part.title}
          </h3>
        )}
        <div className="pysurface-stack" key={reset}>
          {(part
            ? part.fields.map((name) => op.fields.find((f) => f.name === name)!)
            : op.fields
          ).map((f) => (
            <Input
              key={f.name}
              field={f}
              control={n.controls.find((c) => c.field === f.name)}
              value={draft[f.name]}
              set={(value) => {
                set({ ...draft, [f.name]: value });
                edit(true);
              }}
            />
          ))}
        </div>
        <div className="pysurface-tools">
          {step > 0 && (
            <button type="button" onClick={() => go(step - 1)}>
              Back
            </button>
          )}
          {changed && (
            <button type="button" onClick={resetDraft}>
              Reset
            </button>
          )}
          <button
            type="submit"
            className="primary"
            disabled={disabled || stale}
          >
            {final ? n.submit : "Next"}
          </button>
        </div>
      </fieldset>
    </form>
  );
}
