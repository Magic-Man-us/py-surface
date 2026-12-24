# PySurface project boundary

PySurface owns the Python interface definitions, Pydantic validation, FastAPI service, generated TypeScript contracts, React renderer, visual builder, optional agent plugin, and their verification tools.

- Keep product-specific content and workflows in the consuming application. Use this repository's own builder and runtime to verify UI behavior.
- Keep the agent implementation in `pysurface.agents` and its dependencies in the `agents` extra. Python and Codex share the same role profiles, skills and MCP manifest. Verify the installed wheel without a sibling project.
- Treat a request involving another project as a separate deliverable. Do not import its code, profiles, reports or services into this package. If the intended destination is unclear, clarify before crossing the project boundary.
- Keep Python as the contract source. Regenerate TypeScript from OpenAPI and check drift. Preserve inherited defaults, optional integrations and explicit host ownership of identity and data.
- Review new MCP operations against the builder's needs. Verify the exact installed tool catalog. Do not change global client settings.
- Run `bash scripts/verify.sh` locally. Use its release archive. Package only this repository's approved sources and matching build outputs. Never collect sibling directories, local databases, client configuration, virtual environments or historical builds.
