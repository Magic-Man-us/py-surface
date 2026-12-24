import { gzipSync } from "node:zlib";
import { defineConfig, type Plugin } from "vite";

/** Measure each reachable JS file once. Moving startup code to a shared chunk
 * must not hide its download cost. CSS is reported separately by Vite. */
function sizeBudget(): Plugin {
  return {
    name: "pysurface-size-budget",
    writeBundle(_, bundle) {
      const chunks = Object.values(bundle).filter(
        (item) => item.type === "chunk",
      );
      const entry = chunks.filter((item) => item.isEntry);
      const editor = chunks.find((item) =>
        item.facadeModuleId?.endsWith("/builder/editor.tsx"),
      );
      if (!entry.length || !editor)
        this.error("Expected separate runtime and builder entries.");

      const measure = (
        name: string,
        roots: typeof chunks,
        maxBytes: number,
        maxGzip: number,
      ) => {
        const files = new Set(roots.map((item) => item.fileName));
        let bytes = 0;
        let compressed = 0;
        for (const file of files) {
          const chunk = bundle[file];
          if (!chunk || chunk.type !== "chunk")
            this.error("Missing JS chunk " + file);
          bytes += Buffer.byteLength(chunk.code);
          compressed += gzipSync(chunk.code).length;
          for (const dependency of chunk.imports) files.add(dependency);
        }
        const report =
          name + " JS · " + bytes + " bytes · " + compressed + " gzip";
        console.log(report);
        if (bytes > maxBytes || compressed > maxGzip) {
          this.error(
            report +
              " exceeds budget of " +
              maxBytes +
              " bytes and " +
              maxGzip +
              " gzip.",
          );
        }
      };
      measure("Runtime startup", entry, 500_000, 125_000);
      measure("Builder startup", [...entry, editor], 580_000, 145_000);
      measure("All chunks", chunks, 840_000, 230_000);
    },
  };
}

export default defineConfig(({ mode }) => ({
  publicDir: false,
  plugins: mode === "shell" ? [sizeBudget()] : [],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  build:
    mode === "shell"
      ? { outDir: "../src/pysurface/static", emptyOutDir: true }
      : {
          cssCodeSplit: true,
          lib: {
            entry: { index: "src/index.ts", style: "src/style.css" },
            formats: ["es"],
            fileName: (_format, name) => name + ".js",
            cssFileName: "style",
          },
          rollupOptions: {
            external: [
              "react",
              "react-dom",
              "react/jsx-runtime",
              "@tanstack/react-query",
              "lucide-react",
              "openapi-fetch",
              "@dagrejs/dagre",
              "diff",
              "react-markdown",
              "remark-gfm",
            ],
          },
        },
}));
