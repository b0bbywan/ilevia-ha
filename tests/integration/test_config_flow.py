"""Config flow: the single entry, then favourite stops as subentries."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mel_ilevia.const import (
    CONF_DESTINATION,
    CONF_FOLLOWED,
    CONF_LINE,
    CONF_LINES,
    CONF_QUAYS,
    CONF_STOP_CODE,
    DOMAIN,
    SUBENTRY_STOP,
)
from custom_components.mel_ilevia.pyilevia import (
    IleviaConnectionError,
    IleviaQueryTooShortError,
    IleviaTooManyResultsError,
    Quay,
    Stop,
)

from .conftest import GARE_LILLE_FLANDRES


def _value(line: str, destination: str) -> str:
    return json.dumps([line, destination])


# ------------------------------------------------------------------- the entry
async def test_create_entry(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "ilévia"
    assert result["data"] == {}


async def test_create_entry_api_down(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    mock_client.get_lines.side_effect = IleviaConnectionError("down")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    mock_client.get_lines.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_single_entry(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    MockConfigEntry(domain=DOMAIN, data={}).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


# ---------------------------------------------------------- adding a favourite
@pytest.fixture
async def entry(hass: HomeAssistant, mock_client: AsyncMock) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="ilévia", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _search(hass: HomeAssistant, entry: MockConfigEntry, query: str) -> Any:
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_STOP), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return await hass.config_entries.subentries.async_configure(result["flow_id"], {"query": query})


async def test_add_stop(hass: HomeAssistant, entry: MockConfigEntry, mock_client: AsyncMock, gare: Stop) -> None:
    result = await _search(hass, entry, "flandres")
    mock_client.search_stops.assert_awaited_once_with("flandres", limit=25)
    assert result["step_id"] == "stop"

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"stop": GARE_LILLE_FLANDRES})
    assert result["step_id"] == "pairs"
    assert result["description_placeholders"] == {"stop": "GARE LILLE FLANDRES"}
    mock_client.get_departures.assert_awaited_with(list(gare.quay_codes))

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_FOLLOWED: [_value("14", "WATTIGNIES MARAIS"), _value("TRAM", "TOURCOING CENTRE")]},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "GARE LILLE FLANDRES"
    assert result["unique_id"] == GARE_LILLE_FLANDRES
    assert result["data"] == {
        CONF_STOP_CODE: GARE_LILLE_FLANDRES,
        CONF_QUAYS: list(gare.quay_codes),
        CONF_LINES: list(gare.public_line_codes),
        CONF_FOLLOWED: [
            {CONF_LINE: "14", CONF_DESTINATION: "WATTIGNIES MARAIS"},
            {CONF_LINE: "TRAM", CONF_DESTINATION: "TOURCOING CENTRE"},
        ],
    }
    await hass.async_block_till_done()
    # The entry reloaded with the new stop: its quays are polled.
    assert set(gare.quay_codes) <= set(entry.runtime_data.departures.quays)


async def test_live_pairs_are_offered(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    result = await _search(hass, entry, "flandres")
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"stop": GARE_LILLE_FLANDRES})
    selector = result["data_schema"].schema[CONF_FOLLOWED].config
    labels = [option["label"] for option in selector["options"]]
    # Numbered lines first, in numeric order; each pair once.
    assert labels[:3] == ["14 → MARQUETTE LES VOILES", "14 → WATTIGNIES MARAIS", "50 → CHEMIN DE MESSINES"]
    assert "TRAM → TOURCOING CENTRE" in labels
    assert len(labels) == len(set(labels))


async def test_one_result_skips_the_choice(
    hass: HomeAssistant, entry: MockConfigEntry, mock_client: AsyncMock, gare: Stop
) -> None:
    mock_client.search_stops.return_value = [gare]
    result = await _search(hass, entry, "gare lille flandres")
    assert result["step_id"] == "pairs"


async def test_homonyms_get_their_commune(hass: HomeAssistant, entry: MockConfigEntry, mock_client: AsyncMock) -> None:
    def octroi(code: str, commune: str) -> Stop:
        quay = Quay.from_dict(
            {
                "code_arret_commercial": code,
                "code_arret_physique": f"Q{code}",
                "nom_commercial_arret": "L OCTROI",
                "commune": commune,
                "code_ligne_public": "18",
            }
        )
        return Stop.group([quay])[0]

    mock_client.search_stops.return_value = [octroi("447", "Lille"), octroi("5582", "Lomme")]
    result = await _search(hass, entry, "octroi")
    labels = [option["label"] for option in result["data_schema"].schema["stop"].config["options"]]
    assert labels == ["L OCTROI (Lille)", "L OCTROI (Lomme)"]
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"stop": "5582"})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_LINE: "18", CONF_DESTINATION: "Lomme Saint-Philibert"}
    )
    assert result["title"] == "L OCTROI (Lomme)"


async def test_manual_pair(hass: HomeAssistant, entry: MockConfigEntry, mock_client: AsyncMock) -> None:
    """A line not running right now, typed by hand, next to a live one."""
    result = await _search(hass, entry, "flandres")
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"stop": GARE_LILLE_FLANDRES})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_FOLLOWED: [_value("14", "WATTIGNIES MARAIS")],
            CONF_LINE: "N1",
            CONF_DESTINATION: " Lomme Saint-Philibert ",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_FOLLOWED] == [
        {CONF_LINE: "14", CONF_DESTINATION: "WATTIGNIES MARAIS"},
        {CONF_LINE: "N1", CONF_DESTINATION: "Lomme Saint-Philibert"},
    ]


async def test_manual_pair_duplicating_a_live_one(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    result = await _search(hass, entry, "flandres")
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"stop": GARE_LILLE_FLANDRES})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_FOLLOWED: [_value("14", "WATTIGNIES MARAIS")], CONF_LINE: "14", CONF_DESTINATION: "Wattignies Marais"},
    )
    assert result["data"][CONF_FOLLOWED] == [{CONF_LINE: "14", CONF_DESTINATION: "WATTIGNIES MARAIS"}]


@pytest.mark.parametrize(
    ("user_input", "error"),
    [
        ({}, "no_pair"),
        ({CONF_FOLLOWED: []}, "no_pair"),
        ({CONF_LINE: "N1"}, "manual_incomplete"),
        ({CONF_DESTINATION: "Lomme"}, "manual_incomplete"),
        ({CONF_LINE: "N1", CONF_DESTINATION: "   "}, "manual_incomplete"),
    ],
)
async def test_pairs_errors(
    hass: HomeAssistant, entry: MockConfigEntry, user_input: dict[str, Any], error: str
) -> None:
    result = await _search(hass, entry, "flandres")
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"stop": GARE_LILLE_FLANDRES})
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], user_input)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    # The form keeps working: fix it and finish.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_FOLLOWED: [_value("14", "WATTIGNIES MARAIS")]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_live_departures_unavailable(hass: HomeAssistant, entry: MockConfigEntry, mock_client: AsyncMock) -> None:
    mock_client.get_departures.side_effect = IleviaConnectionError("down")
    result = await _search(hass, entry, "flandres")
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"stop": GARE_LILLE_FLANDRES})
    assert result["step_id"] == "pairs"
    assert result["errors"] == {"base": "live_unavailable"}
    assert result["data_schema"].schema[CONF_FOLLOWED].config["options"] == []
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_LINE: "14", CONF_DESTINATION: "Wattignies Marais"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("raised", "errors"),
    [
        (IleviaQueryTooShortError(3), {"query": "query_too_short"}),
        (IleviaTooManyResultsError(1771, 500), {"query": "too_many_results"}),
        (IleviaConnectionError("down"), {"base": "cannot_connect"}),
    ],
)
async def test_search_errors(
    hass: HomeAssistant, entry: MockConfigEntry, mock_client: AsyncMock, raised: Exception, errors: dict[str, str]
) -> None:
    mock_client.search_stops.side_effect = raised
    result = await _search(hass, entry, "rue")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == errors


async def test_no_stop_found(hass: HomeAssistant, entry: MockConfigEntry, mock_client: AsyncMock) -> None:
    mock_client.search_stops.return_value = []
    result = await _search(hass, entry, "zzz")
    assert result["errors"] == {"query": "no_stop_found"}


async def test_stop_already_followed(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    result = await _search(hass, setup_integration, "flandres")
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"stop": GARE_LILLE_FLANDRES})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


# ----------------------------------------------------------------- reconfigure
async def test_reconfigure_pairs(hass: HomeAssistant, setup_integration: MockConfigEntry) -> None:
    subentry_id = next(iter(setup_integration.subentries))
    result = await setup_integration.start_subentry_reconfigure_flow(hass, subentry_id)
    assert result["step_id"] == "pairs"
    # The followed pairs come first, checked, even one not in the live list.
    schema = result["data_schema"].schema
    default = next(key for key in schema if key == CONF_FOLLOWED).default()
    assert default == [_value("14", "WATTIGNIES MARAIS"), _value("TRAM", "Tourcoing Centre")]
    labels = [option["label"] for option in schema[CONF_FOLLOWED].config["options"]]
    assert labels[:2] == ["14 → WATTIGNIES MARAIS", "TRAM → Tourcoing Centre"]
    assert "TRAM → TOURCOING CENTRE" not in labels  # same pair as the followed one

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_FOLLOWED: [_value("TRAM", "Tourcoing Centre"), _value("L5", "MARCQ FERME AUX OIES")]}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    subentry = setup_integration.subentries[subentry_id]
    assert subentry.data[CONF_FOLLOWED] == [
        {CONF_LINE: "TRAM", CONF_DESTINATION: "Tourcoing Centre"},
        {CONF_LINE: "L5", CONF_DESTINATION: "MARCQ FERME AUX OIES"},
    ]
    assert subentry.data[CONF_STOP_CODE] == GARE_LILLE_FLANDRES
