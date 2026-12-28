"""Sensors: next departures of the followed pairs, traffic messages of the favourites.

- a favourite stop: next (and following) departure per followed line + destination
  pair, and the messages about the stop: closed or moved, or a departure from it cancelled;
- a favourite line: its traffic messages, and for the metro its state (incident in
  progress or not, read from the messages, see pyilevia ``parse_incident``);
- the entry: when the latest message was published (diagnostic).

Message counts are published messages, not necessarily in effect: the feed has
no period (see pyilevia ``Disruption.expires_at``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, override

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from .const import (
    CONF_DESTINATION,
    CONF_FOLLOWED,
    CONF_LINE,
    CONF_LINE_CODE,
    CONF_QUAYS,
    DOMAIN,
    UPCOMING_IN_ATTRIBUTES,
)
from .coordinator import (
    IleviaConfigEntry,
    IleviaDeparturesCoordinator,
    IleviaDisruptionsCoordinator,
    line_subentries,
    stop_subentries,
)
from .entity import IleviaEntity, IleviaFavouriteEntity
from .pyilevia import (
    CancelledDeparture,
    Departure,
    Disruption,
    Incident,
    IncidentKind,
    LineCatalog,
    StopDisruption,
    TransportMode,
    closed_station,
    concerns_destination,
    departs_towards,
    destination_key,
    parse_incident,
    upcoming,
)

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
    """The sensors of every favourite, and the entry's latest-message sensor."""
    runtime = entry.runtime_data
    expected: set[str] = set()

    def add(sensors: list[SensorEntity], subentry: ConfigSubentry | None = None) -> None:
        expected.update(sensor.unique_id for sensor in sensors if sensor.unique_id)
        async_add_entities(sensors, config_subentry_id=subentry.subentry_id if subentry else None)

    for subentry in stop_subentries(entry):
        sensors: list[SensorEntity] = [
            IleviaDepartureSensor(runtime.departures, runtime.disruptions, subentry, pair, description, runtime.lines)
            for pair in followed_pairs(subentry)
            for description in _descriptions(_mode(runtime.lines, pair.line))
        ]
        sensors.append(IleviaStopMessagesSensor(runtime.disruptions, subentry, runtime.lines))
        add(sensors, subentry)
    for subentry in line_subentries(entry):
        line_sensors: list[SensorEntity] = [IleviaLineMessagesSensor(runtime.disruptions, subentry, runtime.lines)]
        line = runtime.lines.get(subentry.data[CONF_LINE_CODE])
        if line is not None and line.mode is TransportMode.METRO:
            line_sensors.append(IleviaLineStateSensor(runtime.disruptions, subentry))
        add(line_sensors, subentry)
    if runtime.disruptions.active:
        add([IleviaLatestMessageSensor(runtime.disruptions, entry.entry_id, runtime.lines)])
    _remove_unfollowed(hass, entry, expected)


def _mode(lines: LineCatalog, public_code: str) -> TransportMode:
    line = lines.by_public_code(public_code)
    return line.mode if line else TransportMode.UNKNOWN


@callback
def _remove_unfollowed(hass: HomeAssistant, entry: IleviaConfigEntry, expected: set[str]) -> None:
    """Drop the sensors no longer created (pair unfollowed, last favourite removed).

    The devices of removed favourites go with their subentries; the entry-level device of
    the latest message sensor is dropped here once that sensor is no longer created.
    """
    registry = er.async_get(hass)
    for registered in er.async_entries_for_config_entry(registry, entry.entry_id):
        if registered.domain == Platform.SENSOR and registered.unique_id not in expected:
            registry.async_remove(registered.entity_id)
    if f"{entry.entry_id}_latest_message" not in expected:
        devices = dr.async_get(hass)
        if device := devices.async_get_device(identifiers={(DOMAIN, entry.entry_id)}):
            devices.async_remove_device(device.id)


class IleviaDepartureSensor(IleviaFavouriteEntity[IleviaDeparturesCoordinator], SensorEntity):
    """The time of the next (or following) departure of a line + destination pair.

    The next departure also carries the traffic messages of its line that concern its
    direction (all of them unless a message is restricted to other directions), as the
    departure integrations of other networks attach remarks to departures, and the times
    of this pair's departures a message cancels.
    """

    entity_description: IleviaDepartureDescription
    # The upcoming list changes every minute and only helps cards: keep it out of history.
    _unrecorded_attributes = frozenset({"upcoming", "quay", "messages", "cancelled"})

    def __init__(
        self,
        coordinator: IleviaDeparturesCoordinator,
        disruptions: IleviaDisruptionsCoordinator,
        subentry: ConfigSubentry,
        pair: FollowedPair,
        description: IleviaDepartureDescription,
        lines: LineCatalog,
    ) -> None:
        super().__init__(coordinator, subentry)
        self.entity_description = description
        self._pair = pair
        self._disruptions = disruptions
        self._lines = lines
        self._line = lines.by_public_code(pair.line)
        # Destinations of the same line followed here, known even when it is not running.
        self._followed_destinations = {
            other.destination for other in followed_pairs(subentry) if other.line == pair.line
        }
        self._subentry_id = subentry.subentry_id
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
            attributes["messages"] = [_message(m, self._lines) for m in self._messages()]
            attributes["cancelled"] = [dt_util.as_utc(c.departs_at).isoformat() for c in self._cancelled()]
        return attributes

    def _destinations(self) -> set[str]:
        """The line's destinations at this stop: running now, or followed."""
        return self._followed_destinations | {
            d.destination
            for d in self.coordinator.data or []
            if d.line == self._pair.line and d.quay in self._pair.quays
        }

    def _messages(self) -> list[Disruption]:
        """The line's messages concerning this direction: see :func:`concerns_destination`."""
        data = self._disruptions.data
        if not data or self._line is None:
            return []
        destinations = self._destinations()
        return [
            message
            for message in _published([m for m in data.messages if m.line_code == self._line.code])
            if concerns_destination(message, self._pair.destination, other_destinations=destinations)
        ]

    def _cancelled(self) -> list[CancelledDeparture]:
        """This pair's cancelled departures still to come, soonest first: see :func:`departs_towards`."""
        data = self._disruptions.data
        if not data or self._line is None:
            return []
        destinations = self._destinations()
        return sorted(
            (
                cancelled
                for cancelled in _to_come(data.cancellations.get(self._subentry_id, []))
                if cancelled.disruption.line_code == self._line.code
                and departs_towards(cancelled, self._pair.destination, other_destinations=destinations)
            ),
            key=lambda cancelled: cancelled.departs_at,
        )

    @override
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_gone)
        if self.entity_description.rank == 0:
            self.async_on_remove(self._disruptions.async_add_listener(self.async_write_ha_state))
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


# ------------------------------------------------------------------ messages
def _published(disruptions: list[Disruption]) -> list[Disruption]:
    """Drop the messages whose window ended since the last poll."""
    now = dt_util.utcnow()
    return [disruption for disruption in disruptions if not disruption.is_expired(now)]


def _to_come(cancellations: list[CancelledDeparture]) -> list[CancelledDeparture]:
    """Drop the cancelled departures whose time has come, or whose message is no longer published."""
    now = dt_util.utcnow()
    return [c for c in cancellations if not c.has_left(now) and not c.disruption.is_expired(now)]


def _message(disruption: Disruption, lines: LineCatalog) -> dict[str, Any]:
    line = lines.get(disruption.line_code) if disruption.line_code else None
    return {
        "line": line.public_code if line else disruption.line_code,
        "text": disruption.text,
        # For a compact display: one line, and the rest to unfold.
        "summary": disruption.summary,
        "details": disruption.details,
        "links": list(disruption.links),
        "updated": dt_util.as_utc(disruption.updated_at).isoformat() if disruption.updated_at else None,
    }


class IleviaLineMessagesSensor(IleviaFavouriteEntity[IleviaDisruptionsCoordinator], SensorEntity):
    """How many traffic messages are published on a favourite line; the texts as attributes."""

    _attr_translation_key = "line_messages"
    _unrecorded_attributes = frozenset({"messages"})

    def __init__(self, coordinator: IleviaDisruptionsCoordinator, subentry: ConfigSubentry, lines: LineCatalog) -> None:
        super().__init__(coordinator, subentry)
        self._code: str = subentry.data[CONF_LINE_CODE]
        self._line = lines.get(self._code)
        self._lines = lines
        self._attr_unique_id = f"{subentry.subentry_id}_messages"

    def _messages(self) -> list[Disruption]:
        data = self.coordinator.data
        return _published([m for m in data.messages if m.line_code == self._code]) if data else []

    @property
    @override
    def native_value(self) -> int:
        return len(self._messages())

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "line": self._line.public_code if self._line else self._code,
            "line_color": self._line.color if self._line else None,
            "messages": [_message(message, self._lines) for message in self._messages()],
        }


# Worst first.
_SEVERITY = (IncidentKind.INTERRUPTED, IncidentKind.SLOWED)
NO_INCIDENT = "no_incident"


class IleviaLineStateSensor(IleviaFavouriteEntity[IleviaDisruptionsCoordinator], SensorEntity):
    """Whether a metro line is interrupted or slowed right now, from its incident messages.

    An incident counts from the start its message announces, if any ("de 22h30"), until
    the end it announces ("jusque 13h55 environ"; the morning for "à la fin de service"),
    not while the message stays published (hours after). An interruption "toujours en
    cours" has no end: two hours at most, or until a newer incident. The sensor re-renders
    at those times: the feed is only polled every few minutes.

    Closed stations are an attribute, not a state: the line runs through them.
    """

    _attr_translation_key = "line_state"
    _attr_device_class = SensorDeviceClass.ENUM
    _unrecorded_attributes = frozenset({"message"})

    def __init__(self, coordinator: IleviaDisruptionsCoordinator, subentry: ConfigSubentry) -> None:
        super().__init__(coordinator, subentry)
        self._code: str = subentry.data[CONF_LINE_CODE]
        self._attr_unique_id = f"{subentry.subentry_id}_state"
        self._attr_options = [NO_INCIDENT, *(kind.value for kind in reversed(_SEVERITY))]
        self._unsub_end: CALLBACK_TYPE | None = None

    def _messages(self) -> list[Disruption]:
        data = self.coordinator.data
        return _published([m for m in data.messages if m.line_code == self._code]) if data else []

    def _announced(self) -> list[Incident]:
        """Incidents not over yet, started or not."""
        now = dt_util.utcnow()
        incidents = [incident for incident in map(parse_incident, self._messages()) if incident is not None]
        # Newest first. One without an announced end only holds until a newer one, even over since.
        newest = next((incident for incident in incidents if incident.has_started(now)), None)
        return [i for i in incidents if not i.is_over(now) and (not i.open_ended or i is newest)]

    def _closed_stations(self) -> list[str]:
        """Stations not served, once each."""
        return list(dict.fromkeys(name for name in map(closed_station, self._messages()) if name))

    def _incidents(self) -> list[Incident]:
        """Incidents in progress, worst then latest first."""
        now = dt_util.utcnow()
        incidents = [incident for incident in self._announced() if incident.has_started(now)]
        # Messages come newest first: a stable sort by severity keeps that order within a kind.
        return sorted(incidents, key=lambda incident: _SEVERITY.index(incident.kind))

    @property
    @override
    def native_value(self) -> str:
        incidents = self._incidents()
        return incidents[0].kind.value if incidents else NO_INCIDENT

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        attributes: dict[str, Any] = {"closed_stations": self._closed_stations()}
        incidents = self._incidents()
        if not incidents:
            return attributes
        incident = incidents[0]
        # Without an announced start, a message is published within minutes of the incident.
        since = incident.since or incident.disruption.updated_at
        return attributes | {
            "cause": incident.cause,
            "since": dt_util.as_utc(since).isoformat() if since else None,
            # "À la fin de service" and "toujours en cours" have no time: no end to show.
            "until": None
            if incident.until_end_of_service or incident.open_ended
            else dt_util.as_utc(incident.until).isoformat(),
            "section": list(incident.section) if incident.section else None,
            "direction": incident.direction,
            "message": incident.disruption.text,
        }

    @override
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_end)
        self._schedule_end()

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        super()._handle_coordinator_update()
        self._schedule_end()

    @callback
    def _schedule_end(self) -> None:
        """Re-render when the next incident starts or ends."""
        self._cancel_end()
        now = dt_util.utcnow()
        if changes := [incident.next_change(now) for incident in self._announced()]:
            self._unsub_end = async_track_point_in_utc_time(self.hass, self._async_incident_over, min(changes))

    @callback
    def _cancel_end(self) -> None:
        if self._unsub_end is not None:
            self._unsub_end()
            self._unsub_end = None

    @callback
    def _async_incident_over(self, _now: datetime) -> None:
        self._unsub_end = None
        self.async_write_ha_state()
        self._schedule_end()


class IleviaStopMessagesSensor(IleviaFavouriteEntity[IleviaDisruptionsCoordinator], SensorEntity):
    """How many messages concern a favourite stop; the texts as attributes.

    A message closes or moves the stop (``kind`` ``closure``, with its ``source``), or
    cancels departures from it (``kind`` ``cancelled_departures``, the departures still to
    come listed). Its unique id and translation key keep their first name, closures.
    """

    _attr_translation_key = "stop_closures"
    _unrecorded_attributes = frozenset({"messages"})

    def __init__(self, coordinator: IleviaDisruptionsCoordinator, subentry: ConfigSubentry, lines: LineCatalog) -> None:
        super().__init__(coordinator, subentry)
        self._subentry_id = subentry.subentry_id
        self._lines = lines
        self._attr_unique_id = f"{subentry.subentry_id}_stop_closures"

    def _closures(self) -> list[StopDisruption]:
        data = self.coordinator.data
        now = dt_util.utcnow()
        closures = data.closures.get(self._subentry_id, []) if data else []
        return [closure for closure in closures if not closure.disruption.is_expired(now)]

    def _cancellations(self) -> dict[Disruption, list[CancelledDeparture]]:
        """The departures still to come each message cancels from the stop, in the messages' order."""
        data = self.coordinator.data
        by_message: dict[Disruption, list[CancelledDeparture]] = {}
        for cancelled in _to_come(data.cancellations.get(self._subentry_id, []) if data else []):
            by_message.setdefault(cancelled.disruption, []).append(cancelled)
        return by_message

    def _messages(self) -> list[dict[str, Any]]:
        closures = [
            {**_message(closure.disruption, self._lines), "kind": "closure", "source": closure.source.value}
            for closure in self._closures()
        ]
        cancellations = [
            {
                **_message(disruption, self._lines),
                "kind": "cancelled_departures",
                "departures": [
                    {"destination": c.destination, "departs_at": dt_util.as_utc(c.departs_at).isoformat()}
                    for c in cancelled
                ],
            }
            for disruption, cancelled in self._cancellations().items()
        ]
        return closures + cancellations

    @property
    @override
    def native_value(self) -> int:
        return len(self._messages())

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"messages": self._messages()}


class IleviaLatestMessageSensor(IleviaEntity[IleviaDisruptionsCoordinator], SensorEntity):
    """When the latest traffic message on the network was published: shows the feed is alive.

    The messages published then (several when the network republishes its messages at
    night) are an attribute. On a device of its own, the entry's: its entity id then reads
    ``sensor.ilevia_latest_traffic_message``.
    """

    _attr_translation_key = "latest_message"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset({"messages"})

    def __init__(self, coordinator: IleviaDisruptionsCoordinator, entry_id: str, lines: LineCatalog) -> None:
        super().__init__(coordinator)
        self._lines = lines
        self._attr_unique_id = f"{entry_id}_latest_message"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="ilévia",
            manufacturer="ilévia",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    @override
    def native_value(self) -> datetime | None:
        data = self.coordinator.data
        updated = [m.updated_at for m in data.messages if m.updated_at] if data else []
        return max(updated, default=None)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        latest = self.native_value
        if latest is None:
            return {"messages": []}
        messages = [m for m in self.coordinator.data.messages if m.updated_at == latest]
        return {"messages": [_message(m, self._lines) for m in messages]}
