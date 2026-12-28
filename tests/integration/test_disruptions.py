"""Traffic messages: favourite lines, metro state, followed departures, closed favourite stops, the latest message."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import STATE_UNAVAILABLE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mel_ilevia.const import CONF_LINE, CONF_LINE_CODE, DISRUPTIONS_INTERVAL, DOMAIN, SUBENTRY_LINE
from custom_components.mel_ilevia.pyilevia import Disruption, IleviaConnectionError, LineCatalog, Quay, Stop

from .conftest import FOLLOWED, line_subentry, stop_subentry

METRO = "sensor.ilevia_m1_traffic_messages"
CLOSURES = "sensor.gare_lille_flandres_stop_messages"
LATEST = "sensor.ilevia_latest_traffic_message"
METRO_STATE = "sensor.ilevia_m1_state"


@pytest.fixture
def config_entry(gare: Stop, catalog: LineCatalog) -> MockConfigEntry:
    """Gare Lille Flandres and the metro M1."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="ilévia",
        data={},
        subentries_data=[stop_subentry(gare, FOLLOWED), line_subentry(catalog, "ME1")],
    )


def _message(line_code: str, text: str, *, modified: str = "2026-12-04T14:30:00Z", item: str = "") -> Disruption:
    """A message published at ``modified`` (Paris time, suffixed Z like the feed) for 24 hours."""
    expires = (dt_util.parse_datetime(modified.removesuffix("Z")) + timedelta(days=1)).isoformat()  # type: ignore[operator]
    return Disruption.from_dict(
        {
            "identifiant_perturbation": item or f"test-{line_code}-{modified}",
            "cible": f"ILEVIA:LineRef::{line_code}:LOC",
            "type_perturbation": "Information",
            "message": text,
            "date_modification": modified,
            "heure_fin_prevue": f"{expires}Z",
        }
    )


async def _refresh(hass: HomeAssistant, frozen_time: Any) -> None:
    frozen_time.tick(DISRUPTIONS_INTERVAL + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


# ------------------------------------------------------------- favourite lines
async def test_line_messages(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    state = hass.states.get(METRO)
    assert state is not None
    # Four M1 messages recorded, one expired.
    assert state.state == "3"
    assert state.name == "ilévia M1 Traffic messages"
    assert state.attributes["line"] == "M1"
    assert state.attributes["line_color"] == "#FDC41F"
    messages = state.attributes["messages"]
    assert [message["line"] for message in messages] == ["M1"] * 3
    assert "INTERRUPTIONS DE LA LIGNE 1 DU METRO" in messages[0]["text"]
    assert messages[0]["summary"] == "🚧 INTERRUPTIONS DE LA LIGNE 1 DU METRO 🚧"
    assert messages[0]["details"].startswith("📅 la ligne 1 du métro ne circulera pas")
    assert [message["updated"] for message in messages] == sorted((m["updated"] for m in messages), reverse=True)


async def test_republished_message_is_counted_once(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: AsyncMock, disruptions: list[Disruption]
) -> None:
    newest = max((d for d in disruptions if d.line_code == "ME1"), key=lambda d: d.updated_at)  # type: ignore[arg-type,return-value]
    disruptions.append(_message("ME1", newest.message_html, modified="2026-12-04T14:00:00Z", item="copy"))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(METRO).state == "3"  # type: ignore[union-attr]


async def test_messages_expired_since_the_poll_are_dropped(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: AsyncMock, disruptions: list[Disruption]
) -> None:
    disruptions.append(_message("ME1", "Trafic interrompu.", modified="2026-12-03T14:00:00Z"))

    async def every_message(**_: Any) -> list[Disruption]:
        return disruptions  # expired ones included, as if they expired since the poll

    mock_client.get_disruptions.side_effect = every_message
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(METRO).state == "3"  # type: ignore[union-attr]


async def test_messages_are_out_of_history(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    for entity_id in (METRO, CLOSURES):
        entity = hass.data["entity_components"]["sensor"].get_entity(entity_id)
        assert "messages" in entity._unrecorded_attributes


async def test_api_down_makes_message_sensors_unavailable(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: AsyncMock, frozen_time: Any
) -> None:
    mock_client.get_disruptions.side_effect = IleviaConnectionError("down")
    await _refresh(hass, frozen_time)
    for entity_id in (METRO, METRO_STATE, CLOSURES, LATEST):
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE  # type: ignore[union-attr]
    # Departures come from another request.
    assert hass.states.get("sensor.gare_lille_flandres_14_wattignies_marais").state != STATE_UNAVAILABLE  # type: ignore[union-attr]


async def test_follow_a_line(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    result = await hass.config_entries.subentries.async_init(
        (setup_integration.entry_id, SUBENTRY_LINE), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    labels = [option["label"] for option in result["data_schema"].schema[CONF_LINE].config["options"]]
    # Metro first (M1 is already followed), then the tram, then buses numbered first.
    assert labels[:4] == ["M2", "TRAM", "9", "10"]
    assert labels.index("B1") > labels.index("852")

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {CONF_LINE: "ME2"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "ilévia M2"
    assert result["data"] == {CONF_LINE_CODE: "ME2"}
    await hass.async_block_till_done()
    subentry = next(s for s in setup_integration.subentries.values() if s.unique_id == "ME2")
    assert subentry.subentry_type == SUBENTRY_LINE
    assert hass.states.get("sensor.ilevia_m2_traffic_messages").state == "0"  # type: ignore[union-attr]


async def test_follow_a_line_api_down(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: AsyncMock
) -> None:
    mock_client.get_lines.side_effect = IleviaConnectionError("down")
    result = await hass.config_entries.subentries.async_init(
        (setup_integration.entry_id, SUBENTRY_LINE), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_line_followed_meanwhile(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    first = await hass.config_entries.subentries.async_init(
        (setup_integration.entry_id, SUBENTRY_LINE), context={"source": SOURCE_USER}
    )
    second = await hass.config_entries.subentries.async_init(
        (setup_integration.entry_id, SUBENTRY_LINE), context={"source": SOURCE_USER}
    )
    await hass.config_entries.subentries.async_configure(first["flow_id"], {CONF_LINE: "ME2"})
    await hass.async_block_till_done()
    result = await hass.config_entries.subentries.async_configure(second["flow_id"], {CONF_LINE: "ME2"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_no_favourite_no_request(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    mock_client.get_disruptions.assert_not_awaited()
    assert entry.runtime_data.disruptions.update_interval is None
    assert hass.states.get(LATEST) is None


# ------------------------------------------------------------------ metro state
PARIS = ZoneInfo("Europe/Paris")


def _incident(text: str, published: str) -> Disruption:
    """An M1 incident published at ``published`` (HH:MM, Paris) on the recorded day."""
    return _message(
        "ME1", f"En raison d'un défaut sur une rame, la ligne 1 du métro {text}", modified=f"2026-12-04T{published}:00Z"
    )


def _utc(hour: int, minute: int) -> str:
    return datetime(2026, 12, 4, hour, minute, tzinfo=PARIS).astimezone(ZoneInfo("UTC")).isoformat()


async def test_no_incident(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    # The recorded M1 messages: a planned closure and its companions, no incident.
    state = hass.states.get(METRO_STATE)
    assert state is not None
    assert state.state == "no_incident"
    assert state.name == "ilévia M1 State"
    assert state.attributes["options"] == ["no_incident", "slowed", "interrupted"]
    assert "since" not in state.attributes
    assert "until" not in state.attributes


async def test_interrupted_until_the_announced_end(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    disruptions: list[Disruption],
    frozen_time: Any,
) -> None:
    disruptions.append(
        _incident(
            "est interrompue entre les stations GARE LILLE FLANDRES et RIHOUR en direction de CHU-EURASANTE "
            "jusque 14h 49 environ.",
            "14:40",
        )
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(METRO_STATE)
    assert state is not None
    assert state.state == "interrupted"
    assert state.attributes["cause"] == "défaut sur une rame"
    assert state.attributes["since"] == _utc(14, 40)
    assert state.attributes["until"] == _utc(14, 49)
    assert state.attributes["section"] == ["GARE LILLE FLANDRES", "RIHOUR"]
    assert state.attributes["direction"] == "CHU-EURASANTE"
    assert hass.states.get(METRO).state == "4"  # type: ignore[union-attr]

    # At the announced end, before the next poll: the message is still published.
    polls = mock_client.get_disruptions.await_count
    frozen_time.move_to(datetime(2026, 12, 4, 14, 49, tzinfo=PARIS))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert mock_client.get_disruptions.await_count == polls
    assert hass.states.get(METRO_STATE).state == "no_incident"  # type: ignore[union-attr]
    assert hass.states.get(METRO).state == "4"  # type: ignore[union-attr]


async def test_interrupted_to_the_end_of_service(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    disruptions: list[Disruption],
    frozen_time: Any,
) -> None:
    """Announced at 14:40 for 14:49: interrupted from 14:49 (before the next poll) to the morning."""
    text = "Essais Alstom en cours :\n► interruption de 14h49 à la fin de service. Bus relais à disposition."
    disruptions.append(_message("ME1", text, modified="2026-12-04T14:40:00Z"))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(METRO_STATE).state == "no_incident"  # type: ignore[union-attr]

    polls = mock_client.get_disruptions.await_count
    frozen_time.move_to(datetime(2026, 12, 4, 14, 49, tzinfo=PARIS))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert mock_client.get_disruptions.await_count == polls
    state = hass.states.get(METRO_STATE)
    assert state is not None
    assert state.state == "interrupted"
    assert state.attributes["since"] == _utc(14, 49)
    assert state.attributes["until"] is None  # "à la fin de service": no time
    assert state.attributes["cause"] == "Essais Alstom en cours"

    frozen_time.move_to(datetime(2026, 12, 5, 4, 59, tzinfo=PARIS))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(METRO_STATE).state == "interrupted"  # type: ignore[union-attr]
    frozen_time.move_to(datetime(2026, 12, 5, 5, 0, tzinfo=PARIS))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(METRO_STATE).state == "no_incident"  # type: ignore[union-attr]


async def test_interrupted_beats_slowed(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: AsyncMock, disruptions: list[Disruption]
) -> None:
    disruptions.append(_incident("est interrompue jusque 15h30 environ.", "14:30"))
    disruptions.append(_incident("est ralentie jusque 15h00 environ.", "14:40"))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(METRO_STATE)
    assert state.state == "interrupted"  # type: ignore[union-attr]
    assert state.attributes["since"] == _utc(14, 30)  # type: ignore[union-attr]
    assert state.attributes["until"] == _utc(15, 30)  # type: ignore[union-attr]


STILL_IN_PROGRESS = (
    "L'interruption sur la ligne 1 du métro est toujours en cours. Nos équipes sont pleinement mobilisées à la "
    "résolution de l’incident et procèdent à l'ajustement de la durée de la perturbation."
)


async def test_still_in_progress_after_the_announced_end(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    disruptions: list[Disruption],
    frozen_time: Any,
) -> None:
    """No end announced any more: interrupted, without one, two hours at most."""
    disruptions.append(_incident("est interrompue jusque 14h 30 environ.", "14:10"))
    disruptions.append(_message("ME1", STILL_IN_PROGRESS, modified="2026-12-04T14:35:00Z"))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(METRO_STATE)
    assert state is not None
    assert state.state == "interrupted"
    assert state.attributes["since"] == _utc(14, 35)
    assert state.attributes["until"] is None

    frozen_time.move_to(datetime(2026, 12, 4, 16, 35, tzinfo=PARIS))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(METRO_STATE).state == "no_incident"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("text", "expected"),
    [("est ralentie jusque 15h30 environ.", "slowed"), ("est interrompue jusque 14h 38 environ.", "no_incident")],
)
async def test_a_newer_incident_replaces_the_one_still_in_progress(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    disruptions: list[Disruption],
    text: str,
    expected: str,
) -> None:
    """Its end counts, even past: the line does not go back to the older message."""
    disruptions.append(_message("ME1", STILL_IN_PROGRESS, modified="2026-12-04T14:20:00Z"))
    disruptions.append(_incident(text, "14:30"))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(METRO_STATE).state == expected  # type: ignore[union-attr]


async def test_ended_incident_still_published(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: AsyncMock, disruptions: list[Disruption]
) -> None:
    disruptions.append(_incident("est interrompue jusque 14h 30 environ.", "14:20"))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(METRO_STATE).state == "no_incident"  # type: ignore[union-attr]
    assert hass.states.get(METRO).state == "4"  # type: ignore[union-attr]


def _closed(station: str, published: str) -> Disruption:
    """The feed's wording, without a space after the name."""
    text = f"La station de métro {station}est actuellement non desservie. Merci de vous reporter sur les stations."
    return _message("ME1", text, modified=f"2026-12-04T{published}:00Z")


async def test_no_closed_station(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    assert hass.states.get(METRO_STATE).attributes["closed_stations"] == []  # type: ignore[union-attr]


async def test_closed_stations(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    disruptions: list[Disruption],
    frozen_time: Any,
) -> None:
    """Listed once each while their message is published; the line itself runs."""
    disruptions.append(_closed("GAMBETTA", "14:20"))
    disruptions.append(_closed("RIHOUR", "14:30"))
    disruptions.append(
        _message(
            "ME1",
            "En raison d'un colis suspect, la station de métro RIHOUR est non desservie.",
            modified="2026-12-04T14:35:00Z",
        )
    )
    disruptions.append(
        _message("ME2", "La station de métro FIVESest actuellement non desservie.", modified="2026-12-04T14:36:00Z")
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(METRO_STATE)
    assert state is not None
    assert state.state == "no_incident"
    assert sorted(state.attributes["closed_stations"]) == ["GAMBETTA", "RIHOUR"]

    disruptions[:] = [m for m in disruptions if "GAMBETTA" not in m.text]
    await _refresh(hass, frozen_time)
    assert hass.states.get(METRO_STATE).attributes["closed_stations"] == ["RIHOUR"]  # type: ignore[union-attr]


async def test_closed_station_during_an_incident(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: AsyncMock, disruptions: list[Disruption]
) -> None:
    disruptions.append(_closed("RIHOUR", "14:30"))
    disruptions.append(_incident("est ralentie jusque 15h00 environ.", "14:40"))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(METRO_STATE)
    assert state is not None
    assert state.state == "slowed"
    assert state.attributes["closed_stations"] == ["RIHOUR"]


async def test_message_out_of_history(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    entity = hass.data["entity_components"]["sensor"].get_entity(METRO_STATE)
    assert "message" in entity._unrecorded_attributes


async def test_no_state_for_a_bus_line(hass: HomeAssistant, catalog: LineCatalog, mock_client: AsyncMock) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={}, subentries_data=[line_subentry(catalog, "14")])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    subentry_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("sensor", DOMAIN, f"{subentry_id}_messages") is not None
    assert registry.async_get_entity_id("sensor", DOMAIN, f"{subentry_id}_state") is None


# ---------------------------------------------------------- followed departures
DEVIATION_14 = (
    "Actuellement, en raison d'un stationnement gênant , votre ligne est déviée :\n► En direction de Marquette les "
    "Voiles, les arrêts Lycée Louis Pasteur, Thionville et Caserne Kléber ne sont pas desservis.\nVous pouvez vous "
    "reporter aux arrêts Gare Lille Flandres et Ramadier."
)


def _departure_sensor(hass: HomeAssistant, entry: MockConfigEntry, unique_suffix: str) -> str:
    subentry_id = next(iter(entry.subentries))
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{subentry_id}_{unique_suffix}")
    assert entity_id is not None
    return entity_id


async def test_departure_messages(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    # The two recorded tram messages name no direction of their own ("quai direction Lille",
    # "Roubaix vers Lille"): both concern every tram departure.
    state = hass.states.get(_departure_sensor(hass, setup_integration, "tram_tourcoing_centre_next"))
    assert state is not None
    texts = [m["text"] for m in state.attributes["messages"]]
    assert len(texts) == 2
    assert any("Villa Cavrois" in text for text in texts)
    assert state.attributes["messages"][0]["line"] == "TRAM"
    assert (
        hass.states.get(  # type: ignore[union-attr]
            _departure_sensor(hass, setup_integration, "14_wattignies_marais_next")
        ).attributes["messages"]
        == []
    )
    entity = hass.data["entity_components"]["sensor"].get_entity(state.entity_id)
    assert "messages" in entity._unrecorded_attributes


async def test_departure_messages_of_other_directions_are_dropped(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: AsyncMock, disruptions: list[Disruption]
) -> None:
    disruptions.append(_message("14", DEVIATION_14))
    disruptions.append(
        _message(
            "14",
            "► En direction de Wattignies, l'arrêt Bas Jardin n'est pas desservi.",
            modified="2026-12-04T14:20:00Z",
        )
    )
    disruptions.append(_message("14", "Votre ligne est déviée.", modified="2026-12-04T14:10:00Z"))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(_departure_sensor(hass, config_entry, "14_wattignies_marais_next"))
    # Towards Marquette les Voiles, a destination running at the stop: not this one.
    assert [m["text"] for m in state.attributes["messages"]] == [  # type: ignore[union-attr]
        "► En direction de Wattignies, l'arrêt Bas Jardin n'est pas desservi.",
        "Votre ligne est déviée.",
    ]


async def test_departure_messages_follow_the_traffic_feed(
    hass: HomeAssistant, setup_integration: MockConfigEntry, mock_client: AsyncMock, disruptions: list[Disruption]
) -> None:
    entity_id = _departure_sensor(hass, setup_integration, "14_wattignies_marais_next")
    disruptions.append(_message("14", "Votre ligne est déviée."))
    departures = mock_client.get_departures.await_count
    await setup_integration.runtime_data.disruptions.async_refresh()
    await hass.async_block_till_done()
    assert mock_client.get_departures.await_count == departures
    assert [m["text"] for m in hass.states.get(entity_id).attributes["messages"]] == [  # type: ignore[union-attr]
        "Votre ligne est déviée."
    ]


async def test_no_messages_on_the_following_departure(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    entity_id = _departure_sensor(hass, setup_integration, "tram_tourcoing_centre_following")
    er.async_get(hass).async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(setup_integration.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state is not None
    assert "messages" not in state.attributes


# ------------------------------------------------------- closed favourite stops
async def test_no_closure_in_the_recorded_messages(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    # "L'arrêt Rihour n'est pas desservi et reporté à la Gare Lille Flandres": the replacement stop.
    state = hass.states.get(CLOSURES)
    assert state is not None
    assert state.state == "0"
    assert state.attributes["messages"] == []


async def test_closed_stop(
    hass: HomeAssistant, setup_integration: MockConfigEntry, disruptions: list[Disruption], frozen_time: Any
) -> None:
    disruptions.append(_message("14", "En raison de travaux, l'arrêt Gare Lille Flandres n'est pas desservi."))
    await _refresh(hass, frozen_time)
    state = hass.states.get(CLOSURES)
    assert state.state == "1"  # type: ignore[union-attr]
    [message] = state.attributes["messages"]  # type: ignore[union-attr]
    assert message["line"] == "14"
    assert message["source"] == "text"
    assert message["text"].startswith("En raison de travaux")


async def test_stop_named_like_part_of_another(
    hass: HomeAssistant, mock_client: AsyncMock, stops: list[Stop], disruptions: list[Disruption]
) -> None:
    """A stop called "GARE" is not closed by a message closing Gare Lille Flandres on its line."""
    quay = {"code_arret_commercial": "999", "code_arret_physique": "GAR001", "nom_commercial_arret": "GARE"}
    gare = Stop.group([Quay.from_dict({**quay, "code_ligne": "14"})])[0]
    stops.append(gare)
    disruptions.append(_message("14", "L'arrêt Gare Lille Flandres n'est pas desservi."))
    entry = MockConfigEntry(domain=DOMAIN, data={}, subentries_data=[stop_subentry(gare, [("14", "X")])])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.gare_stop_messages").state == "0"  # type: ignore[union-attr]


# ------------------------------------------- departures cancelled from a favourite stop
CANCELLED_14 = (
    "Ce 04/12, les départs suivants ne sont pas réalisés :▶ Gare Lille Flandres vers Wattignies Marais : 15h10"
    "▶ Gare Lille Flandres vers Marquette les Voiles : 15h20▶ Ramadier : 15h30"
)


async def _cancel(hass: HomeAssistant, disruptions: list[Disruption], frozen_time: Any) -> None:
    disruptions.append(_message("14", CANCELLED_14))
    await _refresh(hass, frozen_time)


async def test_cancelled_departures_from_the_stop(
    hass: HomeAssistant, setup_integration: MockConfigEntry, disruptions: list[Disruption], frozen_time: Any
) -> None:
    await _cancel(hass, disruptions, frozen_time)
    state = hass.states.get(CLOSURES)
    assert state.state == "1"  # type: ignore[union-attr]
    [message] = state.attributes["messages"]  # type: ignore[union-attr]
    assert message["kind"] == "cancelled_departures"
    assert message["line"] == "14"
    # From this stop only: not the one from Ramadier.
    assert message["departures"] == [
        {"destination": "Wattignies Marais", "departs_at": _utc(15, 10)},
        {"destination": "Marquette les Voiles", "departs_at": _utc(15, 20)},
    ]


async def test_cancelled_departures_of_the_pair(
    hass: HomeAssistant, setup_integration: MockConfigEntry, disruptions: list[Disruption], frozen_time: Any
) -> None:
    await _cancel(hass, disruptions, frozen_time)
    pair = hass.states.get(_departure_sensor(hass, setup_integration, "14_wattignies_marais_next"))
    # Towards Marquette les Voiles, another destination running at the stop: not this pair's.
    assert pair.attributes["cancelled"] == [_utc(15, 10)]  # type: ignore[union-attr]
    tram = hass.states.get(_departure_sensor(hass, setup_integration, "tram_tourcoing_centre_next"))
    assert tram.attributes["cancelled"] == []  # type: ignore[union-attr]
    entity = hass.data["entity_components"]["sensor"].get_entity(pair.entity_id)  # type: ignore[union-attr]
    assert "cancelled" in entity._unrecorded_attributes


async def test_cancelled_departures_leave(
    hass: HomeAssistant, setup_integration: MockConfigEntry, disruptions: list[Disruption], frozen_time: Any
) -> None:
    await _cancel(hass, disruptions, frozen_time)
    pair_id = _departure_sensor(hass, setup_integration, "14_wattignies_marais_next")
    frozen_time.move_to(datetime(2026, 12, 4, 15, 10, tzinfo=PARIS))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    [message] = hass.states.get(CLOSURES).attributes["messages"]  # type: ignore[union-attr]
    assert [d["departs_at"] for d in message["departures"]] == [_utc(15, 20)]
    assert _utc(15, 10) not in hass.states.get(pair_id).attributes["cancelled"]  # type: ignore[union-attr]
    frozen_time.move_to(datetime(2026, 12, 4, 15, 20, tzinfo=PARIS))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(CLOSURES).state == "0"  # type: ignore[union-attr]


async def test_stops_fetched_once_and_names_when_lines_change(
    hass: HomeAssistant,
    setup_integration: MockConfigEntry,
    mock_client: AsyncMock,
    disruptions: list[Disruption],
    frozen_time: Any,
) -> None:
    mock_client.get_stop.assert_awaited_once()
    # Lines with messages serving Gare Lille Flandres: the tram (71) and 86.
    mock_client.get_stops_on_lines.assert_awaited_once_with(frozenset({"71", "86"}))

    await _refresh(hass, frozen_time)
    assert mock_client.get_stops_on_lines.await_count == 1

    disruptions.append(_message("14", "Ligne 14 : arrêt Gare Lille Flandres déplacé."))
    await _refresh(hass, frozen_time)
    assert mock_client.get_stops_on_lines.await_count == 2
    mock_client.get_stops_on_lines.assert_awaited_with(frozenset({"14", "71", "86"}))
    mock_client.get_stop.assert_awaited_once()


# ----------------------------------------------------------- the latest message
async def test_latest_message(
    hass: HomeAssistant, setup_integration: MockConfigEntry, disruptions: list[Disruption]
) -> None:
    state = hass.states.get(LATEST)
    assert state is not None
    newest = max(d.updated_at for d in disruptions if d.updated_at)
    assert dt_util.parse_datetime(state.state) == newest.replace(microsecond=0)
    assert [m["updated"] for m in state.attributes["messages"]] == [newest.astimezone(dt_util.UTC).isoformat()]
    assert state.attributes["messages"][0]["text"]
    entry = er.async_get(hass).async_get(LATEST)
    assert entry is not None and entry.entity_category is EntityCategory.DIAGNOSTIC
    entity = hass.data["entity_components"]["sensor"].get_entity(LATEST)
    assert "messages" in entity._unrecorded_attributes


async def test_latest_messages_republished_together(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: AsyncMock, disruptions: list[Disruption]
) -> None:
    """At night the network republishes its messages at the same minute: all of them are shown."""
    disruptions.append(_message("ME1", "Premier message.", modified="2026-12-04T14:45:00Z"))
    disruptions.append(_message("14", "Second message.", modified="2026-12-04T14:45:00Z"))
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    messages = hass.states.get(LATEST).attributes["messages"]  # type: ignore[union-attr]
    assert sorted((m["line"], m["text"]) for m in messages) == [("14", "Second message."), ("M1", "Premier message.")]


async def test_last_favourite_removed(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    for subentry_id in list(setup_integration.subentries):
        hass.config_entries.async_remove_subentry(setup_integration, subentry_id)
        await hass.async_block_till_done()
    assert er.async_get(hass).async_get(LATEST) is None
    # No device left behind, the entry-level one included.
    assert dr.async_entries_for_config_entry(dr.async_get(hass), setup_integration.entry_id) == []
