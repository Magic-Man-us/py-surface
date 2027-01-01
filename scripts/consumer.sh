#!/usr/bin/env bash
# Verify both installable packages outside the checkout and drive the installed CLI.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
consumer="$(mktemp -d)"
trap 'rm -rf "$consumer"' EXIT
version="$(cd "$root" && uv version --short --offline)"
test "$(cd "$root/react" && node -p "require('./package.json').version")" = "$version"
cd "$consumer"
uv venv --python 3.12
uv pip install "$root/dist/py_surface-$version-py3-none-any.whl"
.venv/bin/python - <<'PY'
from importlib.metadata import distribution
from importlib.util import find_spec
from importlib.resources import files
package = distribution("py-surface")
assert package.metadata["Name"] == "py-surface"
assert {entry.name: entry.value for entry in package.entry_points if entry.group == "console_scripts"} == {
    "pysurface": "pysurface.cli:main",
    "pysurface-qa": "pysurface.qa.cli:main",
}
assert find_spec("fastmcp") is None
assert find_spec("pydantic_ai") is None
assert "agents" in package.metadata.get_all("Provides-Extra")
assert find_spec("projection_kit") is None
assert files("pysurface").joinpath("static/index.html").is_file()
PY
export PYSURFACE_CLI="$consumer/.venv/bin/pysurface"
test "$("$PYSURFACE_CLI" --version)" = "pysurface $version"
if "$PYSURFACE_CLI" builder missing.json --mcp 2>missing.log; then
  exit 1
fi
grep -Fq 'py-surface[mcp]' missing.log
test ! -e missing.json
(
  cd "$root"
  for suite in browser runtime_browser recovery_browser identity_browser; do
    uv run --no-sync python -m "scripts.$suite"
  done
)
# Replace the base environment with each extra in isolation. Always exercise
# the built wheel, never the editable checkout or another agent environment.
install_extra() {
  (cd "$root" && UV_PROJECT_ENVIRONMENT="$consumer/.venv" uv sync --locked --no-install-project --extra "$1" --no-dev)
  uv pip install --no-deps "$root/dist/py_surface-$version-py3-none-any.whl"
  uv pip check
}
install_extra agents
.venv/bin/python -I -m unittest discover -s "$root/tests" -p test_agents.py -v
install_extra qa
(cd "$root" && uv run --no-sync python -m scripts.qa_acceptance)
react_major="${REACT_MAJOR:-19}"
npm init -y >/dev/null
npm install --prefer-offline --no-audit --no-fund "$root/react/pysurface-react-$version.tgz" "react@$react_major" "react-dom@$react_major" "@types/react@$react_major" "@types/react-dom@$react_major" typescript@5.9
cat >check.mts <<'TS'
import {Application, usePySurface, type Schema, type Manifest, type ApplicationProps} from "@pysurface/react";
import "@pysurface/react/style.css";
export type SurfaceContext = ReturnType<typeof usePySurface>;
export function checkTypes(manifest:Manifest,props:ApplicationProps):Schema["Defaults"] {
  void Application;
  void props;
  return manifest.app.defaults;
}
TS
node_modules/.bin/tsc --strict --noUncheckedSideEffectImports --noEmit --jsx react-jsx --module ESNext --moduleResolution bundler --target ES2022 check.mts
node_modules/.bin/tsc --strict --noUncheckedSideEffectImports --noEmit --jsx react-jsx --module NodeNext --moduleResolution NodeNext --target ES2022 check.mts
node --input-type=module -e 'import { Application, usePySurface } from "@pysurface/react"; if (![Application, usePySurface].every(fn => typeof fn === "function")) process.exit(1)'
echo "Installed npm package passed strict consumer compilation and ESM import."
