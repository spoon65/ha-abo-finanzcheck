"""Monthly budget per account, editable from the dashboard."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SubBudgetConfigEntry
from .const import CURRENCIES
from .entity import SubBudgetEntity
from .manager import SubBudgetManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SubBudgetConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    manager = entry.runtime_data
    async_add_entities([BudgetNumber(manager, cur) for cur in CURRENCIES])


class BudgetNumber(SubBudgetEntity, NumberEntity):
    """Overall monthly spending budget of one currency (0 = no budget)."""

    _attr_icon = "mdi:wallet-outline"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_max_value = 100_000_000
    _attr_native_step = 1

    def __init__(self, manager: SubBudgetManager, account: str) -> None:
        super().__init__(manager, "monthly_budget", account=account)
        self._attr_native_unit_of_measurement = account

    @property
    def native_value(self) -> float:
        return self.manager.budget(self.account) or 0

    async def async_set_native_value(self, value: float) -> None:
        await self.manager.async_set_budget(self.account, value)
