"""Home Assistant side fixtures: a client mock serving the recorded API payloads.

The library is imported as ``custom_components.mel_ilevia.pyilevia``, the module the
integration uses: importing it as top-level ``pyilevia`` would make a second copy
whose classes and exceptions the integration does not recognise.
"""

from __future__ import annotations

import json
from collections.abc import Generator, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mel_ilevia.const import (
    CONF_DESTINATION,
    CONF_FOLLOWED,
    CONF_LINE,
    CONF_LINE_CODE,
    CONF_LINES,
    CONF_QUAYS,
    CONF_STOP_CODE,
    DOMAIN,
    SUBENTRY_LINE,
    SUBENTRY_STOP,
)
from custom_components.mel_ilevia.pyilevia import (
    Departure,
    Disruption,
    IleviaClient,
    Line,
    LineCatalog,
    Quay,
    Stop,
    upcoming,
)

FIXTURES = Path(__file__).parents[1] / "pyilevia" / "fixtures"
# When the fixtures were recorded (scripts/record_fixtures.py).
RECORDED_AT = datetime(2026, 12, 4, 14, 47, 47, tzinfo=ZoneInfo("Europe/Paris"))
GARE_LILLE_FLANDRES = "920"


def _properties(name: str) -> list[dict[str, Any]]:
    return [feature["properties"] for feature in json.loads((FIXTURES / name).read_text(encoding="utf-8"))["features"]]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/mel_ilevia in every test."""


@pytest.fixture(autouse=True)
def frozen_time(freezer: Any) -> Any:
    """The clock of the recorded payloads."""
    freezer.move_to(RECORDED_AT)
    return freezer


@pytest.fixture
def catalog() -> LineCatalog:
    return LineCatalog(Line.from_dict(row) for row in _properties("lines.json"))


@pytest.fixture
def stops() -> list[Stop]:
    """Commercial stops named like "flandres": Gare Lille Flandres (920) and three others."""
    return Stop.group(Quay.from_dict(row) for row in _properties("stops_flandres.json"))


@pytest.fixture
def gare(stops: list[Stop]) -> Stop:
    return next(stop for stop in stops if stop.code == GARE_LILLE_FLANDRES)


@pytest.fixture
def departures() -> list[Departure]:
    """Every recorded departure at Gare Lille Flandres, gone ones included."""
    return [d for d in map(Departure.from_dict, _properties("departures_gare_lille_flandres.json")) if d]


@pytest.fixture
def disruptions() -> list[Disruption]:
    """Every recorded traffic message, expired ones included."""
    return [Disruption.from_dict(row) for row in _properties("disruptions.json")]


@pytest.fixture
def mock_client(
    catalog: LineCatalog, departures: list[Departure], stops: list[Stop], disruptions: list[Disruption]
) -> Generator[AsyncMock]:
    """An IleviaClient answering like the live API did when the fixtures were recorded.

    ``disruptions`` is served live: tests may change the list.
    """
    client = AsyncMock(spec=IleviaClient)
    client.get_lines.return_value = catalog
    client.search_stops.return_value = stops

    async def get_stop(code: str) -> Stop | None:
        return next((stop for stop in stops if stop.code == code), None)

    async def get_stops_on_lines(line_codes: Iterable[str]) -> list[Stop]:
        wanted = set(line_codes)
        return [stop for stop in stops if wanted & set(stop.line_codes)]

    async def get_disruptions(*, now: datetime | None = None, include_expired: bool = False) -> list[Disruption]:
        reference = now or dt_util.utcnow()
        return [d for d in disruptions if include_expired or not d.is_expired(reference)]

    client.get_stop.side_effect = get_stop
    client.get_stops_on_lines.side_effect = get_stops_on_lines
    client.get_disruptions.side_effect = get_disruptions

    async def get_departures(quays: Iterable[str], *, now: datetime | None = None) -> list[Departure]:
        wanted = set(quays)
        return upcoming((d for d in departures if d.quay in wanted), now or dt_util.utcnow())

    client.get_departures.side_effect = get_departures
    with (
        patch("custom_components.mel_ilevia.IleviaClient", return_value=client),
        patch("custom_components.mel_ilevia.config_flow.IleviaClient", return_value=client),
    ):
        yield client


def stop_subentry(stop: Stop, followed: list[tuple[str, str]]) -> ConfigSubentryData:
    """A favourite stop subentry following ``(line, destination)`` pairs."""
    return ConfigSubentryData(
        data={
            CONF_STOP_CODE: stop.code,
            CONF_QUAYS: list(stop.quay_codes),
            CONF_LINES: list(stop.public_line_codes),
            CONF_FOLLOWED: [{CONF_LINE: line, CONF_DESTINATION: destination} for line, destination in followed],
        },
        subentry_type=SUBENTRY_STOP,
        title=stop.name,
        unique_id=stop.code,
    )


def line_subentry(catalog: LineCatalog, code: str) -> ConfigSubentryData:
    """A favourite line subentry, by internal code."""
    line = catalog.get(code)
    assert line is not None
    return ConfigSubentryData(
        data={CONF_LINE_CODE: code},
        subentry_type=SUBENTRY_LINE,
        title=f"ilévia {line.public_code}",
        unique_id=code,
    )


# 14 → Wattignies Marais leaves once (14:56:01); the tram to Tourcoing three times
# (14:49:00, 14:59:32, 15:07:02). The destination is typed differently on purpose.
FOLLOWED = [("14", "WATTIGNIES MARAIS"), ("TRAM", "Tourcoing Centre")]


@pytest.fixture
def config_entry(gare: Stop) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="ilévia",
        data={},
        subentries_data=[stop_subentry(gare, FOLLOWED)],
    )


@pytest.fixture
async def setup_integration(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: AsyncMock
) -> MockConfigEntry:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry
