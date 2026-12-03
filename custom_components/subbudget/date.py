"""Dashboard form: date of the next booking / first due date of a subscription."""

from __future__ import annotations

from datetime import date

from homeassistant.components.date import DateEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SubBudgetConfigEntry
from .entity import SubBudgetEntity
from .manager import SubBudgetManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SubBudgetConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([FormDate(entry.runtime_data)])


class FormDate(SubBudgetEntity, DateEntity):
    """Shows today unless another date was picked."""

    _attr_icon = "mdi:calendar"

    def __init__(self, manager: SubBudgetManager) -> None:
        super().__init__(manager, "form_date")

    @property
    def native_value(self) -> date:
        return self.manager.draft.get("date") or self.manager.today()

    async def async_set_value(self, value: date) -> None:
        self.manager.set_draft("date", value)
