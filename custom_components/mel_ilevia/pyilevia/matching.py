"""Which disruptions concern a line, a direction, and which ones concern a stop.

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
   lines as ``known_names`` (:meth:`IleviaClient.get_stops_on_lines`). Nor is the
   direction a passage opens with ("► En direction de Lille Porte de Douai, les arrêts
   ... ne sont pas desservis"). Initials compare with or without their dots ("PS de
   Lezennes" is "P.S. DE LEZENNES") and never end a sentence ("W. Churchill"), and the
   abbreviations of a short explicit list are written out ("V. d'Ascq").

The text step is a heuristic, hence :class:`MatchSource` on every stop match.

Line messages are not split by direction either, but a message restricted to some
directions opens its passages with them ("► En direction de Marquette les Voiles, les
arrêts ... ne sont pas desservis", "Uniquement en direction de X, ...", "le trafic est
ralenti en direction de Roubaix/Tourcoing"): :func:`directions`. Elsewhere "en direction
de" only locates a stop ("reportez-vous à l'arrêt X desservi en direction de Y") and is
ignored. :func:`concerns_destination` drops a message only when every direction it
names is another known destination of the line: names are towns as often as termini
("Roubaix" for "EUROTELEPORT"), and an unknown name keeps the message.
Messages are published, not necessarily in effect (see :attr:`Disruption.expires_at`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from ._text import normalize
from .cancellations import CancelledDeparture, cancelled_departures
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
# "► En direction de X, les arrêts A et B ne sont pas desservis": X is where the buses go.
_DIRECTION_BEFORE = re.compile(r"\b(?:direction(?: d[eu])?|vers) $")
_MIN_NAME_LENGTH = 4
# On the raw text and the names, so that a dot only ends a sentence. Dotted initials
# ("P.S. DE LEZENNES", "C.H. DRON") lose their dots, as messages also write them without
# ("PS de Lezennes"); a single capital initial ("W. CHURCHILL", "A.THOMAS") its dot.
_INITIALS = re.compile(r"\b(?:\w\.){2,}")
_INITIAL = re.compile(r"\b([A-ZÀ-Ý])\.\s*(?=\w)")
# Abbreviations, explicit: the feed writes "V. d'Ascq", the referential has both
# "V. D ASCQ CONTRESCARPE" and "VILLENEUVE D ASCQ HOTEL DE VILLE". Add them as seen.
_ABBREVIATIONS = ((re.compile(r"\bV\.\s*D\s*['\u2019 ]\s*ASCQ\b", re.IGNORECASE), "Villeneuve d'Ascq"),)
# Cancelled departures name their origin as said, not as the referential does: the
# referential name for each, explicit, as seen (tram, 2026-12-11 and 12).
_ORIGINS = {
    normalize(written): normalize(referential)
    for written, referential in (
        ("Lille Flandres", "Gare Lille Flandres"),
        ("Gare Lille Flanres", "Gare Lille Flandres"),
        ("Eurotéléport", "Roubaix Eurotéléport"),
    )
}

# On the raw text. A direction scopes a passage when it opens a statement (start, bullet,
# colon, full stop), possibly after "uniquement", or follows the verb ("est ralenti en
# direction de"). Its name ends at a clause ("uniquement", "jusqu'à", "l'arrêt ..."), at
# punctuation, or at a full stop opening a sentence (". Vous"), not at the one of an
# abbreviation ("C.H. DRON", "V. d'Ascq"). "A/B" names two directions.
_BULLETS = "►▶➡👉•"
_DIRECTION_NAME_END = (
    rf"(?=\s*(?:\buniquement\b|\bjusqu|\bl['\u2019]\s*arr[eê]t|\bles\s+arr[eê]ts\b|[,:;({_BULLETS}\n]|$)"
    r"|\.(?-i:\s*[A-ZÀ-Ý][a-zà-ÿ]|\s*$))"
)
_DIRECTION = re.compile(
    rf"(?:^|[{_BULLETS}:.;!]\s*|\b(?:est|sont)\s+\w+\s+)(?:uniquement\s+)?(?:en\s+direction\s+de|vers)\s+"
    rf"(?P<name>[^,:;({_BULLETS}\n]+?){_DIRECTION_NAME_END}",
    re.IGNORECASE | re.MULTILINE,
)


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
    the longest known name wins. So is one inside the direction a passage opens with
    ("► En direction de Saint André Chemin de Messines, les arrêts ...").
    """
    name = _comparable(stop_name)
    if len(name) < _MIN_NAME_LENGTH:
        return False
    pattern = _word_pattern(name)
    longer = [
        _word_pattern(other)
        for other in {_comparable(known) for known in known_names}
        if other != name and pattern.search(other)
    ]
    text = _spelled_out(text)
    ignored = [*longer, *_direction_patterns(text)]
    for raw_sentence in _SENTENCE_BREAK.split(text):
        sentence = normalize(raw_sentence)
        covered = [match.span() for other in ignored for match in other.finditer(sentence)]
        for found in pattern.finditer(sentence):
            if any(start <= found.start() and found.end() <= end for start, end in covered):
                continue
            before, after = sentence[: found.start()], sentence[found.end() :]
            if _REPLACEMENT.search(before) or _DIRECTION_BEFORE.search(before):
                continue
            if _CLOSURE_AFTER.search(after) or _CLOSURE_BEFORE.search(before):
                return True
    return False


def _direction_patterns(text: str) -> list[re.Pattern[str]]:
    """The directions opening a passage, with the words before them, to find in a normalised sentence.

    A direction holding a closure phrase ran into the statement ("En direction de Lille le
    terminus X n'est pas desservi"): it is left out, X is closed.
    """
    names = (normalize(match["name"]) for match in _DIRECTION.finditer(text))
    return [
        re.compile(rf"\b(?:direction de|vers) {re.escape(name)}\b") for name in names if not _CLOSURE_AFTER.search(name)
    ]


def _spelled_out(text: str) -> str:
    """Abbreviations written out, initials without dots: a dot left in ``text`` ends a sentence."""
    for abbreviation, full in _ABBREVIATIONS:
        text = abbreviation.sub(full, text)
    text = _INITIALS.sub(lambda initials: initials[0].replace(".", ""), text)
    return _INITIAL.sub(r"\1 ", text)


def _comparable(name: str) -> str:
    return normalize(_spelled_out(name))


def directions(text: str) -> tuple[str, ...]:
    """The directions a message is restricted to, as written; empty when it names none."""
    names = (name.strip() for match in _DIRECTION.finditer(text) for name in match["name"].split("/"))
    return tuple(dict.fromkeys(name for name in names if name))


def concerns_destination(disruption: Disruption, destination: str, *, other_destinations: Iterable[str] = ()) -> bool:
    """Whether a line message concerns the departures towards ``destination``.

    False only when every direction the message names is one of ``other_destinations``
    (the line's other destinations at the stop, from live departures): a message naming
    no direction, ``destination``, or a direction not known there, is kept.
    """
    return _concerns(directions(disruption.text), destination, other_destinations)


def cancelled_from(
    disruptions: Iterable[Disruption], stop: Stop, *, line_codes: Iterable[str] | None = None
) -> list[CancelledDeparture]:
    """The cancelled departures leaving from the stop, on ``line_codes`` (default: its lines).

    The origin must be the stop's name, as closures compare names (initials, "V. d'Ascq"):
    a town ("Roubaix vers Lille") is no stop.
    """
    lines = set(stop.line_codes if line_codes is None else line_codes)
    names = {_comparable(name) for name in _names(stop)}
    return [
        cancelled
        for disruption in disruptions
        if disruption.line_code in lines
        for cancelled in cancelled_departures(disruption)
        if _origin(cancelled.origin) in names
    ]


def _origin(name: str) -> str:
    comparable = _comparable(name)
    return _ORIGINS.get(comparable, comparable)


def departs_towards(cancelled: CancelledDeparture, destination: str, *, other_destinations: Iterable[str] = ()) -> bool:
    """Whether a cancelled departure is one towards ``destination``, as :func:`concerns_destination`.

    Without a destination in the text, it is one of every destination of the line there.
    """
    names = (cancelled.destination,) if cancelled.destination else ()
    return _concerns(names, destination, other_destinations)


def _concerns(names: tuple[str, ...], destination: str, other_destinations: Iterable[str]) -> bool:
    if not names or any(_same_place(name, destination) for name in names):
        return True
    others = list(other_destinations)
    return not all(any(_same_place(name, other) for other in others) for name in names)


def _same_place(first: str, second: str) -> bool:
    """Whether two names agree word for word as far as the shorter goes, in any order.

    "Wattignies" and "WATTIGNIES MARAIS" agree; so do abbreviations ("4 CANTONS STADE P.
    MAUROY" against "4 Cantons Stade Pierre Mauroy").
    """
    shorter, longer = sorted((normalize(first).split(), normalize(second).split()), key=len)
    return bool(shorter) and all(any(_same_word(word, other) for other in longer) for word in shorter)


def _same_word(first: str, second: str) -> bool:
    """Equal, or one is an abbreviation of the other ("p" for "pierre", "hipp" for "hippodrome")."""
    return first.startswith(second) or second.startswith(first)


def _word_pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"\b{re.escape(name)}\b")


def _names(stop: Stop) -> set[str]:
    return {name for name in (stop.name, *(quay.name for quay in stop.quays)) if name}
