// Compile trusted schemas at build time. The browser never compiles server data.
import Ajv from "ajv/dist/2020.js";
import standalone from "ajv/dist/standalone/index.js";
import { readFileSync } from "node:fs";
import { build } from "esbuild";
const schema = JSON.parse(readFileSync("src/generated/schema.json", "utf8"));
// Pydantic repeats nullable appearance fields on every component. Compile
// identical alternatives once. The on-disk JSON Schema stays unchanged.
const references = new Map();
for (const [model, definition] of Object.entries(schema.$defs)) {
  for (const [field, property] of Object.entries(definition.properties ?? {})) {
    if (!property.anyOf) continue;
    const key = JSON.stringify(property);
    const reference = references.get(key);
    if (reference) definition.properties[field] = { $ref: reference };
    else references.set(key, "#/$defs/" + model + "/properties/" + field);
  }
}
const ajv = new Ajv({
  strict: false,
  inlineRefs: false,
  messages: false,
  code: { source: true },
});
const source = standalone(ajv, ajv.compile(schema));
await build({
  stdin: { contents: source, resolveDir: process.cwd() },
  platform: "browser",
  format: "esm",
  bundle: true,
  minify: true,
  outfile: "src/generated/check.js",
});
