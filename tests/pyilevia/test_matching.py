"""Which disruptions concern a line or a stop."""

from __future__ import annotations

from datetime import datetime

import pytest
from pyilevia import (
    Disruption,
    MatchSource,
    Quay,
    Stop,
    StopDisruption,
    distinct,
    for_line,
    for_stop,
    mentions_closed_stop,
    unexpired,
)
from pyilevia._time import PARIS


@pytest.fixture
def disruptions(props) -> list[Disruption]:
    return [Disruption.from_dict(row) for row in props("disruptions.json")]


def _text(disruptions: list[Disruption], fragment: str) -> str:
    return next(d.text for d in disruptions if fragment in d.text)


def _stop(code: str, name: str, quays: dict[str, str]) -> Stop:
    """A stop whose quays serve the given comma-separated internal line codes."""
    return Stop.group(
        Quay.from_dict(
            {
                "code_arret_commercial": code,
                "code_arret_physique": quay,
                "nom_commercial_arret": name,
                "code_ligne": lines,
            }
        )
        for quay, lines in quays.items()
    )[0]


def _disruption(target: str, message: str) -> Disruption:
    return Disruption.from_dict({"cible": target, "message": message, "identifiant_perturbation": "test"})


class TestMentionsClosedStop:
    """The text heuristic, on the messages recorded while designing it."""

    def test_skipped_stop(self, disruptions):
        text = _text(disruptions, "Rihour n'est pas desservi")
        assert mentions_closed_stop(text, "RIHOUR")

    def test_replacement_stop_is_not_closed(self, disruptions):
        text = _text(disruptions, "Rihour n'est pas desservi")
        assert not mentions_closed_stop(text, "GARE LILLE FLANDRES")

    def test_bullet_after_closure_sentence(self, disruptions):
        text = _text(disruptions, "ne desservent pas la station")
        assert mentions_closed_stop(text, "Rihour")
        assert not mentions_closed_stop(text, "Gare Lille Flandres")
        assert not mentions_closed_stop(text, "REPUBLIQUE BEAUX ARTS")

    def test_still_served_station(self, disruptions):
        text = _text(disruptions, "Villa Cavrois")
        assert not mentions_closed_stop(text, "VILLA CAVROIS")

    def test_cancelled_departure_is_not_a_closed_stop(self, disruptions):
        text = _text(disruptions, "Wervicq Curie")
        assert not mentions_closed_stop(text, "WERVICQ CURIE")
        assert not mentions_closed_stop(text, "ARMENTIERES J. ROSTAND")

    def test_alternatives_list_is_not_a_closure(self, disruptions):
        text = _text(disruptions, "solutions alternatives")
        for name in ("GARE LILLE FLANDRES", "PORTE DES POSTES", "PONT DE BOIS", "FIVES"):
            assert not mentions_closed_stop(text, name)

    @pytest.mark.parametrize(
        "text",
        [
            "Fermeture de l'arrêt Les Prés jusqu'au 12/12.",
            "La ligne 14 ne dessert pas l'arrêt Les Prés.",
            "L'arrêt LES PRES est déplacé au n°12 de la rue.",
            "Arrêt Les Prés supprimé, report à Mairie.",
            "► Les Prés => report à Mairie",
            "Les arrêts Les Prés et Mairie ne seront pas desservis.",
            "L’arrêt Les Prés n’est plus desservi.",
            "L'arrêt Les Prés est fermé.",
            "Neutralisation de l'arrêt Les Prés.",
        ],
    )
    def test_closure_phrasings(self, text):
        assert mentions_closed_stop(text, "LES PRES")

    @pytest.mark.parametrize(
        "text",
        [
            "Report de l'arrêt Mairie à l'arrêt Les Prés.",
            "Les Prés vers Marcq Ferme aux Oies : départ de 7h00 non réalisé.",
            "Travaux près de Les Prés. L'arrêt Mairie n'est pas desservi.",
            "L'arrêt Les Prés reste desservi.",
            "Les Présidents : arrêt non desservi",  # another stop, longer name
        ],
    )
    def test_not_a_closure(self, text):
        assert not mentions_closed_stop(text, "LES PRES")

    def test_too_short_names_are_ignored(self):
        assert not mentions_closed_stop("L'arrêt LYS n'est pas desservi.", "LYS")


class TestLongestKnownNameWins:
    """Stop names that start other stop names (GARE, MAIRIE, EGLISE exist in the referential)."""

    KNOWN = ("GARE", "GARE LILLE FLANDRES", "MAIRIE", "MAIRIE DE CROIX", "REPUBLIQUE BEAUX ARTS", "RIHOUR")

    @pytest.mark.parametrize(
        ("text", "name"),
        [
            ("L'arrêt Gare Lille Flandres n'est pas desservi.", "GARE"),
            ("L'arrêt Mairie de Croix n'est pas desservi.", "MAIRIE"),
            ("Fermeture de l'arrêt Mairie de Croix.", "MAIRIE"),
            ("L'arrêt République Beaux-Arts n'est pas desservi.", "REPUBLIQUE"),
        ],
    )
    def test_prefix_of_a_known_name(self, text, name):
        assert mentions_closed_stop(text, name)  # without the referential: the old false positive
        assert not mentions_closed_stop(text, name, known_names=self.KNOWN)

    def test_the_short_name_itself_still_matches(self):
        text = "L'arrêt Gare n'est pas desservi. Report à Gare Lille Flandres."
        assert mentions_closed_stop(text, "GARE", known_names=self.KNOWN)
        assert not mentions_closed_stop(text, "GARE LILLE FLANDRES", known_names=self.KNOWN)

    def test_both_in_one_sentence(self):
        text = "Les arrêts Gare Lille Flandres et Gare ne sont pas desservis."
        assert mentions_closed_stop(text, "GARE", known_names=self.KNOWN)
        assert mentions_closed_stop(text, "GARE LILLE FLANDRES", known_names=self.KNOWN)

    def test_for_stop_passes_known_names(self):
        gare = _stop("1", "GARE", {"WAM001": "9"})
        message = _disruption("ILEVIA:LineRef::9:LOC", "L'arrêt Gare Lille Flandres n'est pas desservi.")
        assert for_stop([message], gare) != []
        assert for_stop([message], gare, known_names=self.KNOWN) == []


class TestForLineAndUnexpired:
    def test_for_line(self, disruptions):
        metro = for_line(disruptions, "ME1")
        assert metro and all(d.line_code == "ME1" for d in metro)
        assert for_line(disruptions, "M1") == []  # public code: not a target

    def test_unexpired(self, disruptions, recorded_at):
        current = unexpired(disruptions, recorded_at)
        assert current and len(current) < len(disruptions)
        assert all(d.expires_at is None or d.expires_at > recorded_at for d in current)
        later = datetime(2030, 1, 1, tzinfo=PARIS)
        assert unexpired(disruptions, later) == [d for d in disruptions if d.expires_at is None]


class TestDistinct:
    def test_republished_message_is_kept_once(self, disruptions):
        # The same M1 text, republished on 03/12 and 04/12 under two ids.
        republished = [d for d in disruptions if "INTERRUPTIONS DE LA LIGNE 1" in d.text and d.line_code == "ME1"]
        assert len(republished) == 2
        kept = [d for d in distinct(disruptions) if d.text == republished[0].text and d.line_code == "ME1"]
        assert kept == [max(republished, key=lambda d: d.updated_at or datetime.min.replace(tzinfo=PARIS))]

    def test_newest_first(self, disruptions):
        updated = [d.updated_at for d in distinct(disruptions)]
        assert updated == sorted(updated, reverse=True)

    def test_same_text_on_two_lines_is_two_messages(self):
        text = "<b>Braderie</b> : le réseau s'adapte."
        assert (
            len(distinct([_disruption("ILEVIA:LineRef::ME1:LOC", text), _disruption("ILEVIA:LineRef::71:LOC", text)]))
            == 2
        )

    def test_text_compared_normalised(self):
        first = _disruption("ILEVIA:LineRef::ME1:LOC", "Ligne  interrompue.")
        second = _disruption("ILEVIA:LineRef::ME1:LOC", "<p>LIGNE interrompue</p>")
        assert len(distinct([first, second])) == 1


class TestForStop:
    def test_text_match_on_a_line_serving_the_stop(self):
        stop = _stop("1", "LES PRES", {"LPR001": "14,50", "LPR002": "14"})
        disruption = _disruption("ILEVIA:LineRef::14:LOC", "<p>L'arrêt <b>Les Prés</b> n'est pas desservi.</p>")
        assert for_stop([disruption], stop) == [StopDisruption(disruption, MatchSource.TEXT)]

    def test_lines_not_serving_the_stop_are_ignored(self):
        stop = _stop("1", "LES PRES", {"LPR001": "14"})
        disruption = _disruption("ILEVIA:LineRef::86:LOC", "L'arrêt Les Prés n'est pas desservi.")
        assert for_stop([disruption], stop) == []

    def test_line_codes_override(self):
        stop = _stop("1", "LES PRES", {"LPR001": "14,50"})
        disruption = _disruption("ILEVIA:LineRef::50:LOC", "L'arrêt Les Prés n'est pas desservi.")
        assert for_stop([disruption], stop, line_codes=["14"]) == []
        assert len(for_stop([disruption], stop, line_codes=["50"])) == 1

    @pytest.mark.parametrize("target", ["ILEVIA:StopPointRef:BP:LPR002:LOC", "ILEVIA:StopAreaRef::1:LOC"])
    def test_target_match(self, target):
        stop = _stop("1", "LES PRES", {"LPR001": "14", "LPR002": "14"})
        disruption = _disruption(target, "Travaux.")
        [match] = for_stop([disruption], stop)
        assert match.source is MatchSource.TARGET
        assert match.disruption is disruption

    def test_other_stop_target(self):
        stop = _stop("1", "LES PRES", {"LPR001": "14"})
        assert for_stop([_disruption("ILEVIA:StopPointRef:BP:XXX001:LOC", "L'arrêt Les Prés est fermé")], stop) == []

    def test_recorded_messages_flag_nothing_at_gare_lille_flandres(self, disruptions, props):
        gare = next(
            stop
            for stop in Stop.group(Quay.from_dict(row) for row in props("stops_flandres.json"))
            if stop.code == "920"
        )
        # Every line of the network, metro included: the station is only ever a replacement.
        assert for_stop(disruptions, gare, line_codes=[d.line_code for d in disruptions if d.line_code]) == []
