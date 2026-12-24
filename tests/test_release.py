"""Keep unrelated files out of the distributed project."""

import io
import json
import tarfile
from pathlib import Path

import pytest

from pysurface import Definition
from scripts.release import check_react_sources, check_schema, check_tar, verify_members


@pytest.mark.parametrize(
    "unexpected", ["../other/app.py", "profiles/agent.toml", "private.db", "index.html"]
)
def test_extra_and_duplicate_files_fail(unexpected: str) -> None:
    with pytest.raises(ValueError, match="Unexpected"):
        verify_members("package", ["index.html", unexpected], {"index.html"})


def test_required_files_cannot_disappear() -> None:
    with pytest.raises(ValueError, match="missing"):
        verify_members("package", [], {"index.html"})
    verify_members("package", ["index.html"], {"index.html"})


def test_stale_packaged_content(tmp_path: Path) -> None:
    source = tmp_path / "index.js"
    source.write_bytes(b"first")
    entry = tarfile.TarInfo("package/dist/index.js")
    entry.size = source.stat().st_size
    package = tmp_path / "library.tgz"
    with tarfile.open(package, "w:gz") as archive:
        archive.addfile(entry, io.BytesIO(source.read_bytes()))
    check_tar(package, {entry.name: source})
    source.write_bytes(b"other")
    with pytest.raises(ValueError, match="differs"):
        check_tar(package, {entry.name: source})


def test_stale_schema(tmp_path: Path) -> None:
    path = tmp_path / "definition.schema.json"
    path.write_text(json.dumps(Definition.model_json_schema()))
    check_schema(path)
    path.write_text("{}")
    with pytest.raises(ValueError, match="schema differs"):
        check_schema(path)


def test_unreviewed_typescript_in_extracted_project(tmp_path: Path) -> None:
    src = tmp_path / "react/src"
    src.mkdir(parents=True)
    (src / "index.ts").touch()
    approved = {"react/src/index.ts"}
    check_react_sources(tmp_path, approved)
    (src / "unrelated.ts").touch()
    with pytest.raises(ValueError, match="unrelated.ts"):
        check_react_sources(tmp_path, approved)


def test_distribution_requires_the_compiled_renderer(tmp_path: Path) -> None:
    from hatch_build import require_renderer

    with pytest.raises(RuntimeError, match="renderer"):
        require_renderer(tmp_path)
    index = tmp_path / "index.html"
    index.write_text('<script src="/assets/index.js"></script><link href="/assets/style.css">')
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "index.js").touch()
    with pytest.raises(RuntimeError, match="renderer"):
        require_renderer(tmp_path)
    (assets / "style.css").touch()
    require_renderer(tmp_path)

    (assets / "index.js").write_text('import("./editor.js")')
    with pytest.raises(RuntimeError, match="renderer"):
        require_renderer(tmp_path)
    (assets / "editor.js").write_text('const deps = ["assets/editor.css"]')
    with pytest.raises(RuntimeError, match="renderer"):
        require_renderer(tmp_path)
    (assets / "editor.css").touch()
    require_renderer(tmp_path)
