"""Sensor showing how recent the metered usage data from Amber is."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AmberUsageConfigEntry, AmberUsageCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AmberUsageConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensor."""
    async_add_entities([LatestDataSensor(entry.runtime_data)])


class LatestDataSensor(CoordinatorEntity[AmberUsageCoordinator], SensorEntity):
    """The end of the most recent hour of metered usage received from Amber."""

    _attr_has_entity_name = True
    _attr_translation_key = "latest_data"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: AmberUsageCoordinator) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.site_id}_latest_data"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.site_id)},
            name=f"Amber usage {coordinator.nmi}",
            manufacturer="Amber Electric",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> datetime | None:
        """Return when the metered data from Amber ends."""
        return self.coordinator.data.latest_data

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return when the estimates that follow the metered data end."""
        estimated_to = self.coordinator.data.estimated_to
        return {"estimated_to": estimated_to.isoformat() if estimated_to else None}
