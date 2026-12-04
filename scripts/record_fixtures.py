"""Record real API responses as test fixtures for pyilevia.

Run from the repository root:  python scripts/record_fixtures.py

Responses are stored as returned by the server (re-indented for readable diffs),
so the tests exercise the parsers on real payloads, quirks included. Departures
are time-sensitive: the tests pin ``now`` to the recording time, printed below.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

BASE_URL = "https://data.lillemetropole.fr/geoserver/ogc/features/v1/collections"
FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "pyilevia" / "fixtures"

# Lines served at GARE LILLE FLANDRES, plus the metro, the B1/B2 relay buses and the
# lines targeted by the disruptions seen while designing the matcher.
LINES = (
    "71",
    "ME1",
    "ME2",
    "RME1",
    "RME2",
    "10",
    "14",
    "50",
    "51",
    "52",
    "852",
    "86",
    "88",
    "9",
    "E1",
    "E5",
    "L1",
    "L5",
    "L9",
    "L90",
    "L91",
    "N1",
    "72",
    "82",
)
# GARE LILLE FLANDRES quays (stop 920) + SEQ001, a quay the stop referential does not know.
DEPARTURE_QUAYS = (
    "LIG003",
    "LIG006",
    "LIG011",
    "LIG017",
    "LIG018",
    "LIG022",
    "LIG024",
    "LIG091",
    "LIG101",
    "LIG111",
    "LIG112",
    "LIG114",
    "LIG115",
    "LIG117",
    "SEQ001",
)


def _in(field: str, values: tuple[str, ...]) -> str:
    return f"{field} IN ({','.join(repr(v) for v in values)})"


def fetch(collection: str, cql: str | None = None, limit: int = 5000) -> tuple[int, object]:
    params = {"f": "application/json", "limit": str(limit)}
    if cql:
        params |= {"filter": cql, "filter-lang": "cql-text"}
    url = f"{BASE_URL}/dsp_ilevia:{collection}/items?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(url, timeout=60) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as err:
        return err.code, json.load(err)


def save(name: str, payload: object) -> None:
    path = FIXTURES / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"  {path.relative_to(FIXTURES.parent.parent.parent)}")


def main() -> int:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    print(f"Recording at {datetime.now(UTC).isoformat(timespec='seconds')}")
    recordings = {
        "lines.json": ("couleurs_lignes", _in("code_ligne", LINES)),
        "stops_flandres.json": ("physical_stop", "nom_commercial_arret ILIKE '%FLANDRES%'"),
        "departures_gare_lille_flandres.json": ("prochains_passages", _in("code_arret_physique", DEPARTURE_QUAYS)),
        "disruptions.json": ("perturbations", None),
        "error_bad_filter.json": ("physical_stop", "nom_commercial_arret ILIKE 'X' garbage"),
    }
    for name, (collection, cql) in recordings.items():
        status, payload = fetch(collection, cql)
        expected = 400 if name.startswith("error") else 200
        if status != expected:
            print(f"{name}: HTTP {status}, expected {expected}", file=sys.stderr)
            return 1
        save(name, payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
