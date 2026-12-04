"""Next and following departure sensors of the followed pairs."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mel_ilevia.const import CONF_DESTINATION, CONF_FOLLOWED, CONF_LINE, DOMAIN
from custom_components.mel_ilevia.pyilevia import IleviaConnectionError

PARIS = ZoneInfo("Europe/Paris")


def _paris(hour: int, minute: int, second: int) -> str:
    return datetime(2026, 12, 4, hour, minute, second, tzinfo=PARIS).astimezone(ZoneInfo("UTC")).isoformat()


def _entity_id(hass: HomeAssistant, entry: MockConfigEntry, line: str, key: str, rank: str) -> str:
    subentry_id = next(iter(entry.subentries))
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{subentry_id}_{line}_{key}_{rank}")
    assert entity_id is not None
    return entity_id


async def _enable(hass: HomeAssistant, entry: MockConfigEntry, entity_id: str) -> None:
    er.async_get(hass).async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


async def test_next_departure(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    entity_id = _entity_id(hass, setup_integration, "14", "wattignies_marais", "next")
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == _paris(14, 56, 1)
    assert state.attributes["device_class"] == "timestamp"
    assert state.attributes["line"] == "14"
    assert state.attributes["destination"] == "WATTIGNIES MARAIS"
    assert state.attributes["line_color"] == "#005321"
    assert state.attributes["quay"] == "LIG114"
    assert state.attributes["upcoming"] == [_paris(14, 56, 1)]
    assert state.name == "GARE LILLE FLANDRES 14 → WATTIGNIES MARAIS"


async def test_typed_destination_matches_the_feed(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    # Followed as "Tourcoing Centre", announced as "TOURCOING CENTRE".
    state = hass.states.get(_entity_id(hass, setup_integration, "tram", "tourcoing_centre", "next"))
    assert state is not None
    assert state.state == _paris(14, 49, 0)
    assert len(state.attributes["upcoming"]) == 3


async def test_icon_follows_the_mode(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    registry = er.async_get(hass)
    tram = registry.async_get(_entity_id(hass, setup_integration, "tram", "tourcoing_centre", "next"))
    bus = registry.async_get(_entity_id(hass, setup_integration, "14", "wattignies_marais", "next"))
    assert tram is not None and tram.translation_key == "next_departure_tram"
    assert bus is not None and bus.translation_key == "next_departure_bus"


async def test_following_departure_is_disabled_by_default(
    hass: HomeAssistant, setup_integration: MockConfigEntry
) -> None:
    entity_id = _entity_id(hass, setup_integration, "tram", "tourcoing_centre", "following")
    entry = er.async_get(hass).async_get(entity_id)
    assert entry is not None and entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(entity_id) is None

    await _enable(hass, setup_integration, entity_id)
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == _paris(14, 59, 32)
    assert "upcoming" not in state.attributes


async def test_no_departure_is_unknown(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    entity_id = _entity_id(hass, setup_integration, "14", "wattignies_marais", "following")
    await _enable(hass, setup_integration, entity_id)
    state = hass.states.get(entity_id)
    assert state is not None and state.state == STATE_UNKNOWN


async def test_gone_departure_without_a_new_fetch(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: AsyncMock, frozen_time: Any
) -> None:
    tram = _entity_id(hass, setup_integration, "tram", "tourcoing_centre", "next")
    bus = _entity_id(hass, setup_integration, "14", "wattignies_marais", "next")

    # Polls run at 14:47:47 (setup), 14:48:47, 14:49:47. After the 14:48:47 one the
    # tram still leaves at 14:49:00...
    frozen_time.move_to(datetime(2026, 12, 4, 14, 48, 50, tzinfo=PARIS))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(tram).state == _paris(14, 49, 0)  # type: ignore[union-attr]
    fetches = mock_client.get_departures.await_count

    # ...and once it has left, the sensor moves on without waiting for the next poll.
    frozen_time.move_to(datetime(2026, 12, 4, 14, 49, 1, tzinfo=PARIS))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert mock_client.get_departures.await_count == fetches
    assert hass.states.get(tram).state == _paris(14, 59, 32)  # type: ignore[union-attr]
    assert hass.states.get(bus).state == _paris(14, 56, 1)  # type: ignore[union-attr]


async def test_api_down_makes_sensors_unavailable(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: AsyncMock, frozen_time: Any
) -> None:
    entity_id = _entity_id(hass, setup_integration, "14", "wattignies_marais", "next")
    mock_client.get_departures.side_effect = IleviaConnectionError("down")
    frozen_time.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE  # type: ignore[union-attr]


async def test_unfollowed_pair_is_removed(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    registry = er.async_get(hass)
    tram = _entity_id(hass, setup_integration, "tram", "tourcoing_centre", "next")
    bus = _entity_id(hass, setup_integration, "14", "wattignies_marais", "next")
    subentry = next(iter(setup_integration.subentries.values()))

    followed = [{CONF_LINE: "14", CONF_DESTINATION: "WATTIGNIES MARAIS"}]
    hass.config_entries.async_update_subentry(
        setup_integration, subentry, data={**subentry.data, CONF_FOLLOWED: followed}
    )
    await hass.async_block_till_done()

    assert registry.async_get(tram) is None
    assert registry.async_get(bus) is not None
    assert hass.states.get(bus).state == _paris(14, 56, 1)  # type: ignore[union-attr]
