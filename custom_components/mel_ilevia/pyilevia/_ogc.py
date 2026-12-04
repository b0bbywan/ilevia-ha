"""OGC API Features plumbing: CQL filters and paginated feature fetching."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from typing import Any

import aiohttp

from ._text import normalize
from .errors import (
    IleviaApiError,
    IleviaConnectionError,
    IleviaResponseError,
    IleviaTimeoutError,
    IleviaTooManyResultsError,
)

_LOGGER = logging.getLogger(__name__)

PAGE_SIZE = 5000
MAX_PAGES = 20

DEPARTURES = "dsp_ilevia:prochains_passages"
DISRUPTIONS = "dsp_ilevia:perturbations"
PHYSICAL_STOPS = "dsp_ilevia:physical_stop"
LINES = "dsp_ilevia:couleurs_lignes"

_LINE_CODE = re.compile(r"^[A-Za-z0-9]+$")


def literal(value: str) -> str:
    """A CQL string literal."""
    return "'" + value.replace("'", "''") + "'"


def in_filter(field: str, values: Iterable[str]) -> str:
    """``field IN ('a','b')``; callers must not pass an empty iterable."""
    return f"{field} IN ({','.join(literal(value) for value in values)})"


def list_contains_filter(field: str, codes: Iterable[str]) -> str:
    """Rows whose comma-separated ``field`` (``"14,50,51"``) contains any of ``codes``.

    Codes are alphanumeric line codes; anything else is refused rather than escaped,
    since ``%`` and ``_`` are LIKE wildcards.
    """
    clauses: list[str] = []
    for code in codes:
        if not _LINE_CODE.match(code):
            raise ValueError(f"Invalid line code: {code!r}")
        clauses.append(
            f"{field} = '{code}' OR {field} LIKE '{code},%' OR {field} LIKE '%,{code}' OR {field} LIKE '%,{code},%'"
        )
    if not clauses:
        raise ValueError("No line code")
    return " OR ".join(f"({clause})" for clause in clauses)


def search_length(query: str) -> int:
    """Letters and digits a search carries once normalised."""
    return len(normalize(query).replace(" ", ""))


def like_pattern(query: str) -> str | None:
    """An ILIKE pattern matching every word of ``query`` in order, ``None`` if it has none.

    Words are normalised (no accents, no punctuation), which also covers names the
    referential writes without apostrophes ("L OCTROI"). Match it against
    :func:`unaccented`: ILIKE folds case but not accents.
    """
    words = normalize(query).split()
    if not words:
        return None
    return "%" + "%".join(words) + "%"


def unaccented(field: str) -> str:
    """``field`` with accents stripped server-side ("ÉCOLE" → "ECOLE"), a GeoServer function."""
    return f"strStripAccents({field})"


async def fetch_features(
    session: aiohttp.ClientSession,
    base_url: str,
    collection: str,
    *,
    cql: str | None = None,
    timeout: float,
    max_features: int | None = None,
) -> list[Mapping[str, Any]]:
    """The ``properties`` of every feature of a collection, following ``next`` links.

    With ``max_features``, a single page of that size is requested and
    :class:`IleviaTooManyResultsError` is raised if the query matches more.
    """
    first_params = {"f": "application/json", "limit": str(max_features or PAGE_SIZE)}
    if cql is not None:
        first_params |= {"filter": cql, "filter-lang": "cql-text"}
    url: str | None = f"{base_url}/{collection}/items"
    params: dict[str, str] | None = first_params
    features: list[Mapping[str, Any]] = []
    for _ in range(MAX_PAGES):
        if url is None:
            break
        page = await _get_json(session, url, params, timeout)
        features.extend(
            feature["properties"]
            for feature in page.get("features") or ()
            if isinstance(feature, Mapping) and isinstance(feature.get("properties"), Mapping)
        )
        url, params = _next_link(page), None  # the next link carries every parameter
        if max_features is not None:
            matched = page.get("numberMatched")
            matched = matched if isinstance(matched, int) and not isinstance(matched, bool) else None
            if url is not None or (matched is not None and matched > max_features):
                raise IleviaTooManyResultsError(matched, max_features)
            break
    if url is not None:
        _LOGGER.warning("%s: results truncated after %d pages of %d", collection, MAX_PAGES, PAGE_SIZE)
    return features


def _next_link(page: Mapping[str, Any]) -> str | None:
    for link in page.get("links") or ():
        if isinstance(link, Mapping) and link.get("rel") == "next" and isinstance(link.get("href"), str):
            return str(link["href"])
    return None


async def _get_json(
    session: aiohttp.ClientSession,
    url: str,
    params: Mapping[str, str] | None,
    timeout: float,
) -> Mapping[str, Any]:
    try:
        async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status >= 400:
                raise IleviaApiError(
                    resp.status, await _error_message(resp), retry_after=_retry_after(resp.headers.get("Retry-After"))
                )
            payload = await resp.json(content_type=None)
    except TimeoutError as err:
        raise IleviaTimeoutError(f"Timeout on GET {url}") from err
    except aiohttp.ClientError as err:
        raise IleviaConnectionError(f"Cannot reach {url}: {err}") from err
    except ValueError as err:
        raise IleviaResponseError(f"Invalid JSON from {url}") from err
    if not isinstance(payload, Mapping):
        raise IleviaResponseError(f"Unexpected payload from {url}")
    return payload


def _retry_after(value: str | None) -> float | None:
    """``Retry-After`` in seconds; the HTTP-date form is not worth supporting here."""
    try:
        seconds = float(value) if value is not None else None
    except ValueError:
        return None
    return seconds if seconds is not None and seconds >= 0 else None


async def _error_message(resp: aiohttp.ClientResponse) -> str:
    text = (await resp.text()).strip()
    try:
        payload = await resp.json(content_type=None)
    except ValueError:
        return text[:300]
    if isinstance(payload, Mapping) and isinstance(payload.get("title"), str):
        return str(payload["title"]).strip()
    return text[:300]
