"""Launch a private stdio MCP process for a local project."""

import argparse
from pathlib import Path


def main() -> None:
    """Keep optional dependencies outside the normal builder and runtime imports."""
    parser = argparse.ArgumentParser(prog="pysurface-qa", description=__doc__)
    parser.add_argument(
        "--origin", required=True, help="Local application at http://127.0.0.1:PORT"
    )
    parser.add_argument(
        "--configure",
        type=Path,
        metavar="PROJECT",
        help="Add this interpreter and settings to a project and exit",
    )
    args = parser.parse_args()
    try:
        from .server import create_server
    except ModuleNotFoundError as exc:
        parser.error(f"Missing {exc.name}. Install the PySurface qa extra.")
    try:
        if args.configure:
            from .configure import configure

            print(configure(args.configure, args.origin))
            return
        server = create_server(args.origin)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    server.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
