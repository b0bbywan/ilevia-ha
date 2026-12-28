"""Incidents in progress, on real messages (collected from the feed, dates in Paris time)."""

from __future__ import annotations

from datetime import datetime

import pytest
from pyilevia import Disruption, IncidentKind, closed_station, parse_incident
from pyilevia._time import PARIS


def _message(text: str, published: str, line: str = "ME1") -> Disruption:
    """A message as the feed gives it: Paris time wrongly suffixed Z."""
    return Disruption.from_dict(
        {
            "identifiant_perturbation": "test",
            "cible": f"ILEVIA:LineRef::{line}:LOC",
            "type_perturbation": "Information",
            "message": text,
            "date_modification": f"{published}Z",
        }
    )


def _paris(day: int, hour: int, minute: int, month: int = 12) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=PARIS)


# 2026-12-05, collected.
RAME = (
    "En raison d'un défaut sur une rame , la ligne 1 du métro est interrompue jusque 13h 55 environ. "
    'Calculez votre trajet alternatif dans la rubrique "itinéraire". '
    "ilévia vous prie de l'excuser pour la gêne occasionnée."
)
RALENTIE = (
    "En raison d'un incident technique, la ligne 1 du métro est ralentie jusque 05h15 environ. "
    "Merci de votre compréhension."
)
# 2026-08-29, Wayback Machine snapshot of the feed.
PORTE = (
    "En raison d'un défaut de porte, la ligne 2 du métro est interrompue entre les stations LES PRES-EDGARD PISANI "
    "et C.H. DRON en direction de C.H. DRON jusque 22h 55 environ. "
    "ilévia vous prie de l'excuser pour la gêne occasionnée."
)
PORTE_UPDATE = (
    "En raison d'un défaut de porte, la ligne 2 du métro est interrompue uniquement en direction de C.H. DRON "
    "jusque 22h 55 environ. ilévia vous prie de l'excuser pour le gêne occasionnée."
)

# 2026-12-06, collected: published at 22:30, as it began.
ESSAIS = (
    "🚧 INTERRUPTION DE LA LIGNE 1 DU MÉTRO 🚧\n"
    "Essais Alstom en cours :\n"
    "► interruption de 22h30 à la fin de service. Bus relais à disposition.\n"
    "ℹ Retrouvez l’ensemble des informations, y compris l'emplacement et les horaires de passage des bus "
    "relais, sur la page dédiée de notre site internet en cliquant[ici]"
)

# 2026-12-18, collected: published after "jusque 10h 18/12/2026 10:50", the last announced end.
TOUJOURS = (
    "L'interruption sur la ligne 1 du métro est toujours en cours. Nos équipes sont pleinement mobilisées à la "
    "résolution de l’incident et procèdent à l'ajustement de la durée de la perturbation. Calculez votre trajet "
    'alternatif dans la rubrique "itinéraire". Nous vous tenons informés dans les meilleurs délais et vous remercions '
    "pour votre patience."
)


class TestStillInProgress:
    def test_interrupted_two_hours_at_most(self):
        incident = parse_incident(_message(TOUJOURS, "2026-12-18T10:59:42.277"))
        assert incident is not None
        assert incident.kind is IncidentKind.INTERRUPTED
        assert incident.open_ended
        assert not incident.is_over(_paris(18, 12, 59))
        assert incident.is_over(_paris(18, 13, 0))
        assert incident.cause is None and incident.section is None and incident.direction is None

    def test_other_incidents_announce_their_end(self):
        for text, published in ((RAME, "2026-12-05T13:32:00"), (ESSAIS, "2026-12-06T22:30:00")):
            incident = parse_incident(_message(text, published))
            assert incident is not None and not incident.open_ended


class TestToEndOfService:
    def test_interrupted_from_tonight_to_the_morning(self):
        incident = parse_incident(_message(ESSAIS, "2026-12-06T22:30:00"))
        assert incident is not None
        assert incident.kind is IncidentKind.INTERRUPTED
        assert incident.since == _paris(6, 22, 30)
        assert incident.until == _paris(7, 5, 0)
        assert incident.until_end_of_service
        assert incident.cause == "Essais Alstom en cours"
        assert incident.section is None and incident.direction is None

    def test_announced_before_it_starts(self):
        incident = parse_incident(_message(ESSAIS, "2026-12-06T22:10:00"))
        assert incident is not None
        assert not incident.has_started(_paris(6, 22, 29))
        assert incident.next_change(_paris(6, 22, 29)) == _paris(6, 22, 30)
        assert incident.has_started(_paris(6, 22, 30))
        assert incident.next_change(_paris(6, 22, 30)) == _paris(7, 5, 0)

    def test_republished_after_midnight(self):
        """Republished at 01:10, it is still the interruption that began at 22:30 the evening before."""
        incident = parse_incident(_message(ESSAIS, "2026-12-07T01:10:00"))
        assert incident is not None
        assert incident.since == _paris(6, 22, 30)
        assert not incident.is_over(_paris(7, 4, 59))
        assert incident.is_over(_paris(7, 5, 0))

    def test_republished_the_next_morning(self):
        incident = parse_incident(_message(ESSAIS, "2026-12-07T04:45:00"))
        assert incident is not None and incident.is_over(_paris(7, 5, 0))

    def test_without_cause(self):
        text = "► interruption uniquement de 21h à la fin du service."
        incident = parse_incident(_message(text, "2026-12-06T20:50:00"))
        assert incident is not None
        assert incident.since == _paris(6, 21, 0)
        assert incident.cause is None

    def test_dated_closure_is_not_tonight(self):
        """Planned for given days: not read (yet)."""
        text = ESSAIS.replace(
            "Essais Alstom en cours :", "la ligne 1 du métro ne circulera pas :\nLes dimanches 6 et 13"
        )
        assert parse_incident(_message(text, "2026-12-06T04:45:00")) is None

    def test_real_time_incidents_have_no_start(self):
        incident = parse_incident(_message(RAME, "2026-12-05T13:38:00"))
        assert incident is not None
        assert incident.since is None and not incident.until_end_of_service
        assert incident.has_started(_paris(5, 13, 0))
        assert incident.next_change(_paris(5, 13, 40)) == _paris(5, 13, 55)


class TestParseIncident:
    def test_interrupted_line(self):
        incident = parse_incident(_message(RAME, "2026-12-05T13:38:00"))
        assert incident is not None
        assert incident.kind is IncidentKind.INTERRUPTED
        assert incident.until == _paris(5, 13, 55)
        assert incident.cause == "défaut sur une rame"
        assert incident.section is None
        assert incident.direction is None

    def test_slowed_line(self):
        incident = parse_incident(_message(RALENTIE, "2026-12-05T05:04:00"))
        assert incident is not None
        assert incident.kind is IncidentKind.SLOWED
        assert incident.until == _paris(5, 5, 15)
        assert incident.cause == "incident technique"

    def test_section_and_direction(self):
        incident = parse_incident(_message(PORTE, "2026-08-29T22:42:00", line="ME2"))
        assert incident is not None
        assert incident.section == ("LES PRES-EDGARD PISANI", "C.H. DRON")
        assert incident.direction == "C.H. DRON"
        assert incident.until == _paris(29, 22, 55, month=8)
        assert incident.cause == "défaut de porte"

    def test_direction_only(self):
        incident = parse_incident(_message(PORTE_UPDATE, "2026-08-29T22:44:00", line="ME2"))
        assert incident is not None
        assert incident.section is None
        assert incident.direction == "C.H. DRON"

    def test_html_message(self):
        incident = parse_incident(_message(f"<p><b>Info</b> : {RAME}</p>", "2026-12-05T13:38:00"))
        assert incident is not None and incident.until == _paris(5, 13, 55)

    def test_end_after_midnight(self):
        text = "En raison d'un incident technique, la ligne 1 du métro est interrompue jusque 00h30 environ."
        incident = parse_incident(_message(text, "2026-12-05T23:50:00"))
        assert incident is not None and incident.until == _paris(6, 0, 30)

    def test_republished_after_its_end(self):
        """Republished in the night, "jusque 23h00" is the evening before, not the coming one."""
        text = "En raison d'un incident technique, la ligne 1 du métro est interrompue jusque 23h00 environ."
        incident = parse_incident(_message(text, "2026-12-06T03:12:00"))
        assert incident is not None and incident.until == _paris(5, 23, 0)

    def test_hour_without_minutes(self):
        text = "En raison d'un défaut du pilote automatique, la ligne 1 du métro est interrompue jusque 22h environ."
        incident = parse_incident(_message(text, "2026-12-03T21:10:00"))
        assert incident is not None and incident.until == _paris(3, 22, 0)
        assert incident.cause == "défaut du pilote automatique"

    def test_end_without_space(self):
        """2026-12-12, collected: "jusque06h 30"."""
        text = (
            "En raison d'un défaut sur le pilote automatique, la ligne 1 du métro est interrompue jusque06h 30 "
            "environ. Des bus relais sont à votre disposition."
        )
        incident = parse_incident(_message(text, "2026-12-12T05:42:48"))
        assert incident is not None and incident.until == _paris(12, 6, 30)

    def test_end_with_a_date_stamp(self):
        """2026-12-12, collected: a template glitch, the stamp is the end, not "07h 12"."""
        text = (
            "En raison d'un défaut sur une rame, la ligne 2 du métro est interrompue entre les stations V. D ASCQ "
            "JEAN JAURES et LOMME SAINT PHILIBERT jusque 07h 12/12/2026 07:30:00 environ. ilévia vous prie de "
            "l'excuser pour la gêne occasionnée."
        )
        incident = parse_incident(_message(text, "2026-12-12T07:31:43", line="ME2"))
        assert incident is not None
        assert incident.until == _paris(12, 7, 30)
        assert incident.section == ("V. D ASCQ JEAN JAURES", "LOMME SAINT PHILIBERT")

    def test_is_over(self):
        incident = parse_incident(_message(RAME, "2026-12-05T13:38:00"))
        assert incident is not None
        assert not incident.is_over(_paris(5, 13, 54))
        assert incident.is_over(_paris(5, 13, 55))

    @pytest.mark.parametrize(
        "text",
        [
            # Planned closure: no real-time phrasing.
            "🚧 INTERRUPTIONS DE LA LIGNE 1 DU METRO 🚧 la ligne 1 du métro ne circulera pas : Les dimanches 6 et "
            "13 décembre ► interruption uniquement de 22h30 à la fin de service.",
            # Companions of an interruption.
            "En cas d'activation, les Bus Relais Métro ne desservent pas la station : ► Rihour => report à Gare "
            "Lille Flandres ou à République Beaux Arts.",
            "LORS DES INTERRUPTIONS DE LA LIGNE 1 DU METRO 👉 L'arrêt Rihour n'est pas desservi et reporté à la "
            "Gare Lille Flandres.",
            # Interrupted, but no announced end.
            "En raison d'un défaut de porte, la ligne 2 du métro est interrompue entre les stations A et B.",
            # A bus detour.
            "Actuellement , en raison d'un stationnement gênant , votre ligne est déviée : ► En direction de "
            "Marquette les Voiles , les arrêts Lycée Louis Pasteur, Thionville et Caserne Kléber ne sont pas "
            "desservis.",
        ],
    )
    def test_not_an_incident(self, text):
        assert parse_incident(_message(text, "2026-12-05T10:00:00")) is None

    def test_no_publication_time(self):
        message = Disruption.from_dict({"cible": "ILEVIA:LineRef::ME1:LOC", "message": RAME})
        assert parse_incident(message) is None


# 2026-12-19, collected: the space after the name is missing in the feed.
RIHOUR = (
    "La station de métro RIHOURest actuellement non desservie. Merci de vous reporter sur les stations attenantes. "
    "ilévia vous prie de l'excuser pour la gêne occasionnée."
)


class TestClosedStation:
    @pytest.mark.parametrize("name", ["RIHOUR", "GAMBETTA", "WAZEMMES"])
    def test_name_glued_to_the_verb(self, name):
        message = _message(RIHOUR.replace("RIHOUR", name), "2026-12-19T11:01:32")
        assert closed_station(message) == name

    def test_name_with_spaces_and_dots(self):
        message = _message(RIHOUR.replace("RIHOURest", "C.H. DRON est"), "2026-12-19T11:01:32", line="ME2")
        assert closed_station(message) == "C.H. DRON"

    def test_after_a_cause(self):
        """The wording of the operator's website for the same closure, without "actuellement" before the verb."""
        text = (
            "Actuellement, en raison d'une demande des forces de l'ordre, la station de métro RIHOUR est non "
            "desservie. Nous vous invitons à vous reporter sur les stations attenantes."
        )
        assert closed_station(_message(text, "2026-12-19T11:01:00")) == "RIHOUR"

    def test_only_the_station_not_served(self):
        text = "La station de métro FIVES est ouverte. La station de métro RIHOUR est actuellement non desservie."
        assert closed_station(_message(text, "2026-12-19T11:01:32")) == "RIHOUR"

    @pytest.mark.parametrize(
        "text",
        [
            RAME,
            # Planned for a given day: not closed now.
            "Le dimanche 13 décembre, la station de métro RIHOUR est non desservie.",
            # Relay buses, and a bus stop named after the station.
            "En cas d'activation, les Bus Relais Métro ne desservent pas la station : ► Rihour => report à Gare "
            "Lille Flandres ou à République Beaux Arts.",
            "LORS DES INTERRUPTIONS DE LA LIGNE 1 DU METRO 👉 L'arrêt Rihour n'est pas desservi et reporté à la "
            "Gare Lille Flandres.",
        ],
    )
    def test_no_closed_station(self, text):
        assert closed_station(_message(text, "2026-12-05T10:00:00")) is None
