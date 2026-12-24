# Authoring with PySurface agents

PySurface includes two optional agent roles. A Pydantic AI host and a Codex workspace use the same policies, skills and loopback MCP connection. Use one checkout, one lockfile and one version. The visual builder and saved site run independently of both agents.

| Role | Design tools in draft mode |
| --- | --- |
| `pysurface_reviewer` | Describe the interface, inspect its revision and validate a definition |
| `pysurface_author` | The same checks plus submission of a private draft |

## Start the builder

Use the extracted PySurface release with Python 3.12 or newer and uv. From a Git checkout, first follow the [renderer build instructions](../README.md#develop-and-verify). Keep your service binding if the site uses application data.

```sh
uv sync --locked --inexact --extra agents
uv run --locked --extra agents pysurface builder site.json --mcp-drafts
```

The builder listens on [loopback](http://127.0.0.1:8000/builder). A missing file creates a blank project. The MCP connection defaults to `http://127.0.0.1:8000/mcp/`. For a custom builder port, pass `--port` when starting the builder. In Python, pass the same integer as `port` to `build_agent`. This overrides only the current agent’s local connection and draft links. For Codex, set the matching URL in `plugins/pysurface/mcp.json` before installing the plugin.

For server-enforced read-only access, replace `--mcp-drafts` with `--mcp`. This exposes only `describe_pysurface` and `validate_pysurface`. Omit both flags to disable MCP. A Codex-only installation requires just the `mcp` extra.

## Use Pydantic AI

For a host project, install the release wheel with its agent dependencies.

```sh
uv pip install './dist/pysurface-0.11.2-py3-none-any.whl[agents]'
```

Import `build_agent` from `pysurface.agents`. Call `build_agent(role, model, *, headers=None, port=None)` with `author` or `reviewer` and your host’s model or provider name. The returned native Pydantic AI agent supports `await agent.run(prompt)` and uses a filtered MCP toolset. Install the model provider dependencies in the host. Start a fresh agent for every identity and supply authorized headers at runtime. Avoid passing secrets in prompts.

When upgrading from a separate agent installation, create one clean environment with the unified wheel. Update Python imports and reinstall the local Codex marketplace from this checkout. FastMCP 4 handles the server and client in the same environment.

## Use Codex

Run these commands from the PySurface repository or extracted release root.

```sh
codex plugin marketplace add .
codex plugin add pysurface@pysurface-local
codex plugin list --marketplace pysurface-local --json
codex mcp list --json
```

Start a new Codex session in this trusted workspace. The portable plugin supplies skills and an MCP connection. The roles in `.codex/agents` are workspace-scoped. A skill invoked directly inherits the permissions of the calling client.

To remove the local installation, run the following commands.

```sh
codex plugin remove pysurface@pysurface-local
codex plugin marketplace remove pysurface-local
```

## Review and save

1. Inspect the saved interface and validate the proposed changes. A proposal carries the revision returned by inspection.
2. Open the author’s draft link in the same workspace and identity. Choose **Review changes** and **Open in editor**. Check the preview and bindings.
3. Choose **Save file** when ready. Ask the reviewer to inspect the resulting revision and validate the saved definition.

The tools cannot overwrite the project, list private drafts, request live rows or execute application commands. On a revision conflict, inspect the project again. If a proposal response was lost, check the draft shelf before retrying. Every accepted proposal creates a draft.

The default builder is single-user. See [identity and access](handbook.md#identity-and-access) for protected deployments. Check the selected model’s data policy and context limits before providing complete definitions and service metadata.
