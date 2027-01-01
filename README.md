# PySurface

[![PyPI version](https://img.shields.io/pypi/v/py-surface?style=flat)](https://pypi.org/project/py-surface/)
[![Python 3.12 or newer](https://img.shields.io/badge/python-3.12%2B-3776AB)](https://pypi.org/project/py-surface/)
[![MIT license](https://img.shields.io/github/license/Magic-Man-us/py-surface)](https://github.com/Magic-Man-us/py-surface/blob/main/LICENSE)

**Build dashboards and internal tools in Python or a visual editor.** PySurface saves the layout as JSON, validates it with Pydantic, and serves it with FastAPI. The React frontend comes in the Python package.

```sh
python -m pip install py-surface
pysurface builder site.json
```

[Quickstart](#quickstart) · [Run the dashboard](#run-the-dashboard) · [Python example](#build-a-page-in-python) · [Guides](#guides)

![Trail watch in dark mode showing totals for six trails, a bar chart of hikers and a pie chart of cyclists.](https://raw.githubusercontent.com/Magic-Man-us/py-surface/main/docs/assets/dashboard.png)

## Quickstart

Use **Python 3.12+** in a virtual environment. Install `py-surface` with the hyphen and use `pysurface` for the CLI and Python import.

Run the commands above and open [the builder](http://127.0.0.1:8000/builder). A new `site.json` starts with one empty page.

1. Choose **Add first component** and set **Format** to **Markdown**.
2. Enter `**Hello from PySurface**` in **Content** and choose **Insert component**. The preview shows your message in bold.
3. Choose **Save file**, then **Open saved site** to see the result.

Stop the builder with **Ctrl+C**. In the same directory, check the file and serve the page without editing controls.

```sh
pysurface check site.json
pysurface serve site.json
```

Open [the saved site](http://127.0.0.1:8000/). Restart the runtime to load changes. The builder and runtime bind to `127.0.0.1` and accept `--port`.

## Run the dashboard

[Trail watch](https://github.com/Magic-Man-us/py-surface/blob/main/examples/trails.py) uses six sample records to drive three metrics, two charts, and a searchable table. It runs locally without a database or API key.

Save [trails.py](https://raw.githubusercontent.com/Magic-Man-us/py-surface/main/examples/trails.py) in an empty directory and run it there with PySurface installed.

```sh
python trails.py
```

Open [Trail watch](http://127.0.0.1:8765/). You should see **1,588 hikers** and **386 cyclists**. Select **Trail counts** to explore the rows, or switch to **Dark** to match the screenshot.

### Edit the same dashboard

Stop the server with **Ctrl+C**, then reopen the same `trails.json` in the builder.

```sh
python trails.py --edit
```

![PySurface builder with the Trail watch component tree on the left, a live dashboard preview in the center and appearance controls on the right.](https://raw.githubusercontent.com/Magic-Man-us/py-surface/main/docs/assets/builder.png)

In the [dashboard builder](http://127.0.0.1:8765/builder), choose **Defaults**, change **Accent**, and select **Apply changes**. Choose **Save file**, stop the builder, and run `python trails.py` again. The new accent persists because the script reuses your saved layout.

To use your own data, replace the sample rows in `counts()`. The charts, totals, and table all read from that one function.

## Build a page in Python

You can also create the JSON file directly. Save this example as `welcome.py` and run it in a directory without an existing `welcome.json`.

```python
from pysurface import Definition, Page, Route, Text

page = Page(
    title="Team handbook",
    layout=Text(variant="markdown", value="**Start here** · Read the release checklist."),
)
site = Definition(title="Engineering", navigation=(Route(path="/", page=page),))

with open("welcome.json", "x", encoding="utf-8") as output:
    output.write(site.model_dump_json(indent=2, exclude_none=True))
```

```sh
python welcome.py
pysurface serve welcome.json
```

Open [the handbook](http://127.0.0.1:8000/) to see the page. Stop the server and run `pysurface builder welcome.json` to keep editing visually.

## Working with the builder

- **Appearance** — Components set to **Inherit** follow the site defaults. **Apply changes** updates the preview. **Save file** writes the JSON.
- **Boards** — Run pending queries, then choose **Use layout in definition** or **Discard** before saving.
- **Recovery** — After **Draft saved locally** appears, reopen the same file and choose **Recover draft** or **Export draft**. Keep `.pysurface/drafts.sqlite3` private. It can contain unfinished configuration and filter values.

## Connect a service

For live data, install your application alongside PySurface. If `myapp.dashboard` exports a `Service` named `service`, pass the same binding to `builder`, `check`, and `serve`.

```sh
pysurface builder site.json --service myapp.dashboard:service
```

The local CLI assumes a single user. For protected deployments, configure `Service.identity` and pass `--require-identity`. Your host controls authentication, workspace membership, and access to data and actions.

## Optional agent tools

Install `py-surface[agents]` for Pydantic AI or `py-surface[mcp]` for Codex alone. Start the builder with `--mcp` for inspection and validation, or enable private proposals with the following command.

```sh
pysurface builder site.json --mcp-drafts
```

`PySurface.reviewer()` can inspect and validate the site. `PySurface.author()` can also submit a draft. Choose **Review changes**, then **Open in editor** to inspect it before saving.

## Guides

- [Handbook](https://github.com/Magic-Man-us/py-surface/blob/main/docs/handbook.md) covers components, file format, services, and access control.
- [React renderer](https://github.com/Magic-Man-us/py-surface/blob/main/react/README.md) explains how to embed `@pysurface/react` and use `usePySurface` with the runtime API at `/api/pysurface`.
- [Agent guide](https://github.com/Magic-Man-us/py-surface/blob/main/docs/agents.md) shows how to connect Pydantic AI or Codex and review drafts.
- [Browser QA](https://github.com/Magic-Man-us/py-surface/blob/main/docs/qa.md) explains how to install `py-surface[qa]` and run `pysurface-qa` with Chromium.

**Upgrading an existing project?** Back up the JSON file and SQLite databases before opening the builder. Follow the [upgrade guide](https://github.com/Magic-Man-us/py-surface/blob/main/docs/handbook.md#upgrading-to-pysurface) to preserve drafts and layouts. Update Python and React together. The current renderer uses protocol 5 and reads version 1 site files.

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

PySurface is available under the [MIT License](https://github.com/Magic-Man-us/py-surface/blob/main/LICENSE). You can use it in commercial or open-source applications. Include the copyright and permission notices when distributing copies or substantial portions of PySurface.

Bundled dependencies retain their own licenses. See the [third-party notices](https://github.com/Magic-Man-us/py-surface/blob/main/THIRD_PARTY_NOTICES.txt).
