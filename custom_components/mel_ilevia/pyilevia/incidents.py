"""Incidents in progress, read from the text of traffic messages.

The feed never says whether a message is in effect (see :attr:`Disruption.expires_at`),
but the network writes its real-time incidents with a stable phrasing, seen on
both metro lines::

    En raison d'un défaut sur une rame, la ligne 1 du métro est interrompue
    jusque 13h 55 environ.
    En raison d'un défaut de porte, la ligne 2 du métro est interrompue entre les
    stations LES PRES-EDGARD PISANI et C.H. DRON en direction de C.H. DRON jusque
    22h 55 environ.
    En raison d'un incident technique, la ligne 1 du métro est ralentie jusque
    05h15 environ.

:func:`parse_incident` reads the kind (interrupted or slowed), the cause, the
section, the direction and the announced end. Such messages stay published long
after that end (hours), so the end is what tells an incident in progress from
an old one: :meth:`Incident.is_over`. A message without an announced end, or
announcing a planned closure ("ne circulera pas : les dimanches 6 et 13"), is
not an incident here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from ._time import PARIS
from .models import Disruption


class IncidentKind(StrEnum):
    """How bad an incident is."""

    SLOWED = "slowed"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True, slots=True)
class Incident:
    """An incident announced by a message, with its announced end."""

    disruption: Disruption
    kind: IncidentKind
    until: datetime
    cause: str | None = None
    section: tuple[str, str] | None = None  # between these two stations
    direction: str | None = None  # towards this terminus only

    def is_over(self, now: datetime) -> bool:
        """Whether the announced end has passed (the message itself may linger for hours)."""
        return self.until <= now


_FLAGS = re.IGNORECASE
_KIND = re.compile(r"\b(?:est|sont)\s+(?P<kind>interrompue?s?|ralentie?s?)\b", _FLAGS)
_APOSTROPHE = "['\u2019]"
_UNTIL = re.compile(rf"\bjusqu(?:e|{_APOSTROPHE}\s*à)\s+(?P<hour>\d{{1,2}})\s*h\s*(?P<minute>\d{{2}})?", _FLAGS)
_CAUSE = re.compile(
    rf"\ben raison (?:d{_APOSTROPHE}\s*(?:une?\s+)?|de\s+(?:la\s+|l{_APOSTROPHE}\s*)?|du\s+|des\s+)"
    r"(?P<cause>[^,.;]+?)\s*,",
    _FLAGS,
)
# A station name ends before the next clause, a comma, or a sentence: ". " then a word in
# lower case ("Merci"), not ". DRON" inside "C.H. DRON".
_NAME_END = r"(?=\s+(?:uniquement|en direction|jusqu)|\s*,|\.\s+\w*(?-i:[a-zà-ÿ])|\s*\.?\s*$)"
_SECTION = re.compile(rf"\bentre les stations\s+(?P<start>.+?)\s+et\s+(?P<end>.+?){_NAME_END}", _FLAGS)
_DIRECTION = re.compile(rf"\ben direction de\s+(?P<direction>.+?){_NAME_END}", _FLAGS)


def parse_incident(disruption: Disruption) -> Incident | None:
    """The incident a message announces, if it follows the real-time incident phrasing."""
    text = " ".join(disruption.text.split())
    kind = _KIND.search(text)
    until = _UNTIL.search(text)
    if kind is None or until is None or disruption.updated_at is None:
        return None
    cause = _CAUSE.search(text)
    section = _SECTION.search(text)
    direction = _DIRECTION.search(text)
    return Incident(
        disruption=disruption,
        kind=IncidentKind.INTERRUPTED if kind["kind"].lower().startswith("interromp") else IncidentKind.SLOWED,
        until=_announced_end(disruption.updated_at, int(until["hour"]), int(until["minute"] or 0)),
        cause=cause["cause"].strip() if cause else None,
        section=(section["start"].strip(), section["end"].strip()) if section else None,
        direction=direction["direction"].strip() if direction else None,
    )


def _announced_end(published: datetime, hour: int, minute: int) -> datetime:
    """The announced time closest to the publication: the text gives no date.

    Published 23:50 "jusque 00h30" ends the next day; a message republished at
    03:12 still saying "jusque 23h00" ended the day before.
    """
    local = published.astimezone(PARIS)
    same_day = local.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    candidates = (same_day - timedelta(days=1), same_day, same_day + timedelta(days=1))
    return min(candidates, key=lambda end: abs(end - local))
