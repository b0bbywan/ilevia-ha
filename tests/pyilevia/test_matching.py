"""Which disruptions concern a line or a stop."""

from __future__ import annotations

from datetime import datetime

import pytest
from pyilevia import (
    CancelledDeparture,
    Disruption,
    MatchSource,
    Quay,
    Stop,
    StopDisruption,
    cancelled_departures,
    cancelled_from,
    concerns_destination,
    departs_towards,
    directions,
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


# Real messages, collected from the feed (2026-08 to 2026-12).
DEVIATION_14 = (
    "Actuellement, en raison d'un stationnement gênant , votre ligne est déviée :\n► En direction de Marquette les "
    "Voiles, les arrêts Lycée Louis Pasteur, Thionville et Caserne Kléber ne sont pas desservis.\nVous pouvez vous "
    "reporter aux arrêts Gare Lille Flandres et Ramadier."
)
TERMINUS_10 = (
    "Actuellement, en raison d’une intervention des forces de l'ordre, le terminus Gare Lille Flandres est déplacé rue "
    "des Cannoniers à l'arrêt de la ligne 14 en direction de Marquette les Voiles."
)
WORKS_L2 = (
    "Jusqu'au 31/12/26 inclus, en raison de travaux :► En direction de Loos les Oliveaux, les arrêts Barbusse, La "
    "Marlière, Châtelet et La Paix ne sont pas desservis. Vous pouvez vous reporter à l’arrêt Barbusse desservi en "
    "direction de Wattignies ou à l’arrêt provisoire situé rue des Frères Lumières.► En direction de Wattignies Centre "
    "Commercial, les arrêts Loos Les Oliveaux, Collège Descartes, La Paix et Châtelet ne sont pas desservis. Vous "
    "pouvez vous reporter à l’arrêt Loos les Oliveaux desservi en direction de Loos Les Oliveaux qui devient le "
    "terminus provisoire de votre ligne ou La Marlière."
)
CONCERT_L1 = (
    "Le 29/08/26 de 12h00 à la fin de service, uniquement pour les services desservant Wambrechies Château- en raison "
    "du d'un concert:► Vers Wambrechies Château,l'arrêt Wambrechies Château n'est pas desservi.Vous pouvez vous "
    "reporter à l'arrêt Petit Paradis (en direction de Château) qui devient le terminus provisoire.► Vers Fâches, les "
    "arrêts Wambrechies Petit paradis et Wambrechies Château ne sont pas desservis.Vous pouvez vous reporter à "
    "l'arrêt Pasteur."
)
WORKS_13 = (
    "Jusqu'au 30/08 inclus, en raison de travaux :► Vers V. d’Ascq Hôtel de Ville les arrêts Boulevard de Mons et "
    "Parmentier ne sont pas desservis.Vous pouvez vous reporter aux arrêts Campus,Faidherbe ainsi qu'à l'arrêt "
    "Boulevard de Mons en direction de Lille Five."
)
TRAM_SLOWED = (
    "Actuellement, en raison d'un incident voyageur, le trafic tramway est ralenti en direction de Roubaix/Tourcoing."
)
GAS_LEAK_15 = (
    "Actuellement, en raison d'une fuite de gaz, votre ligne est déviée : \n► En direction de Lille Porte de Douai, "
    "les arrêts Lesquin Cimetière, Ronchin République, Carnot, Ferrer, De Gaulle, 18-juin, Saint Venant et Destoop "
    "ne sont pas desservis.\n Vous pouvez vous reporter aux arrêts Petite Chapelle et Ronchin Mairie."
)
WORKS_C7 = (
    "Actuellement, en raison de travaux, votre ligne est déviée : \n► En direction de ZI Hellu Épine, l'arrêt PS de "
    "Lezennes n'est pas desservi.\n Vous pouvez vous reporter aux arrêts Ferry et Avenir."
)
RESCUE_18 = (
    "Actuellement, en raison d'une intervention des secours, votre ligne est déviée : \n► Dans les deux sens de "
    "circulation, l'arrêt V. d'Ascq Hôtel de Ville n'est pas desservi.\n Vous pouvez vous reporter à l'arrêt Valmy."
)
WORKS_18 = (
    "Actuellement, en raison de travaux, votre ligne est déviée : \n► En direction de V. d'Ascq Hôtel de Ville, "
    "l'arrêt PS de Lezennes n'est pas desservi.\n Vous pouvez vous reporter aux arrêts Lille Mont de Terre et Avenir."
)
# 2026-12-27: the direction is written with its town, the stop is "CHEMIN DE MESSINES".
WORKS_50 = (
    "Actuellement, en raison de travaux, votre ligne est déviée : \n► En direction de Saint André Chemin de Messines, "
    "les arrêts Hippodrome, Clemenceau Hippodrome et Buisson ne sont pas desservis.\n Vous pouvez vous reporter aux "
    "arrêts Marcq Piscine et Rouges Barres."
)


class TestDeviations:
    """Closed stops in the deviation messages (2026-12-07), whose passages open with a direction."""

    @pytest.mark.parametrize(
        ("text", "terminus"),
        [
            (GAS_LEAK_15, "LILLE PORTE DE DOUAI"),
            (WORKS_C7, "ZI HELLU - EPINE"),
            (DEVIATION_14, "MARQUETTE LES VOILES"),
            (WORKS_13, "VILLENEUVE D ASCQ HOTEL DE VILLE"),
            (WORKS_50, "CHEMIN DE MESSINES"),
            ("► En direction de Lille/Roubaix Eurotéléport, l'arrêt Buisson n'est pas desservi.", "EUROTELEPORT"),
            (WORKS_18, "VILLENEUVE D ASCQ HOTEL DE VILLE"),
        ],
    )
    def test_the_direction_is_not_closed(self, text, terminus):
        assert not mentions_closed_stop(text, terminus)

    @pytest.mark.parametrize("name", ["LESQUIN CIMETIERE", "18 JUIN", "DESTOOP"])
    def test_the_stops_are(self, name):
        assert mentions_closed_stop(GAS_LEAK_15, name)

    @pytest.mark.parametrize("name", ["HIPPODROME", "CLEMENCEAU HIPPODROME", "BUISSON"])
    def test_the_stops_after_a_direction_with_its_town(self, name):
        assert mentions_closed_stop(WORKS_50, name)

    def test_a_closure_in_the_same_clause_as_the_direction(self):
        """No comma nor "l'arrêt" ends the direction: the terminus after it is still read."""
        text = "► En direction de Lille le terminus Buisson n'est pas desservi."
        assert mentions_closed_stop(text, "BUISSON")

    def test_a_terminus_closed_in_its_own_direction(self):
        """ "► Vers Wambrechies Château, l'arrêt Wambrechies Château n'est pas desservi"."""
        assert mentions_closed_stop(CONCERT_L1, "WAMBRECHIES CHATEAU")

    @pytest.mark.parametrize(
        ("text", "name"),
        [
            (WORKS_C7, "P.S. DE LEZENNES"),
            ("► L'arrêt P.S. de Lezennes n'est pas desservi.", "P.S. DE LEZENNES"),
            ("► L'arrêt P.S. de Lezennes n'est pas desservi.", "PS DE LEZENNES"),
        ],
    )
    def test_initials_with_or_without_dots(self, text, name):
        assert mentions_closed_stop(text, name)

    @pytest.mark.parametrize(
        ("text", "name"),
        [
            ("► L'arrêt W. Churchill n'est pas desservi.", "W. CHURCHILL"),
            ("► L'arrêt Piscine M. Dormoy est fermé.", "PISCINE M. DORMOY"),
            ("► L'arrêt A. Thomas n'est pas desservi.", "A.THOMAS"),
            ("► L'arrêt Ste Marie H. Boidin n'est pas desservi.", "STE MARIE H.BOIDIN"),
        ],
    )
    def test_a_single_initial_does_not_end_the_sentence(self, text, name):
        assert mentions_closed_stop(text, name)


class TestAbbreviations:
    """The feed writes "V. d'Ascq"; the referential has both "V. D ASCQ ..." and "VILLENEUVE D ASCQ ..."."""

    def test_rescue_on_the_18(self):
        """2026-12-08: the stop is "VILLENEUVE D ASCQ HOTEL DE VILLE" in the referential."""
        assert mentions_closed_stop(RESCUE_18, "VILLENEUVE D ASCQ HOTEL DE VILLE")
        assert not mentions_closed_stop(RESCUE_18, "VALMY")

    @pytest.mark.parametrize(
        "text",
        [
            "► L'arrêt Villeneuve d'Ascq Contrescarpe n'est pas desservi.",
            "► L'arrêt V. d'Ascq Contrescarpe n'est pas desservi.",
            "► L'arrêt V. d’Ascq Contrescarpe n'est pas desservi.",
        ],
    )
    def test_both_spellings(self, text):
        assert mentions_closed_stop(text, "V. D ASCQ CONTRESCARPE")
        assert mentions_closed_stop(text, "VILLENEUVE D ASCQ CONTRESCARPE")


class TestDirections:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (DEVIATION_14, ("Marquette les Voiles",)),
            # Each passage opens with its direction; "desservi en direction de" only locates a stop.
            (WORKS_L2, ("Loos les Oliveaux", "Wattignies Centre Commercial")),
            # "Vers", a missing space, a stop in brackets "(en direction de Château)".
            (CONCERT_L1, ("Wambrechies Château", "Fâches")),
            # An abbreviation, no comma before the stops.
            (WORKS_13, ("V. d’Ascq Hôtel de Ville",)),
            ("►Vers Wattrelos Centre l'arrêt Henri Carette est reporté 30 métres plus loin.", ("Wattrelos Centre",)),
            # After the verb; "A/B" is two directions.
            (TRAM_SLOWED, ("Roubaix", "Tourcoing")),
            (
                "En raison d'un défaut de porte, la ligne 2 du métro est interrompue uniquement en direction de C.H. "
                "DRON jusque 22h 55 environ. ilévia vous prie de l'excuser.",
                ("C.H. DRON",),
            ),
            (
                "Lignes de nuit :\n► Uniquement en direction de Neuville Promenade de Flandres, "
                "l'arrêt Watt est reporté.",
                ("Neuville Promenade de Flandres",),
            ),
        ],
    )
    def test_directions(self, text, expected):
        assert directions(text) == expected

    @pytest.mark.parametrize(
        "text",
        [
            # Another line's stop, located by its direction.
            TERMINUS_10,
            # A cancelled departure "from A to B".
            "Ce vendredi 4/12, le départ suivant n'est pas réalisé :▶De Wervicq Curie vers Armentières J. Rostand : "
            "06h55.",
            "Derniers départs de Gare Lille Flandres à 00h25 vers Roubaix et 00h35 vers Tourcoing.",
            "Fermeture de la station Gare Lille Flandres à 00h30 dans toutes les directions.",
            "l'ensemble des équipements du quai direction Lille de la station Villa Cavrois sont indisponibles.",
        ],
    )
    def test_no_direction(self, text):
        assert directions(text) == ()


class TestConcernsDestination:
    # Line 14 at Gare Lille Flandres.
    OTHERS = ("MARQUETTE LES VOILES", "WATTIGNIES CIMETIERE", "WATTIGNIES MARAIS")

    def _concerns(self, text: str, destination: str, others=OTHERS) -> bool:
        return concerns_destination(_disruption("ILEVIA:LineRef::14:LOC", text), destination, other_destinations=others)

    def test_its_own_direction(self):
        assert self._concerns(DEVIATION_14, "MARQUETTE LES VOILES")

    def test_the_other_direction(self):
        assert not self._concerns(DEVIATION_14, "WATTIGNIES MARAIS")
        assert not self._concerns(DEVIATION_14, "WATTIGNIES CIMETIERE")

    def test_a_town_covers_its_termini(self):
        text = "► En direction de Wattignies uniquement, l'arrêt Bas Jardin n'est pas desservi."
        assert self._concerns(text, "WATTIGNIES CIMETIERE")
        assert not self._concerns(text, "MARQUETTE LES VOILES")

    def test_no_direction_concerns_every_destination(self):
        assert self._concerns(TERMINUS_10, "WATTIGNIES MARAIS")

    def test_an_unknown_direction_keeps_the_message(self):
        """ "Roubaix" is a town, the departures say "EUROTELEPORT": the tram message is kept."""
        others = ("EUROTELEPORT", "TOURCOING CENTRE")
        assert self._concerns(TRAM_SLOWED, "EUROTELEPORT", others)
        assert self._concerns(TRAM_SLOWED, "TOURCOING CENTRE", others)

    def test_without_other_destinations_nothing_is_dropped(self):
        assert self._concerns(DEVIATION_14, "WATTIGNIES MARAIS", others=())

    def test_abbreviations(self):
        text = "► En direction de 4 Cantons Stade Pierre Mauroy, l'arrêt Pont de Bois n'est pas desservi."
        assert self._concerns(text, "4 CANTONS STADE P. MAUROY", others=("LEERS CENTRE COMMERCIAL",))
        assert not self._concerns(text, "LEERS CENTRE COMMERCIAL", others=("4 CANTONS STADE P. MAUROY",))


class TestCancelledFrom:
    """Cancelled departures leaving from a favourite stop (real messages, 2026-12-07 and 2026-12-09)."""

    TOURCOING = _stop("1", "TOURCOING CENTRE", {"TCC001": "71", "TCC002": "30"})
    TRAM = "Ce 09/12, le départ suivant n'est pas réalisé :► Tourcoing Centre vers Gare Lille Flandres : 10h41"
    BUS_30 = (
        "Ce 09/12, les départs suivants ne sont pas réalisés :▶ Tourcoing Centre : 7h25▶ Wasquehal Jean Paul Sarte : "
        "8h17"
    )

    def _cancelled(self, line: str, text: str) -> Disruption:
        return Disruption.from_dict(
            {"cible": f"ILEVIA:LineRef::{line}:LOC", "message": text, "date_modification": "2026-12-09T07:00:00Z"}
        )

    def test_from_the_stop(self):
        messages = [self._cancelled("71", self.TRAM), self._cancelled("30", self.BUS_30)]
        found = cancelled_from(messages, self.TOURCOING)
        assert [(c.disruption.line_code, c.departs_at.strftime("%H:%M")) for c in found] == [
            ("71", "10:41"),
            ("30", "07:25"),
        ]

    def test_another_stop_of_the_list(self):
        wasquehal = _stop("2", "WASQUEHAL JEAN PAUL SARTRE", {"WJP001": "30"})
        assert cancelled_from([self._cancelled("30", self.BUS_30)], wasquehal) == []  # "Sarte" in the text

    def test_only_the_lines_serving_the_stop(self):
        assert cancelled_from([self._cancelled("72", self.TRAM)], self.TOURCOING) == []

    def test_abbreviation_in_the_origin(self):
        text = "Ce 07/12, votre ligne ne réalise pas le départ prévu à 23h08 de V. d'Ascq Hôtel de Ville."
        hotel_de_ville = _stop("3", "VILLENEUVE D ASCQ HOTEL DE VILLE", {"VHV001": "18"})
        assert len(cancelled_from([self._cancelled("18", text)], hotel_de_ville)) == 1

    @pytest.mark.parametrize(
        ("origin", "stop"),
        [
            ("Lille Flandres", "GARE LILLE FLANDRES"),
            ("Gare Lille Flanres", "GARE LILLE FLANDRES"),
            ("Eurotéléport", "ROUBAIX EUROTELEPORT"),
        ],
    )
    def test_origin_as_the_tram_writes_it(self, origin, stop):
        """2026-12-11 and 12: the referential name, from an explicit table."""
        text = f"Ce 11/12, les départs suivants ne sont pas réalisés :-{origin} vers Tourcoing : 13h17"
        assert len(cancelled_from([self._cancelled("71", text)], _stop("5", stop, {"Q001": "71"}))) == 1

    def test_a_town_is_not_its_stops(self):
        """The whole name, not a part: "Roubaix" is not the stop "ROUBAIX GRAND PLACE"."""
        grand_place = _stop("4", "ROUBAIX GRAND PLACE", {"RGP001": "71"})
        text = "Ce 04/12,le départ suivant n'est pas réalisé-Roubaix vers Lille : 11h04"
        assert cancelled_from([self._cancelled("71", text)], grand_place) == []


class TestDepartsTowards:
    def _one(self, text: str) -> CancelledDeparture:
        message = Disruption.from_dict(
            {"cible": "ILEVIA:LineRef::71:LOC", "message": text, "date_modification": "2026-12-09T07:00:00Z"}
        )
        [cancelled] = cancelled_departures(message)
        return cancelled

    def test_its_destination(self):
        cancelled = self._one(TestCancelledFrom.TRAM)
        assert departs_towards(cancelled, "GARE LILLE FLANDRES", other_destinations=("TOURCOING CENTRE",))

    def test_another_known_destination(self):
        cancelled = self._one(TestCancelledFrom.TRAM)
        assert not departs_towards(cancelled, "TOURCOING CENTRE", other_destinations=("GARE LILLE FLANDRES",))

    def test_abbreviated_destination(self):
        text = (
            "Ce 09/12, le départ suivant n'est pas réalisé :▶ Leers Centre Commercial vers 4 Cantons Stade P. Mauroy : "
            "20h15"
        )
        cancelled = self._one(text)
        assert departs_towards(cancelled, "4 CANTONS STADE P. MAUROY", other_destinations=("LEERS CENTRE COMMERCIAL",))

    def test_without_a_destination_every_one(self):
        cancelled = self._one("Ce 09/12, le départ suivant n'est pas réalisé :► Tourcoing Centre : 7h25")
        assert departs_towards(cancelled, "WASQUEHAL", other_destinations=("ROUBAIX",))
