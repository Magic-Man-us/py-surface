"""Build a single-project release from the reviewed source list and verified packages."""

import json
import subprocess
import tarfile
import tomllib
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from pysurface import Definition

ROOT = Path(__file__).resolve().parents[1]


def verify_members(label: str, names: Iterable[str], expected: set[str]) -> None:
    """Reject extra, duplicate and missing archive members."""
    entries = list(names)
    actual = set(entries)
    if len(entries) != len(actual) or actual != expected:
        raise ValueError(
            f"Unexpected {label} contents. Added {sorted(actual - expected)}, "
            f"missing {sorted(expected - actual)}, duplicates {len(entries) - len(actual)}"
        )


def source_files() -> set[str]:
    """Keep the approved source list independent of the surrounding workspace."""
    manifest = ROOT / "scripts/release-files.txt"
    approved = set(manifest.read_text(encoding="utf-8").splitlines())
    if (ROOT / ".git").exists():
        tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode()
        verify_members("repository", tracked.rstrip("\0").split("\0"), approved)
    # Extracted releases have no Git metadata. TypeScript still compiles all of src.
    check_react_sources(ROOT, approved)
    return approved


def check_react_sources(root: Path, approved: set[str]) -> None:
    """Prevent untracked modules from becoming public TypeScript declarations."""
    sources = {
        path.relative_to(root).as_posix()
        for path in (root / "react/src").rglob("*")
        if path.is_file()
    }
    sources.discard("react/src/generated/check.js")
    verify_members("React source", sources, {n for n in approved if n.startswith("react/src/")})


def check_schema(path: Path) -> None:
    """Ensure the deployment schema describes the installed Python definition."""
    if json.loads(path.read_bytes()) != Definition.model_json_schema():
        raise ValueError("Deployment schema differs from the current definition")


def check_tar(path: Path, expected: dict[str, Path | None]) -> None:
    with tarfile.open(path) as archive:
        members = archive.getmembers()
        if not all(item.isfile() for item in members):
            raise ValueError(f"Expected only regular files in {path.name}")
        verify_members(path.name, (item.name for item in members), set(expected))
        for member in members:
            source = expected[member.name]
            if source is None:  # Generated distribution metadata
                continue
            content = archive.extractfile(member)
            if content is None or content.read() != source.read_bytes():
                raise ValueError(f"{path.name} differs from {source}")


def release() -> Path:
    """Check package boundaries before writing a versioned ZIP under dist."""
    sources = source_files()
    schema = ROOT / "dist/definition.schema.json"
    check_schema(schema)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    stem = f"py_surface-{version}"
    wheel = ROOT / "dist" / f"{stem}-py3-none-any.whl"
    sdist = ROOT / "dist" / f"{stem}.tar.gz"
    react = ROOT / "react" / f"pysurface-react-{version}.tgz"
    static = ROOT / "src/pysurface/static"
    assets = {
        file.relative_to(ROOT).as_posix()
        for pattern in ("index.html", "assets/*.js", "assets/*.css")
        for file in static.glob(pattern)
    }
    if "src/pysurface/static/index.html" not in assets:
        raise ValueError("Build the frontend before packaging")
    package = {name for name in sources if name.startswith("src/pysurface/")} | assets
    # Codex discovers these paths at repository root. A wheel keeps the same
    # files under the agent package so a host needs no checkout at runtime.
    resources = {n for n in sources if n.startswith((".agents/", ".codex/", "plugins/"))}
    members = {name.removeprefix("src/"): name for name in package}
    members.update({f"pysurface/agents/{name}": name for name in resources})
    members[f"{stem}.dist-info/licenses/LICENSE"] = "LICENSE"
    members[f"{stem}.dist-info/licenses/THIRD_PARTY_NOTICES.txt"] = "THIRD_PARTY_NOTICES.txt"
    metadata = {
        f"{stem}.dist-info/{entry}" for entry in ("METADATA", "WHEEL", "entry_points.txt", "RECORD")
    }
    with ZipFile(wheel) as archive:
        verify_members(wheel.name, archive.namelist(), set(members) | metadata)
        for member, name in members.items():
            if archive.read(member) != (ROOT / name).read_bytes():
                raise ValueError(f"Wheel differs from source at {name}")
    check_tar(
        sdist,
        {
            f"{stem}/{name}": ROOT / name
            for name in package
            | resources
            | {
                ".gitignore",
                "LICENSE",
                "README.md",
                "hatch_build.py",
                "THIRD_PARTY_NOTICES.txt",
                "pyproject.toml",
            }
        }
        | {f"{stem}/PKG-INFO": None},
    )
    library = ROOT / "react/dist"
    entries: dict[str, Path | None] = {
        f"package/dist/{p.relative_to(library).as_posix()}": p
        for pattern in ("*.js", "*.css", "**/*.d.ts")
        for p in library.glob(pattern)
    }
    for name in ("package.json", "README.md", "style.css.d.ts"):
        entries[f"package/{name}"] = ROOT / "react" / name
    entries["package/LICENSE"] = ROOT / "LICENSE"
    check_tar(react, entries)
    files = (
        sources | assets | {p.relative_to(ROOT).as_posix() for p in (wheel, sdist, react, schema)}
    )
    target = ROOT / "dist" / f"PySurface-{version}.zip"
    with TemporaryDirectory(dir=target.parent) as staging:
        tmp = Path(staging) / target.name
        with ZipFile(tmp, "w", ZIP_DEFLATED) as archive:
            for name in sorted(files):
                path = ROOT / name
                if (
                    not path.is_file()
                    or path.resolve() != path
                    or ".." in path.parts
                    or not path.is_relative_to(ROOT)
                ):
                    raise ValueError(f"Expected a regular project file at {name}")
                archive.write(path, f"pysurface/{name}")
        with ZipFile(tmp) as archive:
            verify_members(target.name, archive.namelist(), {f"pysurface/{name}" for name in files})
            if archive.testzip() is not None:
                raise ValueError("Release ZIP failed integrity check")
        tmp.replace(target)
    return target


if __name__ == "__main__":
    print(release())
