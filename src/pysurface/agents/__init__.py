"""Author and review local PySurface interfaces with the optional agents extra."""

import tomllib
from pathlib import Path
from typing import Literal

import httpx2
from fastmcp.client.transports import StreamableHttpTransport
from pydantic import (
    AliasPath,
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    validate_call,
)
from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.models import Model

from ..base import PORT

# Editable installs resolve the same Codex resources from the repository root.
_PACKAGE = Path(__file__).resolve().parent
_ROOT = _PACKAGE if (_PACKAGE / "plugins").is_dir() else _PACKAGE.parents[2]
_PLUGIN = _ROOT / "plugins" / "pysurface"
type Role = Literal["author", "reviewer"]


class _Profile(BaseModel):
    """Read the same capability selection and instructions used by the local Codex role."""

    name: str = Field(min_length=1)
    developer_instructions: str = Field(min_length=1)
    tools: frozenset[str] = Field(
        min_length=1,
        validation_alias=AliasPath(
            "plugins",
            "pysurface@pysurface-local",
            "mcp_servers",
            "pysurface",
            "enabled_tools",
        ),
    )


class _Connection(BaseModel):
    """Validate the local MCP entry without duplicating the portable plugin manifest."""

    transport: Literal["streamable-http"] = Field(
        validation_alias=AliasPath("mcpServers", "pysurface", "type")
    )
    url: AnyHttpUrl = Field(validation_alias=AliasPath("mcpServers", "pysurface", "url"))

    @field_validator("url")
    @classmethod
    def local_builder(cls, url: AnyHttpUrl) -> AnyHttpUrl:
        """Only the loopback builder supports this plugin's draft handoff."""
        if (
            url.host != "127.0.0.1"
            or url.scheme != "http"
            or url.username
            or url.password
            or url.query is not None
            or url.fragment is not None
            or url.port == 0
            or url.path != "/mcp/"
        ):
            raise ValueError("Use the local PySurface builder on 127.0.0.1 at /mcp/.")
        return url


def endpoint(*, port: int | None = None) -> str:
    """Resolve the plugin target, optionally overriding only its local port."""
    url = _Connection.model_validate_json((_PLUGIN / "mcp.json").read_bytes()).url
    if port is not None:
        return f"{url.scheme}://{url.host}:{PORT.validate_python(port)}{url.path}"
    return str(url)


def _local_client(
    headers: dict[str, str] | None = None,
    timeout: httpx2.Timeout | None = None,
    auth: httpx2.Auth | None = None,
    *,
    follow_redirects: bool = False,
) -> httpx2.AsyncClient:
    """Always connect directly to the builder, including on hosts with proxy variables."""
    return httpx2.AsyncClient(
        headers=headers, timeout=timeout or 30, auth=auth, follow_redirects=False, trust_env=False
    )


@validate_call(config=ConfigDict(arbitrary_types_allowed=True, strict=True))
def build_agent(
    role: Role,
    model: Model | str,
    *,
    headers: dict[str, str] | None = None,
    port: int | None = None,
) -> Agent[None, str]:
    """Bind one role to the local builder using the manifest or an explicit port.

    Create a fresh agent per authenticated user. A port override applies only to
    this agent, including the origin it uses when handing off draft links.
    """
    profile = _ROOT / ".codex" / "agents" / f"pysurface-{role}.toml"
    settings = _Profile.model_validate(tomllib.loads(profile.read_text(encoding="utf-8")))
    if settings.name != f"pysurface_{role}":
        raise ValueError("The PySurface profile does not match the requested role")
    skill = "author-pysurface" if role == "author" else "review-pysurface"
    instructions = (_PLUGIN / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    url = endpoint(port=port)
    transport = StreamableHttpTransport(url, headers=headers, httpx_client_factory=_local_client)
    tools: MCPToolset[None] = MCPToolset(transport, prefer_tasks=False)
    return Agent(
        model,
        name=settings.name,
        instructions=[
            settings.developer_instructions,
            instructions.split("---\n", 2)[-1],
            f"Builder origin: {url.removesuffix('/mcp/')}",
        ],
        toolsets=[tools.filtered(lambda _, tool: tool.name in settings.tools)],
    )
