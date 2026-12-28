# ilévia (MEL) for Home Assistant

[Français](README.md) · **English**

Next departures and traffic information for the ilévia network (Métropole Européenne
de Lille), from the MEL open data API. No API key needed.

> **Status: stable release.** Favourite stops, their next departures, traffic messages
> per line and per stop and the metro line state work; the state will read more kinds of
> messages once they are better known. The integration installs with HACS as a custom
> repository (it is not in the default list yet).

## Features

- **Favourite stops**: follow line + destination pairs at a bus or tram stop (e.g.
  *Gare Lille Flandres · 14 → Wattignies Marais*). Each pair gets a sensor with the time
  of its next departure (Home Assistant shows "in 4 minutes"), the next three times as an
  attribute, and a disabled-by-default sensor for the following departure. The next
  departure also carries the traffic messages of its line as an attribute, without those
  restricted to another direction ("► En direction de Marquette les Voiles, …" is not shown
  on *14 → Wattignies Marais*), and the times of its cancelled departures to come
  (attribute `cancelled`).
- **Favourite lines**, metro included: the number of traffic messages published on the
  line, their texts and links as an attribute. The only way to follow the metro, which
  has no real-time departures.
- **Metro state**: a followed metro line also gets a *no incident* / *slowed* /
  *interrupted* sensor, with the cause, since when (the announced start, else the
  message's publication: the feed gives no start), the announced end, and the section
  and direction when the message gives them. It reads the real-time incident messages
  ("…la ligne 1 du métro est interrompue jusque 13h55 environ") and goes back to *no
  incident* at the announced end, even though the message stays published for hours.
  It also reads tonight's interruptions ("► interruption de 22h30 à la fin de service"):
  interrupted from 22:30, with no end time, until the service resumes in the morning.
  An interruption "toujours en cours" (still in progress) has no announced end any more:
  the line stays interrupted, with no end time, until the next incident message, 2 hours at
  most. Closures planned for given days ("les dimanches 6 et 13 décembre") and other
  messages without an announced end are not read yet.
  Closed stations ("La station de métro RIHOUR est actuellement non desservie") are listed
  in the `closed_stations` attribute, without changing the state: the line is running. The
  feed does not announce the reopening: a station stays listed as long as its message is
  published, up to 24 hours.
- **Stop messages**: each favourite stop also counts the messages saying it is not served
  or moved (found in the message text, which is where the network writes it), and those
  cancelling a departure from it ("Ce 09/12, le départ suivant n'est pas réalisé :►
  Tourcoing Centre vers Gare Lille Flandres : 10h41"), as long as that departure is to
  come. The message must spell out the stop's whole name: "Roubaix vers Lille" names no
  stop.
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

### Messages on a dashboard

Every `messages` attribute (line, stop, departure and latest message sensors) lists the
messages with their full `text`, a one-line `summary` (the first statement, without the
leading "Actuellement", at most 110 characters) and the `details` that follow it (empty
when the summary says it all), and when it was `updated`. A Markdown card can then show
them compactly, one line per message with its publication time ("yesterday 13:38": a
message stays published 24 hours, an incident of yesterday would otherwise look current),
the rest unfolded on click; for a stop (adapt the entity prefix):

```yaml
type: markdown
title: Gare Lille Flandres
content: >-
  {%- set ns = namespace(seen=[]) -%}
  {%- for s in integration_entities('mel_ilevia')
       | select('search', '^sensor\.gare_lille_flandres_') -%}
  {%- for m in state_attr(s, 'messages') or [] if m.text not in ns.seen -%}
  {%- set ns.seen = ns.seen + [m.text] %}
  {%- set t = as_local(as_datetime(m.updated)) %}
  {%- set days = (now().date() - t.date()).days %}
  {%- set when = t.strftime('%H:%M') if days == 0 else ('yesterday ' if days == 1 else t.strftime('%d/%m ')) ~ t.strftime('%H:%M') %}
  {% if ns.seen | count > 1 %}<hr>{% endif %}{% if m.details %}<details><summary><b>{{ m.line }}</b> {{ when }} · {{ m.summary }}</summary>{{ m.details | replace('\n', '<br>') }}</details>{% else %}<div><b>{{ m.line }}</b> {{ when }} · {{ m.summary }}</div>{% endif %}
  {%- endfor -%}
  {%- endfor -%}
  {%- if not ns.seen %}No message.{% endif %}
```

The line breaks of the details become `<br>` (a Markdown card joins the lines of HTML),
and a rule separates the messages, unfolded or not.

#### Metro line

For a followed metro line, here M1: its state as a tile, the incident in progress (shown
only then), and its messages. Entity ids follow the language of the instance:
`sensor.ilevia_m1_state` and `sensor.ilevia_m1_traffic_messages` in English,
`sensor.ilevia_m1_etat` and `sensor.ilevia_m1_messages_trafic` in French. Replace them
in the four places marked below, the two templates included.

```yaml
type: vertical-stack
cards:
  - type: tile
    entity: sensor.ilevia_m1_state  # 1. French: sensor.ilevia_m1_etat
    name: Metro M1
  - type: conditional
    conditions:
      - condition: state
        entity: sensor.ilevia_m1_state  # 2. French: sensor.ilevia_m1_etat
        # Listed rather than "state_not: no_incident", which a mistyped id would meet.
        state:
          - slowed
          - interrupted
    card:
      type: markdown
      # 3. The state sensor again, on the first line of the template.
      content: >-
        {%- set s = 'sensor.ilevia_m1_state' -%}
        {#- Rendered even while the card is hidden: no attribute without incident. -#}
        {%- set since = state_attr(s, 'since') -%}
        {%- set until = state_attr(s, 'until') -%}
        {%- set start = ' since ' ~ as_timestamp(since) | timestamp_custom('%H:%M') if since else '' -%}
        {%- set end = ' until ' ~ as_timestamp(until) | timestamp_custom('%H:%M') if until else (' until the end of service' if 'fin de service' in (state_attr(s, 'message') or '') else ', end unknown') -%}
        {#- Upper case first only: "Essais Alstom en cours" keeps its name. -#}
        {%- set cause = state_attr(s, 'cause') or 'incident' -%}
        <ha-alert alert-type="{{ 'error' if is_state(s, 'interrupted') else 'warning' }}"
        title="{{ state_translated(s) }}{{ start }}{{ end }}">
        {{- cause[:1] | upper }}{{ cause[1:] -}}
        {%- if state_attr(s, 'section') %}, between {{ state_attr(s, 'section') | join(' and ') }}{% endif -%}
        {%- if state_attr(s, 'direction') %}, towards {{ state_attr(s, 'direction') }}{% endif -%}
        </ha-alert>
  - type: markdown
    title: M1 messages
    # 4. French: sensor.ilevia_m1_messages_trafic
    content: >-
      {%- for m in state_attr('sensor.ilevia_m1_traffic_messages', 'messages') or [] %}
      {%- set t = as_local(as_datetime(m.updated)) %}
      {%- set days = (now().date() - t.date()).days %}
      {%- set when = t.strftime('%H:%M') if days == 0 else ('yesterday ' if days == 1 else t.strftime('%d/%m ')) ~ t.strftime('%H:%M') %}
      {% if not loop.first %}<hr>{% endif %}{% if m.details %}<details><summary><b>{{ when }}</b> · {{ m.summary }}</summary>{{ m.details | replace('\n', '<br>') }}</details>{% else %}<div><b>{{ when }}</b> · {{ m.summary }}</div>{% endif %}
      {%- else %}No message.{% endfor %}
```

During an interruption published at 14:52 and announced "jusque 15h10", the second card
reads *Interrupted since 14:52 until 15:10 — Défaut sur une rame, between GARE LILLE
FLANDRES and RIHOUR, towards CHU-EURASANTE*, and disappears at 15:10. The card editor's
preview always shows a conditional card, an empty one without incident: on the dashboard
it is hidden. The messages card lists what is *published*: the incident message stays there for hours after
its end, the state does not. A planned closure is republished every night: its time is
that of the last publication, not of the closure.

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
