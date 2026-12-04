"""Timestamp quirks and text helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pyilevia._text import extract_links, html_to_text, normalize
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
