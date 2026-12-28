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
an old one: :meth:`Incident.is_over`.

It also reads an interruption for the rest of the evening, published as it starts
(2026-12-06, 22:30)::

    Essais Alstom en cours :
    ► interruption de 22h30 à la fin de service. Bus relais à disposition.

The end of service has no time: the incident then lasts until the service resumes
in the morning (:attr:`Incident.until_end_of_service`).

When an interruption outlasts its announced ends, a message without one replaces them
(2026-12-18, 10:59, after "jusque 10h 50")::

    L'interruption sur la ligne 1 du métro est toujours en cours. Nos équipes [...]
    procèdent à l'ajustement de la durée de la perturbation.

It stays published for more than a day: the incident lasts two hours at most
(:attr:`Incident.open_ended`), and any newer incident of the line replaces it, which is up
to the caller. Any other message without an announced end, or announcing a dated closure
("ne circulera pas : les dimanches 6 et 13 décembre ► interruption uniquement de 22h30 à la
fin de service"), is not an incident here.

A closed metro station is not an incident of the line, which keeps running through it:
:func:`closed_station` reads it (2026-12-19, the space missing in the feed)::

    La station de métro RIHOURest actuellement non desservie.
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
    since: datetime | None = None  # announced start ("de 22h30"); None: published as it began
    # "à la fin de service": no time, ``until`` is when the service resumes.
    until_end_of_service: bool = False
    # "toujours en cours": no announced end, ``until`` only bounds how long the message is believed.
    open_ended: bool = False

    def has_started(self, now: datetime) -> bool:
        """Whether the announced start has come (always, without one)."""
        return self.since is None or self.since <= now

    def is_over(self, now: datetime) -> bool:
        """Whether the announced end has passed (the message itself may linger for hours)."""
        return self.until <= now

    def next_change(self, now: datetime) -> datetime:
        """When it starts, if it has not yet, else when it ends."""
        return self.since if self.since is not None and now < self.since else self.until


_FLAGS = re.IGNORECASE
_KIND = re.compile(r"\b(?:est|sont)\s+(?P<kind>interrompue?s?|ralentie?s?)\b", _FLAGS)
_APOSTROPHE = "['\u2019]"
# "jusque 13h 55", "jusque06h 30" (no space, 2026-12-12), and once "jusque 07h 12/12/2026 07:30:00" (a template
# glitch, 2026-12-12): there the date and time stamp is the end.
_UNTIL = re.compile(
    rf"\bjusqu(?:e|{_APOSTROPHE}\s*à)\s*(?P<hour>\d{{1,2}})\s*h\s*"
    r"(?:(?P<stamp>\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2})(?::\d{2})?|(?P<minute>\d{2}))?",
    _FLAGS,
)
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
_TO_END_OF_SERVICE = re.compile(
    r"\binterruption\s+(?:uniquement\s+)?de\s+(?P<hour>\d{1,2})\s*h\s*(?P<minute>\d{2})?"
    r"\s+(?:à|a)\s+la\s+fin\s+d[eu]\s+service",
    _FLAGS,
)
_STILL_IN_PROGRESS = re.compile(
    r"\binterruption\s+sur\s+la\s+ligne\s+\w+[^.;:]*?\s+est\s+toujours\s+en\s+cours\b", _FLAGS
)
_OPEN_ENDED = timedelta(hours=2)
# A day or a month: the interruption is planned for given dates, not tonight's.
_DATED = re.compile(
    r"\b(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|janvier|f[ée]vrier|mars|avril|mai|juin|juillet"
    r"|ao[uû]t|septembre|octobre|novembre|d[ée]cembre)s?\b",
    _FLAGS,
)
# The name is often glued to the verb ("RIHOURest"). It never holds another "station", so as
# not to start in the sentence of another one.
_CLOSED_STATION = re.compile(
    r"\bla station de métro\s+(?P<name>(?:(?!\bstation)[^,;:►])+?)\s*est\s+(?:actuellement\s+)?non desservie\b",
    _FLAGS,
)
# The line before the interruption, ending with a colon: "Essais Alstom en cours :".
_LEAD = re.compile(r"^\s*(?P<cause>[^\n:►]+?)\s*:\s*\n?\s*►\s*interruption", _FLAGS | re.MULTILINE)
# The first metro leaves after 5:00 every day: an evening interruption is over by then.
_SERVICE_RESUMES = 5


def parse_incident(disruption: Disruption) -> Incident | None:
    """The incident a message announces, if it follows the real-time incident phrasing."""
    if disruption.updated_at is None:
        return None
    text = " ".join(disruption.text.split())
    if _STILL_IN_PROGRESS.search(text):
        until_at_most = disruption.updated_at + _OPEN_ENDED
        return Incident(disruption, IncidentKind.INTERRUPTED, until_at_most, open_ended=True)
    kind = _KIND.search(text)
    until = _UNTIL.search(text)
    if kind is None or until is None:
        return _to_end_of_service(disruption, text)
    cause = _CAUSE.search(text)
    section = _SECTION.search(text)
    direction = _DIRECTION.search(text)
    return Incident(
        disruption=disruption,
        kind=IncidentKind.INTERRUPTED if kind["kind"].lower().startswith("interromp") else IncidentKind.SLOWED,
        until=_until(disruption.updated_at, until),
        cause=cause["cause"].strip() if cause else None,
        section=(section["start"].strip(), section["end"].strip()) if section else None,
        direction=direction["direction"].strip() if direction else None,
    )


def closed_station(disruption: Disruption) -> str | None:
    """The metro station a message says is not served now, as the message writes it.

    The message announces no reopening: the station counts as closed while the message
    is published (:meth:`Disruption.is_expired`), up to a day.
    """
    text = " ".join(disruption.text.split())
    match = _CLOSED_STATION.search(text)
    return match["name"] if match and not _DATED.search(text) else None


def _until(published: datetime, until: re.Match[str]) -> datetime:
    if until["stamp"]:
        return datetime.strptime(until["stamp"], "%d/%m/%Y %H:%M").replace(tzinfo=PARIS)
    return _closest(published, int(until["hour"]), int(until["minute"] or 0))


def _to_end_of_service(disruption: Disruption, text: str) -> Incident | None:
    """An interruption from a time to the end of service, tonight's (no date in the text)."""
    match = _TO_END_OF_SERVICE.search(text)
    if match is None or _DATED.search(text) or disruption.updated_at is None:
        return None
    since = _closest(disruption.updated_at, int(match["hour"]), int(match["minute"] or 0))
    resumes = since.replace(hour=_SERVICE_RESUMES, minute=0)
    if resumes <= since:
        resumes += timedelta(days=1)
    lead = _LEAD.search(disruption.text)
    return Incident(
        disruption=disruption,
        kind=IncidentKind.INTERRUPTED,
        until=resumes,
        cause=lead["cause"].strip() if lead else None,
        since=since,
        until_end_of_service=True,
    )


def _closest(published: datetime, hour: int, minute: int) -> datetime:
    """The announced time closest to the publication: the text gives no date.

    Published 23:50 "jusque 00h30" ends the next day; a message republished at
    03:12 still saying "jusque 23h00" ended the day before.
    """
    local = published.astimezone(PARIS)
    same_day = local.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    candidates = (same_day - timedelta(days=1), same_day, same_day + timedelta(days=1))
    return min(candidates, key=lambda end: abs(end - local))
