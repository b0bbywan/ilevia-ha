"""Collect the ilévia disruption feed over time, to study its messages (M2).

The MEL feed never says when an incident ends: a message is only republished,
replaced or removed. This collector polls it (every 2 minutes from a systemd
timer) and keeps every version of every message with the first and last time it
was seen and the time it left the feed. Nothing is published: the database is
copied back for analysis.

Outages seen elsewhere (lived through, shown by another app) go by hand into the
``observed`` table, never into ``messages``: the study compares what happened
with what the feed published, and some outages it never publishes at all.

    python3 scripts/collect_disruptions.py --db disruptions.sqlite            # one poll
    python3 scripts/collect_disruptions.py --db disruptions.sqlite --summary  # what was collected

Standard library only, so it runs with the system Python of a small always-on
host. Times are UTC ISO 8601; the feed's own fields are stored as received.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

URL = (
    "https://data.lillemetropole.fr/geoserver/ogc/features/v1/collections/"
    "dsp_ilevia:perturbations/items?f=application/json&limit=1000"
)
USER_AGENT = "mel_ilevia-disruption-collector"
TIMEOUT = 30

SCHEMA = """
CREATE TABLE IF NOT EXISTS fetches (
    at TEXT NOT NULL,            -- poll time (UTC)
    ok INTEGER NOT NULL,         -- 1 = feed read, 0 = failure (then nothing is marked gone)
    count INTEGER,               -- messages in the feed
    error TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    item TEXT NOT NULL,          -- identifiant_perturbation
    modified TEXT NOT NULL,      -- date_modification, as received (Paris time wrongly suffixed Z)
    message_id TEXT,             -- identifiant_message
    target TEXT,                 -- cible (ILEVIA:LineRef::ME1:LOC)
    kind TEXT,                   -- type_perturbation
    expires TEXT,                -- heure_fin_prevue, as received
    html TEXT,                   -- message
    raw TEXT NOT NULL,           -- every property, JSON
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    gone_at TEXT,                -- first successful poll without this version
    PRIMARY KEY (item, modified)
);
CREATE TABLE IF NOT EXISTS observed (
    target TEXT NOT NULL,        -- as in messages.target (ILEVIA:LineRef::ME1:LOC)
    kind TEXT NOT NULL,          -- interrupted | slowed
    cause TEXT,
    section_from TEXT,           -- NULL: whole line
    section_to TEXT,
    start TEXT NOT NULL,         -- UTC, like first_seen
    end TEXT,                    -- UTC, NULL: unknown
    published INTEGER,           -- 1 if the MEL feed carried it, 0 if not, NULL unchecked
    source TEXT NOT NULL,        -- who observed it (user, MobiLille...)
    note TEXT
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def fetch() -> list[dict[str, object]]:
    request = urllib.request.Request(URL, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        payload = json.load(response)
    returned, matched = payload.get("numberReturned"), payload.get("numberMatched")
    if isinstance(returned, int) and isinstance(matched, int) and returned < matched:
        raise RuntimeError(f"truncated feed: {returned} of {matched}")
    return [feature["properties"] for feature in payload["features"]]


def record(db: sqlite3.Connection, at: str, messages: list[dict[str, object]]) -> None:
    seen: set[tuple[str, str]] = set()
    for props in messages:
        key = (str(props.get("identifiant_perturbation")), str(props.get("date_modification")))
        seen.add(key)
        updated = db.execute(
            "UPDATE messages SET last_seen = ?, gone_at = NULL WHERE item = ? AND modified = ?", (at, *key)
        ).rowcount
        if not updated:
            db.execute(
                "INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                (
                    *key,
                    props.get("identifiant_message"),
                    props.get("cible"),
                    props.get("type_perturbation"),
                    props.get("heure_fin_prevue"),
                    props.get("message"),
                    json.dumps(props, ensure_ascii=False, sort_keys=True),
                    at,
                    at,
                ),
            )
    for item, modified in db.execute("SELECT item, modified FROM messages WHERE gone_at IS NULL").fetchall():
        if (item, modified) not in seen:
            db.execute("UPDATE messages SET gone_at = ? WHERE item = ? AND modified = ?", (at, item, modified))
    db.execute("INSERT INTO fetches VALUES (?, 1, ?, NULL)", (at, len(messages)))


def poll(db: sqlite3.Connection) -> int:
    at = _now()
    try:
        messages = fetch()
    except (OSError, ValueError, KeyError, RuntimeError, urllib.error.URLError) as err:
        with db:
            db.execute("INSERT INTO fetches VALUES (?, 0, NULL, ?)", (at, repr(err)))
        print(f"{at} fetch failed: {err!r}", file=sys.stderr)
        return 1
    with db:
        record(db, at, messages)
    return 0


def summary(db: sqlite3.Connection) -> None:
    first, last, polls, failures = db.execute("SELECT min(at), max(at), count(*), sum(ok = 0) FROM fetches").fetchone()
    print(f"polls: {polls} ({failures or 0} failed), {first} → {last}")
    print("versions by target (in feed now / total):")
    for target, current, total in db.execute(
        "SELECT target, sum(gone_at IS NULL), count(*) FROM messages GROUP BY target ORDER BY count(*) DESC"
    ):
        print(f"  {target}: {current} / {total}")
    observed, unpublished = db.execute("SELECT count(*), sum(published = 0) FROM observed").fetchone()
    print(f"observed outages: {observed} ({unpublished or 0} not in the feed)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, required=True, help="SQLite database (created if missing)")
    parser.add_argument("--summary", action="store_true", help="print what was collected instead of polling")
    args = parser.parse_args()
    db = sqlite3.connect(args.db)
    try:
        db.executescript(SCHEMA)
        if args.summary:
            summary(db)
            return 0
        return poll(db)
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
