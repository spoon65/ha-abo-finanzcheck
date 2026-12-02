"""Buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AboConfigEntry
from .entity import AboEntity
from .manager import AboManager
from .models import Subscription


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AboConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    manager = entry.runtime_data
    async_add_entities([CheckRemindersButton(manager)])
    for sid, sub in manager.subscriptions.items():
        async_add_entities([MarkPaidButton(manager, sub)], config_subentry_id=sid)


class MarkPaidButton(AboEntity, ButtonEntity):
    """Advance the subscription to its next due date."""

    _attr_icon = "mdi:check-circle"

    def __init__(self, manager: AboManager, sub: Subscription) -> None:
        super().__init__(manager, "mark_paid", sub)

    async def async_press(self) -> None:
        await self.manager.async_mark_paid(self.sub.subentry_id)


class CheckRemindersButton(AboEntity, ButtonEntity):
    """Run the daily reminder check now (handy for testing)."""

    _attr_icon = "mdi:bell-check"

    def __init__(self, manager: AboManager) -> None:
        super().__init__(manager, "check_reminders")

    async def async_press(self) -> None:
        await self.manager.async_daily_check()
