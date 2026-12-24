import { lazy, type CSSProperties } from "react";
import { Deferred } from "./deferred.js";
import type { Schema } from "./client.js";

const sizes: Record<Schema["Size"], string> = {
  xs: ".75rem",
  sm: ".8125rem",
  md: ".875rem",
  lg: "1rem",
  xl: "1.25rem",
  "2xl": "1.5rem",
  "3xl": "1.875rem",
};
type Options = Partial<
  Pick<Schema["Page"], "text_size" | "title_size" | "align" | "spacing">
>;
type Appearance = CSSProperties & {
  "--pysurface-text"?: string;
  "--pysurface-title"?: string;
  "--pysurface-gap"?: string;
};
export function appearance(options: Options): Appearance {
  const style: Appearance = {};
  if (options.text_size) {
    style["--pysurface-text"] = sizes[options.text_size];
    style.fontSize = "var(--pysurface-text)";
  }
  if (options.title_size)
    style["--pysurface-title"] = sizes[options.title_size];
  if (options.align) style.textAlign = options.align;
  if (options.spacing)
    style["--pysurface-gap"] = { tight: "8px", normal: "16px", airy: "24px" }[
      options.spacing
    ];
  return style;
}
export function visual(n: Schema["Page"] | Schema["Component"]) {
  return {
    "data-theme": n.theme ?? undefined,
    "data-accent": n.accent ?? undefined,
    "data-radius": n.radius ?? undefined,
    style: appearance(n),
  };
}

const MarkdownText = lazy(() => import("./markdown.js"));

export function RichText({ value }: { value: string }) {
  return (
    <Deferred label="formatted text">
      <MarkdownText value={value} />
    </Deferred>
  );
}

/** Option indices preserve the JSON type of each Pydantic enum or literal. */
export function ChoiceOptions({
  values,
}: {
  values: Schema["FieldInfo"]["choices"];
}) {
  return values.map((value, index) => (
    <option key={index} value={index}>
      {String(value)}
    </option>
  ));
}
