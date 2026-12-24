"""Opt-in project wiring for the private stdio server. No changes to user settings."""

import json
import sys
import tomllib
from pathlib import Path
from tempfile import NamedTemporaryFile

from filelock import FileLock

from .browser import local_origin


def configure(project: Path, origin: str) -> Path:
    """Add only the local browser QA entry. Preserve all other project settings."""
    origin = local_origin(origin)
    args = ["-I", "-m", "pysurface.qa.cli", "--origin", origin]
    block = (
        "[mcp_servers.pysurface_qa]\n"
        f"command = {json.dumps(sys.executable, ensure_ascii=False)}\n"
        f"args = {json.dumps(args, ensure_ascii=False)}\n"
    )
    root = project.resolve(strict=True)
    folder = root / ".codex"
    if not root.is_dir() or folder.is_symlink():
        raise ValueError("Choose a project with a regular .codex directory")
    folder.mkdir(exist_ok=True)
    target = folder / "config.toml"
    with FileLock(str(folder / "pysurface-qa.lock"), timeout=5):
        if target.is_symlink():
            raise ValueError("Project config is a symlink")
        previous = target.read_bytes() if target.exists() else b""
        servers = tomllib.loads(previous.decode()).get("mcp_servers", {})
        if not isinstance(servers, dict) or any(
            not isinstance(entry, dict) for entry in servers.values()
        ):
            raise ValueError("Project mcp_servers must be a table")
        if "pysurface_qa" in servers:
            expected = tomllib.loads(block)["mcp_servers"]["pysurface_qa"]
            if servers["pysurface_qa"] != expected:
                raise ValueError(f"Existing pysurface_qa settings differ. Review {target}")
            return target
        data = previous + (b"\n" if previous else b"") + block.encode()
        tomllib.loads(data.decode())
        with NamedTemporaryFile(dir=folder, delete=False) as file:
            temporary = Path(file.name)
            file.write(data)
        try:
            if previous != (target.read_bytes() if target.exists() else b""):
                raise ValueError("Project settings changed during setup")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return target
