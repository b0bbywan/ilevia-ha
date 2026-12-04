"""Base entity: each favourite (stop or line) is a service device tied to its config subentry."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator

from .const import ATTRIBUTION, DOMAIN


class IleviaEntity[CoordinatorT: DataUpdateCoordinator[Any]](CoordinatorEntity[CoordinatorT]):
    """An entity of the integration."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION


class IleviaFavouriteEntity[CoordinatorT: DataUpdateCoordinator[Any]](IleviaEntity[CoordinatorT]):
    """An entity of a favourite stop or line, on the favourite's device."""

    def __init__(self, coordinator: CoordinatorT, subentry: ConfigSubentry) -> None:
        super().__init__(coordinator)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            name=subentry.title,
            manufacturer="ilévia",
            entry_type=DeviceEntryType.SERVICE,
        )
