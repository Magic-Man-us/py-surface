import type { Schema } from "../client";
import { useState, type ChangeEvent } from "react";

/** Keep incomplete text verbatim until an author explicitly applies an edit. */
export type InspectorValues = Schema["InspectorEdit"]["values"];

/** Use the same values for controlled fields and crash recovery. */
export function useInspectorDraft(recovered?: InspectorValues) {
  const [values, setValues] = useState<InspectorValues>(recovered ?? {});
  function update(patch: InspectorValues) {
    setValues((current) => ({ ...current, ...patch }));
  }
  function text(name: string, fallback = "") {
    const value = values[name];
    return typeof value === "string" ? value : fallback;
  }
  function input(name: string, fallback = "") {
    return {
      name,
      value: text(name, fallback),
      onChange: (
        event: ChangeEvent<
          HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement
        >,
      ) => update({ [name]: event.currentTarget.value }),
    };
  }
  return { values, update, text, input, clear: () => setValues({}) };
}

export type InspectorDraft = ReturnType<typeof useInspectorDraft>;
