# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**ilevia-ha** is a Home Assistant custom integration (domain `mel_ilevia`, HACS) for the ilévia public
transport network of the Métropole Européenne de Lille: next departures at favourite stops and traffic
disruptions. It reads the MEL open data OGC API Features (`dsp_ilevia:*` collections), no API key.
Modelled on [odio-ha](https://github.com/b0bbywan/odio-ha) (runtime_data, base entity, quality scale, CI).

Plan: https://claude.ai/artifact/Lw7iNhEgq69dhSY9PxM6hM — milestones M0 (repo + pyilevia, done),
M1 favourite stops (config subentries, departures coordinator, timestamp sensors, done), M2 traffic
messages (message counts per favourite line and closed favourite stop, metro line state from real-time incident
messages; planned closures and undated incidents wait for the disruption corpus, see below), M4 TER. No separate
quality milestone: every change follows the Gold conventions from the start (translated exceptions, reconfigure,
tests), except diagnostics (deliberately none: no credential, no device, nothing a raw API call doesn't show).
HA no longer accepts new integrations into core, so core-only conventions (`strings.json`) don't apply.
The README is in French (`README.md`, shown by GitHub and HACS: the users are in France), with the English
version in `README.en.md`: every README change goes into both, French entity ids first in the French one.
Out of scope for now: V'Lille, park-and-ride, repair issues.

## Commands

```bash
uv venv --python 3.14 && uv pip install --group dev   # add --system-certs behind a TLS-inspecting proxy
.venv/bin/pytest                                      # all tests
.venv/bin/pytest tests/pyilevia/test_matching.py      # one file
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy .
python scripts/record_fixtures.py                     # re-record real API payloads into tests/pyilevia/fixtures
python3 scripts/collect_disruptions.py --db x.sqlite  # one poll of the disruption feed into SQLite (stdlib only)
```

## Architecture

### Embedded library: `custom_components/mel_ilevia/pyilevia/`

The API client lives inside the integration (no PyPI release yet) but **must stay extractable**:

- no `homeassistant` / `custom_components` import and no `..` relative import — enforced by
  `pyilevia/ruff.toml` (TID251/TID252) and `tests/pyilevia/test_independence.py`;
- relative imports inside the package; only third-party dependency: `aiohttp` (provided by HA), so
  `manifest.json` keeps `requirements: []`;
- session injected (`IleviaClient(async_get_clientsession(hass))`), never created by the integration;
- the integration imports only the public API (`from .pyilevia import ...`), never `_private` modules.

Extraction later: `git subtree split` the folder into a `pyilevia` repo, add a `pyproject.toml`, replace
`.pyilevia` imports with `pyilevia`, add the requirement. The tests already import `pyilevia` top-level
(pytest `pythonpath` includes `custom_components/mel_ilevia`), so they move unchanged. Integration
tests, in contrast, must import it as `custom_components.mel_ilevia.pyilevia` (one module identity per
test process, or `isinstance`/`except` checks break).

Modules: `client.py` (`IleviaClient`: `get_lines`, `search_stops`, `get_stop`, `get_departures`,
`get_disruptions`), `models.py` (frozen dataclasses with tolerant `from_dict`), `matching.py` (disruption ↔ line /
stop, `distinct` republished copies, `cancelled_from` / `departs_towards`), `cancellations.py`
(`cancelled_departures`: origin / destination / time of the departures a message cancels), `incidents.py`
(`parse_incident`: real-time incident phrasing, kind / cause / section / direction / announced end; tonight's
interruptions to the end of service), `_ogc.py` (CQL, pagination via `next` links, error mapping), `_time.py`,
`_text.py` (HTML → text, `normalize` for name comparison, `split_summary` → `Disruption.summary` / `.details`:
first statement up to a line break, bullet or sentence, "Actuellement" dropped, cut at 110 characters between
words), `errors.py` (`IleviaError` ⊃ `IleviaConnectionError` ⊃ `IleviaTimeoutError`, `IleviaApiError(.status,
.message)`).

### API quirks (all verified live, all handled in pyilevia)

- **Timestamps** are Paris wall-clock times wrongly suffixed `Z`. `_time.parse_local_datetime` drops the
  `Z` and applies `Europe/Paris`; departures prefer `cle_tri`, whose trailing timestamp has the true offset.
- **Two line code systems**: `prochains_passages.code_ligne` is the *public* code (`TRAM`, `L5`);
  `perturbations` and `physical_stop` use the *internal* code (`71`, `ME1` = metro M1, `RME1` = relay bus B1).
  `LineCatalog` (from `couleurs_lignes`, one-to-one) maps them. `Departure.line` is public,
  `Disruption.line_code` / `Quay.line_codes` are internal.
- `physical_stop.code_ligne` is a **comma-separated list**. One row per quay; quays group into commercial
  stops by `code_arret_commercial` (up to 14 quays). **No metro quays** in the referential.
- A quay serves several lines *and directions*: a followed pair is line + destination (`sens_ligne`), not a quay.
  Destinations exist only in live departures (no referential).
- Departure station names are abbreviated ("CLEMENCEAU HIPP."): join departures to stops by quay code.
- Departures already gone and disruptions past `heure_fin_prevue` linger in the feeds: filtered client-side.
  Departures also go stale between polls: entities re-apply `upcoming(departures, now)` when they render.
- **Disruptions have no period**: `heure_fin_prevue` is mostly the first publication + 24 h (a night republication
  keeps it), a rolling publication window (`Disruption.expires_at`), not the disruption's end; some are shorter
  (a cancelled departure: shortly after it; tram slowdowns: hours or minutes), all filtered client-side. A message
  without an end ("la ligne 1 circule avec un temps d'attente allongé", 2026-12-08) stays in the feed past its
  window (36 h and counting). Type `Information`, or `Perturbation` (30 of 208 message versions collected by
  2026-12-19, not used). Many messages announce future or conditional changes ("les dimanches 6 et 13",
  "en cas d'activation"). Published ≠ in effect. No open source does better (no SIRI-SX / GTFS-RT Alerts for ilévia;
  MobiLille's backend is undocumented, no terms).
- `ILIKE` folds case but not accents: `search_stops` filters on `strStripAccents(nom_commercial_arret)`
  (GeoServer function, verified live), then keeps names holding every normalised word. It refuses queries under
  3 letters/digits (`IleviaQueryTooShortError`) and over 500 matched quays (`IleviaTooManyResultsError`).
- Without `limit`, the API returns whole collections (2 MB for `physical_stop`): always filter.
- No metro real-time, no theoretical timetable (no delay), GTFS-RT feed unusable (buses only, no names).
- **Real-time incidents** follow one phrasing: "En raison de <cause>, la ligne N du métro est interrompue|ralentie
  [entre les stations A et B] [(uniquement) en direction de X] jusque HHhMM environ" (`13h 55`, `05h15`, `22h`,
  `jusque06h 30`; once a template glitch, `jusque 07h 12/12/2026 07:30:00`, whose stamp is the end).
  The message stays published hours after that end, and is republished at night with a new `date_modification`:
  the end is the announced time closest to the publication (`_closest`). Item ids are not stable either
  (the whole feed got new ids on 2026-12-04 at 23:04 with unchanged texts): identify messages by text.
  Tonight's interruptions read "<cause> :\n► interruption de HHhMM à la fin de service" (published as they
  begin, 2026-12-06 22:30): interrupted from that time until 05:00 (`_SERVICE_RESUMES`; the end of service has no
  time in the feed, the first metro leaves after 5:00), `until_end_of_service`. With a day or month in the text
  ("les dimanches 6 et 13 décembre") it is a planned closure, not read.
  Past its announced ends, "L'interruption sur la ligne 1 du métro est toujours en cours." (2026-12-18 10:59, after
  "10:50"; still in the feed 32 h later): `open_ended`, 2 h at most (`_OPEN_ENDED`, our choice, not the feed's), and
  the state sensor drops it as soon as the line has a newer incident, even over.
- **Closed metro stations**: "La station de métro RIHOURest actuellement non desservie." (2026-12-19, the space missing
  in the feed), published 24 h, no reopening announced: `closed_station`, the name as written.

### Stop disruptions (`matching.py`)

Disruptions target lines (`LineRef`); skipped/moved stops are only in the message text. `for_stop` matches
first on a stop target (`StopPointRef`/`StopAreaRef` with a quay or commercial code), then on text, only for
messages about lines serving the stop: the stop name followed in the same sentence by a closure phrase
("non desservi", "report", "supprimé", "est fermé", "déplacé"...) or preceded by one ("ne dessert pas
l'arrêt", "fermeture de"). A name after "report" is the *replacement* stop and never matches, nor does one
after "direction (de)" / "vers" (the terminus a deviation passage opens with), nor anywhere inside that direction
(`_direction_patterns`: "En direction de Saint André Chemin de Messines", stop "CHEMIN DE MESSINES"), nor a name
inside a longer one of `known_names` (stop "GARE" vs "Gare Lille Flandres"; feed them from `get_stops_on_lines`).
Text and names are `_spelled_out` first, so that a dot only ends a sentence: dotted initials lose their dots ("PS de
Lezennes" = "P.S. DE LEZENNES"), a single capital initial too ("W. Churchill"), and `_ABBREVIATIONS` write out the
feed's abbreviations ("V. d'Ascq", while the referential has both "V. D ASCQ ..." and "VILLENEUVE D ASCQ ..."). That
list is explicit, no generic rule: add an entry when a real message needs one. Each match carries `MatchSource.TARGET`
/ `TEXT`. Test new phrasings against real messages in `test_matching.py`.

Cancelled departures (`cancellations.py`): "Ce 09/12, le(s) départ(s) suivant(s) n'est/ne sont pas réalisé(s) :▶ [de]
ORIGIN [vers DESTINATION] : HHhMM ▶ ..." (or "le tramway ne réalise pas les départs suivants :- de ...", bullets or
dashes, several times "13h17/14h27" or "06h36 et 08h28", a replacement "(réalisé à ...)" after them, not read) or
"votre ligne ne réalise pas le départ prévu à HHhMM de ORIGIN", the day from the text ("Ce 09/12", "Le lundi 07
décembre", year closest to the publication), else the publication's. Often announced ahead (04:00 for 20:15),
published until shortly after the departure. `cancelled_from` keeps those whose origin *is* the stop's name
(`_comparable` equality, no prefix: "Roubaix" is a town, a typo "Sarte" misses), after `_ORIGINS`, an explicit
table of the names the tram writes ("Lille Flandres", "Eurotéléport"): add an entry when a real message needs one.
`departs_towards` reads the destination as `concerns_destination` reads directions (none: every one).

Directions: `directions(text)` reads the directions a message is restricted to, only where one opens a passage
("► En direction de X, …", "Uniquement en direction de X", "est ralenti en direction de A/B"), never where it locates
a stop ("reportez-vous à l'arrêt Y desservi en direction de X", "de A vers B : 06h55"). `concerns_destination` drops
a message for a destination only when every named direction is *another known destination* of the line at the stop
(live departures + followed pairs): names are towns as often as termini ("Roubaix" for `EUROTELEPORT`), so an
unknown name keeps the message. Names compare word by word, in any order, prefixes allowed ("P." = "Pierre").

### Integration (`custom_components/mel_ilevia/`)

- One config entry (`single_config_entry`, nothing to type), favourites are **config subentries**:
  - stops (`SUBENTRY_STOP`): data `stop_code`, `quays`, `lines` (public codes, for manual pairs), `followed`
    (`[{line: public code, destination: label}]`). Subentry unique_id = commercial stop code. Flow: search
    (`search_stops`) → pick → pairs (live departures + manual line/destination) ; reconfigure = pairs step.
  - lines (`SUBENTRY_LINE`): data `line_code` (internal, as disruptions target it), unique_id = that code, title
    `ilévia {public code}`. Flow: one dropdown from `get_lines()`, metro, tram, then buses.
- `IleviaDeparturesCoordinator`: one `get_departures` per minute for every favourite quay (no stop: no
  polling). `IleviaDisruptionsCoordinator`: one `get_disruptions` every 2 min (no favourite: no polling),
  `distinct()` (a standing message is republished daily under a new id), then `for_stop` per favourite stop: the
  stops are fetched once (`get_stop`), the `known_names` again only when the set of disrupted lines serving them
  changes; `cancelled_from` per favourite stop too (`IleviaDisruptions.cancellations`).
  `entry.runtime_data = IleviaRuntimeData(client, lines, departures, disruptions)`. Any subentry change reloads the
  entry (update listener).
- `sensor.py`: per followed pair, `next` and `following` (disabled) timestamp sensors, unique_id
  `{subentry_id}_{slug(line)}_{slug(destination_key)}_{next|following}`, device per subentry
  (`DeviceEntryType.SERVICE`). `next` also carries its line's messages filtered by `concerns_destination` (attribute
  `messages`, unrecorded, refreshed by the disruptions coordinator too, as other integrations attach remarks to
  departures), and `cancelled` (unrecorded): the times of this pair's cancelled departures to come
  (`departs_towards`, line = the pair's). Entities re-apply `upcoming()` on render and schedule a re-render at the
  next departure time (+1 s). Translation key per mode (`next_departure_bus`/`_tram`) only for the icon.
  Sensors not created at setup (unfollowed pair, last favourite gone) are removed from the registry.
  Every `messages` item: `line` (public), `text`, `summary`, `details`, `links`, `updated` (+ `source` on closures).
  Messages: per line `{subentry_id}_messages`, per stop `{subentry_id}_stop_closures` (named "Stop messages", the
  unique id and translation key kept from when it only counted closures: closures with `kind` `closure` + `source`,
  then messages cancelling departures from the stop with `kind` `cancelled_departures` + `departures` still to
  come; counts, `messages` attribute out of the recorder, expired ones and departed ones dropped on render, the
  coordinator re-rendering every 2 min), and `{entry_id}_latest_message` (diagnostic timestamp, the
  messages published then as attribute, on an entry-level `ilévia` device so its entity id is
  `sensor.ilevia_latest_traffic_message`). Metro lines only:
  `{subentry_id}_state`, enum `no_incident` / `slowed` / `interrupted` from `parse_incident` on the line's messages,
  worst then newest incident started and not past its announced end (attributes `cause`, `since` = the announced
  start, else the message's publication, the feed having no start, `until` (None for "fin de service" and "toujours en
  cours"), `section`, `direction`); re-renders at the next start or end (`Incident.next_change`). `closed_stations`
  (always there, names from `closed_station`) is an attribute and not a state: the line runs through them. Base classes in
  `entity.py`: `IleviaEntity[Coordinator]`, `IleviaFavouriteEntity` (device per subentry).
- **Disruption corpus** (M2 line state): `scripts/collect_disruptions.py` polls the feed every 2 min on an always-on
  host (systemd user timer) and keeps every message version with first/last seen and the time it left the feed:
  the feed never says when an incident ends. Only the MEL feed is used: third-party aggregators (MobiLille, Lille
  Mobilité) are inspiration, never a source. Outages seen elsewhere go by hand into its `observed` table, never into
  `messages`: the feed misses some entirely (M1, 2026-12-10 17:44–19:30, power supply, never published).
- **HA 2026.3 compatibility** (`hacs.json` minimum): schemas always built with `voluptuous` through
  `config_flow._flow_schema`, typed `Any` (HA ≥ 2026.10 validates with probatio, accepts voluptuous schemas but
  types its flow API with `probatio.Schema`). Never import probatio: HA < 2026.10 serialises forms with voluptuous
  only, and the min CI job keeps probatio installed next to HA 2026.3. No `ConfigEntry.get_subentries_of_type`
  (use `stop_subentries` / `line_subentries`).

## Testing

- `tests/pyilevia/`: library tests on payloads recorded from the live API (`fixtures/`, refreshed with
  `scripts/record_fixtures.py`), served by a fake aiohttp OGC server (`conftest.py`: `fake_api.respond`,
  `fake_api.queries`). The fake does not apply CQL filters: feed it what the server would answer.
  Time-dependent tests use the `recorded_at` fixture (update it when re-recording).
- `tests/integration/`: Home Assistant side with `pytest-homeassistant-custom-component` (dev group; it pins
  HA and pytest). `conftest.py` patches `IleviaClient` in `__init__` and `config_flow` with a mock serving the
  recorded fixtures and freezes time at `RECORDED_AT`. Import the library as `custom_components.mel_ilevia
  .pyilevia` there. The plugin blocks sockets: the pyilevia tests lift that (`socket_enabled`) for their
  loopback fake API.

CI (`.github/workflows/ci.yml`): ruff, then mypy + pytest on Python 3.14; the HA version is chosen through
the plugin version: pinned (dev group), min (`PHCC_MIN`, the plugin for HA 2026.3.1), latest and beta (newest
plugin releases). The plugin lags HA by a few weeks and breaks with a newer HA (HA 2026.12 + plugin 0.13.375
fails at import): never install HA over it. `validate.yml`: HACS + hassfest. `release.yml`: on tag, runs the CI
workflow first, checks the manifest version and zips `custom_components/mel_ilevia` (pyilevia included).

Brand icon (`custom_components/mel_ilevia/brand/icon.png` 256 px, `icon@2x.png` 512 px): the official ilévia app
icon exactly as the App Store serves it (app id 429143032, Keolis Lille Métropole). The ilevia.fr legal notice
allows intact reproduction with the source cited (README) but forbids any adaptation without written consent:
never crop, trim, recolour or redraw it; if a takedown is requested, replace it with a neutral icon.
