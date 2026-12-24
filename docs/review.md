# PySurface 0.11.0 review

Saved definitions still use format 1. Renderer protocol 5 identifies the renamed API and session contract. The builder has a create-only proposal endpoint and a linked review flow. The default design catalog remains two tools. Draft mode exposes exactly four.

| Condition | Expected result and local check |
| --- | --- |
| Stale revision, invalid route, invalid definition, unchanged proposal | No checkpoint created. The MCP integration test compares the private list before the first accepted edit. |
| Caller lacks edit permission or changes identity | The draft transport rejects read-only access. A second editor sees a separate draft list. |
| Missing review target | The browser reports the unavailable draft without offering a different checkpoint. |
| Linked review | The browser compares definitions, opens the draft, checks the original bytes, then saves and rereads the compiled definition. |

Limitations include full-document payloads, no cross-user sharing and no deduplication of retries. The review reflects saved configuration. It cannot see a different tab’s unfinished work.

## Distribution checks

The agent roles and skills ship in the PySurface wheel, source distribution and release ZIP. Release checks compare every resource with its canonical source. The isolated consumer first checks a base install without AI dependencies, then runs both Pydantic AI roles against the installed CLI in one environment. The QA check installs only the QA extra.

The installed consumer check verifies the Python wheel metadata, both CLI targets, and the ESM exports for `Application` and `usePySurface`. It compiles the public TypeScript declarations in Bundler and NodeNext mode. The authoring and identity tests verify the design tool names, revision checks and access boundaries.

A clean Python build previously succeeded without a renderer. Non-editable builds now check the HTML entry point and its referenced assets. The npm package builds before packing and ships a declaration for the CSS export. Both TypeScript consumer checks enforce side-effect import resolution.

## Builder and runtime

| Reproduction | Correction and test |
| --- | --- |
| Multiple filters pushed the result table below the first phone screen. | The query controls start collapsed on phones. Chromium verifies keyboard expansion, editing, collapse and recovery of pending input. |
| A query form inherited the full editor height. | The editor has its own CSS class. Chromium checks that query controls fit their content. |
| A source named `constructor` could resolve to an inherited JavaScript property during loading. | The renderer checks for an own property before reading results. The browser test loads this source. |
| A compact calendar date appeared empty in the query editor. | The date control uses the normalized calendar value. Chromium checks the displayed date and result count. |
| A layout could transfer into the site definition while a bound query was still loading. | Both layout actions wait for a successful result. The installed builder check holds the HTTP request open, confirms the transfer is disabled and then releases the request. |
| The chart inspector offered text fields for a numeric Y axis. | Insertion and editing share one field filter. Changes to the source or chart variant reconcile field choices. Chromium checks the transition from a graph to a numeric chart. |
| Browser pattern handling ignored an invalid board name. | Convert the generated name pattern to HTML's character class syntax. Chromium checks a name containing spaces and a valid hyphenated name. |
| Time and date-time controls lost precision or dropped offsets during editing. | ISO text input preserves fractional seconds and explicit offsets. The installed application submits a timezone-aware value to a Pydantic command. |

## Contract consistency

- Draft comparisons now distinguish booleans from numbers at every nesting level. Tests cover proposals, recovery and draft integers outside the exact JavaScript range.
- The editor uses generated FastAPI request and response types for saves, checkpoints and queries. Endpoint paths and calendar validation rules come from Python.
- A browser replica used millisecond timestamps. Python also lost precision on sufficiently distant dates through floating-point conversion. Both query paths now compare integer microseconds and sort strings by Unicode code point. A shared set of cases covers sub-millisecond comparisons, timezone equivalence, dates before 1970 and after 2400, and supplementary characters.
- A whole-number floating-point enum choice serialized by JavaScript was rejected as an integer. Comparison now respects JSON number semantics and keeps booleans distinct.
- The default TypeScript consumer check missed extensionless declaration imports in ESM projects. The package uses explicit JavaScript module paths and a named record result type. The consumer script checks Bundler and NodeNext resolution.

## Release quality

The source allowlist applies to React source files even in an extracted directory without Git. The build excludes Vite public files. The release process compares source and npm tarball entries with their corresponding files, checks the wheel against the Python sources and compiled assets, and compares the deployment schema with Pydantic. Removed, duplicated, altered and unreviewed package entries have regression checks.

The optional QA process exposes only twelve Playwright actions and three DevTools inspections. The FastAPI design endpoint independently exposes two operations for describing and validating interfaces. The builder adds project inspection and draft proposals only with `--mcp-drafts`. Projection Kit stays optional.

## Local verification

Run `bash scripts/verify.sh` from the root with Chromium available to Playwright. Set `CHROMIUM_PATH` for a system binary. The script enforces a 90% Python coverage floor, compares regenerated OpenAPI and TypeScript artifacts, checks the frontend bundles, runs the installed browser and QA flows and builds the release ZIP. Set `REACT_MAJOR=18` for the alternate React consumer.

## Limits

The review covers local Chromium, packaged consumers and the shipped contract. It cannot verify an application's host identity policy, data provider or transactional command semantics. Conditional writes, migration exercises and provider capacity remain open in the [roadmap](ROADMAP.md). See [the handbook](handbook.md) for deployment details.
