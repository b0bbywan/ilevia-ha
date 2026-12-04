"""Departures coordinator: one request per cycle for the quays of every favourite stop."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import override

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_QUAYS, DEPARTURES_INTERVAL, DOMAIN, SUBENTRY_STOP
from .pyilevia import Departure, IleviaApiError, IleviaClient, IleviaError, LineCatalog

_LOGGER = logging.getLogger(__name__)


@dataclass
class IleviaRuntimeData:
    """What the platforms share: the API client, the line catalog and the coordinator."""

    client: IleviaClient
    lines: LineCatalog
    departures: IleviaDeparturesCoordinator


type IleviaConfigEntry = ConfigEntry[IleviaRuntimeData]


def stop_subentries(entry: ConfigEntry) -> list[ConfigSubentry]:
    """The favourite stops (``ConfigEntry.get_subentries_of_type`` is newer than HA 2026.3)."""
    return [subentry for subentry in entry.subentries.values() if subentry.subentry_type == SUBENTRY_STOP]


class IleviaDeparturesCoordinator(DataUpdateCoordinator[list[Departure]]):
    """Fetches the upcoming departures at the quays of every favourite stop.

    The data is the raw list, soonest first; entities pick their line +
    destination pair and drop the departures gone since the fetch.
    """

    config_entry: IleviaConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: IleviaConfigEntry, client: IleviaClient) -> None:
        self.client = client
        self.quays = sorted({quay for stop in stop_subentries(config_entry) for quay in stop.data[CONF_QUAYS]})
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN} departures",
            # No favourite stop, nothing to poll: the entry reloads when one is added.
            update_interval=DEPARTURES_INTERVAL if self.quays else None,
        )

    @override
    async def _async_update_data(self) -> list[Departure]:
        try:
            return await self.client.get_departures(self.quays)
        except IleviaApiError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="api_error",
                translation_placeholders={"status": str(err.status), "message": err.message},
            ) from err
        except IleviaError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
