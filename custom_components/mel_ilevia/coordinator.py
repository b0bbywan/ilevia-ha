"""Coordinators: one request per cycle for each source, whatever the number of favourites."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import override

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_QUAYS,
    DEPARTURES_INTERVAL,
    DISRUPTIONS_INTERVAL,
    DOMAIN,
    SUBENTRY_LINE,
    SUBENTRY_STOP,
)
from .pyilevia import (
    Departure,
    Disruption,
    IleviaApiError,
    IleviaClient,
    IleviaError,
    LineCatalog,
    distinct,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class IleviaRuntimeData:
    """What the platforms share: the API client, the line catalog and the coordinators."""

    client: IleviaClient
    lines: LineCatalog
    departures: IleviaDeparturesCoordinator
    disruptions: IleviaDisruptionsCoordinator


type IleviaConfigEntry = ConfigEntry[IleviaRuntimeData]


# ``ConfigEntry.get_subentries_of_type`` is newer than HA 2026.3.
def stop_subentries(entry: ConfigEntry) -> list[ConfigSubentry]:
    """The favourite stops."""
    return [subentry for subentry in entry.subentries.values() if subentry.subentry_type == SUBENTRY_STOP]


def line_subentries(entry: ConfigEntry) -> list[ConfigSubentry]:
    """The favourite lines."""
    return [subentry for subentry in entry.subentries.values() if subentry.subentry_type == SUBENTRY_LINE]


def _update_failed(err: IleviaError) -> UpdateFailed:
    if isinstance(err, IleviaApiError):
        return UpdateFailed(
            translation_domain=DOMAIN,
            translation_key="api_error",
            translation_placeholders={"status": str(err.status), "message": err.message},
        )
    return UpdateFailed(
        translation_domain=DOMAIN,
        translation_key="cannot_connect",
        translation_placeholders={"error": str(err)},
    )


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
        except IleviaError as err:
            raise _update_failed(err) from err


@dataclass(frozen=True)
class IleviaDisruptions:
    """The traffic messages published now."""

    # Whole network, one per line and text, newest first (a dozen messages).
    messages: list[Disruption] = field(default_factory=list)


class IleviaDisruptionsCoordinator(DataUpdateCoordinator[IleviaDisruptions]):
    """Fetches the traffic messages of the whole network (a dozen), for the favourite lines."""

    config_entry: IleviaConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: IleviaConfigEntry, client: IleviaClient) -> None:
        self.client = client
        self.active = bool(line_subentries(config_entry))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN} disruptions",
            # No favourite, nothing to poll: the entry reloads when one is added.
            update_interval=DISRUPTIONS_INTERVAL if self.active else None,
        )

    @override
    async def _async_update_data(self) -> IleviaDisruptions:
        if not self.active:
            return IleviaDisruptions()
        try:
            return IleviaDisruptions(messages=distinct(await self.client.get_disruptions()))
        except IleviaError as err:
            raise _update_failed(err) from err
