"""Cancelled departures, read from the messages that announce them (real texts, 2026-12-04 to 2026-12-12)."""

from __future__ import annotations

from datetime import datetime

import pytest
from pyilevia import CancelledDeparture, Disruption, cancelled_departures
from pyilevia._time import PARIS


def _message(text: str, modified: str, line: str = "71") -> Disruption:
    """A message as the feed gives it: Paris time suffixed Z."""
    return Disruption.from_dict(
        {
            "identifiant_perturbation": "test",
            "cible": f"ILEVIA:LineRef::{line}:LOC",
            "message": text,
            "date_modification": modified,
        }
    )


def _at(day: int, hour: int, minute: int, month: int = 12) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=PARIS)


def _read(text: str, modified: str) -> list[tuple[str, str | None, datetime]]:
    return [(c.origin, c.destination, c.departs_at) for c in cancelled_departures(_message(text, modified))]


@pytest.mark.parametrize(
    ("text", "modified", "expected"),
    [
        (
            "Ce 09/12, le départ suivant n'est pas réalisé :► Tourcoing Centre vers Gare Lille Flandres : 10h41",
            "2026-12-09T10:36:45Z",
            [("Tourcoing Centre", "Gare Lille Flandres", _at(9, 10, 41))],
        ),
        (
            "Ce 09/12, les départs suivants ne sont pas réalisés :▶ Tourcoing Centre : 7h25▶ Wasquehal Jean Paul "
            "Sarte : 8h17",
            "2026-12-09T07:41:01Z",
            [("Tourcoing Centre", None, _at(9, 7, 25)), ("Wasquehal Jean Paul Sarte", None, _at(9, 8, 17))],
        ),
        (
            "Ce 07/12, votre ligne ne réalise pas le départ prévu à 23h08 de Villeneuve d'Ascq Hôtel de Ville.",
            "2026-12-07T23:48:59Z",
            [("Villeneuve d'Ascq Hôtel de Ville", None, _at(7, 23, 8))],
        ),
        (
            # Announced in the morning for the evening; a trailing sentence after the time.
            "Le lundi 07 décembre, en raison de travaux, le départ suivant n'est pas réalisé :▶ Leers Centre "
            "Commercial vers 4 Cantons Stade P. Mauroy : 20h15.Dernier départ avancé à 19h18.",
            "2026-12-07T04:00:00Z",
            [("Leers Centre Commercial", "4 Cantons Stade P. Mauroy", _at(7, 20, 15))],
        ),
        (
            # A dash instead of a bullet; towns, not stops.
            "Ce 04/12,le départ suivant n'est pas réalisé-Roubaix vers Lille : 11h04",
            "2026-12-04T11:00:30Z",
            [("Roubaix", "Lille", _at(4, 11, 4))],
        ),
        (
            "Ce vendredi 4/12, le départ suivant n'est pas réalisé :▶De Wervicq Curie vers Armentières J. Rostand : "
            "06h55.",
            "2026-12-04T04:00:00Z",
            [("Wervicq Curie", "Armentières J. Rostand", _at(4, 6, 55))],
        ),
        (
            "Ce vendredi 4/12, le départ suivant n'est pas réalisé :▶ de Gare Lille Europe vers Comines Gare : 07h00",
            "2026-12-04T04:00:00Z",
            [("Gare Lille Europe", "Comines Gare", _at(4, 7, 0))],
        ),
        (
            # Dashes right after the colon and between departures.
            "Ce 11/12, les départs suivants ne sont pas réalisés :-Lille Flandres vers Eurotéléport : 12h42"
            "-Eurotéléport vers Lille : 13h16.Relance à Buisson vers Lille à 13h34.",
            "2026-12-11T10:54:54Z",
            [("Lille Flandres", "Eurotéléport", _at(11, 12, 42)), ("Eurotéléport", "Lille", _at(11, 13, 16))],
        ),
        (
            # Several times per departure.
            "Ce 11/12, les départs suivants ne sont pas réalisés :-Gare Lille Flandres vers Tourcoing : "
            "13h17/14h27/15h37-Tourcoing Centre vers Lille : 13h51/15h01/16h17-Gare Lille Flandres vers "
            "Eurotéléport : 16h54/18h14-Eurotéléport vers Lille : 17h36.",
            "2026-12-11T12:18:06Z",
            [
                ("Gare Lille Flandres", "Tourcoing", _at(11, 13, 17)),
                ("Gare Lille Flandres", "Tourcoing", _at(11, 14, 27)),
                ("Gare Lille Flandres", "Tourcoing", _at(11, 15, 37)),
                ("Tourcoing Centre", "Lille", _at(11, 13, 51)),
                ("Tourcoing Centre", "Lille", _at(11, 15, 1)),
                ("Tourcoing Centre", "Lille", _at(11, 16, 17)),
                ("Gare Lille Flandres", "Eurotéléport", _at(11, 16, 54)),
                ("Gare Lille Flandres", "Eurotéléport", _at(11, 18, 14)),
                ("Eurotéléport", "Lille", _at(11, 17, 36)),
            ],
        ),
        (
            # "ne réalise pas les départs suivants", "et" between times, the replacement departure not read.
            "Ce 12/12, le tramway ne réalise pas les départs suivants :- de Tourcoing Centre vers Gare Lille "
            "Flandres : 06h36 et 08h28 (réalisé à 08h51 de Buisson vers Gare Lille Flandres)- de Gare Lille Flanres "
            "vers Tourcoing Centre : 07h54 et 07h12 (réalisé à 07h20 de Brossolette vers Tourcoing Centre)- de "
            "Eurotéléport vers Gare Lille Flandres : 10h49 et 11h59 (réalisé à 12h22 de Buisson vers Gare Lille "
            "Flandres)- De Gare Lille Flandres vers Eurotéléport : 11h25",
            "2026-12-12T07:09:54Z",
            [
                ("Tourcoing Centre", "Gare Lille Flandres", _at(12, 6, 36)),
                ("Tourcoing Centre", "Gare Lille Flandres", _at(12, 8, 28)),
                ("Gare Lille Flanres", "Tourcoing Centre", _at(12, 7, 54)),
                ("Gare Lille Flanres", "Tourcoing Centre", _at(12, 7, 12)),
                ("Eurotéléport", "Gare Lille Flandres", _at(12, 10, 49)),
                ("Eurotéléport", "Gare Lille Flandres", _at(12, 11, 59)),
                ("Gare Lille Flandres", "Eurotéléport", _at(12, 11, 25)),
            ],
        ),
    ],
)
def test_real_messages(text, modified, expected):
    assert _read(text, modified) == expected


def test_the_date_of_the_text_wins():
    """Announced the day before: the departure is on the day the text gives."""
    text = "Ce 10/12, le départ suivant n'est pas réalisé :► Tourcoing Centre : 6h05"
    assert _read(text, "2026-12-09T22:00:00Z") == [("Tourcoing Centre", None, _at(10, 6, 5))]


def test_without_a_date_the_day_of_publication():
    text = "Le départ suivant n'est pas réalisé :► Tourcoing Centre : 18h05"
    assert _read(text, "2026-12-09T16:00:00Z") == [("Tourcoing Centre", None, _at(9, 18, 5))]


def test_across_the_new_year():
    text = "Ce 02/01, le départ suivant n'est pas réalisé :► Tourcoing Centre : 6h05"
    assert _read(text, "2026-12-31T20:00:00Z") == [("Tourcoing Centre", None, datetime(2027, 1, 2, 6, 5, tzinfo=PARIS))]


@pytest.mark.parametrize(
    "text",
    [
        # A deviation, a closure, a timetable: no cancelled departure.
        "Actuellement, en raison de travaux, votre ligne est déviée : ► En direction de Wambrechies, l'arrêt Les "
        "Platanes n'est pas desservi.",
        "Vendredi 11 décembre, de 18h30 à 23h00 environ, en raison de l'Urban Trail de Tourcoing :Le terminus "
        "Tourcoing Centre n'est pas desservi. Dernier départ de Tourcoing Centre vers Gare Lille Flandres : 18h29",
        "En raison d'un défaut sur une rame, la ligne 2 du métro est interrompue jusque 08h 40 environ.",
    ],
)
def test_other_messages(text):
    assert cancelled_departures(_message(text, "2026-12-09T08:00:00Z")) == []


def test_keeps_its_message():
    text = "Ce 09/12, le départ suivant n'est pas réalisé :► Tourcoing Centre : 7h25"
    message = _message(text, "2026-12-09T07:00:00Z")
    [cancelled] = cancelled_departures(message)
    assert cancelled == CancelledDeparture(message, "Tourcoing Centre", _at(9, 7, 25))
    assert cancelled.has_left(_at(9, 7, 25))
    assert not cancelled.has_left(_at(9, 7, 24))


def test_no_publication_time():
    text = "Le départ suivant n'est pas réalisé :► Tourcoing Centre : 7h25"
    message = Disruption.from_dict({"cible": "ILEVIA:LineRef::71:LOC", "message": text})
    assert cancelled_departures(message) == []
