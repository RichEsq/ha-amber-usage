"""Sensor showing how recent the imported Amber usage data is."""

from __future__ import annotations

from datetime import datetime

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
    """The end of the most recent hour of metered usage that has been imported."""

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
        """Return when the imported data ends."""
        return self.coordinator.data.latest_data
