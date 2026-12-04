"""Base entity: a favourite stop is a service device tied to its config subentry."""

from __future__ import annotations

from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN
from .coordinator import IleviaDeparturesCoordinator


class IleviaStopEntity(CoordinatorEntity[IleviaDeparturesCoordinator]):
    """An entity of a favourite stop."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(self, coordinator: IleviaDeparturesCoordinator, subentry: ConfigSubentry) -> None:
        super().__init__(coordinator)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            name=subentry.title,
            manufacturer="ilévia",
            entry_type=DeviceEntryType.SERVICE,
        )
