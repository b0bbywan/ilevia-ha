# ilévia (MEL) for Home Assistant

Next departures and traffic information for the ilévia network (Métropole Européenne
de Lille), from the MEL open data API. No API key needed.

> **Status: early development (M0).** The API client is ready; the integration itself
> (favourite stops, departure sensors, disruptions) comes in the next milestones.
> Nothing is installable from HACS yet.

## Planned features

- **Favourite stops**: follow line + destination pairs at a stop (e.g. *Gare Lille
  Flandres · 14 → Wattignies Marais*), each with a next-departure timestamp sensor.
- **Disruptions**: per followed pair, per stop (skipped or moved stops), and per
  favourite line, metro included.
- Only favourites are queried: one request per minute for every favourite stop at once.

Out of scope for now: V'Lille, park-and-ride car parks.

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
