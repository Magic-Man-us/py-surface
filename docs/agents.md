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

The builder listens on [loopback](http://127.0.0.1:8000/builder). A missing file creates a blank project. The MCP connection defaults to `http://127.0.0.1:8000/mcp/`. For a custom builder port, pass `--port` when starting the builder. All four Python entry points accept the matching `port` keyword. The override applies only to that connection and its draft links. For Codex, set the matching URL in `plugins/pysurface/mcp.json` before installing the plugin.

For server-enforced read-only access, replace `--mcp-drafts` with `--mcp`. This exposes only `describe_pysurface` and `validate_pysurface`. Omit both flags to disable MCP. A Codex-only installation requires just the `mcp` extra.

## Use Pydantic AI

For a host project, install the release wheel with its agent dependencies.

```sh
uv pip install './dist/py_surface-0.12.2-py3-none-any.whl[agents]'
```

For an existing agent, attach one role for the current run. Pass your usual dependencies and conversation history as needed. The next run only receives the role if you supply it again.

```python
from pysurface.agents import PySurface

result = await agent.run(prompt, capabilities=[PySurface.reviewer()])
```

To keep a role across runs, pass it when constructing the agent. Choose one of these configurations per agent. The host supplies the model and its provider dependencies.

```python
from pydantic_ai import Agent
from pysurface.agents import PySurface, build_agent, build_toolset

# Add role instructions, the skill and filtered MCP tools to your own agent.
author = Agent(model, capabilities=[PySurface.author()])

# Keep your own instructions and add only the selected MCP tools.
reviewer = Agent(model, instructions=policy, toolsets=[build_toolset("reviewer")])

# Create a named agent with the full role and no host configuration.
standalone = build_agent("reviewer", model)
```

Each configuration uses Pydantic AI’s own `await agent.run(prompt)`. Both factories take `"author"` or `"reviewer"`. All paths use the same MCP connection settings and intersect the role’s allowed tools with the tools the server advertises. No separate MCP client or second agent loop is needed.

Use one PySurface role at a time. Registering both roles or adding a toolset alongside its capability creates overlapping tool names. A role only filters tools supplied by PySurface. The host keeps its other tools and permissions. Use `--mcp` to enforce read-only access on the MCP server.

For a protected builder, create a fresh capability, toolset or standalone agent for each identity. Pass authorized request headers at runtime, for instance `PySurface.reviewer(headers=headers, port=8765)`. Keep credentials out of prompts.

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
