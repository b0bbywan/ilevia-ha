"""Model parsing on recorded payloads."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from pyilevia import (
    Departure,
    Disruption,
    Line,
    LineCatalog,
    Quay,
    Stop,
    TransportMode,
    destination_key,
    parse_reference,
    upcoming,
)
from pyilevia._time import PARIS


@pytest.fixture
def catalog(props) -> LineCatalog:
    return LineCatalog(Line.from_dict(row) for row in props("lines.json"))


class TestLines:
    def test_internal_and_public_codes(self, catalog):
        tram = catalog.get("71")
        assert tram is not None
        assert tram.public_code == "TRAM"
        assert tram.mode is TransportMode.TRAM
        assert catalog.by_public_code("TRAM") is tram

    def test_metro_and_relay_bus(self, catalog):
        assert catalog.get("ME1") == Line("ME1", "M1", TransportMode.METRO, "#FDC41F", "#000000")
        assert catalog.get("RME1").public_code == "B1"
        assert catalog.get("RME1").mode is TransportMode.BUS

    def test_container(self, catalog, props):
        assert len(catalog) == len(props("lines.json"))
        assert "ME2" in catalog
        assert "M2" not in catalog  # public codes are not internal codes
        assert {line.code for line in catalog} >= {"71", "ME1", "L5"}
        assert catalog.get("NOPE") is None
        assert catalog.by_public_code("NOPE") is None

    def test_tolerant_parsing(self):
        line = Line.from_dict({"code_ligne": "X1", "couleur_fond_hexadecimal": "abc"})
        assert line == Line("X1", "X1", TransportMode.UNKNOWN, None, None)


class TestStops:
    @pytest.fixture
    def stops(self, props) -> list[Stop]:
        return Stop.group(Quay.from_dict(row) for row in props("stops_flandres.json"))

    def test_grouping(self, stops):
        assert [stop.name for stop in stops] == [
            "COMTESSE DES FLANDRES",
            "GARE LILLE FLANDRES",
            "SQUARE FLANDRES",
            "SQUARE FLANDRES",
        ]
        gare = stops[1]
        assert gare.code == "920"
        assert len(gare.quays) == 14
        assert gare.quay_codes == tuple(sorted(gare.quay_codes))
        assert gare.communes == ("Lille",)

    def test_comma_separated_lines(self, stops):
        gare = stops[1]
        quay = next(quay for quay in gare.quays if quay.code == "LIG114")
        assert quay.line_codes == ("14", "50", "86", "88", "9", "E1", "L9", "L90", "L91")
        assert "71" in gare.line_codes
        assert "TRAM" in gare.public_line_codes
        assert "71" not in gare.public_line_codes

    def test_quay_fields(self, stops):
        tram_quay = next(quay for quay in stops[1].quays if quay.code == "LIG011")
        assert tram_quay.mode is TransportMode.TRAM
        assert tram_quay.stop_code == "920"
        assert tram_quay.latitude is not None and 50 < tram_quay.latitude < 51
        assert tram_quay.longitude is not None and 3 < tram_quay.longitude < 3.2

    def test_quays_without_stop_code_are_dropped(self):
        assert Stop.group([Quay.from_dict({"code_arret_physique": "X"})]) == []


class TestDepartures:
    def test_parse(self, props):
        rows = props("departures_gare_lille_flandres.json")
        departures = [Departure.from_dict(row) for row in rows]
        assert all(departures)
        tram = next(d for d in departures if d.line == "TRAM" and d.quay == "LIG011")
        assert tram.destination == "EUROTELEPORT"
        assert tram.departs_at.tzinfo is not None
        assert tram.departs_at.utcoffset() == timedelta(hours=1)
        assert tram.updated_at is not None and tram.updated_at <= tram.departs_at
        assert tram.station_id.endswith(":LOC")

    def test_destination_key(self):
        departure = Departure.from_dict(
            {"sens_ligne": "CHARIOT D'OR", "heure_estimee_depart": "2026-12-04T12:00:00Z", "code_ligne": "88"}
        )
        assert departure is not None
        assert departure.destination_key == "chariot d or"

    def test_sort_key_wins_over_bogus_z(self):
        departure = Departure.from_dict(
            {"heure_estimee_depart": "2026-12-04T12:00:00Z", "cle_tri": "X/Y/2026-12-04T12:00:30.000+01:00"}
        )
        assert departure is not None
        assert departure.departs_at == datetime(2026, 12, 4, 12, 0, 30, tzinfo=PARIS)

    def test_no_time_no_departure(self):
        assert Departure.from_dict({"code_ligne": "14"}) is None

    def test_destination_key_for_typed_destinations(self):
        assert destination_key("Wattignies – Marais ") == destination_key("WATTIGNIES MARAIS") == "wattignies marais"
        assert destination_key("Lomme Saint-Philibert") == "lomme saint philibert"

    def test_upcoming(self, props, recorded_at):
        departures = [d for d in map(Departure.from_dict, props("departures_gare_lille_flandres.json")) if d]
        now = upcoming(departures, recorded_at)
        later = upcoming(departures, recorded_at + timedelta(minutes=10))
        assert 0 < len(later) < len(now)
        assert later == now[len(now) - len(later) :]  # same order, the gone ones dropped
        assert [d.departs_at for d in now] == sorted(d.departs_at for d in now)


class TestDisruptions:
    def test_parse_reference(self):
        assert parse_reference("ILEVIA:LineRef::ME1:LOC") == ("LineRef", "ME1")
        assert parse_reference("ILEVIA:StopPoint:BP:SEQ001:LOC") == ("StopPoint", "SEQ001")
        assert parse_reference("TRANSPOLE:StopPointRef:BP:3150:LOC") == ("StopPointRef", "3150")
        assert parse_reference("") == ("", None)
        assert parse_reference("garbage") == ("", None)

    def test_parse(self, props):
        disruptions = [Disruption.from_dict(row) for row in props("disruptions.json")]
        assert disruptions
        assert all(d.target_type == "LineRef" for d in disruptions)
        metro = [d for d in disruptions if d.line_code == "ME1"]
        assert metro
        relay = next(d for d in disruptions if d.line_code == "RME1")
        assert relay.links == ("https://www.ilevia.fr/cms/actualite/travaux-metro-m1",)
        assert "Rihour" in relay.text
        assert relay.expires_at is not None and relay.expires_at.tzinfo is not None
        assert not relay.targets_stop

    def test_is_expired(self):
        disruption = Disruption.from_dict(
            {"cible": "ILEVIA:LineRef::14:LOC", "heure_fin_prevue": "2026-12-04T12:00:00Z"}
        )
        assert not disruption.is_expired(datetime(2026, 12, 4, 11, 59, tzinfo=PARIS))
        assert disruption.is_expired(datetime(2026, 12, 4, 12, 0, tzinfo=PARIS))
        assert not Disruption.from_dict({"cible": "ILEVIA:LineRef::14:LOC"}).is_expired(datetime.now(PARIS))

    def test_expiry_is_a_publication_window(self, props):
        # Verified live: heure_fin_prevue is always date_modification + 24 h (give
        # or take a few milliseconds), so it says nothing about the disruption's end.
        disruptions = [Disruption.from_dict(row) for row in props("disruptions.json")]
        windows = [d.expires_at - d.updated_at for d in disruptions if d.expires_at and d.updated_at]
        assert windows
        assert all(abs(window - timedelta(hours=24)) < timedelta(seconds=1) for window in windows)

    def test_stop_target(self):
        disruption = Disruption.from_dict({"cible": "ILEVIA:StopPointRef:BP:LIG114:LOC"})
        assert disruption.targets_stop
        assert disruption.line_code is None
        assert disruption.target_code == "LIG114"
