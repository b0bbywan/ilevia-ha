"""Cancelled departures, read from the messages that announce them.

The network announces a departure it will not run, the same day or ahead, with two
phrasings (2026-12-04 to 2026-12-09)::

    Ce 09/12, le départ suivant n'est pas réalisé :► Tourcoing Centre vers Gare Lille Flandres : 10h41
    Ce 09/12, les départs suivants ne sont pas réalisés :▶ Tourcoing Centre : 7h25▶ Wasquehal ... : 8h17
    Le lundi 07 décembre, en raison de travaux, le départ suivant n'est pas réalisé :▶ Leers Centre
    Commercial vers 4 Cantons Stade P. Mauroy : 20h15.Dernier départ avancé à 19h18.
    Ce 07/12, votre ligne ne réalise pas le départ prévu à 23h08 de Villeneuve d'Ascq Hôtel de Ville.

then, from 2026-12-11, several times per departure, after a dash and with replacements::

    Ce 11/12, les départs suivants ne sont pas réalisés :-Gare Lille Flandres vers Tourcoing : 13h17/14h27/15h37-...
    Ce 12/12, le tramway ne réalise pas les départs suivants :- de Tourcoing Centre vers Gare Lille Flandres :
    06h36 et 08h28 (réalisé à 08h51 de Buisson vers Gare Lille Flandres)- de Gare Lille Flanres vers ...

:func:`cancelled_departures` reads each departure: where it leaves from (as written: a
stop, sometimes a town), towards where when the text says, and when. The day is the
one the text gives ("Ce 09/12", "Le lundi 07 décembre"), else the day of publication.
Matching the origin with a stop is :func:`pyilevia.matching.cancelled_from`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ._time import PARIS
from .models import Disruption


@dataclass(frozen=True, slots=True)
class CancelledDeparture:
    """A departure a message says is not run."""

    disruption: Disruption
    origin: str  # as written
    departs_at: datetime
    destination: str | None = None  # as written; None when the text gives none

    def has_left(self, now: datetime) -> bool:
        """Whether its time has come: nothing left to warn about."""
        return self.departs_at <= now


_FLAGS = re.IGNORECASE
_APOSTROPHE = "['\u2019]"
_BULLETS = "▶►➡•"
_MONTHS = (
    "janvier",
    "f[ée]vrier",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "ao[uû]t",
    "septembre",
    "octobre",
    "novembre",
    "d[ée]cembre",
)
_MONTH_NAMES = [re.compile(rf"^{month}$", _FLAGS) for month in _MONTHS]
_WEEKDAY = r"(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)"
# "Ce 09/12", "Ce vendredi 4/12", "Le lundi 07 décembre".
_DAY = re.compile(
    rf"\b(?:ce|le)\s+(?:{_WEEKDAY}\s+)?(?P<day>\d{{1,2}})"
    rf"(?:\s*/\s*(?P<month>\d{{1,2}})|\s+(?P<month_name>{'|'.join(_MONTHS)}))\b",
    _FLAGS,
)
_TIME = r"(?P<hour>\d{1,2})\s*h\s*(?P<minute>\d{2})?"
_TIME_OF_DAY = re.compile(_TIME)
_ANY_TIME = r"\d{1,2}\s*h\s*(?:\d{2})?"
# "le départ suivant n'est pas réalisé :", "le tramway ne réalise pas les départs suivants :", then the departures.
_LIST = re.compile(
    rf"\bd[ée]parts?\s+suivants?\s+(?:n{_APOSTROPHE}\s*est|ne\s+sont)\s+pas\s+r[ée]alis[ée]e?s?"
    r"|\bne\s+r[ée]alise\s+pas\s+les?\s+d[ée]parts?\s+suivants?",
    _FLAGS,
)
# "[de] ORIGIN [vers DESTINATION] : HHhMM[/HHhMM| et HHhMM]", after a bullet, a colon or a dash. What follows the
# times ("(réalisé à 08h51 de Buisson ...)", the replacement) is not read.
_ITEM = re.compile(
    rf"[{_BULLETS}:\-\u2013]\s*(?:de\s+)?(?P<origin>[^\s{_BULLETS}:\-\u2013][^{_BULLETS}:]*?)"
    rf"(?:\s+vers\s+(?P<destination>[^{_BULLETS}:]+?))?\s*:\s*"
    rf"(?P<times>{_ANY_TIME}(?:\s*(?:/|\bet\b)\s*{_ANY_TIME})*)",
    _FLAGS,
)
# "votre ligne ne réalise pas le départ prévu à 23h08 de ORIGIN."
_SINGLE = re.compile(
    rf"\bne\s+r[ée]alise\s+pas\s+le\s+d[ée]part\s+pr[ée]vu\s+à\s+{_TIME}\s+de\s+(?P<origin>.+?)"
    r"(?=\.\s*(?:[A-ZÀ-Ý][a-zà-ÿ]|$)|\s*$)",
    _FLAGS,
)


def cancelled_departures(disruption: Disruption) -> list[CancelledDeparture]:
    """The departures a message says are not run, in the order of the text."""
    if disruption.updated_at is None:
        return []
    text = " ".join(disruption.text.split())
    day = _day(text, disruption.updated_at)
    found: list[CancelledDeparture] = []
    listed = _LIST.search(text)
    if listed is not None:
        for item in _ITEM.finditer(text, listed.end()):
            found.extend(
                CancelledDeparture(
                    disruption=disruption,
                    origin=item["origin"].strip(),
                    departs_at=_at(day, time),
                    destination=item["destination"].strip() if item["destination"] else None,
                )
                for time in _TIME_OF_DAY.finditer(item["times"])
            )
    for single in _SINGLE.finditer(text):
        found.append(
            CancelledDeparture(disruption=disruption, origin=single["origin"].strip(), departs_at=_at(day, single))
        )
    return found


def _day(text: str, published: datetime) -> date:
    """The day the text gives, in the year closest to the publication; else the day of publication."""
    local = published.astimezone(PARIS).date()
    match = _DAY.search(text)
    if match is None:
        return local
    if match["month"]:
        month = int(match["month"])
    else:
        month = next(i for i, name in enumerate(_MONTH_NAMES, 1) if name.match(match["month_name"]))
    candidates = []
    for year in (local.year - 1, local.year, local.year + 1):
        try:
            candidates.append(date(year, month, int(match["day"])))
        except ValueError:
            continue
    return min(candidates, key=lambda candidate: abs(candidate - local), default=local)


def _at(day: date, time: re.Match[str]) -> datetime:
    start = datetime(day.year, day.month, day.day, tzinfo=PARIS)
    return start + timedelta(hours=int(time["hour"]), minutes=int(time["minute"] or 0))
