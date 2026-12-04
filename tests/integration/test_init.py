"""Entry setup, unload and reload on favourite changes."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mel_ilevia.const import DEPARTURES_INTERVAL, DOMAIN
from custom_components.mel_ilevia.pyilevia import IleviaApiError, IleviaConnectionError, Stop

from .conftest import stop_subentry


async def test_setup_and_unload(hass: HomeAssistant, setup_integration: MockConfigEntry, gare: Stop) -> None:
    entry = setup_integration
    assert entry.state is ConfigEntryState.LOADED
    coordinator = entry.runtime_data.departures
    assert coordinator.quays == sorted(gare.quay_codes)
    assert coordinator.update_interval == DEPARTURES_INTERVAL
    assert entry.runtime_data.lines.by_public_code("TRAM") is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_one_request_for_every_stop(
    hass: HomeAssistant, mock_client: AsyncMock, gare: Stop, stops: list[Stop]
) -> None:
    square = next(stop for stop in stops if stop.name == "SQUARE FLANDRES")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={},
        subentries_data=[stop_subentry(gare, [("14", "WATTIGNIES MARAIS")]), stop_subentry(square, [("9", "X")])],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    mock_client.get_departures.assert_awaited_once_with(sorted({*gare.quay_codes, *square.quay_codes}))


async def test_no_stop_no_polling(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.departures.update_interval is None
    mock_client.get_departures.assert_awaited_once_with([])  # the real client sends nothing then


async def test_api_down_at_startup_retries(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: AsyncMock
) -> None:
    mock_client.get_lines.side_effect = IleviaConnectionError("down")
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert config_entry.reason == "Cannot reach the MEL open data API: down"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (IleviaApiError(503, "Service Unavailable"), "The MEL open data API answered HTTP 503: Service Unavailable"),
        (IleviaConnectionError("down"), "Cannot reach the MEL open data API: down"),
    ],
)
async def test_departures_error_at_startup_retries(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: AsyncMock, error: Exception, reason: str
) -> None:
    mock_client.get_departures.side_effect = error
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert config_entry.reason == reason


async def test_new_stop_reloads_the_entry(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: AsyncMock, stops: list[Stop]
) -> None:
    square = next(stop for stop in stops if stop.name == "SQUARE FLANDRES")
    data = stop_subentry(square, [("9", "X")])
    hass.config_entries.async_add_subentry(setup_integration, ConfigSubentry(**data))
    await hass.async_block_till_done()
    assert setup_integration.state is ConfigEntryState.LOADED
    assert set(square.quay_codes) <= set(setup_integration.runtime_data.departures.quays)
