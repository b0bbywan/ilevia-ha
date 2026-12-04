"""The ilévia (MEL) integration: next departures and traffic messages at favourite stops and lines."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .coordinator import (
    IleviaConfigEntry,
    IleviaDeparturesCoordinator,
    IleviaDisruptionsCoordinator,
    IleviaRuntimeData,
)
from .pyilevia import IleviaClient, IleviaError

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: IleviaConfigEntry) -> bool:
    """Load the line catalog, fetch the first departures and messages, set up the platforms."""
    client = IleviaClient(async_get_clientsession(hass))
    try:
        lines = await client.get_lines()
    except IleviaError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"error": str(err)},
        ) from err

    departures = IleviaDeparturesCoordinator(hass, entry, client)
    await departures.async_config_entry_first_refresh()
    disruptions = IleviaDisruptionsCoordinator(hass, entry, client)
    await disruptions.async_config_entry_first_refresh()

    entry.runtime_data = IleviaRuntimeData(client=client, lines=lines, departures=departures, disruptions=disruptions)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Favourites are subentries: adding, changing or removing one reloads the entry,
    # which recomputes what to poll.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: IleviaConfigEntry) -> bool:
    """Unload the platforms."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: IleviaConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
