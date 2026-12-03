"""Dashboard form: description / name of the next booking or subscription."""

from __future__ import annotations

from homeassistant.components.text import TextEntity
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
    async_add_entities([DescriptionText(entry.runtime_data)])


class DescriptionText(SubBudgetEntity, TextEntity):
    _attr_icon = "mdi:text"
    _attr_native_max = 100

    def __init__(self, manager: SubBudgetManager) -> None:
        super().__init__(manager, "form_description")

    @property
    def native_value(self) -> str:
        return self.manager.draft.get("description", "")

    async def async_set_value(self, value: str) -> None:
        self.manager.set_draft("description", value)
