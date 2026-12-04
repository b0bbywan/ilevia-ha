"""Config flow: one entry, favourite stops and lines as subentries.

Adding a stop: search by name, pick the commercial stop, then pick the line +
destination pairs to follow among those seen in the live departures. A pair
that does not run right now (night, rare line) can be typed by hand.

Adding a line: pick it, metro first. It follows the line's traffic messages,
the only way to follow the metro, which has no real-time departures.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any, override

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .const import (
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
from .pyilevia import (
    MAX_SEARCH_QUAYS,
    MIN_SEARCH_LENGTH,
    IleviaClient,
    IleviaError,
    IleviaQueryTooShortError,
    IleviaTooManyResultsError,
    Line,
    Stop,
    TransportMode,
    destination_key,
)

CONF_QUERY = "query"
CONF_STOP = "stop"
MAX_STOPS_LISTED = 25


def _flow_schema(fields: dict[Any, Any]) -> Any:
    """Build a form schema with voluptuous, whatever the Home Assistant version.

    Since 2026.10 Home Assistant validates with probatio, which accepts voluptuous
    schemas but types its flow API with ``probatio.Schema``: hence ``Any``. Never
    import probatio here: before 2026.10 HA serialises forms with voluptuous only,
    and probatio may still be installed alongside it.
    """
    return vol.Schema(fields)


QUERY_SCHEMA = _flow_schema({vol.Required(CONF_QUERY): TextSelector()})


class IleviaConfigFlow(ConfigFlow, domain=DOMAIN):
    """The single entry: nothing to type, the API is checked."""

    VERSION = 1

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_STOP: StopSubentryFlow, SUBENTRY_LINE: LineSubentryFlow}

    @override
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await IleviaClient(async_get_clientsession(self.hass)).get_lines()
            except IleviaError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(title="ilévia", data={})
        return self.async_show_form(step_id="user", errors=errors)


type Pair = tuple[str, str]  # (line public code, destination as shown)


class StopSubentryFlow(ConfigSubentryFlow):
    """Add a favourite stop, or change the pairs it follows."""

    def __init__(self) -> None:
        self._stops: dict[str, Stop] = {}
        self._title = ""
        self._stop_code = ""
        self._quays: list[str] = []
        self._lines: list[str] = []
        self._pairs: list[Pair] = []
        self._selected: list[Pair] = []

    def _client(self) -> IleviaClient:
        return IleviaClient(async_get_clientsession(self.hass))

    # ---------------------------------------------------------------- search
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                stops = await self._client().search_stops(user_input[CONF_QUERY], limit=MAX_STOPS_LISTED)
            except IleviaQueryTooShortError:
                errors[CONF_QUERY] = "query_too_short"
            except IleviaTooManyResultsError:
                errors[CONF_QUERY] = "too_many_results"
            except IleviaError:
                errors["base"] = "cannot_connect"
            else:
                if not stops:
                    errors[CONF_QUERY] = "no_stop_found"
                else:
                    self._stops = {stop.code: stop for stop in stops}
                    if len(stops) == 1:
                        return await self._async_select(stops[0])
                    return await self.async_step_stop()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(QUERY_SCHEMA, user_input),
            errors=errors,
            description_placeholders={"min_length": str(MIN_SEARCH_LENGTH), "max_quays": str(MAX_SEARCH_QUAYS)},
        )

    async def async_step_stop(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            return await self._async_select(self._stops[user_input[CONF_STOP]])
        options = [SelectOptionDict(value=stop.code, label=_with_communes(stop)) for stop in self._stops.values()]
        selector = SelectSelector(SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST))
        return self.async_show_form(step_id="stop", data_schema=_flow_schema({vol.Required(CONF_STOP): selector}))

    async def _async_select(self, stop: Stop) -> SubentryFlowResult:
        if any(subentry.unique_id == stop.code for subentry in self._get_entry().subentries.values()):
            return self.async_abort(reason="already_configured")
        # Two stops share some names ("L OCTROI" in Lille and Lomme): tell them apart.
        homonyms = Counter(other.name for other in self._stops.values())[stop.name] > 1
        self._title = _with_communes(stop) if homonyms else stop.name
        self._stop_code = stop.code
        self._quays = list(stop.quay_codes)
        self._lines = list(stop.public_line_codes)
        return await self._async_show_pairs()

    # ------------------------------------------------------------ reconfigure
    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        self._title = subentry.title
        self._quays = list(subentry.data[CONF_QUAYS])
        self._lines = list(subentry.data[CONF_LINES])
        self._selected = [(pair[CONF_LINE], pair[CONF_DESTINATION]) for pair in subentry.data[CONF_FOLLOWED]]
        return await self._async_show_pairs()

    # ----------------------------------------------------------------- pairs
    async def _async_show_pairs(self) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        try:
            departures = await self._client().get_departures(self._quays)
        except IleviaError:
            departures = []
            errors["base"] = "live_unavailable"
        live = [(departure.line, departure.destination) for departure in departures]
        self._pairs = _unique([*self._selected, *sorted(live, key=_pair_order)])
        return self._show_pairs_form(errors)

    @callback
    def _show_pairs_form(
        self, errors: dict[str, str], user_input: Mapping[str, Any] | None = None
    ) -> SubentryFlowResult:
        options = [SelectOptionDict(value=json.dumps(pair), label=f"{pair[0]} → {pair[1]}") for pair in self._pairs]
        schema = _flow_schema(
            {
                vol.Optional(CONF_FOLLOWED, default=[json.dumps(pair) for pair in self._selected]): SelectSelector(
                    SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST)
                ),
                vol.Optional(CONF_LINE): SelectSelector(
                    SelectSelectorConfig(options=sorted(self._lines, key=_line_order), mode=SelectSelectorMode.DROPDOWN)
                ),
                vol.Optional(CONF_DESTINATION): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="pairs",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
            description_placeholders={"stop": self._title},
        )

    async def async_step_pairs(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is None:
            return self._show_pairs_form({})
        followed = [tuple(json.loads(value)) for value in user_input.get(CONF_FOLLOWED, [])]
        line, destination = user_input.get(CONF_LINE), (user_input.get(CONF_DESTINATION) or "").strip()
        if bool(line) != bool(destination):
            return self._show_pairs_form({"base": "manual_incomplete"}, user_input)
        if line and destination:
            followed.append((line, destination))
        pairs = _unique(followed)
        if not pairs:
            return self._show_pairs_form({"base": "no_pair"}, user_input)

        data = [{CONF_LINE: line, CONF_DESTINATION: destination} for line, destination in pairs]
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_and_abort(
                self._get_entry(), self._get_reconfigure_subentry(), data_updates={CONF_FOLLOWED: data}
            )
        return self.async_create_entry(
            title=self._title,
            data={
                CONF_STOP_CODE: self._stop_code,
                CONF_QUAYS: self._quays,
                CONF_LINES: self._lines,
                CONF_FOLLOWED: data,
            },
            unique_id=self._stop_code,
        )


class LineSubentryFlow(ConfigSubentryFlow):
    """Follow the traffic messages of a line."""

    def __init__(self) -> None:
        self._lines: dict[str, Line] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        entry = self._get_entry()
        if user_input is not None:
            line = self._lines[user_input[CONF_LINE]]
            if any(subentry.unique_id == line.code for subentry in entry.subentries.values()):
                return self.async_abort(reason="already_configured")
            return self.async_create_entry(
                title=f"ilévia {line.public_code}", data={CONF_LINE_CODE: line.code}, unique_id=line.code
            )
        try:
            catalog = await IleviaClient(async_get_clientsession(self.hass)).get_lines()
        except IleviaError:
            return self.async_abort(reason="cannot_connect")
        followed = {subentry.unique_id for subentry in entry.subentries.values()}
        self._lines = {line.code: line for line in sorted(catalog, key=_catalog_order) if line.code not in followed}
        options = [SelectOptionDict(value=line.code, label=line.public_code) for line in self._lines.values()]
        selector = SelectSelector(SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN))
        return self.async_show_form(step_id="user", data_schema=_flow_schema({vol.Required(CONF_LINE): selector}))


def _with_communes(stop: Stop) -> str:
    return f"{stop.name} ({', '.join(stop.communes)})" if stop.communes else stop.name


def _unique(pairs: Iterable[tuple[Any, ...]]) -> list[Pair]:
    """Pairs in order, without the same line + destination twice (destinations compared normalised)."""
    seen: set[tuple[str, str]] = set()
    unique: list[Pair] = []
    for line, destination in pairs:
        key = (line, destination_key(destination))
        if key not in seen:
            seen.add(key)
            unique.append((line, destination))
    return unique


def _line_order(line: str) -> tuple[bool, int, str]:
    """Numbered lines first, in numeric order, then the others (L5, TRAM...)."""
    return (not line.isdigit(), int(line) if line.isdigit() else 0, line)


_MODE_ORDER = (TransportMode.METRO, TransportMode.TRAM, TransportMode.BUS)


def _catalog_order(line: Line) -> tuple[int, tuple[bool, int, str]]:
    """Metro, tram, then buses in line order."""
    rank = _MODE_ORDER.index(line.mode) if line.mode in _MODE_ORDER else len(_MODE_ORDER)
    return (rank, _line_order(line.public_code))


def _pair_order(pair: Pair) -> tuple[tuple[bool, int, str], str]:
    return (_line_order(pair[0]), pair[1])
