# Browser QA

Use the optional browser tools to inspect a local PySurface page, exercise the visual builder and verify the saved definition. The production HTTP service does not start Chromium. The HTTP design endpoint exposes `describe_pysurface` and `validate_pysurface` by default when enabled. Starting the builder with `--mcp-drafts` adds `inspect_project` and `propose_pysurface`. Both modes run independently of browser QA.

## Setup

From a Git checkout, [build the renderer](../README.md#develop-and-verify) first. Release ZIPs already contain the compiled assets. Install the QA extra and a matching Chromium build in the PySurface directory.

```sh
uv sync --locked --inexact --extra qa
uv run --no-sync playwright install chromium
uv run --no-sync pysurface builder site.json
```

Set `CHROMIUM_PATH` to use an existing compatible browser. With the builder running, use a second terminal to configure the project where the client will run.

```sh
uv run --no-sync pysurface-qa --origin http://127.0.0.1:8000 --configure .
```

Keep `.codex/config.toml` and `.codex/pysurface-qa.lock` local to this machine. This writes one project-local stdio entry named `pysurface_qa`. It preserves other entries and refuses to overwrite conflicting settings. Review the project configuration before trusting it in a new session. Omit `--configure .` to launch the stdio process directly. An explicit loopback origin is required in both modes.

## Operations

| Task | Tools |
| --- | --- |
| Open a relative path and release the temporary browser | `playwright_open`, `playwright_close` |
| Await a visible control or confirmation | `playwright_wait_for`, `playwright_wait_text` |
| Read accessible controls, visible text and pointer state or capture a viewport PNG | `playwright_snapshot`, `playwright_screenshot` |
| Operate named controls | `playwright_click`, `playwright_fill`, `playwright_select` |
| Check responsive layouts, keyboard navigation and dragging | `playwright_viewport`, `playwright_press`, `playwright_pointer` |
| Inspect console errors, aggregate network counters and page metrics | `devtools_console`, `devtools_network`, `devtools_metrics` |

Use a disposable project. A click can write data or trigger a host operation. Never enter credentials. Screenshots and console output may contain project information. Each process owns one temporary browser page. The tools provide no general JavaScript evaluator or raw DevTools dispatcher.

The installed-package test opens the builder, edits the theme and title, waits for draft and disk acknowledgements, starts a new browser and checks the resulting definition with Pydantic. It also compares the complete operation names against the reviewed catalog.
