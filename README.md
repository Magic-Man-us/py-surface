# PySurface

[![PyPI version](https://img.shields.io/pypi/v/py-surface)](https://pypi.org/project/py-surface/)

Build a web interface visually, save it as JSON, and serve it with FastAPI. PySurface includes a React renderer, so you can build your first page with Python alone.

Use the local builder to arrange text, forms, tables, and charts. Connect a Python service when you need live data or actions. Your application controls who can see the data and what they can change.

## Quickstart

Use **Python 3.12 or newer** in an activated virtual environment. Install `py-surface` from PyPI. The command and Python import are both `pysurface`.

```sh
python -m pip install py-surface
pysurface builder site.json
```

Open the [local builder](http://127.0.0.1:8000/builder). If `site.json` doesn't exist, PySurface creates it with one empty page.

1. Choose **Add first component**.
2. Set **Format** to **Markdown** and enter `**Hello from PySurface**` in **Content**.
3. Choose **Insert component**. The preview should show your message in bold.
4. Choose **Save file**, then **Open saved site** to see the saved page.

### Run the saved site

Stop the builder with **Ctrl+C**. In the same directory, validate the file and start the runtime.

```sh
pysurface check site.json
pysurface serve site.json
```

Open [the running site](http://127.0.0.1:8000/). You should see the same message without the editing controls. The runtime reads the file at startup. Restart it after saving changes.

Both modes listen on `127.0.0.1`. Use `--port` to change the port. Only the builder exposes editing endpoints.

## Editing and recovery

- **Style the whole site.** Set the theme, typography, and spacing under **Defaults**, then choose **Apply changes** to refresh the preview. Leave individual components on **Inherit** to follow those defaults.
- **Save a board layout.** Run any pending query, then choose **Use layout in definition** or **Discard** before saving the file.
- **Recover a draft.** After **Draft saved locally** appears, you can reopen the same file and choose **Recover draft**. Review any external changes before saving. **Export draft** keeps a separate copy.

Keep `.pysurface/drafts.sqlite3` private. It can contain unfinished configuration and filter values. A draft checkpoint leaves `site.json` unchanged until you choose **Save file**.

## Connect a Python service

Install your application alongside PySurface. If it exports a `Service` instance named `service` from `myapp.dashboard`, start the builder with that binding.

```sh
pysurface builder site.json --service myapp.dashboard:service
```

Use the same `--service` value with `check` and `serve` so all three commands resolve the same data sources and actions.

The local CLI assumes a single user. For protected deployments, configure `Service.identity` with a verified resolver and pass `--require-identity`. Your host handles authentication, workspace membership, data access, and authorization.

## Optional integrations

The core builder runs without an AI model. To let a Pydantic AI agent propose changes, install the agent tools and enable draft submissions.

```sh
python -m pip install 'py-surface[agents]'
pysurface builder site.json --mcp-drafts
```

Use `PySurface.reviewer()` from `pysurface.agents` to inspect and validate a site. `PySurface.author()` can also submit private drafts. Open a proposal in the builder, choose **Review changes**, then **Open in editor**. Only **Save file** updates the site.

For Codex alone, install `py-surface[mcp]`. Start the builder with `--mcp` for read-only tools at `/mcp/` or `--mcp-drafts` to accept proposals.

## Guides

The repository and project ZIP include these guides.

- [Handbook](docs/handbook.md) covers components, file format, services, and access control.
- [React renderer](react/README.md) explains how to embed `@pysurface/react` and use `usePySurface` with the runtime API at `/api/pysurface`.
- [Agent guide](docs/agents.md) shows how to connect Pydantic AI or Codex and review drafts.
- [Browser QA](docs/qa.md) explains how to install `py-surface[qa]` and run `pysurface-qa` with Chromium.

**Upgrading an existing project?** Back up the JSON file and SQLite databases before opening the builder. Follow the [upgrade guide](docs/handbook.md#upgrading-to-pysurface) to preserve drafts and layouts. Update Python and React together. The current renderer uses protocol 5 and reads version 1 site files.

## Develop and verify

For a Git checkout, use Python 3.12+, uv, and Node.js 20.19+ or 22.12+. Run these commands from the repository root to generate the TypeScript contracts from Python and build the renderer before packaging.

```sh
uv sync --locked
npm --prefix react ci --no-audit --no-fund
npm --prefix react run generate
npm --prefix react run build
uv build
```

Start the local build with `uv run --locked pysurface builder site.json`. The project ZIP already includes the compiled renderer.

For the full release checks, run the following commands.

```sh
uv sync --locked --all-extras
uv run --no-sync playwright install chromium
bash scripts/verify.sh
```

Set `CHROMIUM_PATH` to use an existing Chromium executable. The installed React package tests use React 19 by default. Set `REACT_MAJOR=18` to check React 18.

Verification checks generated contracts, lint, types, coverage, package contents, and browser behavior. It writes the project ZIP and `definition.schema.json` to `dist/`. Update `scripts/release-files.txt` when adding, removing, or renaming tracked files.

## License

PySurface is available under the [MIT License](LICENSE). You can use it in commercial or open-source applications. Include the copyright and permission notices when distributing copies or substantial portions of PySurface.

Bundled dependencies retain their own licenses. See the [third-party notices](THIRD_PARTY_NOTICES.txt).
