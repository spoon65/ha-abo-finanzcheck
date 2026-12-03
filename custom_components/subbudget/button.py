"""Buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SubBudgetConfigEntry
from .entity import SubBudgetEntity
from .manager import SubBudgetManager
from .models import Subscription


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SubBudgetConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    manager = entry.runtime_data
    async_add_entities([CheckRemindersButton(manager)])
    for sid, sub in manager.subscriptions.items():
        async_add_entities([MarkPaidButton(manager, sub)], config_subentry_id=sid)


class MarkPaidButton(SubBudgetEntity, ButtonEntity):
    """Advance the subscription to its next due date."""

    _attr_icon = "mdi:check-circle"

    def __init__(self, manager: SubBudgetManager, sub: Subscription) -> None:
        super().__init__(manager, "mark_paid", sub)

    async def async_press(self) -> None:
        await self.manager.async_mark_paid(self.sub.subentry_id)


class CheckRemindersButton(SubBudgetEntity, ButtonEntity):
    """Run the daily reminder check now (handy for testing)."""

    _attr_icon = "mdi:bell-check"

    def __init__(self, manager: SubBudgetManager) -> None:
        super().__init__(manager, "check_reminders")

    async def async_press(self) -> None:
        await self.manager.async_daily_check()
