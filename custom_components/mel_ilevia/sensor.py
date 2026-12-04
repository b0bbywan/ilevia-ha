"""Next-departure sensors: one per followed line + destination pair of a favourite stop."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, override

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import Platform
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from .const import (
    CONF_DESTINATION,
    CONF_FOLLOWED,
    CONF_LINE,
    CONF_QUAYS,
    UPCOMING_IN_ATTRIBUTES,
)
from .coordinator import IleviaConfigEntry, IleviaDeparturesCoordinator, stop_subentries
from .entity import IleviaStopEntity
from .pyilevia import Departure, LineCatalog, TransportMode, destination_key, upcoming

# Everything goes through the coordinator.
PARALLEL_UPDATES = 0

# Re-render this long after a departure time, once it has surely gone.
_GONE_AFTER = timedelta(seconds=1)


@dataclass(frozen=True, kw_only=True)
class IleviaDepartureDescription(SensorEntityDescription):
    """Which upcoming departure of the pair the sensor shows."""

    rank: int


# Translation keys per mode give the icon (icons.json); names are the same.
_MODES = {TransportMode.BUS: "bus", TransportMode.TRAM: "tram"}


def _descriptions(mode: TransportMode) -> tuple[IleviaDepartureDescription, ...]:
    suffix = f"_{_MODES[mode]}" if mode in _MODES else ""
    return (
        IleviaDepartureDescription(
            key="next",
            translation_key=f"next_departure{suffix}",
            device_class=SensorDeviceClass.TIMESTAMP,
            rank=0,
        ),
        IleviaDepartureDescription(
            key="following",
            translation_key=f"following_departure{suffix}",
            device_class=SensorDeviceClass.TIMESTAMP,
            entity_registry_enabled_default=False,
            rank=1,
        ),
    )


@dataclass(frozen=True)
class FollowedPair:
    """A line + destination pair followed at a stop."""

    line: str  # public code, as departures carry it
    destination: str  # as shown
    quays: frozenset[str]

    @property
    def key(self) -> str:
        return destination_key(self.destination)

    def unique_id(self, subentry_id: str, description: IleviaDepartureDescription) -> str:
        return f"{subentry_id}_{slugify(self.line)}_{slugify(self.key)}_{description.key}"

    def departures(self, departures: list[Departure], now: datetime) -> list[Departure]:
        """This pair's departures not gone at ``now``, soonest first."""
        return upcoming(
            (d for d in departures if d.quay in self.quays and d.line == self.line and d.destination_key == self.key),
            now,
        )


def followed_pairs(subentry: ConfigSubentry) -> list[FollowedPair]:
    quays = frozenset(subentry.data[CONF_QUAYS])
    return [
        FollowedPair(line=pair[CONF_LINE], destination=pair[CONF_DESTINATION], quays=quays)
        for pair in subentry.data[CONF_FOLLOWED]
    ]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IleviaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One next and one following departure sensor per followed pair."""
    runtime = entry.runtime_data
    expected: set[str] = set()
    for subentry in stop_subentries(entry):
        sensors = [
            IleviaDepartureSensor(runtime.departures, subentry, pair, description, runtime.lines)
            for pair in followed_pairs(subentry)
            for description in _descriptions(_mode(runtime.lines, pair.line))
        ]
        expected.update(sensor.unique_id for sensor in sensors if sensor.unique_id)
        async_add_entities(sensors, config_subentry_id=subentry.subentry_id)
    _remove_unfollowed(hass, entry, expected)


def _mode(lines: LineCatalog, public_code: str) -> TransportMode:
    line = lines.by_public_code(public_code)
    return line.mode if line else TransportMode.UNKNOWN


@callback
def _remove_unfollowed(hass: HomeAssistant, entry: IleviaConfigEntry, expected: set[str]) -> None:
    """Drop the sensors of pairs no longer followed (subentry reconfigured)."""
    registry = er.async_get(hass)
    for registered in er.async_entries_for_config_entry(registry, entry.entry_id):
        if registered.domain == Platform.SENSOR and registered.unique_id not in expected:
            registry.async_remove(registered.entity_id)


class IleviaDepartureSensor(IleviaStopEntity, SensorEntity):
    """The time of the next (or following) departure of a line + destination pair."""

    entity_description: IleviaDepartureDescription
    # The upcoming list changes every minute and only helps cards: keep it out of history.
    _unrecorded_attributes = frozenset({"upcoming", "quay"})

    def __init__(
        self,
        coordinator: IleviaDeparturesCoordinator,
        subentry: ConfigSubentry,
        pair: FollowedPair,
        description: IleviaDepartureDescription,
        lines: LineCatalog,
    ) -> None:
        super().__init__(coordinator, subentry)
        self.entity_description = description
        self._pair = pair
        self._line = lines.by_public_code(pair.line)
        self._attr_unique_id = pair.unique_id(subentry.subentry_id, description)
        self._attr_translation_placeholders = {"line": pair.line, "destination": pair.destination}
        self._unsub_gone: CALLBACK_TYPE | None = None

    def _departures(self) -> list[Departure]:
        return self._pair.departures(self.coordinator.data or [], dt_util.utcnow())

    @property
    @override
    def native_value(self) -> datetime | None:
        departures = self._departures()
        rank = self.entity_description.rank
        return departures[rank].departs_at if len(departures) > rank else None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        departures = self._departures()
        attributes: dict[str, Any] = {
            "line": self._pair.line,
            "destination": self._pair.destination,
        }
        if self._line is not None:
            attributes["line_color"] = self._line.color
        rank = self.entity_description.rank
        if len(departures) > rank:
            attributes["quay"] = departures[rank].quay
        if rank == 0:
            attributes["upcoming"] = [
                dt_util.as_utc(d.departs_at).isoformat() for d in departures[:UPCOMING_IN_ATTRIBUTES]
            ]
        return attributes

    @override
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_gone)
        self._schedule_gone()

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        super()._handle_coordinator_update()
        self._schedule_gone()

    @callback
    def _schedule_gone(self) -> None:
        """Re-render once the next departure has left: the feed is only polled every minute."""
        self._cancel_gone()
        departures = self._departures()
        if departures:
            self._unsub_gone = async_track_point_in_utc_time(
                self.hass, self._async_departure_gone, departures[0].departs_at + _GONE_AFTER
            )

    @callback
    def _cancel_gone(self) -> None:
        if self._unsub_gone is not None:
            self._unsub_gone()
            self._unsub_gone = None

    @callback
    def _async_departure_gone(self, _now: datetime) -> None:
        self._unsub_gone = None
        self.async_write_ha_state()
        self._schedule_gone()
