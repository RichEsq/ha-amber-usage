"""Amber Electric Usage: import Amber's metered usage and cost as statistics."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import AmberUsageConfigEntry, AmberUsageCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: AmberUsageConfigEntry) -> bool:
    """Set up Amber Electric Usage from a config entry."""
    coordinator = AmberUsageCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AmberUsageConfigEntry) -> bool:
    """Unload a config entry. Stored statistics are kept."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
