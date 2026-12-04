# ilévia (MEL) for Home Assistant

Next departures and traffic information for the ilévia network (Métropole Européenne
de Lille), from the MEL open data API. No API key needed.

> **Status: early development (M1).** Favourite stops and their next departures work;
> traffic information comes next. Nothing is published on HACS yet.

## Features

- **Favourite stops**: follow line + destination pairs at a bus or tram stop (e.g.
  *Gare Lille Flandres · 14 → Wattignies Marais*). Each pair gets a sensor with the time
  of its next departure (Home Assistant shows "in 4 minutes"), the next three times as an
  attribute, and a disabled-by-default sensor for the following departure.
- Only favourites are queried: one request per minute for every favourite stop at once.

Planned: traffic messages per favourite line and per stop (M2). Out of scope for now:
V'Lille, park-and-ride car parks.

## Installation

Requires Home Assistant 2026.3 or later. Until the integration is on HACS, add this
repository to HACS as a custom repository (category *Integration*), or copy
`custom_components/mel_ilevia` into your configuration folder, then restart.

## Usage

1. **Settings → Devices & services → Add integration → ilévia (MEL)**: nothing to type.
2. On the ilévia entry, **Add a stop**: search it by name (accents and case do not
   matter), pick it, then tick the line → destination pairs to follow. The list shows
   the departures running right now; for a line that is not running (at night, a rare
   line), pick it under *Other line* and type its destination.
3. To change the pairs of a stop later, reconfigure it from its menu.

When nothing leaves soon (at night), a sensor is *unknown*; it is *unavailable* only when
the open data API cannot be reached.

## Data source

[OGC API Features of the MEL open data portal](https://data.lillemetropole.fr/geoserver/ogc/features/v1/collections)
(`dsp_ilevia:*` collections). Known limits of the data:

- no real-time departures for the metro (disruptions only);
- estimated times only, no timetable: no delay computation;
- traffic messages carry no period: a published message may announce a future or
  conditional change, not one in effect now.

This project is not affiliated with ilévia, Keolis or the Métropole Européenne de Lille.
The integration icon is the unmodified icon of the official ilévia app
([App Store](https://apps.apple.com/fr/app/il%C3%A9via/id429143032), retrieved on 2026-12-04),
a trademark of Keolis Lille Métropole, used for identification only.

## Development

```bash
uv venv --python 3.14 && uv pip install --group dev
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy .
python scripts/record_fixtures.py   # refresh the recorded API payloads
```

The API client, `pyilevia`, lives in `custom_components/mel_ilevia/pyilevia/` and must
not import Home Assistant: it is meant to become a standalone package.

## License

MIT
