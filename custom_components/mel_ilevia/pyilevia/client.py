"""Async client for the ilévia collections of the MEL open data API."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, Self

import aiohttp

from . import _ogc
from ._text import normalize
from .errors import IleviaConnectionError, IleviaQueryTooShortError
from .models import Departure, Disruption, Line, LineCatalog, Quay, Stop, upcoming

DEFAULT_BASE_URL = "https://data.lillemetropole.fr/geoserver/ogc/features/v1/collections"
DEFAULT_TIMEOUT = 15.0
MIN_SEARCH_LENGTH = 3
MAX_SEARCH_QUAYS = 500


class IleviaClient:
    """Stateless client: one method per question, each one a single filtered query.

    ``session`` is optional: pass a shared :class:`aiohttp.ClientSession`
    (e.g. Home Assistant's) to reuse it, or omit it and the client manages its
    own. Only sessions created by the client are closed by :meth:`close`.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        request_timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._session = session
        self._owns_session = session is None
        self._base_url = base_url.rstrip("/")
        self._timeout = request_timeout

    @property
    def session(self) -> aiohttp.ClientSession:
        """The session in use; an injected one is never replaced, even once closed."""
        if not self._owns_session:
            assert self._session is not None
            if self._session.closed:
                raise IleviaConnectionError("The injected session is closed")
        elif self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def close(self) -> None:
        """Close the session if this client created it."""
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def _features(
        self, collection: str, cql: str | None = None, *, max_features: int | None = None
    ) -> list[Mapping[str, Any]]:
        return await _ogc.fetch_features(
            self.session, self._base_url, collection, cql=cql, timeout=self._timeout, max_features=max_features
        )

    # ----------------------------------------------------------------- lines
    async def get_lines(self) -> LineCatalog:
        """Every line, with its public code, mode and colours (~350 lines)."""
        return LineCatalog(Line.from_dict(row) for row in await self._features(_ogc.LINES))

    # ----------------------------------------------------------------- stops
    async def search_stops(self, query: str, *, limit: int = 20) -> list[Stop]:
        """Commercial stops whose name contains every word of ``query``.

        Case, accents and punctuation are ignored. Metro stations are not in the
        referential (it only lists bus and tram quays).

        Raises :class:`IleviaQueryTooShortError` below ``MIN_SEARCH_LENGTH`` letters
        or digits, and :class:`IleviaTooManyResultsError` when the query matches
        more than ``MAX_SEARCH_QUAYS`` quays: both ask the user to refine it.
        """
        if _ogc.search_length(query) < MIN_SEARCH_LENGTH:
            raise IleviaQueryTooShortError(MIN_SEARCH_LENGTH)
        pattern = _ogc.like_pattern(query)
        assert pattern is not None  # a long enough query has words
        rows = await self._features(
            _ogc.PHYSICAL_STOPS,
            f"{_ogc.unaccented('nom_commercial_arret')} ILIKE {_ogc.literal(pattern)}",
            max_features=MAX_SEARCH_QUAYS,
        )
        # The pattern only asks for the words in order; keep names holding every
        # word once normalised (the server does not strip punctuation).
        wanted = normalize(query).split()
        stops = Stop.group(Quay.from_dict(row) for row in rows)
        return [stop for stop in stops if all(word in normalize(stop.name) for word in wanted)][:limit]

    async def get_stop(self, code: str) -> Stop | None:
        """A commercial stop and all its quays, by ``code_arret_commercial``."""
        rows = await self._features(_ogc.PHYSICAL_STOPS, f"code_arret_commercial = {_ogc.literal(code)}")
        stops = Stop.group(Quay.from_dict(row) for row in rows)
        return stops[0] if stops else None

    async def get_stops_on_lines(self, line_codes: Iterable[str]) -> list[Stop]:
        """Commercial stops with a quay served by any of the lines (internal codes).

        Gives the stop names a disruption message on those lines may mention, for
        :func:`pyilevia.for_stop`'s ``known_names``. No line, no request.
        """
        codes = sorted(set(line_codes))
        if not codes:
            return []
        rows = await self._features(_ogc.PHYSICAL_STOPS, _ogc.list_contains_filter("code_ligne", codes))
        return Stop.group(Quay.from_dict(row) for row in rows)

    # ------------------------------------------------------------ departures
    async def get_departures(self, quays: Iterable[str], *, now: datetime | None = None) -> list[Departure]:
        """Upcoming departures at the given quays, soonest first.

        Departures already gone (the feed keeps them for a while) are dropped;
        ``now`` defaults to the current time. No quay, no request.
        """
        codes = sorted(set(quays))
        if not codes:
            return []
        rows = await self._features(_ogc.DEPARTURES, _ogc.in_filter("code_arret_physique", codes))
        departures = [departure for departure in map(Departure.from_dict, rows) if departure is not None]
        return upcoming(departures, now or datetime.now(UTC))

    # ----------------------------------------------------------- disruptions
    async def get_disruptions(self, *, now: datetime | None = None, include_expired: bool = False) -> list[Disruption]:
        """Published traffic information (the whole network: a dozen messages).

        Messages past ``expires_at`` linger in the collection; they are dropped
        unless ``include_expired``. A published message is not necessarily in
        effect: many announce future or conditional changes (see
        :attr:`Disruption.expires_at`).
        """
        disruptions = [Disruption.from_dict(row) for row in await self._features(_ogc.DISRUPTIONS)]
        if include_expired:
            return disruptions
        reference = now or datetime.now(UTC)
        return [disruption for disruption in disruptions if not disruption.is_expired(reference)]
