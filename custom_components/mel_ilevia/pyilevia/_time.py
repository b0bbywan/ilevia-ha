"""Timestamp parsing.

The API suffixes its timestamps with ``Z`` but they are Paris wall-clock times:
``heure_estimee_depart: 2026-12-04T12:05:21Z`` is 12:05 in Lille (11:05 UTC in
winter). The departures' ``cle_tri`` sort key carries the same time with its true
offset (``.../2026-12-04T12:05:21.000+01:00``) and is preferred when present.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")


def parse_local_datetime(value: Any) -> datetime | None:
    """Parse an API timestamp as Paris local time, ignoring its bogus ``Z``.

    A value carrying a real numeric offset (``+01:00``) is trusted as is.
    Returns ``None`` on absence or garbage.
    """
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.removesuffix("Z"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=PARIS)


def parse_sort_key_datetime(value: Any) -> datetime | None:
    """Extract the offset-aware timestamp ending a ``cle_tri`` sort key."""
    if not isinstance(value, str) or "/" not in value:
        return None
    try:
        parsed = datetime.fromisoformat(value.rsplit("/", 1)[1])
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None
