"""SubBudget: subscription payment reminders in CHF and THB."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store

from .const import CONF_REMINDER_TIME, DEFAULT_REMINDER_TIME, DOMAIN, STORAGE_VERSION
from .manager import SubBudgetManager, RateCoordinator

PLATFORMS = [Platform.SENSOR, Platform.BUTTON, Platform.CALENDAR, Platform.NUMBER, Platform.TODO]

type SubBudgetConfigEntry = ConfigEntry[SubBudgetManager]


def _store(hass: HomeAssistant, entry: ConfigEntry) -> Store:
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")


async def async_setup_entry(hass: HomeAssistant, entry: SubBudgetConfigEntry) -> bool:
    """Set up from a config entry."""
    manager = SubBudgetManager(hass, entry, _store(hass, entry))
    await manager.async_load()

    manager.coordinator = RateCoordinator(hass, entry, manager)
    # Don't block setup if the rate API is down; conversions fall back to the last rate.
    await manager.coordinator.async_refresh()

    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    hour, minute, second = (
        int(p) for p in entry.options.get(CONF_REMINDER_TIME, DEFAULT_REMINDER_TIME).split(":")
    )
    entry.async_on_unload(
        async_track_time_change(
            hass, manager.async_daily_check, hour=hour, minute=minute, second=second
        )
    )
    entry.async_on_unload(
        async_track_time_change(hass, manager.async_midnight, hour=0, minute=0, second=5)
    )
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: SubBudgetConfigEntry) -> None:
    """Reload when options or subscriptions change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SubBudgetConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete stored state when the integration is removed."""
    await _store(hass, entry).async_remove()
