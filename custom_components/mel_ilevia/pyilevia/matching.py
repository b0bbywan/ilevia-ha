"""Which disruptions concern a line, and which ones concern a stop.

Disruptions target lines (``LineRef``). A stop that is skipped or moved is usually
only told in the message text ("L'arrêt Rihour n'est pas desservi et reporté à la
Gare Lille Flandres"), so stop matching works in two steps:

1. the target, when the API ever targets a stop (``StopPointRef``/``StopAreaRef``)
   with one of the stop's quay codes or its commercial code;
2. the text of the messages on the lines serving the stop: the stop name followed,
   in the same sentence, by a closure phrase ("non desservi", "report", "supprimé"...),
   or preceded by one ("ne desservent pas la station", "fermeture de l'arrêt").
   A name coming *after* "report" is the replacement stop and is not matched, nor is
   a name that is only the start of a longer known stop name ("GARE" in "Gare Lille
   Flandres", "MAIRIE" in "Mairie de Croix"): pass the names of the stops on the
   lines as ``known_names`` (:meth:`IleviaClient.get_stops_on_lines`).

The text step is a heuristic, hence :class:`MatchSource` on every stop match.
Messages are published, not necessarily in effect (see :attr:`Disruption.expires_at`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from ._text import normalize
from .models import Disruption, Stop

# Sentences are split on the raw text: bullets, arrows and line breaks start a new
# statement in these messages ("...ne desservent pas la station :\n► Rihour => report à...").
_SENTENCE_BREAK = re.compile(r"[\n.!?;►▶➡👉•]+")

# On normalised text (lower case, no accents, punctuation as single spaces).
_CLOSURE_AFTER = re.compile(
    r"\b(?:(?:pas|plus|non) desservie?s?"
    r"|ne (?:sera|seront|sont|est) (?:pas|plus) desservie?s?"
    r"|report\w*"
    r"|supprimee?s?"
    r"|(?:est|sont|sera|seront|reste|restera|resteront) fermee?s?"
    r"|fermeture"
    r"|neutralisee?s?"
    r"|deplacee?s?)\b"
)
_CLOSURE_BEFORE = re.compile(
    r"\b(?:ne (?:dessert|desserv\w*) (?:pas|plus)|fermeture|neutralisation|suppression|deplacement)(?: \w+){0,3} $"
)
_REPLACEMENT = re.compile(r"\breport\w*\b")
_MIN_NAME_LENGTH = 4


class MatchSource(StrEnum):
    """How a disruption was tied to a stop."""

    TARGET = "target"
    TEXT = "text"


@dataclass(frozen=True, slots=True)
class StopDisruption:
    """A disruption concerning a stop itself, and how it was found."""

    disruption: Disruption
    source: MatchSource


def unexpired(disruptions: Iterable[Disruption], now: datetime) -> list[Disruption]:
    """Messages still within their publication window (not necessarily in effect)."""
    return [disruption for disruption in disruptions if not disruption.is_expired(now)]


def distinct(disruptions: Iterable[Disruption]) -> list[Disruption]:
    """One message per target and text, the latest version, newest first.

    A standing message is republished every morning under a new id, and the
    previous copy stays published until its window ends: the same text then
    appears twice on the same target.
    """
    latest: dict[tuple[str, str], Disruption] = {}
    for disruption in disruptions:
        key = (disruption.target, normalize(disruption.text))
        kept = latest.get(key)
        if kept is None or _updated(disruption) > _updated(kept):
            latest[key] = disruption
    return sorted(latest.values(), key=_updated, reverse=True)


def _updated(disruption: Disruption) -> datetime:
    return disruption.updated_at or datetime.min.replace(tzinfo=UTC)


def for_line(disruptions: Iterable[Disruption], line_code: str) -> list[Disruption]:
    """Disruptions targeting a line, by internal code (``ME1``, ``71``)."""
    return [disruption for disruption in disruptions if disruption.line_code == line_code]


def for_stop(
    disruptions: Iterable[Disruption],
    stop: Stop,
    *,
    line_codes: Iterable[str] | None = None,
    known_names: Iterable[str] = (),
) -> list[StopDisruption]:
    """Disruptions concerning the stop itself (skipped, moved, closed).

    Text matching only reads messages about ``line_codes`` (internal codes,
    defaulting to every line serving the stop), so a stop named like a district
    is not matched on another line's message. ``known_names`` are other stop
    names those messages may mention: the stop's name does not match where it
    is only part of one of them.
    """
    stop_refs = {stop.code, *stop.quay_codes}
    lines = set(stop.line_codes if line_codes is None else line_codes)
    names = _names(stop)
    others = tuple(known_names)
    matches: list[StopDisruption] = []
    for disruption in disruptions:
        if disruption.targets_stop:
            if disruption.target_code in stop_refs:
                matches.append(StopDisruption(disruption, MatchSource.TARGET))
        elif disruption.line_code in lines and any(
            mentions_closed_stop(disruption.text, name, known_names=others) for name in names
        ):
            matches.append(StopDisruption(disruption, MatchSource.TEXT))
    return matches


def mentions_closed_stop(text: str, stop_name: str, *, known_names: Iterable[str] = ()) -> bool:
    """Whether a message says the named stop is skipped, moved or closed.

    An occurrence of the name inside a longer one of ``known_names`` is ignored:
    the longest known name wins.
    """
    name = normalize(stop_name)
    if len(name) < _MIN_NAME_LENGTH:
        return False
    pattern = _word_pattern(name)
    longer = [
        _word_pattern(other)
        for other in {normalize(known) for known in known_names}
        if other != name and pattern.search(other)
    ]
    for raw_sentence in _SENTENCE_BREAK.split(text):
        sentence = normalize(raw_sentence)
        covered = [match.span() for other in longer for match in other.finditer(sentence)]
        for found in pattern.finditer(sentence):
            if any(start <= found.start() and found.end() <= end for start, end in covered):
                continue
            before, after = sentence[: found.start()], sentence[found.end() :]
            if _REPLACEMENT.search(before):
                continue
            if _CLOSURE_AFTER.search(after) or _CLOSURE_BEFORE.search(before):
                return True
    return False


def _word_pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"\b{re.escape(name)}\b")


def _names(stop: Stop) -> set[str]:
    return {name for name in (stop.name, *(quay.name for quay in stop.quays)) if name}
