"""Constants for the ilévia (MEL) integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "mel_ilevia"

ATTRIBUTION: Final = "Data: ilévia, Métropole Européenne de Lille open data (Licence Ouverte 2.0)"

# Config subentry types.
SUBENTRY_STOP: Final = "stop"

# Stop subentry data.
CONF_STOP_CODE: Final = "stop_code"
CONF_QUAYS: Final = "quays"
CONF_LINES: Final = "lines"  # public codes of the lines serving the stop, for manual pairs
CONF_FOLLOWED: Final = "followed"  # [{"line": public code, "destination": label}]
CONF_LINE: Final = "line"
CONF_DESTINATION: Final = "destination"

DEPARTURES_INTERVAL: Final = timedelta(seconds=60)
# Departures listed in the next-departure sensor's attributes.
UPCOMING_IN_ATTRIBUTES: Final = 3
