"""Run a local dashboard with sample counts, or edit it with python trails.py --edit."""

import argparse
from pathlib import Path

import uvicorn
from fastapi import Request

import pysurface as ps


class Trail(ps.Contract):
    id: str
    hikers: int
    cyclists: int


async def counts(request: Request) -> list[Trail]:
    """Replace the sample rows with a query to your own data source."""
    return [
        Trail(id="Ridge", hikers=184, cyclists=36),
        Trail(id="Creek", hikers=295, cyclists=87),
        Trail(id="Meadow", hikers=138, cyclists=54),
        Trail(id="Grove", hikers=327, cyclists=112),
        Trail(id="Summit", hikers=248, cyclists=29),
        Trail(id="Lake", hikers=396, cyclists=68),
    ]


service = ps.Service(sources=(ps.source(Trail, counts),))


def dashboard() -> ps.Definition:
    metrics = ps.Layout(
        variant="grid",
        columns=3,
        children=(
            ps.Metric(model=Trail, title="Trails monitored"),
            ps.Metric(
                model=Trail, title="Hikers", aggregate="sum", field="hikers", tone="positive"
            ),
            ps.Metric(
                model=Trail, title="Cyclists", aggregate="sum", field="cyclists", tone="info"
            ),
        ),
    )
    charts = ps.Layout(
        variant="grid",
        children=(
            ps.Chart(model=Trail, title="Hikers by trail", variant="bar", x="id", y="hikers"),
            ps.Chart(model=Trail, title="Cyclists by trail", variant="pie", x="id", y="cyclists"),
        ),
    )
    overview = ps.Page(
        title="Weekend traffic",
        description="Saturday and Sunday counts from six trailheads",
        layout=ps.Layout(variant="stack", children=(metrics, charts)),
    )
    details = ps.Page(title="Trail counts", layout=ps.Table(model=Trail, filters=()))
    return ps.Definition(
        title="Trail watch",
        theme_switch=True,
        defaults=ps.Defaults(accent="violet"),
        navigation=(ps.Route(path="/", page=overview), ps.Route(path="/counts", page=details)),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edit", action="store_true", help="Open the visual builder")
    args = parser.parse_args()
    path = Path("trails.json")
    if not path.exists():
        with path.open("x", encoding="utf-8") as output:
            output.write(dashboard().model_dump_json(indent=2, exclude_none=True))
    app = ps.builder_app(path, service=service) if args.edit else ps.web_app(service, path)
    uvicorn.run(app, host="127.0.0.1", port=8765)
