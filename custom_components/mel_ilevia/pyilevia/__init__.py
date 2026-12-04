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
from .models import Departure, Disruption, Line, LineCatalog, Quay, Stop, TransportMode, parse_reference, upcoming

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_TIMEOUT",
    "MAX_SEARCH_QUAYS",
    "MIN_SEARCH_LENGTH",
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
    "Line",
    "LineCatalog",
    "Quay",
    "Stop",
    "TransportMode",
    "__version__",
    "parse_reference",
    "upcoming",
]
