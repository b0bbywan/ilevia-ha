"""Constants for the ilévia (MEL) integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "mel_ilevia"

ATTRIBUTION: Final = "Data: ilévia, Métropole Européenne de Lille open data (Licence Ouverte 2.0)"

# Config subentry types.
SUBENTRY_STOP: Final = "stop"
SUBENTRY_LINE: Final = "line"

# Stop subentry data.
CONF_STOP_CODE: Final = "stop_code"
CONF_QUAYS: Final = "quays"
CONF_LINES: Final = "lines"  # public codes of the lines serving the stop, for manual pairs
CONF_FOLLOWED: Final = "followed"  # [{"line": public code, "destination": label}]
CONF_LINE: Final = "line"
CONF_DESTINATION: Final = "destination"

# Line subentry data.
CONF_LINE_CODE: Final = "line_code"  # internal code (ME1 for metro M1), as disruptions target it

DEPARTURES_INTERVAL: Final = timedelta(seconds=60)
# A metro incident can be over in a few minutes (door fault on 2026-08-29: 13 min) and the feed
# is a dozen messages: poll it often.
DISRUPTIONS_INTERVAL: Final = timedelta(minutes=2)
# Departures listed in the next-departure sensor's attributes.
UPCOMING_IN_ATTRIBUTES: Final = 3
