# Configuration and service reference

## Upgrading to PySurface

This is a breaking namespace change. Use a fresh environment and deploy the Python and React packages together. There are no aliases or automatic migrations.

1. Back up the project and its SQLite files. Save outstanding edits or export drafts before stopping the previous builder. Keep a separate backup of any existing PySurface data.
2. Keep the version 1 deployment JSON. Update application imports to `pysurface`, validate with `pysurface check`, and retain the same service binding. Use `@pysurface/react`, its `style.css` export and the `usePySurface` hook. Update any custom selectors to the `.pysurface` or `.pysurface-builder` namespace.
3. To retain checkpoints, move the previous draft directory to `.pysurface` beside the same project filename while all writers are stopped. Include any SQLite sidecar files. Do not overwrite an existing directory. The builder opens `.pysurface/drafts.sqlite3`. In an application-owned layout database, rename the existing layout table to `pysurface_layouts` before the first launch if you want to retain those preferences. Keep tenant, workspace and subject identifiers stable.
4. Update host permissions, proxies and any custom clients to the names below. Refresh browser sessions. Request telemetry uses `pysurface.http`, the event `pysurface.request`, the structured field `pysurface` and `request.state.pysurface_request_id`.
5. Refresh MCP discovery and reconfigure project-local QA with `pysurface-qa`. Remove obsolete client entries you no longer need. Test the builder and runtime separately before switching users over.

## Deployment boundary

The unit of deployment is a JSON document validated by `Definition`. Its schema is in `dist/definition.schema.json`. Ship the file, the runtime package and any application-owned service dependencies. Keep the editor on the author's computer.

| Owner | Responsibility |
| --- | --- |
| Definition | Title, page order, routes, content, layout, appearance, query defaults and references to public sources and commands |
| Defaults | The root visual policy for this definition |
| Service | Frozen tuples of typed readers, authorized handlers and optional extension specifications, plus optional identity and layout bindings |
| Manifest | The compiled definition and the service's public field and operation descriptions |
| Project | File identity, revision checking and atomic replacement in the builder |
| React | Render the manifest and handle interaction using the generated discriminated union |
| Application host | Identity, service ownership, data access, transactions and operational policies |

A site title has no effect on the type of the definition. An operation is a callable supplied by the host. A page can refer to one by name, but no executable logic is accepted in the JSON document.

### File format

Definition version 1 and renderer protocol 5 have separate purposes. The first describes the durable file. The second describes the generated runtime response. Use matching Python and React packages. The file root includes a title, defaults, shell controls and a nonempty ordered navigation list. Route paths are unique. Each page has a title, optional description and root component. A new file starts with one empty stack. The first page is used when no route matches.

**Site settings** controls the application title, header, breadcrumbs, page headings and the optional in-session theme switch. Hiding the header removes its navigation links. Add page navigation where required. The first page title can be changed independently of the site name.

### Inheritance

| Setting | Root default | Accepted choices |
| --- | --- | --- |
| Theme | System | System, light, dark |
| Accent | Blue | Blue, violet, teal, amber, rose |
| Radius | Soft | Square, soft, round |
| Text size | Medium | xs, sm, md, lg, xl, 2xl, 3xl |
| Title size | Automatic | Same tokens or automatic scaling |
| Alignment | Start | Start, center, end |
| Spacing | Normal | Tight, normal, airy |

The root defines actual values. Page, layout and component overrides are optional. The closest explicit value wins. **Inherit** removes the local override. The writer omits unset overrides from the saved file. A later change to the root therefore reaches all descendants without a more specific setting. Table and inspector columns can set their own text size. Explicit title sizes take precedence over the body scale for headings. The renderer uses rem units. The optional viewer theme switch resets when the site reloads.

Python callers can inspect the same cascade one level at a time with `Defaults.resolve`. It returns a new policy without mutating the parent. Renderers receive the sparse override tree and inherit settings through CSS.

### Editing workflow

**Apply changes** validates the entire candidate against the service and updates the canvas. **Save file** sends the validated definition and the revision read at open time. Only a successful write changes the file. **Export** downloads an independent JSON copy, which may include explicit nulls for unset overrides. **JSON** edits the full configuration. Complex property lists and object values use JSON controls in the inspector.

The editor retains up to 50 document snapshots in memory. Undo and redo step through accepted edits. Reordering page blocks changes the structure tree. The plus button on a layout adds a child. Split and sidebar layouts require exactly two panels. Tabs and accordions require one label per panel. Change interdependent settings together in the JSON editor.

Board edits are staged separately. Use **Edit layout** to move, hide, resize and restore widgets. Drag the grip or activate the arrow buttons. Width is a 12-column span. Height sets a minimum. Focus temporarily fills the grid. **Use layout in definition** applies board positions and the current query to the authoring draft. Then save the file. The header identifies the active board. Navigation, inspector edits, sibling board edits, site export and file saves are paused until you transfer or discard that board’s changes. Accepted site edits and board changes each have an independent 50-entry history. Undo and redo history resets when you reopen a draft.

Every save checks the revision under a sibling file lock and replaces the destination with a flushed file from the same directory. Keep write access to that directory. A stale writer gets 409. Export the draft before reloading and reconciling external changes. An invalid existing file is never replaced by an empty project.

### SQLite draft recovery

The builder keeps one latest checkpoint per active draft in `.pysurface/drafts.sqlite3` beside the selected file. Each record belongs to a project filename and a personal storage scope. With no identity resolver the process has one local scope. This is plain SQLite on the host. Protect the directory like the project itself and keep it out of version control. Moving or renaming the project changes where the builder looks for drafts.

The builder schedules a checkpoint after 160 ms of idle time or approximately one second of continuous typing. It also attempts an immediate write when the page becomes hidden. **Draft saved locally** means SQLite acknowledged the current edit. A forced stop before then may lose recent input. A busy browser or a pending request can delay acknowledgement. A storage error is visible with a retry control. It does not prevent a validated file save.

- The checkpoint contains the original definition and revision, candidate definition, page and any pending inspector or board edit. It preserves partial JSON, touched controls, staged widget placement and unfinished query values. It excludes loaded source records, runtime form state, command submissions and undo history.
- Reopen the same file under the same identity. Choose **Recover draft** to review the result, **Export draft** to download the unmerged checkpoint or **Discard draft** to delete it. The export includes recovery metadata. Use the builder’s file export for a deployable definition. A checkpoint with obsolete service bindings may need manual review.
- Recovery compares the original, draft and current file. Independent fields can merge within objects and within lists with stable, unique, unchanged route paths or keys. Structural edits and overlapping changes prefer the draft after confirmation. For a pending inspector or board edit, unrelated changes can merge when the target still matches. A changed or moved target requires confirmation and retains the complete draft. Inspect the current file before saving in these cases. The server validates the result again.
- Every checkpoint update and removal compares a sequence. If two tabs edit the same recovered checkpoint, the second writer saves a separate copy. File publication still checks the latest revision. Saving the file and removing its checkpoint are separate operations. A crash between them can leave a redundant draft. Recovery itself never publishes.
- The database retains abandoned drafts until explicitly discarded or cleared by a completed edit. Back up the project file independently. The local store is designed for one host with persistent storage.

## Components

| Component | Supported behavior |
| --- | --- |
| Text | Plain text, headings, Markdown, captions, badges, quotes, dividers, alerts, toast, skeleton and avatar |
| Layout | Stack, row, grid, split, container, sidebar, tabs, accordion, dialog, drawer and card |
| Navigation | Page links, breadcrumb trail, menu, sidebar and palette |
| Board | Named widgets, constraints, query controls, layout changes and optional personal persistence |
| Table and inspector | Inferred columns, overrides, local filtering, sorting, pagination, linked selection and record actions |
| Collection | Lists, trees, timelines, Kanban, chat, logs, tool calls and history |
| Chart and metric | Line, bar, pie, heatmap, directed graphs and aggregates over loaded records |
| Form and buttons | Inferred fields, explicit controls, wizard steps, prefill, confirmations, bulk actions and approvals |
| Viewer | Code, JSON, diff, terminal output, summaries, tool calls and logs |
| Workflow and progress | Steppers, pipelines and completion percentages |
| Extension | A named, host-provided renderer with validated JSON properties |

Markdown works for authored text and columns using the Markdown display format. The shared renderer handles tables, fenced code and task markers. It skips raw HTML, shows image alternative text, and limits links to HTTP, HTTPS, mail and fragments. Use form controls for editable tasks.

## Service integration

Supply the same importable `Service` to each CLI mode. Python hosts may instead call `builder_app` with a path and service, or call `web_app` or `create_api` with a service and a path. An existing FastAPI application can include the service router directly. Use a checked `Definition` object for direct router composition.

- A source reads a request-scoped sequence of public Pydantic records. Keys must be unique strings or JavaScript-safe integers. Represent integers outside ±9,007,199,254,740,991 as strings throughout the transport, including nested data, filters and extension properties. Use serialized names for aliases. Set a custom source key when the identity field differs from `id`.
- A page reader receives a validated query request and returns a frozen `Window` containing rows and the filtered total. It must enforce the same visibility rules as the base reader. The default executor reads the finite sequence, filters it and sorts it in a worker thread. Implement database paging in the host when needed.
- A command receives a request, selected keys and validated inputs. Its authorization policy is required. The server checks selection cardinality, repeated keys and current visibility. Recheck record versions and authorization inside the write transaction when concurrent modifications matter.
- Optional Projection Kit integration returns a source from an application-owned workspace and bounded view. Browser replicas can implement the React snapshot and subscription interfaces without importing Projection Kit.
- The personal layout store can use SQLite or a host implementation. Use the verified identity or supply a principal scoped by tenant, user and application. If both are present the additional principal only subdivides the verified namespace. Board name and edition identify the baseline. Increment the edition on incompatible changes. A compatible personal view takes precedence over the baseline for that edition. If the widgets or query no longer fit the current definition, the service returns the new defaults at the stored revision. The next explicit personal save replaces the old preference with a revision check. Loading a view never rewrites the preference.

### Identity and access

Without an identity resolver, use only the single-user loopback setup. For protected hosting, supply an asynchronous `Service.identity` resolver that authenticates each request, checks workspace membership and returns an immutable `Identity` or `None`. Use `--require-identity` with the CLI to reject a missing resolver at startup. This flag alone cannot authenticate a user. Applications using Starlette can wrap the host in `AuthenticationMiddleware` and bind `StarletteIdentity` to a fixed tenant and workspace. It reads the verified user and granted scopes. For changing memberships supply a resolver that checks the current host policy.

| Permission | Capability |
| --- | --- |
| `pysurface:read` | Required for every protected request, including assets, session metadata, manifests, data, queries, event streams and available saved views |
| `pysurface:command` | Invoke operations subject to their existing authorization rules |
| `pysurface:layout` | Write a personal view |
| `pysurface:edit` | Open the builder and access its project, drafts and editing routes |
| `pysurface:mcp` | Access the design transport. Draft mode also requires edit permission |

Use stable subject, tenant and workspace identifiers. The combination partitions SQLite layouts and drafts. Keep separate application databases or supply a further application namespace when sharing layout storage. The deployment file is shared by everyone with edit access to that project. Use `identity_of(request)` in source readers and handlers to apply record visibility. The host owns sign-in, sign-out, credential verification, request origin policy, session expiration and authorization inside its write transactions. The resolver receives request metadata without consuming the body.

The default React transport opens a session with an opaque scope. Every request includes that scope in `X-PySurface-Scope` or the `pysurface_scope` event-stream parameter. It can reject stale requests and confers no access. Rotate `session_revision` on session changes. A different identity, revision or grant set changes the scope without moving personal storage. The browser checks again on focus, page restoration, return to visibility and every 30 seconds in authenticated mode. A temporary check failure hides the workspace until retry. Confirmed session changes unmount the client, clear its visible state and require reload. Protected event streams recheck at each notification and reconnect after at most 60 seconds. Revocation timing also depends on the host resolver. When embedding a custom React transport, the host must refresh its credentials and change the `scope` prop itself.

### Pydantic contracts

`Contract` is the frozen wire model. `Definition` validates the file shape. `Service.compile` checks references against the host’s declared models, validates extension properties, normalizes defaults and returns a separate `Manifest`. A typed transformation walks each component, including widgets. The builder uses the same `apply_layout` function as personal layout restoration. Frozen slotted dataclasses carry internal service bindings, pages of trusted data, project state and request measurements.

`FieldInfo.widget` is the inferred input. `FieldInfo.widgets` lists the compatible overrides, including `auto`. The form inspector exposes the choices for each field. Pydantic checks overrides on the server. Optional nested objects can be omitted with the inclusion control. The FastAPI command boundary validates the decoded envelope in JSON mode to preserve strict date, UUID and tuple semantics. Extension properties go through the same JSON semantics. Use deterministic validators that accept the serialized representation of their output.

### Data and command paths

A local table works on already loaded rows. A board runs its query only when applied. On screens up to 640 pixels wide, open **Query builder** to edit filters, sorting and page size. Collapsing it keeps pending edits without running them. Recovered pending edits open automatically. Use layout in definition and Save view remain disabled during a query or after a query error. Matching widgets share one result window and its selection. The result count covers the full filtered dataset. A metric bound to the board computes over the current window. The query editor supports all/any grouping, typed comparisons, four sort keys and up to 250 rows per page. Explicit null tests handle missing values. Use ISO calendar dates and date-times. Naive date-times use UTC. Calendar queries compare instants to microsecond precision. Date controls display compact calendar dates in hyphenated form. Time and date-time fields use ISO text to preserve seconds, fractions and explicit UTC offsets. Include an offset when the command requires a timezone. String sorts follow Unicode code point order. Sort ties use stringified public IDs. Mixed-type literal choices remain available for display and input. They cannot be used to filter or sort queries. A table action requires the entire selected set to be on its visible page. During a failed background refresh, cached content stays mounted and commands wait for a successful retry.

The builder canvas reads live data with the request's visibility. It disables command execution in the canvas. The saved application opens separately and can invoke the host's actual commands. A board's personal **Save view** operation is separate from authoring the deployment file.

### Local QA

See [Browser QA](qa.md) for local Playwright and Chromium DevTools checks.

### API and observability

| Route | Purpose |
| --- | --- |
| GET /api/pysurface | Compiled definition and public service metadata |
| POST /api/pysurface/validate | Check a candidate without writing |
| GET /api/pysurface/session | Read the current opaque scope and authentication state |
| GET /api/pysurface/data/{name} | Read scoped records |
| GET /api/pysurface/events/{name} | Optional refresh stream |
| POST /api/pysurface/actions/{name} | Invoke an authorized command |
| POST /api/pysurface/boards/{name}/query | Return rows and total |
| GET or PUT /api/pysurface/boards/{name}/layout | Optional personal layout persistence |
| GET or PUT /api/builder | Editor-only file access for the selected project |
| GET /api/builder/drafts | List this project's personal checkpoint receipts |
| GET, PUT, POST or DELETE /api/builder/drafts/{key} | Export, checkpoint, review or discard the selected UUID at the supplied sequence. Use zero to create |
| POST /api/builder/layout | Validate and transfer one board into a draft without saving the file |
| POST /api/builder/query/{model} | Query an attached source during authoring |

The two host factories share one middleware path. A single request event records the server-generated ID, matched route template, method, status, duration, bytes sent and completion. The default observer writes structured metadata through `pysurface.http`. The application configures log handlers. Requests expose the ID through state. Responses started inside the middleware include the ID header. Stream timing ends at close.

Install the optional mcp extra and pass `--mcp` to enable streamable HTTP at `/mcp/`. FastMCP derives `describe_pysurface` and `validate_pysurface` directly from FastAPI. These expose authored literals and service metadata. Never put secrets in the definition. Keep the builder on loopback.

### Draft proposals

Only builder mode accepts `--mcp-drafts` or `builder_app(..., mcp_drafts=True)`. This implies MCP and requires both the MCP and edit grants on the entire transport when the host authenticates users. The outer host checks each request. Only its resolved storage partition crosses into the dedicated internal client. Runtime records, commands, file writes, layout changes and draft management remain outside MCP.

| Tool added in draft mode | Builder HTTP route | Result |
| --- | --- | --- |
| `inspect_project` | GET `/api/builder` | Current filename, revision and compiled manifest |
| `propose_pysurface` | POST `/api/builder/proposals` | Private draft receipt with ID, sequence, title and update time |

Use the saved `revision` and a full `definition` derived from `manifest.app`. An optional `route` selects the page for preview. The server supplies the base document. A stale revision returns 409. An unchanged definition, missing page or invalid binding returns 422. Each successful submission creates a distinct checkpoint. After an ambiguous network failure, check the draft list before retrying.

Open `/builder?draft=<id>` as the same user in the same workspace. A missing draft never substitutes another. **Review changes** compares the reconciled candidate with the current file. **Open in editor** loads a working draft. Review conflicts and preview the result before **Save file**. The normal file revision check still applies. If a draft arrives while another edit is in progress, finish that edit first or open the link in a separate tab.
