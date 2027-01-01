"""File boundary, concurrent editors, deployment mode and CLI validation."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from pysurface import (
    Board,
    Defaults,
    Definition,
    Layout,
    Page,
    Route,
    Service,
    Table,
    Text,
    Theme,
    Tile,
    builder_app,
    initial_state,
    web_app,
)
from pysurface.authoring import EDITOR, LAYOUT
from pysurface.cli import load_service, main
from pysurface.project import Project


class BuilderTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bundle = Path(folder.name)
        (self.bundle / "index.html").touch()
        self.path = self.bundle / "config" / "site.json"
        self.client = AsyncClient(
            transport=ASGITransport(app=builder_app(self.path, directory=self.bundle)),
            base_url="http://test",
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_save_reload_and_serve(self) -> None:
        opening = (await self.client.get(EDITOR)).json()
        assert opening["manifest"]["app"] == Definition.empty("site").model_dump(mode="json")
        assert (await self.client.get("/builder")).is_success
        app = Definition.empty("Changed")
        headers = {"If-Match": opening["revision"]}
        body = app.model_dump(mode="json")
        replies = await asyncio.gather(
            *(self.client.put(EDITOR, headers=headers, json=body) for _ in range(2))
        )
        assert sorted(reply.status_code for reply in replies) == [200, 409]
        saved = self.path.read_bytes()
        assert Definition.model_validate_json(saved) == app
        assert (await self.client.get("/api/pysurface")).json()["app"] == body
        assert (await self.client.put(EDITOR, json=body)).status_code == 422
        runtime = web_app(Service(), self.path, directory=self.bundle)
        async with AsyncClient(transport=ASGITransport(app=runtime), base_url="http://test") as run:
            assert (await run.get(EDITOR)).status_code == 404
            assert (await run.get("/builder")).status_code == 404
            assert (await run.get("/api/pysurface")).json()["app"] == body
        self.assertEqual(self.path.read_bytes(), saved)
        assert Project(self.path, Service()).initialize().manifest.app == app

    async def test_transfer_uses_layout_validation_and_leaves_disk_unchanged(self) -> None:
        original = self.path.read_bytes()
        board = Board(
            name="board",
            widgets=(
                Tile(key="left", title="Left", content=Text(value=""), locked=True),
                Tile(key="right", title="Right", content=Text(value="")),
            ),
        )
        page = Page(title="Edit", layout=Layout(variant="stack", children=(board,)))
        app = Definition(title="Site", navigation=(Route(path="/", page=page),))
        state = initial_state(board).model_dump(mode="json")
        body = {"definition": app.model_dump(mode="json"), "state": state}
        state["layout"][1]["span"] = 7
        response = await self.client.post(EDITOR + LAYOUT, json=body)
        assert response.is_success
        layout = response.json()["app"]["navigation"][0]["page"]["layout"]
        assert layout["children"][0]["widgets"][1]["span"] == 7
        state["layout"][0]["span"] = 7
        assert (await self.client.post(EDITOR + LAYOUT, json=body)).status_code == 422
        state["name"] = "unknown"
        assert (await self.client.post(EDITOR + LAYOUT, json=body)).status_code == 422
        assert self.path.read_bytes() == original

    async def test_reject_without_replacing(self) -> None:
        before = self.path.read_bytes()
        headers = {"If-Match": (await self.client.get(EDITOR)).json()["revision"]}
        missing = Definition(
            title="Other",
            navigation=(Route(path="/", page=Page(title="Page", layout=Table(model="Missing"))),),
        )
        for bad in (missing.model_dump(mode="json"), {"title": "incomplete"}, {"version": 999}):
            assert (await self.client.put(EDITOR, headers=headers, json=bad)).status_code == 422
        assert (
            await self.client.post(EDITOR + "/query/Unknown", json={"query": {}})
        ).status_code == 404
        assert self.path.read_bytes() == before
        with patch("pysurface.project.os.replace", side_effect=OSError):
            reply = await self.client.put(
                EDITOR, headers=headers, json=Definition.empty("Other").model_dump(mode="json")
            )
            assert reply.status_code == 503
        assert self.path.read_bytes() == before
        self.path.write_text("{")
        for endpoint in (EDITOR, "/api/pysurface"):
            assert (await self.client.get(endpoint)).status_code == 409
        query = await self.client.post("/api/pysurface/boards/desk/query", json={"query": {}})
        assert query.status_code == 409
        assert (
            await self.client.put(
                EDITOR, headers=headers, json=Definition.empty("Other").model_dump(mode="json")
            )
        ).status_code == 409
        with pytest.raises(ValidationError):
            Project(self.path, Service()).initialize()
        assert self.path.read_text() == "{"


def test_unchecked_model_copy_cannot_replace_a_valid_file(tmp_path: Path) -> None:
    project = Project(tmp_path / "app.json", Service())
    original = project.initialize()
    invalid = original.manifest.app.model_copy(update={"navigation": ()})
    with pytest.raises(ValidationError):
        project.service.compile(invalid)
    with pytest.raises(ValidationError):
        project.save(invalid, original.revision)
    assert project.read() == original


def test_defaults_round_trip(tmp_path: Path) -> None:
    project = Project(tmp_path / "app.json", Service())
    base = project.initialize()
    app = Definition(
        title="A",
        defaults=Defaults(text_size="lg", theme=Theme.DARK),
        navigation=(
            Route(
                path="/",
                page=Page(
                    title="P",
                    title_size="xl",
                    layout=Layout(
                        variant="stack", children=(Text(value="A"), Text(value="B", text_size="xs"))
                    ),
                ),
            ),
        ),
    )
    project.save(app, base.revision)
    saved = project.read().manifest.app
    page = saved.navigation[0].page
    assert isinstance(page.layout, Layout)
    first, second = page.layout.children
    assert first.text_size is None and "text_size" not in first.model_fields_set
    changed = Defaults(text_size="2xl", theme=Theme.LIGHT).resolve(page).resolve(page.layout)
    assert changed.resolve(first).text_size == "2xl"
    assert changed.resolve(second).text_size == "xs"
    assert changed.resolve(second).theme == Theme.LIGHT
    with pytest.raises(ValidationError):
        Layout(variant="grid")


def test_command_line(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    Project(path, Service()).initialize()
    assert load_service(None) == Service()
    with pytest.raises(ValueError):
        load_service("invalid")
    with pytest.raises(TypeError):
        load_service("pysurface:Definition")
    for mode in ("builder", "serve", "check"):
        with (
            patch("sys.argv", ["pysurface", mode, str(path)]),
            patch("pysurface.cli.uvicorn.run") as run,
            patch("pysurface.cli.web_app"),
            patch("pysurface.cli.builder_app"),
        ):
            main()
            assert run.call_count == (0 if mode == "check" else 1)
    with patch("sys.argv", ["pysurface", "check", "fail"]), pytest.raises(SystemExit):
        main()


@pytest.mark.parametrize("port", ["0", "-1", "65536"])
def test_invalid_port_cannot_create_a_project(tmp_path: Path, port: str) -> None:
    path = tmp_path / "untouched.json"
    with (
        patch("sys.argv", ["pysurface", "builder", str(path), "--port", port]),
        pytest.raises(SystemExit) as error,
    ):
        main()
    assert error.value.code == 2
    assert not path.exists()


def test_check_rejects_unused_mcp_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with patch("sys.argv", ["pysurface", "check", "site.json", "--mcp"]), pytest.raises(SystemExit):
        main()
    assert "--mcp requires builder or serve mode" in capsys.readouterr().err
