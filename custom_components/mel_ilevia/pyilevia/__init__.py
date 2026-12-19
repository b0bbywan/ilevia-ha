"""pyilevia — async client for the ilévia (Lille metropolitan transport) open data.

Reads the MEL OGC API Features collections: estimated departures, traffic
information, stops and lines. No API key needed::

    from pyilevia import IleviaClient

    async with IleviaClient() as client:
        stop = (await client.search_stops("gare lille flandres"))[0]
        departures = await client.get_departures(stop.quay_codes)

Embedded in the mel_ilevia Home Assistant integration for now, and kept free of
any Home Assistant import so it can become a standalone package.
"""

from .cancellations import CancelledDeparture, cancelled_departures
from .client import DEFAULT_BASE_URL, DEFAULT_TIMEOUT, MAX_SEARCH_QUAYS, MIN_SEARCH_LENGTH, IleviaClient
from .errors import (
    IleviaApiError,
    IleviaConnectionError,
    IleviaError,
    IleviaQueryError,
    IleviaQueryTooShortError,
    IleviaResponseError,
    IleviaTimeoutError,
    IleviaTooManyResultsError,
)
from .incidents import Incident, IncidentKind, closed_station, parse_incident
from .matching import (
    MatchSource,
    StopDisruption,
    cancelled_from,
    concerns_destination,
    departs_towards,
    directions,
    distinct,
    for_line,
    for_stop,
    mentions_closed_stop,
    unexpired,
)
from .models import (
    Departure,
    Disruption,
    Line,
    LineCatalog,
    Quay,
    Stop,
    TransportMode,
    destination_key,
    parse_reference,
    upcoming,
)

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_TIMEOUT",
    "MAX_SEARCH_QUAYS",
    "MIN_SEARCH_LENGTH",
    "CancelledDeparture",
    "Departure",
    "Disruption",
    "IleviaApiError",
    "IleviaClient",
    "IleviaConnectionError",
    "IleviaError",
    "IleviaQueryError",
    "IleviaQueryTooShortError",
    "IleviaResponseError",
    "IleviaTimeoutError",
    "IleviaTooManyResultsError",
    "Incident",
    "IncidentKind",
    "Line",
    "LineCatalog",
    "MatchSource",
    "Quay",
    "Stop",
    "StopDisruption",
    "TransportMode",
    "__version__",
    "cancelled_departures",
    "cancelled_from",
    "closed_station",
    "concerns_destination",
    "departs_towards",
    "destination_key",
    "directions",
    "distinct",
    "for_line",
    "for_stop",
    "mentions_closed_stop",
    "parse_incident",
    "parse_reference",
    "unexpired",
    "upcoming",
]
