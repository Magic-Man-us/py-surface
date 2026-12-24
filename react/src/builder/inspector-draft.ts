import type { Schema } from "../client";
import { useState, type ChangeEvent } from "react";

/** Keep incomplete text verbatim until an author explicitly applies an edit. */
export type InspectorValues = Schema["InspectorEdit"]["values"];
export type InspectorRecovery = {
  recovered?: InspectorValues;
  capture: (values: InspectorValues) => void;
};

/** A keyed inspector mounts once per selection. Persist changes, never untouched defaults. */
export function useInspectorDraft({ recovered, capture }: InspectorRecovery) {
  const [values, setValues] = useState<InspectorValues>(recovered ?? {});
  function update(patch: InspectorValues) {
    const next = { ...values, ...patch };
    setValues(next);
    capture(next);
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
  return { values, update, text, input };
}
