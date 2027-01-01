"""Author, validate and serve a PySurface definition from the same file."""

import argparse
from importlib import import_module
from importlib.metadata import version
from pathlib import Path

import uvicorn

from .api import Service
from .base import PORT
from .hosting import builder_app, web_app
from .project import Project


def load_service(reference: str | None) -> Service:
    """Resolve the application-owned service, independently of the JSON document."""
    if not reference:
        return Service()
    module, separator, name = reference.partition(":")
    if not module or not separator or not name:
        raise ValueError("Use module:attribute for --service")
    binding = vars(import_module(module)).get(name)
    if not isinstance(binding, Service):
        raise TypeError("The chosen attribute must be a Service")
    return binding


def main() -> None:
    """Run one loopback process. Only builder mode is permitted to create or update a file."""
    parser = argparse.ArgumentParser(prog="pysurface", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('py-surface')}")
    parser.add_argument("mode", choices=("builder", "check", "serve"))
    parser.add_argument("file", type=Path)
    parser.add_argument("--port", type=lambda value: PORT.validate_python(int(value)), default=8000)
    parser.add_argument("--service", help="Installed Python module:attribute containing a Service")
    parser.add_argument("--mcp", action="store_true", help="Enable optional design tools")
    parser.add_argument(
        "--require-identity",
        action="store_true",
        help="Refuse to run without a service identity resolver",
    )
    parser.add_argument(
        "--mcp-drafts",
        action="store_true",
        help="Enable design tools and private draft proposals in builder mode",
    )
    args = parser.parse_args()
    if args.mcp_drafts and args.mode != "builder":
        parser.error("--mcp-drafts requires builder mode")
    if args.mcp and args.mode == "check":
        parser.error("--mcp requires builder or serve mode")
    try:
        path: Path = args.file.resolve()
        if path.suffix.lower() != ".json":
            raise ValueError("Choose a .json configuration file")
        service = load_service(args.service)
        if args.require_identity and service.identity is None:
            raise ValueError("--require-identity needs a service with an identity resolver")
        if args.mode == "check":
            site = Project(path, service).read().manifest.app
            print(f"Valid · {site.title} · {len(site.navigation)} page(s)")
            return
        editing = args.mode == "builder"
        app = (
            builder_app(path, service=service, mcp=args.mcp, mcp_drafts=args.mcp_drafts)
            if editing
            else web_app(service, path, mcp=args.mcp)
        )
    except (ImportError, TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"http://127.0.0.1:{args.port}/{'builder' if editing else ''}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port)
