"""Keep the Python distribution usable from a clean checkout or a source archive."""

from pathlib import Path
from re import findall

from hatchling.builders.config import BuilderConfig
from hatchling.builders.hooks.plugin.interface import BuildHookInterface


def require_renderer(bundle: Path) -> None:
    """Reject absent or partial Vite output before creating a release artifact."""
    index = bundle / "index.html"
    assets = (
        findall(r'(?:src|href)="/(assets/[^"]+)"', index.read_text(encoding="utf-8"))
        if index.is_file()
        else []
    )
    if not any(asset.endswith(".js") for asset in assets) or not all(
        (bundle / asset).is_file() for asset in assets
    ):
        raise RuntimeError(
            "Build the PySurface renderer first. Run npm --prefix react ci "
            "and npm --prefix react run build, then retry the Python build."
        )


class RendererHook(BuildHookInterface[BuilderConfig]):
    """Editable development installs precede code generation and the React build."""

    def initialize(self, version: str, build_data: dict[str, object]) -> None:
        if version != "editable":
            require_renderer(Path(self.root) / "src/pysurface/static")
