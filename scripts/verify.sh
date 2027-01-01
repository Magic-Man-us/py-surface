#!/usr/bin/env bash
# Run locally after installing Chromium for Playwright or setting CHROMIUM_PATH.
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --locked --all-extras
npm --prefix react ci --no-audit --no-fund
node react/notices.mjs
contracts="$(mktemp -d)"
trap 'rm -rf "$contracts"' EXIT
cp -R react/src/generated "$contracts/"
npm --prefix react run generate
diff -ru "$contracts/generated" react/src/generated
if [[ -e .git ]]; then git diff --exit-code HEAD -- react/src/generated; fi
uv run --no-sync ruff check
uv run --no-sync ruff format --check
uv run --no-sync mypy
# npm's prepack builds the renderer, declaration files and Vite shell exactly once.
(cd react && npm pack --foreground-scripts)
npm --prefix react test
uv run --no-sync pytest -q --cov=pysurface --cov-report=term-missing --cov-fail-under=90
uv build
uv run --no-sync python -c 'import json;from pysurface import Definition;print(json.dumps(Definition.model_json_schema(),indent=2))' > dist/definition.schema.json
bash scripts/consumer.sh
uv run --no-sync python -m scripts.release
