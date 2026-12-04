"""pyilevia test fixtures: recorded API payloads and a fake OGC API server.

These tests import ``pyilevia`` as a top-level package (see ``pythonpath`` in
pyproject.toml), as they will once the library is extracted.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

FIXTURES = Path(__file__).parent / "fixtures"
PARIS = ZoneInfo("Europe/Paris")


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def properties(name: str) -> list[dict[str, Any]]:
    """The feature properties of a recorded collection."""
    return [feature["properties"] for feature in load_fixture(name)["features"]]


@pytest.fixture(autouse=True)
def _loopback_sockets(request: pytest.FixtureRequest) -> None:
    """Let the fake API listen on loopback.

    Home Assistant's test plugin (pytest-homeassistant-custom-component) blocks
    sockets in every test; its ``socket_enabled`` fixture lifts that. Without the
    plugin, as once the library is extracted, there is nothing to lift.
    """
    with contextlib.suppress(pytest.FixtureLookupError):
        request.getfixturevalue("socket_enabled")


@pytest.fixture
def load() -> Callable[[str], Any]:
    return load_fixture


@pytest.fixture
def props() -> Callable[[str], list[dict[str, Any]]]:
    return properties


@pytest.fixture
def recorded_at() -> datetime:
    """When the fixtures were recorded (scripts/record_fixtures.py), in Paris time."""
    return datetime(2026, 12, 4, 14, 47, 47, tzinfo=PARIS)


@dataclass
class FakeApi:
    """Serves ``/{collection}/items`` from queued responses and records every request."""

    server: TestServer | None = None
    responses: dict[str, list[Response]] = field(default_factory=dict)
    requests: list[tuple[str, dict[str, str]]] = field(default_factory=list)

    @property
    def url(self) -> str:
        assert self.server is not None
        return str(self.server.make_url("")).rstrip("/")

    def respond(
        self,
        collection: str,
        payload: Any,
        status: int = 200,
        *,
        raw: bool = False,
        delay: float = 0,
        headers: dict[str, str] | None = None,
    ) -> None:
        """Queue a response; the last one queued for a collection is repeated.

        ``payload`` is sent as JSON, or as plain text with ``raw``; a callable
        ``payload(api, request)`` builds it per request.
        """
        self.responses.setdefault(collection, []).append(Response(payload, status, raw, delay, headers or {}))

    def queries(self, collection: str) -> list[dict[str, str]]:
        return [query for name, query in self.requests if name == collection]

    async def handle(self, request: web.Request) -> web.Response:
        collection = request.match_info["collection"]
        self.requests.append((collection, dict(request.query)))
        queued = self.responses.get(collection)
        if not queued:
            return web.json_response({"title": f"no fixture for {collection}"}, status=404)
        response = queued.pop(0) if len(queued) > 1 else queued[0]
        if response.delay:
            await asyncio.sleep(response.delay)
        payload = response.payload(self, request) if callable(response.payload) else response.payload
        if response.raw:
            return web.Response(text=payload, status=response.status, headers=response.headers)
        return web.json_response(payload, status=response.status, headers=response.headers)


@dataclass(frozen=True)
class Response:
    payload: Any
    status: int
    raw: bool
    delay: float
    headers: dict[str, str]


@pytest.fixture
async def fake_api() -> AsyncIterator[FakeApi]:
    api = FakeApi()
    app = web.Application()
    app.router.add_get("/{collection}/items", api.handle)
    api.server = TestServer(app)
    await api.server.start_server()
    try:
        yield api
    finally:
        await api.server.close()
