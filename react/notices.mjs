// Collect the licenses from the locked production tree, including lazy chunks.
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));
const target = join(root, "../THIRD_PARTY_NOTICES.txt");
const read = (path) => readFileSync(path, "utf8");
const { packages } = JSON.parse(read(join(root, "package-lock.json")));
const sections = ["Third-party notices for the bundled renderer"];
// The shell and compiled validator also bundle these development dependencies.
const bundled = new Set(["react-dom", "scheduler", "ajv", "fast-deep-equal"]);
for (const [path, metadata] of Object.entries(packages)) {
  if (
    !path ||
    (metadata.dev && !bundled.has(path.split("node_modules/").at(-1)))
  )
    continue;
  const dir = join(root, path);
  const { name, version } = JSON.parse(read(join(dir, "package.json")));
  if (version !== metadata.version) throw new Error("Run npm ci for " + name);
  const licenses = readdirSync(dir).filter((file) =>
    /^licen[cs]e(\..*)?$/i.test(file),
  );
  if (!licenses.length) throw new Error("Review missing license for " + name);
  sections.push(name + " " + version);
  for (const file of licenses.sort()) {
    sections.push(
      read(join(dir, file))
        .replace(/[ \t\r]+$/gm, "")
        .trim(),
    );
  }
}
const text = sections.join("\n\n") + "\n";
if (process.argv.includes("--write")) writeFileSync(target, text);
else if (read(target) !== text)
  throw new Error("Run node react/notices.mjs --write and review the changes.");
