"""Integrate host authentication once for HTTP, editor, events and design tools."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from json import dumps

from fastapi import HTTPException, Request, Response
from starlette.authentication import AuthCredentials, BaseUser, SimpleUser

from .base import Contract

SESSION = "/session"
SCOPE_HEADER = "X-PySurface-Scope"
SCOPE_PARAM = "pysurface_scope"
_ACTOR = "pysurface.identity"
_RESOLVER = "pysurface.resolver"


class Permission(StrEnum):
    """Read is mandatory. Mutations and the two auxiliary surfaces use separate grants."""

    READ = "pysurface:read"
    COMMAND = "pysurface:command"
    LAYOUT = "pysurface:layout"
    EDIT = "pysurface:edit"
    MCP = "pysurface:mcp"


def _key(*parts: str) -> str:
    """Encode ordered identifiers without delimiters or exposing them to the browser."""
    return sha256(dumps(parts, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True)
class Identity:
    """Trusted result of a host's authentication and workspace membership checks.

    Supply stable subject, tenant and workspace identifiers. Rotate session_revision
    on sign-in or policy changes to invalidate prior browser state without losing drafts.
    """

    subject: str
    tenant: str
    workspace: str
    permissions: frozenset[Permission] = frozenset()
    session_revision: str = ""

    def __post_init__(self) -> None:
        if not all(
            isinstance(v, str) and v.strip() for v in (self.subject, self.tenant, self.workspace)
        ):
            raise ValueError("Identity needs a subject, tenant and workspace")
        if not isinstance(self.session_revision, str):
            raise TypeError("Session revision must be a string")
        object.__setattr__(self, "permissions", frozenset(Permission(p) for p in self.permissions))

    @property
    def storage_scope(self) -> str:
        """Stable personal namespace for drafts and layout preferences."""
        return _key(self.tenant, self.workspace, self.subject)

    @property
    def scope(self) -> str:
        """Opaque browser cache key. This value is never an authentication credential."""
        return _key(self.storage_scope, self.session_revision, *sorted(self.permissions))


type IdentityResolver = Callable[[Request], Awaitable[Identity | None]]


@dataclass(frozen=True, slots=True, kw_only=True)
class StarletteIdentity:
    """Use an outer AuthenticationMiddleware with verified users and AuthCredentials.

    The host fixes tenant and workspace for this deployment. Multi-workspace hosts
    should provide their own IdentityResolver to check membership per request.
    """

    tenant: str
    workspace: str

    async def __call__(self, request: Request) -> Identity | None:
        user = request.scope.get("user")
        auth = request.scope.get("auth")
        if (
            not isinstance(user, BaseUser)
            or not user.is_authenticated
            or not isinstance(auth, AuthCredentials)
        ):
            return None
        return Identity(
            subject=user.username if type(user) is SimpleUser else user.identity,
            tenant=self.tenant,
            workspace=self.workspace,
            permissions=frozenset(p for p in Permission if p in auth.scopes),
        )


class Session(Contract):
    """Minimal public session description. No credentials or account details."""

    scope: str
    authenticated: bool


def identity_of(request: Request) -> Identity | None:
    """Return the verified actor for a reader or policy, or None on a local host."""
    actor = request.scope.get(_ACTOR)
    return actor if isinstance(actor, Identity) else None


def storage_scope(request: Request) -> str:
    """Use the verified actor's stable namespace, or a single-user local namespace."""
    actor = identity_of(request)
    return actor.storage_scope if actor else "local"


def session(request: Request) -> Session:
    """Return a cache key scoped to the current identity and permission set."""
    actor = identity_of(request)
    return Session(scope=actor.scope if actor else "local", authenticated=actor is not None)


async def authenticate(request: Request, resolver: IdentityResolver | None) -> None:
    """Validate one request before dispatch. Scope hints only reject stale clients."""
    if resolver is not None:
        try:
            actor = await resolver(request)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(503, "Identity service unavailable") from exc
        if not isinstance(actor, Identity):
            raise HTTPException(401, "Authentication required")
        if Permission.READ not in actor.permissions:
            raise HTTPException(403, "PySurface access denied")
        request.scope[_ACTOR] = actor
        request.scope[_RESOLVER] = resolver
    expected = session(request).scope
    hints = request.headers.getlist(SCOPE_HEADER) + request.query_params.getlist(SCOPE_PARAM)
    if any(value != expected for value in hints):
        raise HTTPException(
            409, "PySurface session changed. Reload to continue.", headers={SCOPE_HEADER: expected}
        )


def require(permission: Permission) -> Callable[[Request], Awaitable[None]]:
    """Guard a capability after authentication. Local services retain their existing policy."""

    async def check(request: Request) -> None:
        actor = identity_of(request)
        if actor and permission not in actor.permissions:
            raise HTTPException(403, "PySurface permission required")

    return check


def router_access(
    resolver: IdentityResolver | None,
) -> Callable[[Request, Response], Awaitable[None]]:
    """Apply the same boundary when the service router is embedded directly in FastAPI."""

    async def verify(request: Request, response: Response) -> None:
        if request.scope.get(_RESOLVER) is not resolver or resolver is None:
            await authenticate(request, resolver)
        response.headers[SCOPE_HEADER] = session(request).scope
        response.headers["Cache-Control"] = "private, no-store"

    return verify
