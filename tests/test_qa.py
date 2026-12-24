"""Verify the optional browser server only configures the selected project."""

import sys
import tomllib
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("fastmcp")
pytest.importorskip("playwright")

from pysurface.qa.cli import main
from pysurface.qa.configure import configure


def test_configure(tmp_path: Path) -> None:
    folder = tmp_path / ".codex"
    folder.mkdir()
    path = folder / "config.toml"
    existing = b'[mcp_servers.workspace]\ncommand="preserve"\n'
    path.write_bytes(existing)
    origin = "http://127.0.0.1:8777"
    with patch.object(
        sys, "argv", ["pysurface-qa", "--configure", str(tmp_path), "--origin", origin]
    ):
        main()
    first = path.read_bytes()
    assert first.startswith(existing)
    servers = tomllib.loads(first.decode())["mcp_servers"]
    assert servers.keys() == {"workspace", "pysurface_qa"}
    assert servers["pysurface_qa"] == {
        "command": sys.executable,
        "args": ["-I", "-m", "pysurface.qa.cli", "--origin", origin],
    }
    assert configure(tmp_path, origin).read_bytes() == first
    assert configure(tmp_path, origin + "/").read_bytes() == first
    with pytest.raises(ValueError, match="settings differ"):
        configure(tmp_path, "http://127.0.0.1:8778")
    assert path.read_bytes() == first


def test_requires_explicit_origin(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="local origin"):
        configure(tmp_path, "https://example.org")
    with (
        patch.object(sys, "argv", ["pysurface-qa", "--configure", str(tmp_path)]),
        pytest.raises(SystemExit) as error,
    ):
        main()
    assert error.value.code == 2
    assert not (tmp_path / ".codex").exists()
