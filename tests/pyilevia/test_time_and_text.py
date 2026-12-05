"""Timestamp quirks and text helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pyilevia import Disruption
from pyilevia._text import extract_links, html_to_text, normalize, split_summary
from pyilevia._time import PARIS, parse_local_datetime, parse_sort_key_datetime


class TestParseLocalDatetime:
    def test_bogus_z_is_paris_time(self):
        parsed = parse_local_datetime("2026-12-04T12:05:21Z")
        assert parsed == datetime(2026, 12, 4, 12, 5, 21, tzinfo=PARIS)
        assert parsed.astimezone(UTC).hour == 11  # winter: UTC+1

    def test_summer_offset(self):
        parsed = parse_local_datetime("2026-07-01T08:00:00Z")
        assert parsed.utcoffset() == timedelta(hours=2)

    def test_fractional_seconds(self):
        assert parse_local_datetime("2026-12-04T11:59:44.909Z") == datetime(
            2026, 12, 4, 11, 59, 44, 909000, tzinfo=PARIS
        )

    def test_explicit_offset_is_trusted(self):
        assert parse_local_datetime("2026-12-04T12:00:00+00:00") == datetime(2026, 12, 4, 12, tzinfo=UTC)

    @pytest.mark.parametrize("value", [None, "", "garbage", 12, "2026-13-45T00:00:00Z"])
    def test_garbage(self, value):
        assert parse_local_datetime(value) is None


class TestParseSortKey:
    def test_true_offset(self):
        parsed = parse_sort_key_datetime("EUROTELEPORT/ACACIAS/2026-12-04T12:05:21.000+01:00")
        assert parsed == datetime(2026, 12, 4, 12, 5, 21, tzinfo=PARIS)

    def test_agrees_with_departure_time(self, props):
        for departure in props("departures_gare_lille_flandres.json"):
            assert parse_sort_key_datetime(departure["cle_tri"]) == parse_local_datetime(
                departure["heure_estimee_depart"]
            )

    @pytest.mark.parametrize("value", [None, "", "NO-SLASH", "A/B/not-a-date", "A/2026-12-04T12:05:21"])
    def test_garbage_or_naive(self, value):
        assert parse_sort_key_datetime(value) is None


class TestHtmlToText:
    def test_real_message(self, props):
        # The raw HTML reads "<b>Rihour </b>n'est pas desservi": select on the rendered text.
        texts = [html_to_text(row["message"]) for row in props("disruptions.json")]
        text = next(text for text in texts if "Rihour n'est pas desservi" in text)
        assert "<" not in text
        assert "\u200b" not in text
        assert "👉 L'arrêt Rihour n'est pas desservi et reporté à la Gare Lille Flandres." in text.splitlines()
        assert text.endswith("en cliquant [ici]")

    def test_breaks_entities_and_blank_lines(self):
        assert html_to_text("<b>A&amp;B</b><br/>\u200b<br>  C\u00a0 D  </p>E") == "A&B\nC D\nE"


def test_extract_links_dedupes_and_unescapes():
    message = "<a href=\"https://x.fr/a?b=1&amp;c=2\">x</a> <a href='https://x.fr/a?b=1&amp;c=2'>y</a>"
    assert extract_links(message) == ("https://x.fr/a?b=1&c=2",)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("L'OCTROI", "l octroi"),
        ("L OCTROI", "l octroi"),
        ("l\u2019Octroi", "l octroi"),
        ("ÉCOLE DES DOUANES", "ecole des douanes"),
        ("Marcq-en-Barœul", "marcq en baroeul"),
        ("CLEMENCEAU HIPP.", "clemenceau hipp"),
        ("  ", ""),
    ],
)
def test_normalize(value, expected):
    assert normalize(value) == expected


class TestSplitSummary:
    """On real messages (collected from the feed)."""

    def test_first_statement_then_the_rest(self):
        text = (
            "Actuellement, en raison d'un stationnement gênant , votre ligne est déviée :\n► En direction de "
            "Marquette les Voiles, les arrêts Lycée Louis Pasteur, Thionville et Caserne Kléber ne sont pas "
            "desservis.\nVous pouvez vous reporter aux arrêts Gare Lille Flandres et Ramadier."
        )
        summary, details = split_summary(text)
        # "Actuellement" dropped, the stray space before the comma too.
        assert summary == "En raison d'un stationnement gênant, votre ligne est déviée"
        assert details.startswith("► En direction de Marquette les Voiles")
        assert details.endswith("Gare Lille Flandres et Ramadier.")

    def test_one_sentence_says_it_all(self):
        text = "Actuellement, en raison d'un incident voyageur, le trafic tramway est ralenti en direction de Roubaix."
        assert split_summary(text) == (
            "En raison d'un incident voyageur, le trafic tramway est ralenti en direction de Roubaix",
            "",
        )

    def test_long_statement_cut_between_words(self):
        text = (
            "Actuellement, en raison d’une intervention des forces de l'ordre, le terminus Gare Lille Flandres est "
            "déplacé rue des Cannoniers à l'arrêt de la ligne 14 en direction de Marquette les Voiles."
        )
        summary, details = split_summary(text, length=60)
        assert summary == "En raison d’une intervention des forces de l'ordre, le…"
        assert (
            details == "…terminus Gare Lille Flandres est déplacé rue des Cannoniers à l'arrêt de la ligne 14 "
            "en direction de Marquette les Voiles."
        )

    def test_cut_keeps_the_following_sentences_intact(self):
        text = (
            "En raison d'un défaut de porte, la ligne 2 du métro est interrompue entre les stations LES "
            "PRES-EDGARD PISANI et C.H. DRON jusque 22h 55 environ. Merci de votre compréhension."
        )
        summary, details = split_summary(text)
        assert summary.endswith("LES PRES-EDGARD PISANI…")
        # "C.H. DRON" is not a sentence end, "environ." is.
        assert details == "…et C.H. DRON jusque 22h 55 environ. Merci de votre compréhension."

    @pytest.mark.parametrize(
        ("text", "summary"),
        [
            (
                "🚧 INTERRUPTIONS DE LA LIGNE 1 DU METRO 🚧\n📅 la ligne 1 du métro ne circulera pas",
                "🚧 INTERRUPTIONS DE LA LIGNE 1 DU METRO 🚧",
            ),
            (
                "Du 30 novembre au 14 décembre, les équipements sont indisponibles. La station reste desservie.Nous "
                "vous invitons à anticiper.",
                "Du 30 novembre au 14 décembre, les équipements sont indisponibles",
            ),
            (
                "Jusqu'au 31/12/26 inclus, en raison de travaux :► En direction de Loos les Oliveaux, les arrêts "
                "Barbusse ne sont pas desservis.",
                "Jusqu'au 31/12/26 inclus, en raison de travaux",
            ),
            # An abbreviation is not a sentence end.
            (
                "La ligne 2 du métro est interrompue uniquement en direction de C.H. DRON. Merci.",
                "La ligne 2 du métro est interrompue uniquement en direction de C.H. DRON",
            ),
            (
                "Ce 04/12,le départ suivant n'est pas réalisé-Roubaix vers Lille : 11h04",
                "Ce 04/12,le départ suivant n'est pas réalisé-Roubaix vers Lille : 11h04",
            ),
        ],
    )
    def test_statement_ends(self, text, summary):
        assert split_summary(text)[0] == summary

    def test_disruption_properties(self):
        disruption = Disruption.from_dict({"message": "<p>Actuellement, votre ligne est déviée :</p><p>► Arrêt X.</p>"})
        assert (disruption.summary, disruption.details) == ("Votre ligne est déviée", "► Arrêt X.")
