"""Coordinators: one request per cycle for each source, whatever the number of favourites."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import override

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_QUAYS,
    CONF_STOP_CODE,
    DEPARTURES_INTERVAL,
    DISRUPTIONS_INTERVAL,
    DOMAIN,
    SUBENTRY_LINE,
    SUBENTRY_STOP,
)
from .pyilevia import (
    CancelledDeparture,
    Departure,
    Disruption,
    IleviaApiError,
    IleviaClient,
    IleviaError,
    LineCatalog,
    Stop,
    StopDisruption,
    cancelled_from,
    distinct,
    for_stop,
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
    """The traffic messages published now, those closing each favourite stop, and the
    departures they cancel from it."""

    # Whole network, one per line and text, newest first (a dozen messages).
    messages: list[Disruption] = field(default_factory=list)
    # By stop subentry id.
    closures: dict[str, list[StopDisruption]] = field(default_factory=dict)
    cancellations: dict[str, list[CancelledDeparture]] = field(default_factory=dict)


class IleviaDisruptionsCoordinator(DataUpdateCoordinator[IleviaDisruptions]):
    """Fetches the traffic messages, finds the favourite stops they close and the
    departures they cancel from them.

    Finding a closed stop in a message needs the stop (its quays and lines,
    fetched once) and the names of the other stops on the lines of the
    messages, so that "GARE" is not found in "Gare Lille Flandres": those are
    fetched again only when the set of lines with messages changes.
    """

    config_entry: IleviaConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: IleviaConfigEntry, client: IleviaClient) -> None:
        self.client = client
        self._stop_codes = {
            subentry.subentry_id: subentry.data[CONF_STOP_CODE] for subentry in stop_subentries(config_entry)
        }
        self.active = bool(self._stop_codes or line_subentries(config_entry))
        self._stops: dict[str, Stop] | None = None
        self._known_lines: frozenset[str] = frozenset()
        self._known_names: tuple[str, ...] = ()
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
            messages = distinct(await self.client.get_disruptions())
            closures = await self._closures(messages)
        except IleviaError as err:
            raise _update_failed(err) from err
        stops = self._stops or {}
        cancellations = {
            subentry_id: cancelled_from(messages, stops[code])
            for subentry_id, code in self._stop_codes.items()
            if code in stops
        }
        return IleviaDisruptions(messages=messages, closures=closures, cancellations=cancellations)

    async def _closures(self, messages: list[Disruption]) -> dict[str, list[StopDisruption]]:
        stops = await self._favourite_stops()
        serving = {code for stop in stops.values() for code in stop.line_codes}
        lines = frozenset(message.line_code for message in messages if message.line_code in serving)
        if lines != self._known_lines:
            self._known_names = tuple(stop.name for stop in await self.client.get_stops_on_lines(lines))
            self._known_lines = lines
        return {
            subentry_id: for_stop(messages, stops[code], known_names=self._known_names)
            for subentry_id, code in self._stop_codes.items()
            if code in stops
        }

    async def _favourite_stops(self) -> dict[str, Stop]:
        if self._stops is None:
            codes = sorted(set(self._stop_codes.values()))
            found = await asyncio.gather(*(self.client.get_stop(code) for code in codes))
            # A stop gone from the referential keeps its departures but cannot be matched.
            self._stops = {stop.code: stop for stop in found if stop is not None}
        return self._stops
