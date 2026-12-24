# PySurface · Delivery checklist

See [the functional review](review.md) for evidence and current limitations.

## Completed in the local release

- [x] Offer private draft proposals from the builder over HTTP and opt-in MCP. Validate the saved revision, route and bindings.
- [x] Compare a linked draft with the saved file and require an explicit editor save. Test identity separation, stale edits and unavailable links.

- [x] Replace screen construction helpers with a typed deployment document and root defaults.
- [x] Author an empty project or edit an existing file, including page navigation, text, Markdown, layouts, visual overrides and model-bound components.
- [x] Reuse the runtime renderer and FastAPI validation inside the builder. Support an application-owned service without binding to a specific product.
- [x] Build grouped queries against real sources. Support local replicas, finite sources and typed provider paging.
- [x] Transfer board edits to the site definition separately from individual preferences. Preserve order, span, minimum height, visibility, collapse and query state.
- [x] Check revisions, stage file replacement, reject invalid changes and verify a fresh serving process.
- [x] Keep the service immutable and supply separate optional Projection Kit and FastMCP integrations.
- [x] Exercise installed packages outside the repository. Ship no bundled application content.
- [x] Check strict JSON DTOs, nested numbers and inferred widget compatibility at the Pydantic boundary.
- [x] Retain form edits through failed refreshes and personal layout saves. Protect one pending board edit across inspector actions, URL changes and sibling drags.
- [x] Verify a wheel built through the source archive and resolve generated clients against actual OpenAPI references.
- [x] Persist independent SQLite drafts and recover inspector and board input after forced stops. Reconcile changes against the latest deployment file.
- [x] Bind host identity to HTTP, streams, design tools, personal layouts and editor drafts. Verify session changes, sign-out, stale saves and recovery after a temporary outage.
- [x] Split optional components, share generated validation code and enforce raw and compressed limits for both startup paths and the total JavaScript output.
- [x] Bound checkpoint delay during continuous input. Rebase compatible pending edits and preserve navigation links when a page moves.
- [x] Restrict chart Y selection to supported fields and prevent nested board insertion.
- [x] Exercise the installed builder through Playwright and Chromium DevTools, then reopen the saved definition.

## P0 · Readiness for shared use

- [ ] **Retry handling.** Support idempotent resubmission after a lost draft receipt and define a retention policy for unclaimed drafts.

- [ ] **Record consistency.** Require conditional writes and idempotency at the application transaction boundary. A retried command after a lost response must produce one durable effect.
- [ ] **Migration.** Test an older document through a versioned migration, including renamed components and saved personal board editions. Preserve an independent rollback copy.
- [ ] **Provider capacity.** Measure query latency and memory with a large provider.

## P1 · Visual editing

- [ ] **Structured inspectors.** Replace JSON controls with dedicated editors for column formats, actions, object lists, conditional inputs, chart series and nested validators. Retain a full-document view and verify round-trip equality.
- [ ] **Direct manipulation.** Select blocks on the canvas, drag between containers, resize by pointer or keyboard and define per-breakpoint spans. Reject invalid placements before commit.
- [ ] **Design policies.** Add named appearance presets, number, currency and duration formats, localization, high contrast and reduced motion. Test inheritance across nested layouts.
- [ ] **Data workflows.** Add grouped aggregates, facets, value suggestions, set and range predicates, cursor windows, virtualized tables and explicit cross-page selection. Verify against a shared conformance corpus.
- [ ] **Renderer coverage.** Drive every layout, viewer, form control and chart through the actual editor and deployed runtime using disposable integration resources.

## P2 · Operations

- [ ] **History and approvals.** Compare saved revisions, review changes, publish approved configurations and restore a prior version.
- [ ] **Live data.** Coordinate subscriptions across sibling boards. Verify reconnects and scoped invalidation with the optional replica under sustained updates.
- [ ] **Observability.** Attach trace correlation and provider timings through the existing observer. Verify bounded delays under slow consumers.
- [ ] **Distribution.** Maintain compatibility tests between file versions, runtime protocols and generated clients. Publish packages only when requested.
