"""Typed models for the ilévia open data collections.

Every model parses tolerantly with ``from_dict`` (the ``properties`` of a GeoJSON
feature): unknown keys are ignored, missing ones fall back to defaults.

Line codes come in two flavours. ``prochains_passages`` uses the **public** code
(``TRAM``, ``L5``, ``14``) while ``perturbations`` and ``physical_stop`` use the
**internal** one (``71``, ``ME1`` for metro line 1, ``RME1`` for its relay bus B1).
:class:`LineCatalog`, built from ``couleurs_lignes``, maps one to the other.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from ._text import extract_links, html_to_text, normalize, split_summary
from ._time import parse_local_datetime, parse_sort_key_datetime


class TransportMode(StrEnum):
    """Transport mode of a line or a quay."""

    BUS = "bus"
    TRAM = "tram"
    METRO = "metro"
    UNKNOWN = "unknown"

    @classmethod
    def parse(cls, value: Any) -> TransportMode:
        """Map ``couleurs_lignes.mode_transport`` (``BUS``) or ``physical_stop`` codes (``B``)."""
        return _MODES.get(str(value or "").strip().upper(), cls.UNKNOWN)


_MODES = {
    "BUS": TransportMode.BUS,
    "B": TransportMode.BUS,
    "TRAMWAY": TransportMode.TRAM,
    "TRAM": TransportMode.TRAM,
    "T": TransportMode.TRAM,
    "METRO": TransportMode.METRO,
    "M": TransportMode.METRO,
}


def _str(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _opt_str(value: Any) -> str | None:
    return _str(value) or None


def _float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _color(value: Any) -> str | None:
    raw = _str(value).lstrip("#")
    return f"#{raw.upper()}" if len(raw) == 6 else None


def _codes(value: Any) -> tuple[str, ...]:
    """Split ``physical_stop``'s comma-separated line lists (``"14,50,51"``)."""
    return tuple(code for code in (part.strip() for part in _str(value).split(",")) if code)


@dataclass(frozen=True, slots=True)
class Line:
    """A line of the network (``couleurs_lignes``)."""

    code: str
    public_code: str
    mode: TransportMode
    color: str | None = None
    text_color: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Line:
        code = _str(data.get("code_ligne"))
        return cls(
            code=code,
            public_code=_str(data.get("code_ligne_public")) or code,
            mode=TransportMode.parse(data.get("mode_transport")),
            color=_color(data.get("couleur_fond_hexadecimal")),
            text_color=_color(data.get("couleur_texte_hexadecimal")),
        )


class LineCatalog:
    """All lines, addressable by internal or public code (a one-to-one mapping)."""

    def __init__(self, lines: Iterable[Line]) -> None:
        self._by_code = {line.code: line for line in lines if line.code}
        self._by_public = {line.public_code: line for line in self._by_code.values()}

    def get(self, code: str) -> Line | None:
        """Line by internal code (``71``, ``ME1``)."""
        return self._by_code.get(code)

    def by_public_code(self, public_code: str) -> Line | None:
        """Line by public code (``TRAM``, ``M1``), as used by departures."""
        return self._by_public.get(public_code)

    def __iter__(self) -> Iterator[Line]:
        return iter(self._by_code.values())

    def __len__(self) -> int:
        return len(self._by_code)

    def __contains__(self, code: object) -> bool:
        return code in self._by_code


@dataclass(frozen=True, slots=True)
class Quay:
    """A physical stop (``physical_stop``): one side of the street, one platform."""

    code: str
    stop_code: str
    name: str
    short_name: str
    street: str
    commune: str
    mode: TransportMode
    line_codes: tuple[str, ...]
    public_line_codes: tuple[str, ...]
    latitude: float | None = None
    longitude: float | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Quay:
        street = " ".join(part for part in (_str(data.get("type_voirie")), _str(data.get("rue"))) if part)
        return cls(
            code=_str(data.get("code_arret_physique")),
            stop_code=_str(data.get("code_arret_commercial")),
            name=_str(data.get("nom_commercial_arret")),
            short_name=_str(data.get("nom_court")),
            street=street,
            commune=_str(data.get("commune")),
            mode=TransportMode.parse(data.get("code_mode_de_transport")),
            line_codes=_codes(data.get("code_ligne")),
            public_line_codes=_codes(data.get("code_ligne_public")),
            latitude=_float(data.get("y")),
            longitude=_float(data.get("x")),
        )


@dataclass(frozen=True, slots=True)
class Stop:
    """A commercial stop: the quays sharing a name and a ``code_arret_commercial``."""

    code: str
    name: str
    communes: tuple[str, ...]
    quays: tuple[Quay, ...]

    @property
    def quay_codes(self) -> tuple[str, ...]:
        return tuple(quay.code for quay in self.quays)

    @property
    def line_codes(self) -> tuple[str, ...]:
        """Internal codes of the lines serving any quay, sorted."""
        return tuple(sorted({code for quay in self.quays for code in quay.line_codes}))

    @property
    def public_line_codes(self) -> tuple[str, ...]:
        """Public codes of the lines serving any quay, sorted."""
        return tuple(sorted({code for quay in self.quays for code in quay.public_line_codes}))

    @classmethod
    def group(cls, quays: Iterable[Quay]) -> list[Stop]:
        """Group quays by commercial stop, sorted by name then code."""
        by_stop: dict[str, list[Quay]] = {}
        for quay in quays:
            if quay.stop_code:
                by_stop.setdefault(quay.stop_code, []).append(quay)
        stops = [
            cls(
                code=code,
                name=members[0].name,
                communes=tuple(sorted({quay.commune for quay in members if quay.commune})),
                quays=tuple(sorted(members, key=lambda quay: quay.code)),
            )
            for code, members in by_stop.items()
        ]
        return sorted(stops, key=lambda stop: (stop.name, stop.code))


@dataclass(frozen=True, slots=True)
class Departure:
    """An estimated departure (``prochains_passages``)."""

    quay: str
    station_id: str
    stop_name: str
    line: str
    """Public line code (``TRAM``, ``L5``): resolve it with :meth:`LineCatalog.by_public_code`."""
    destination: str
    departs_at: datetime
    updated_at: datetime | None = None
    commune: str | None = None

    @property
    def destination_key(self) -> str:
        """Normalised destination, to match a followed line + destination pair."""
        return destination_key(self.destination)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Departure | None:
        """Parse a departure; ``None`` when it carries no usable time."""
        departs_at = parse_sort_key_datetime(data.get("cle_tri")) or parse_local_datetime(
            data.get("heure_estimee_depart")
        )
        if departs_at is None:
            return None
        return cls(
            quay=_str(data.get("code_arret_physique")),
            station_id=_str(data.get("identifiant_station")),
            stop_name=_str(data.get("nom_station")),
            line=_str(data.get("code_ligne")),
            destination=_str(data.get("sens_ligne")),
            departs_at=departs_at,
            updated_at=parse_local_datetime(data.get("date_modification")),
            commune=_opt_str(data.get("commune")),
        )


def destination_key(destination: str) -> str:
    """A destination as compared between departures and followed pairs.

    The feed writes ``sens_ligne`` in capitals without accents ("WATTIGNIES
    MARAIS"): case, accents and punctuation are ignored. Also for destinations
    typed by hand.
    """
    return normalize(destination)


def upcoming(departures: Iterable[Departure], now: datetime) -> list[Departure]:
    """Departures not gone yet at ``now``, soonest first.

    The feed keeps departed trips for a while, and a list fetched a minute ago
    goes stale between two polls: entities should re-apply this when they render.
    """
    return sorted(
        (departure for departure in departures if departure.departs_at >= now),
        key=lambda departure: (departure.departs_at, departure.line, departure.destination),
    )


def parse_reference(value: str) -> tuple[str, str | None]:
    """Split an ``ILEVIA:LineRef::ME1:LOC`` reference into its type and code.

    Returns ``("LineRef", "ME1")``; ``("", None)`` when it is not a reference.
    """
    parts = value.split(":")
    if len(parts) < 3:
        return "", None
    inner = parts[2:-1] if parts[-1] == "LOC" else parts[2:]
    code = next((part for part in reversed(inner) if part), None)
    return parts[1], code


@dataclass(frozen=True, slots=True)
class Disruption:
    """A traffic information message (``perturbations``)."""

    id: str
    message_id: str
    kind: str
    target: str
    target_type: str
    target_code: str | None
    message_html: str
    text: str
    links: tuple[str, ...]
    expires_at: datetime | None = None
    """End of the message's publication, *not* of the disruption: the API sets
    ``heure_fin_prevue`` to ``date_modification`` + 24 h and republishes daily.
    Whether the disruption is in effect is only told by the text ("les dimanches
    6 et 13 décembre", "en cas d'activation")."""
    updated_at: datetime | None = None

    @property
    def line_code(self) -> str | None:
        """Internal code of the targeted line, when the target is a line."""
        return self.target_code if self.target_type == "LineRef" else None

    @property
    def summary(self) -> str:
        """The first statement of the text, on one line: see :func:`split_summary`."""
        return split_summary(self.text)[0]

    @property
    def details(self) -> str:
        """What the text says after :attr:`summary` (empty when the summary says it all)."""
        return split_summary(self.text)[1]

    @property
    def targets_stop(self) -> bool:
        """The target is a stop rather than a line (``StopPointRef``, ``StopAreaRef``...)."""
        return self.target_type.startswith("Stop")

    def is_expired(self, now: datetime) -> bool:
        """Past its publication window: such messages linger in the collection."""
        return self.expires_at is not None and self.expires_at <= now

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Disruption:
        target = _str(data.get("cible"))
        target_type, target_code = parse_reference(target)
        message_html = _str(data.get("message"))
        return cls(
            id=_str(data.get("identifiant_perturbation")),
            message_id=_str(data.get("identifiant_message")),
            kind=_str(data.get("type_perturbation")),
            target=target,
            target_type=target_type,
            target_code=target_code,
            message_html=message_html,
            text=html_to_text(message_html),
            links=extract_links(message_html),
            expires_at=parse_local_datetime(data.get("heure_fin_prevue")),
            updated_at=parse_local_datetime(data.get("date_modification")),
        )
