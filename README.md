# ilévia (MEL) for Home Assistant

Next departures and traffic information for the ilévia network (Métropole Européenne
de Lille), from the MEL open data API. No API key needed.

> **Status: early development (M2).** Favourite stops, their next departures, traffic
> message counts and a first metro line state work; the state will read more kinds of
> messages once they are better known.
> Nothing is published on HACS yet.

## Features

- **Favourite stops**: follow line + destination pairs at a bus or tram stop (e.g.
  *Gare Lille Flandres · 14 → Wattignies Marais*). Each pair gets a sensor with the time
  of its next departure (Home Assistant shows "in 4 minutes"), the next three times as an
  attribute, and a disabled-by-default sensor for the following departure. The next
  departure also carries the traffic messages of its line as an attribute, without those
  restricted to another direction ("► En direction de Marquette les Voiles, …" is not shown
  on *14 → Wattignies Marais*).
- **Favourite lines**, metro included: the number of traffic messages published on the
  line, their texts and links as an attribute. The only way to follow the metro, which
  has no real-time departures.
- **Metro state**: a followed metro line also gets a *no incident* / *slowed* /
  *interrupted* sensor, with the cause, the announced end, and the section and direction
  when the message gives them. It reads the real-time incident messages ("…la ligne 1 du
  métro est interrompue jusque 13h55 environ") and goes back to *no incident* at the
  announced end, even though the message stays published for hours. Planned closures
  and messages without an announced end are not read yet.
- **Closed stops**: each favourite stop also counts the messages saying it is not served
  or moved (found in the message text, which is where the network writes it).
- A diagnostic sensor gives the time of the latest traffic message on the network, and
  that message (its line, text and links) as an attribute.
- Only favourites are queried: one request per minute for every favourite stop at once,
  one every 2 minutes for the traffic messages (a metro incident can be over in a few minutes).

Out of scope for now: V'Lille, park-and-ride car parks.

## Installation

Requires Home Assistant 2026.3 or later.

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=b0bbywan&repository=ilevia-ha&category=integration)

- **HACS**: the button above opens this repository in your HACS (as a custom repository
  until the integration is in the default store). Download *ilévia (MEL)*, then restart
  Home Assistant.
- **Manually**: copy `custom_components/mel_ilevia` into your configuration folder, then
  restart Home Assistant.

## Usage

[![Open your Home Assistant instance and start setting up ilévia (MEL).](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mel_ilevia)

1. Click the button above, or go to **Settings → Devices & services → Add integration →
   ilévia (MEL)**: nothing to type.
2. On the ilévia entry, **Add a stop**: search it by name (accents and case do not
   matter), pick it, then tick the line → destination pairs to follow. The list shows
   the departures running right now; for a line that is not running (at night, a rare
   line), pick it under *Other line* and type its destination.
3. To change the pairs of a stop later, reconfigure it from its menu.
4. **Follow a line** to count its traffic messages: metro first in the list.

When nothing leaves soon (at night), a departure sensor is *unknown*; sensors are
*unavailable* only when the open data API cannot be reached.

Message counts are *published* messages: the same text republished every morning is
counted once, but a message may announce a future change ("the Sundays 6 and 13") or
outlive the incident it reports.

## Removal

To stop following a stop or a line, delete it from its menu on the ilévia entry: its
device and sensors go with it. To remove the integration, delete the ilévia entry in
**Settings → Devices & services**, then, if it was installed with HACS, remove it from
HACS (or delete `custom_components/mel_ilevia`) and restart Home Assistant.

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
