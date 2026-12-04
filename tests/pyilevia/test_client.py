"""IleviaClient against a fake OGC API server serving recorded payloads."""

from __future__ import annotations

import logging
from datetime import timedelta

import aiohttp
import pytest
from pyilevia import (
    MAX_SEARCH_QUAYS,
    IleviaApiError,
    IleviaClient,
    IleviaConnectionError,
    IleviaQueryTooShortError,
    IleviaResponseError,
    IleviaTimeoutError,
    IleviaTooManyResultsError,
    TransportMode,
)

LINES = "dsp_ilevia:couleurs_lignes"
STOPS = "dsp_ilevia:physical_stop"
DEPARTURES = "dsp_ilevia:prochains_passages"
DISRUPTIONS = "dsp_ilevia:perturbations"


@pytest.fixture
async def client(fake_api):
    async with IleviaClient(base_url=fake_api.url) as client:
        yield client


async def test_get_lines(fake_api, client, load):
    fake_api.respond(LINES, load("lines.json"))
    catalog = await client.get_lines()
    assert catalog.by_public_code("TRAM").code == "71"
    assert catalog.get("ME2").mode is TransportMode.METRO
    [query] = fake_api.queries(LINES)
    assert query == {"f": "application/json", "limit": "5000"}


class TestSearchStops:
    async def test_search(self, fake_api, client, load):
        fake_api.respond(STOPS, load("stops_flandres.json"))
        stops = await client.search_stops("gare  Flandres")
        assert [stop.code for stop in stops] == ["920"]
        [query] = fake_api.queries(STOPS)
        # ILIKE folds case but not accents: the server strips them first.
        assert query["filter"] == "strStripAccents(nom_commercial_arret) ILIKE '%gare%flandres%'"
        assert query["filter-lang"] == "cql-text"
        assert query["limit"] == str(MAX_SEARCH_QUAYS)

    async def test_limit_and_partial_words(self, fake_api, client, load):
        fake_api.respond(STOPS, load("stops_flandres.json"))
        stops = await client.search_stops("flandr", limit=2)
        assert [stop.name for stop in stops] == ["COMTESSE DES FLANDRES", "GARE LILLE FLANDRES"]

    async def test_accented_names_match(self, fake_api, client):
        # The server answers with plain and accented names alike: "ecole" used to
        # miss ÉCOLE DES DOUANES when the plain ILIKE already found ECOLE ...
        answer = {
            "features": [
                {"properties": {"code_arret_commercial": "76", "nom_commercial_arret": "ECOLE PASTEUR"}},
                {
                    "properties": {
                        "code_arret_commercial": "77",
                        "code_arret_physique": "MIL002",
                        "nom_commercial_arret": "ÉCOLE DES DOUANES",
                        "code_ligne": "18",
                    }
                },
                {"properties": {"code_arret_commercial": "78", "nom_commercial_arret": "ACOLYTE"}},
            ]
        }
        fake_api.respond(STOPS, answer)
        stops = await client.search_stops("ecole")
        # ACOLYTE does not hold the word: filtered out (the fake ignores filters).
        assert [stop.name for stop in stops] == ["ECOLE PASTEUR", "ÉCOLE DES DOUANES"]
        [query] = fake_api.queries(STOPS)
        assert query["filter"] == "strStripAccents(nom_commercial_arret) ILIKE '%ecole%'"

    @pytest.mark.parametrize("query", ["", "  ", "'%_", "ab", "l'o"])
    async def test_too_short_query_sends_nothing(self, fake_api, client, query):
        with pytest.raises(IleviaQueryTooShortError) as excinfo:
            await client.search_stops(query)
        assert excinfo.value.min_length == 3
        assert fake_api.requests == []

    async def test_too_many_results(self, fake_api, client):
        fake_api.respond(STOPS, {"features": [], "numberMatched": 2874})
        with pytest.raises(IleviaTooManyResultsError) as excinfo:
            await client.search_stops("rue")
        assert excinfo.value.matched == 2874
        assert excinfo.value.limit == MAX_SEARCH_QUAYS

    async def test_too_many_results_without_count(self, fake_api, client):
        fake_api.respond(STOPS, {"features": [], "links": [{"rel": "next", "href": f"{fake_api.url}/x"}]})
        with pytest.raises(IleviaTooManyResultsError) as excinfo:
            await client.search_stops("rue")
        assert excinfo.value.matched is None
        assert len(fake_api.requests) == 1  # the next page is not fetched

    async def test_quotes_cannot_break_the_filter(self, fake_api, client):
        fake_api.respond(STOPS, {"features": []})
        await client.search_stops("l'octroi' OR 1=1 --")
        assert fake_api.queries(STOPS)[0]["filter"] == "strStripAccents(nom_commercial_arret) ILIKE '%l%octroi%or%1%1%'"


async def test_get_stop(fake_api, client, load):
    recorded = load("stops_flandres.json")
    # What the server answers to the filter: the quays of stop 920 only.
    gare = [feature for feature in recorded["features"] if feature["properties"]["code_arret_commercial"] == "920"]
    fake_api.respond(STOPS, {**recorded, "features": gare})
    stop = await client.get_stop("920")
    assert stop is not None
    assert stop.name == "GARE LILLE FLANDRES"
    assert len(stop.quays) == 14
    assert fake_api.queries(STOPS)[0]["filter"] == "code_arret_commercial = '920'"


async def test_get_stop_unknown(fake_api, client):
    fake_api.respond(STOPS, {"features": []})
    assert await client.get_stop("nope") is None


class TestStopsOnLines:
    async def test_filter_on_the_line_list(self, fake_api, client, load):
        fake_api.respond(STOPS, load("stops_flandres.json"))
        stops = await client.get_stops_on_lines(["71", "14", "71"])
        assert "GARE LILLE FLANDRES" in {stop.name for stop in stops}
        [query] = fake_api.queries(STOPS)
        assert query["filter"] == (
            "(code_ligne = '14' OR code_ligne LIKE '14,%' OR code_ligne LIKE '%,14' OR code_ligne LIKE '%,14,%')"
            " OR (code_ligne = '71' OR code_ligne LIKE '71,%' OR code_ligne LIKE '%,71' OR code_ligne LIKE '%,71,%')"
        )

    async def test_no_line_no_request(self, fake_api, client):
        assert await client.get_stops_on_lines([]) == []
        assert fake_api.requests == []

    @pytest.mark.parametrize("code", ["1%", "A_B", "x' OR 1=1", ""])
    async def test_codes_are_validated(self, fake_api, client, code):
        with pytest.raises(ValueError):
            await client.get_stops_on_lines([code])
        assert fake_api.requests == []


class TestDepartures:
    async def test_upcoming_sorted(self, fake_api, client, load, recorded_at):
        fake_api.respond(DEPARTURES, load("departures_gare_lille_flandres.json"))
        departures = await client.get_departures(["LIG114", "LIG011", "LIG114"], now=recorded_at)
        times = [departure.departs_at for departure in departures]
        assert times == sorted(times)
        assert times[0] >= recorded_at
        [query] = fake_api.queries(DEPARTURES)
        assert query["filter"] == "code_arret_physique IN ('LIG011','LIG114')"

    async def test_departed_ones_are_dropped(self, fake_api, client, load, recorded_at):
        fake_api.respond(DEPARTURES, load("departures_gare_lille_flandres.json"))
        later = recorded_at + timedelta(minutes=15)
        everything = await client.get_departures(["LIG011"], now=recorded_at)
        remaining = await client.get_departures(["LIG011"], now=later)
        assert 0 < len(remaining) < len(everything)
        assert all(departure.departs_at >= later for departure in remaining)

    async def test_unknown_lines_and_quays_still_parse(self, fake_api, client, load, recorded_at):
        fake_api.respond(DEPARTURES, load("departures_gare_lille_flandres.json"))
        departures = await client.get_departures(["SEQ001"], now=recorded_at - timedelta(hours=1))
        assert any(departure.quay == "SEQ001" and departure.line == "ATSE" for departure in departures)

    async def test_no_quay_no_request(self, fake_api, client):
        assert await client.get_departures([]) == []
        assert fake_api.requests == []


class TestDisruptions:
    async def test_expired_are_dropped(self, fake_api, client, load, recorded_at):
        fake_api.respond(DISRUPTIONS, load("disruptions.json"))
        current = await client.get_disruptions(now=recorded_at)
        everything = await client.get_disruptions(now=recorded_at, include_expired=True)
        assert 0 < len(current) < len(everything) == len(load("disruptions.json")["features"])
        assert "filter" not in fake_api.queries(DISRUPTIONS)[0]


async def test_pagination_follows_next_links(fake_api, client):
    def page(api, request):
        start = int(request.query.get("startIndex", "0"))
        payload = {"features": [{"properties": {"code_ligne": f"L{start}", "code_ligne_public": f"P{start}"}}]}
        if start < 2:
            payload["links"] = [
                {"rel": "next", "href": f"{api.url}/{LINES}/items?f=application%2Fjson&startIndex={start + 1}"}
            ]
        return payload

    fake_api.respond(LINES, page)
    catalog = await client.get_lines()
    assert [line.code for line in catalog] == ["L0", "L1", "L2"]
    assert [query.get("startIndex") for query in fake_api.queries(LINES)] == [None, "1", "2"]


class TestErrors:
    async def test_api_error_carries_geoserver_title(self, fake_api, client, load):
        fake_api.respond(STOPS, load("error_bad_filter.json"), status=400)
        with pytest.raises(IleviaApiError) as excinfo:
            await client.search_stops("xyz")
        assert excinfo.value.status == 400
        assert excinfo.value.message.startswith("Encountered")
        assert excinfo.value.retry_after is None

    @pytest.mark.parametrize(("header", "expected"), [("120", 120.0), ("soon", None), ("-1", None)])
    async def test_retry_after(self, fake_api, client, header, expected):
        fake_api.respond(LINES, "busy", status=503, raw=True, headers={"Retry-After": header})
        with pytest.raises(IleviaApiError) as excinfo:
            await client.get_lines()
        assert excinfo.value.status == 503
        assert excinfo.value.retry_after == expected

    async def test_error_page_in_html(self, fake_api, client):
        fake_api.respond(LINES, "<html>Bad Gateway</html>", status=502, raw=True)
        with pytest.raises(IleviaApiError) as excinfo:
            await client.get_lines()
        assert excinfo.value.status == 502
        assert excinfo.value.message == "<html>Bad Gateway</html>"

    @pytest.mark.parametrize("body", ["not json", "[1, 2]"])
    async def test_unexpected_body(self, fake_api, client, body):
        fake_api.respond(LINES, body, raw=True)
        with pytest.raises(IleviaResponseError):
            await client.get_lines()

    async def test_truncation_is_logged(self, fake_api, client, caplog, monkeypatch):
        from pyilevia import _ogc

        monkeypatch.setattr(_ogc, "MAX_PAGES", 2)
        endless = {"features": [], "links": [{"rel": "next", "href": f"{fake_api.url}/{LINES}/items?f=x"}]}
        fake_api.respond(LINES, endless)
        with caplog.at_level(logging.WARNING):
            await client.get_lines()
        assert len(fake_api.requests) == 2
        assert "truncated" in caplog.text

    async def test_connection_error(self):
        async with IleviaClient(base_url="http://127.0.0.1:9") as client:
            with pytest.raises(IleviaConnectionError):
                await client.get_lines()

    async def test_timeout(self, fake_api, load):
        fake_api.respond(LINES, load("lines.json"), delay=0.5)
        async with IleviaClient(base_url=fake_api.url, request_timeout=0.1) as client:
            with pytest.raises(IleviaTimeoutError):
                await client.get_lines()


async def test_injected_session_is_not_closed(fake_api, load):
    fake_api.respond(LINES, load("lines.json"))
    async with aiohttp.ClientSession() as session:
        async with IleviaClient(session, base_url=fake_api.url) as client:
            await client.get_lines()
        assert not session.closed


async def test_closed_injected_session_is_not_replaced(fake_api):
    session = aiohttp.ClientSession()
    await session.close()
    client = IleviaClient(session, base_url=fake_api.url)
    with pytest.raises(IleviaConnectionError):  # rather than a private session nobody closes
        await client.get_lines()
    assert fake_api.requests == []
