"""Exercise the same ASGI host through HTTP and the optional MCP transport."""

import json
from datetime import date
from typing import Any, Self
from unittest import IsolatedAsyncioTestCase
from uuid import UUID

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from pydantic import ConfigDict, ValidationInfo, model_validator

import pysurface


class TestHost(IsolatedAsyncioTestCase):
    async def test_strict_command_uses_json_validation_once(self) -> None:
        modes: list[str] = []

        class Schedule(pysurface.Contract):
            model_config = ConfigDict(strict=True)
            day: date
            people: tuple[UUID, ...]
            count: int

            @model_validator(mode="after")
            def record_mode(self, info: ValidationInfo) -> Self:
                modes.append(info.mode)
                return self

        received: list[Schedule] = []

        async def allow(request: Request, keys: tuple[str, ...]) -> bool:
            return True

        async def schedule(
            request: Request, keys: tuple[str, ...], values: Schedule
        ) -> pysurface.Result:
            received.append(values)
            return pysurface.Result()

        operation = pysurface.operation("schedule", Schedule, schedule, authorize=allow)
        app = pysurface.create_api(
            pysurface.Service(operations=(operation,)), pysurface.Definition.empty("Home")
        )
        path = "/api/pysurface/actions/schedule"
        schema = app.openapi()
        body = schema["paths"][path]["post"]["requestBody"]
        ref = body["content"]["application/json"]["schema"]["$ref"]
        command = schema["components"]["schemas"][ref.rsplit("/", 1)[-1]]
        assert command["properties"]["values"]["$ref"].endswith("/Schedule")

        person = UUID(int=1)
        valid = {"day": "2026-01-02", "people": [str(person)], "count": 1}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.post(path, json={"values": valid})).status_code == 200
            invalid = {**valid, "day": "tomorrow", "people": ["bad"], "count": "1"}
            response = await client.post(path, json={"values": invalid})
            assert response.status_code == 422
            assert [item["loc"] for item in response.json()["detail"]] == [
                ["body", "values", "day"],
                ["body", "values", "people", 0],
                ["body", "values", "count"],
            ]
            assert (await client.post(path, json=[])).status_code == 422
            text = await client.post(path, content="{}", headers={"content-type": "text/plain"})
            assert text.status_code == 422
        assert modes == ["json"]
        (values,) = received
        assert values.day == date(2026, 1, 2) and values.people == (person,)

    async def test_observation(self) -> None:
        events: list[pysurface.RequestEvent] = []

        def observe(event: pysurface.RequestEvent) -> None:
            events.append(event)
            raise RuntimeError("unavailable observer")

        app = pysurface.create_api(
            pysurface.Service(), pysurface.Definition.empty("Home"), observe=observe
        )

        @app.get("/sample/{key}")
        async def sample(request: Request, key: str) -> str:
            if key == "error":
                raise RuntimeError("failed")
            return str(request.state.pysurface_request_id)

        async with (
            app.router.lifespan_context(app),
            AsyncClient(
                transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
            ) as client,
        ):
            ok = await client.get("/sample/personal?field=value")
            assert ok.status_code == 200 and ok.json() == ok.headers["x-request-id"]
            assert (await client.get("/sample/error")).status_code == 500
            assert (await client.get("/mcp/")).status_code == 404
        first, second, other = events
        assert first.route == "/sample/{key}" and first.completed
        assert not second.completed and second.status == 500
        assert other.route == "<other>"

    async def test_design_transport(self) -> None:
        pytest.importorskip("fastmcp")
        events: list[pysurface.RequestEvent] = []
        app = pysurface.create_api(
            pysurface.Service(),
            pysurface.Definition.empty("Home"),
            mcp=True,
            observe=events.append,
        )
        async with (
            app.router.lifespan_context(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
        ):

            async def call(method: str, **params: object) -> dict[str, Any]:
                reply = await client.post(
                    "/mcp/",
                    headers={"Accept": "application/json, text/event-stream"},
                    json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                )
                assert reply.status_code == 200, reply.text[:300]
                message = next(
                    line[6:] for line in reply.text.splitlines() if line.startswith("data: ")
                )
                result: dict[str, Any] = json.loads(message)["result"]
                assert not result.get("isError"), str(result)[:500]
                return result

            names = {tool["name"] for tool in (await call("tools/list"))["tools"]}
            assert names == {"describe_pysurface", "validate_pysurface"}
            original = (await call("tools/call", name="describe_pysurface", arguments={}))[
                "structuredContent"
            ]
            assert original == (await client.get("/api/pysurface")).json()
            original["app"]["title"] = "Candidate"
            preview = await call("tools/call", name="validate_pysurface", arguments=original["app"])
            assert preview["structuredContent"]["app"]["title"] == "Candidate"
            assert (await client.get("/api/pysurface")).json()["app"]["title"] == "Home"
            assert any(event.route.endswith("/validate") for event in events)
