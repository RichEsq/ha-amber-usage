"""Amber Electric Usage: import Amber's metered usage and cost as statistics."""

from __future__ import annotations

from datetime import datetime

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store

from .const import DOMAIN, UPDATE_MINUTE
from .coordinator import STORAGE_VERSION, AmberUsageConfigEntry, AmberUsageCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: AmberUsageConfigEntry) -> bool:
    """Set up Amber Electric Usage from a config entry."""
    coordinator = AmberUsageCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    async def refresh(now: datetime) -> None:
        await coordinator.async_request_refresh()

    # Refresh shortly after each hour, once Home Assistant has compiled the
    # previous hour's statistics for the local meter.
    entry.async_on_unload(
        async_track_time_change(hass, refresh, minute=UPDATE_MINUTE, second=0)
    )
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_reload_entry(hass: HomeAssistant, entry: AmberUsageConfigEntry) -> None:
    """Reload when the options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AmberUsageConfigEntry) -> bool:
    """Unload a config entry. Stored statistics are kept."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: AmberUsageConfigEntry) -> None:
    """Remove the integration's own bookkeeping. Stored statistics are kept."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
