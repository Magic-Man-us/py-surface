# PySurface

PySurface is a local visual builder and a FastAPI runtime for versioned interface definitions. The builder edits a JSON file. The runtime reads that same file. React renders the checked definition using types generated from Python.

The optional agent plugin ships with PySurface. This release pairs renderer protocol 5 with deployment format 1. Upgrade Python and React together. Existing site JSON remains valid. See [upgrading to PySurface](docs/handbook.md#upgrading-to-pysurface) before opening an existing project with unsaved drafts or stored layouts.

| Surface | Public name |
| --- | --- |
| Python distribution | `pysurface` |
| Python import | `pysurface` |
| React package and hook | `@pysurface/react` and `usePySurface` |
| Local commands | `pysurface` and `pysurface-qa` |
| Runtime API | `/api/pysurface` |
| Optional design transport | `/mcp/` |
| Optional agent API | `PySurface.author()`, `PySurface.reviewer()`, `build_toolset` and `build_agent` from `pysurface.agents` |
| Local QA server | `pysurface_qa` |

## Install the Python wheel

Use Python 3.12 or newer in a virtual environment. From an extracted release, run the following commands with the wheel version included in your ZIP.

```sh
python -m pip install ./dist/pysurface-0.12.0-py3-none-any.whl
pysurface --version
pysurface builder site.json
```

The wheel includes the browser interface. Installed commands work outside the checkout without Node or uv. For a Git checkout, follow the development instructions below.

## Start the builder

Use Python 3.12 or newer. Once the package is available on PyPI, run these commands in a virtual environment.

```sh
python -m pip install pysurface
pysurface builder site.json
```

From a Git checkout, [build the renderer](#develop-and-verify) first. From a release ZIP, the renderer is ready. The examples below use uv from the project root.

```sh
uv run --locked pysurface builder site.json
```

Open [the builder](http://127.0.0.1:8000/builder). A missing file starts with one empty page. An existing file must validate before it opens. The packaged wheel includes the compiled frontend.

1. Under **Site settings**, change the name and choose which parts of the application header to show.
2. Under **Defaults**, set theme, body scale, title size, accent, spacing, alignment and corner style. Use **Apply changes** to check the draft and refresh the canvas.
3. Add pages and blocks in the structure panel. Select a block to edit its properties. Leave **Appearance overrides** on **Inherit** unless the block needs its own style.
4. Finish one board at a time. Run any pending query, then choose **Use layout in definition** or **Discard**. Use **Save file** to write the entire checked draft. **Open saved site** opens the last saved version.

### Recover work after a restart

Wait for **Draft saved locally**. The builder stores the latest checkpoint in `.pysurface/drafts.sqlite3` beside the project. Reopen the same file and choose **Recover draft**. Review external changes before selecting **Save file**. **Export draft** keeps a separate copy. **Discard draft** removes only that checkpoint. Unsaved input since the last acknowledgement can be lost. Keep the local database private because it can contain unfinished configuration and filter values.

### Review a proposed definition

The optional builder command `uv run --locked --extra mcp pysurface builder site.json --mcp-drafts` enables draft creation over MCP. Open a link to `/builder?draft=<id>` in the same workspace, choose **Review changes**, then **Open in editor**. Check the preview and choose **Save file** only when ready. The ordinary `--mcp` flag remains limited to inspection and validation. See [the handbook](docs/handbook.md) for permissions and the HTTP contract.

## Check and run the saved site

Stop the builder with Ctrl+C. These commands run the installed package against the same file.

```sh
uv run --locked pysurface check site.json
uv run --locked pysurface serve site.json
```

Open [the running site](http://127.0.0.1:8000/). The serving process reads a startup snapshot. Restart it to load a new file. Editing endpoints exist only in builder mode. The CLI binds to loopback. Use `--port` to select a different port.

## Connect a service

With no service, the editor supports unbound components and boards. To use live data and commands, install the application package alongside PySurface and pass `--service` with the importable module and attribute separated by a colon. The attribute must be an immutable `Service`. Use the same binding for builder, check and serve. Source and operation names in the configuration must resolve against this service.

The default loopback process is single-user. For a protected deployment configure `Service.identity` with a verified host resolver and add `--require-identity` to the CLI invocation. A host with an existing Starlette authentication backend can use `StarletteIdentity`. The application owns authentication, workspace membership, data access, command handlers and authorization. See [identity and access](docs/handbook.md#identity-and-access) for the required permissions. An optional layout store holds personal preferences. FastMCP and Projection Kit are independent extras.

- [Configuration and service reference](docs/handbook.md)
- [React package](react/README.md)

## Local agent tools

The [agent guide](docs/agents.md) covers both Pydantic AI and Codex. Install `pysurface[agents]` to run the builder and the author and reviewer in one Python environment. The base runtime has no AI dependency. The plugin and renderer share the framework version.

From the extracted release, start a builder that can accept private draft proposals.

```sh
uv run --locked --extra agents pysurface builder site.json --mcp-drafts
```

Attach a role to one run of an existing Pydantic AI agent. The host keeps its model, dependencies, tools and execution loop.

```python
from pysurface.agents import PySurface

result = await agent.run(prompt, capabilities=[PySurface.reviewer()])
```

Choose `PySurface.author()` to propose private drafts. Use `build_toolset("reviewer")` for MCP tools alone or `build_agent("reviewer", model)` for a standalone agent. See [role selection and access](docs/agents.md#use-pydantic-ai) before sharing a builder.

[Browser QA](docs/qa.md) provides optional Playwright and Chromium DevTools checks for the builder and rendered application. The QA process runs separately from FastAPI. The HTTP design tools describe and validate the interface.

## Develop and verify

Use Python 3.12+, uv and Node 20.19+ or 22.12+. The release wheel already contains the renderer. To build from a clean Git checkout, run the following steps in order. Editable installs allow code generation before the frontend exists. A wheel or source distribution requires the built renderer and its referenced assets.

```sh
uv sync --locked
npm --prefix react ci --no-audit --no-fund
npm --prefix react run generate
npm --prefix react run build
uv build
```

For the full local release check, run these commands from the repository root. The verification script builds the frontend through the npm prepack step.

```sh
uv sync --locked --all-extras
uv run --no-sync playwright install chromium
bash scripts/verify.sh
```

Set `CHROMIUM_PATH` to use an existing Chromium executable. The installed consumer checks use React 19 by default. Set `REACT_MAJOR=18` to test the other supported major version. The local checks regenerate contracts, verify Git drift, run lint and strict typing, enforce Python coverage, run Node tests and build both packages. The browser checks exercise the installed CLI from an isolated working directory. The release directory contains the deployment schema in `dist/definition.schema.json`.

After all checks pass, the script writes a single PySurface ZIP to `dist/`. The source list in `scripts/release-files.txt` is reviewed alongside changes that add, remove or rename files. The release check compares installed package contents with the source and built assets. It excludes sibling projects, local state and repository history.

## Publish to PyPI

The distribution is `pysurface`. PyPI treats `py-surface` as a separate name. For the first release, add a pending GitHub publisher at [PyPI publishing settings](https://pypi.org/manage/account/publishing/) with project `pysurface`, owner `Magic-Man-us`, repository `py-surface`, workflow `publish.yml` and environment `pypi`. A pending publisher does not reserve the name.

Before publishing, configure the GitHub `pypi` environment for `main` and enable reviewer approval where available. Review the wheel and source archive for public distribution, including licensing and the bundled agent files. PyPI makes these files public even when the repository is private.

Pull requests run verification only. In GitHub Actions, run **Verify and publish PySurface** on `main` with the version field empty to rehearse and download the artifacts. To publish, run it again with the exact version from `pyproject.toml`. The workflow checks version agreement with React, tests the installed packages and sends only the verified wheel and source distribution to PyPI using Trusted Publishing. It does not publish to npm.
