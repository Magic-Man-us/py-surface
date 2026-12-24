import { createContext, useContext, type ComponentType } from "react";
import type {
  BoardState,
  Dataset,
  Manifest,
  Row,
  Transport,
  Schema,
} from "./client.js";
export type ExtensionRenderer = ComponentType<Schema["Extension"]>;
export type Selections = Record<string, string[]>;
type Session = {
  manifest: Manifest;
  api: Transport;
  refreshMs?: number;
  data: Dataset;
  selected: Selections;
  choose: (name: string, keys: string[]) => void;
  run: (operation: string, values: Row, keys?: string[]) => Promise<boolean>;
  pending: boolean;
  extension?: ExtensionRenderer;
};
export const Context = createContext<Session | null>(null);
export function usePySurface() {
  const ctx = useContext(Context);
  if (!ctx) throw Error("Mount this component inside Application.");
  return ctx;
}
type Records = {
  rows: Row[];
  keys: string[];
  key: (row: Row) => string;
  fields: Schema["FieldInfo"][];
  active: Row | undefined;
  select: (ids: string[]) => void;
};

export function useRecords(name: string): Records {
  const { manifest, data, selected, choose } = usePySurface();
  const source = manifest.sources[name];
  if (!source || !Object.hasOwn(manifest.sources, name))
    throw Error("Unknown source " + name);
  const key = (row: Row) => String(row[source.key]);
  const rows = Object.hasOwn(data, name) ? data[name]! : [];
  const keys = Object.hasOwn(selected, name) ? selected[name]! : [];
  return {
    rows,
    keys,
    key,
    fields: source.fields,
    active: rows.find((row) => key(row) === keys[0]),
    select: (ids: string[]) => choose(name, ids),
  };
}

/** The builder owns the open edit. Standalone renderers have no canvas lock. */
export const BoardEdit = createContext<{
  path: string;
  active: string | undefined;
  applyLayout: (state: BoardState) => void;
  checkpoint?: Schema["BoardEdit"];
  set: (edit: Schema["BoardEdit"] | undefined) => void;
} | null>(null);
