"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AboConfigEntry
from .const import CURRENCY_CHF, CURRENCY_THB, DUE_SOON_DAYS
from .entity import AboEntity
from .manager import AboManager
from .models import Subscription


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AboConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    manager = entry.runtime_data
    async_add_entities(
        [
            MonthlyTotalSensor(manager, CURRENCY_CHF, yearly=False),
            MonthlyTotalSensor(manager, CURRENCY_THB, yearly=False),
            MonthlyTotalSensor(manager, CURRENCY_CHF, yearly=True),
            MonthlyTotalSensor(manager, CURRENCY_THB, yearly=True),
            ExchangeRateSensor(manager),
            UpcomingPaymentSensor(manager),
            DueSoonSensor(manager),
            *_budget_sensors(manager),
            SavingsRateSensor(manager),
            BudgetUsedSensor(manager),
        ]
    )
    for sid, sub in manager.subscriptions.items():
        async_add_entities(
            [
                NextPaymentSensor(manager, sub),
                DaysUntilSensor(manager, sub),
                AmountSensor(manager, sub),
            ],
            config_subentry_id=sid,
        )


# --------------------------------------------------------------- per subscription
class NextPaymentSensor(AboEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, manager: AboManager, sub: Subscription) -> None:
        super().__init__(manager, "next_payment", sub)

    @property
    def native_value(self) -> date:
        return self.manager.next_due(self.sub.subentry_id)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.manager.payment_info(self.sub)


class DaysUntilSensor(AboEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.DAYS
    _attr_icon = "mdi:timer-sand"

    def __init__(self, manager: AboManager, sub: Subscription) -> None:
        super().__init__(manager, "days_until", sub)

    @property
    def native_value(self) -> int:
        return self.manager.days_until(self.sub.subentry_id)


class AmountSensor(AboEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2

    def __init__(self, manager: AboManager, sub: Subscription) -> None:
        super().__init__(manager, "amount", sub)
        self._attr_native_unit_of_measurement = sub.currency

    @property
    def native_value(self) -> float:
        return self.sub.amount

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        m = self.manager
        return {
            "monthly_chf": _r(m.convert(self.sub.monthly_amount, self.sub.currency, CURRENCY_CHF)),
            "monthly_thb": _r(m.convert(self.sub.monthly_amount, self.sub.currency, CURRENCY_THB)),
            "interval": self.sub.interval,
            "category": self.sub.category,
        }


# --------------------------------------------------------------------- hub
class MonthlyTotalSensor(AboEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:cash-multiple"

    def __init__(self, manager: AboManager, currency: str, yearly: bool) -> None:
        period = "yearly" if yearly else "monthly"
        super().__init__(manager, f"{period}_total_{currency.lower()}")
        self._currency = currency
        self._factor = 12 if yearly else 1
        self._attr_native_unit_of_measurement = currency

    @property
    def native_value(self) -> float | None:
        total = self.manager.monthly_total(self._currency, income=False)
        return None if total is None else round(total * self._factor, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        by_cat: dict[str, float] = {}
        for sub in self.manager.subscriptions.values():
            if sub.is_income:
                continue
            value = self.manager.convert(sub.monthly_amount, sub.currency, self._currency)
            if value is not None:
                by_cat[sub.category] = by_cat.get(sub.category, 0) + value * self._factor
        return {
            "subscriptions": len([s for s in self.manager.subscriptions.values() if not s.is_income]),
            "by_category": {k: round(v, 2) for k, v in sorted(by_cat.items())},
        }


class ExchangeRateSensor(AboEntity, SensorEntity):
    _attr_native_unit_of_measurement = "THB/CHF"
    _attr_suggested_display_precision = 4
    _attr_icon = "mdi:swap-horizontal"

    def __init__(self, manager: AboManager) -> None:
        super().__init__(manager, "exchange_rate")

    @property
    def native_value(self) -> float | None:
        return self.manager.rate

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        rate = self.manager.rate
        return {
            "chf_per_thb": round(1 / rate, 6) if rate else None,
            "source": "manual" if self.manager.entry.options.get("manual_rate") else "ECB (frankfurter.dev)",
            "last_update_success": self.manager.coordinator.last_update_success,
        }


class UpcomingPaymentSensor(AboEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:calendar-alert"

    def __init__(self, manager: AboManager) -> None:
        super().__init__(manager, "upcoming_payment")

    @property
    def native_value(self) -> date | None:
        upcoming = self.manager.upcoming(income=False)
        return self.manager.next_due(upcoming[0].subentry_id) if upcoming else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        upcoming = self.manager.upcoming(income=False)
        return self.manager.payment_info(upcoming[0]) if upcoming else {}


class DueSoonSensor(AboEntity, SensorEntity):
    _attr_icon = "mdi:bell-ring"

    def __init__(self, manager: AboManager) -> None:
        super().__init__(manager, "due_soon")

    @property
    def native_value(self) -> int:
        return len(self.manager.due_soon())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        m = self.manager
        soon = m.due_soon()
        return {
            "days": DUE_SOON_DAYS,
            "payments": [m.payment_info(s) for s in soon],
            "total_chf": _r(_sum(m.convert(s.amount, s.currency, CURRENCY_CHF) for s in soon)),
            "total_thb": _r(_sum(m.convert(s.amount, s.currency, CURRENCY_THB) for s in soon)),
        }


def _sum(values) -> float | None:
    total = 0.0
    for v in values:
        if v is None:
            return None
        total += v
    return total


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


# ------------------------------------------------------------------- budget
def _month_bounds(today: date) -> tuple[date, date]:
    start = today.replace(day=1)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return start, nxt - timedelta(days=1)


def _year_bounds(today: date) -> tuple[date, date]:
    return date(today.year, 1, 1), date(today.year, 12, 31)


def _diff(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else round(a - b, 2)


Calc = Callable[[AboManager, str], float | None]


def _budget_sensors(m: AboManager) -> list[SensorEntity]:
    def avg(income: bool, factor: int) -> Calc:
        return lambda mm, cur: _scale(mm.monthly_total(cur, income=income), factor)

    def avg_balance(factor: int) -> Calc:
        return lambda mm, cur: _scale(
            _diff(mm.monthly_total(cur, income=True), mm.monthly_total(cur, income=False)), factor
        )

    def actual(income: bool, bounds) -> Calc:
        return lambda mm, cur: mm.period_total(cur, income, *bounds(mm.today()))

    def actual_balance(bounds) -> Calc:
        return lambda mm, cur: _diff(
            mm.period_total(cur, True, *bounds(mm.today())),
            mm.period_total(cur, False, *bounds(mm.today())),
        )

    def open_month(income: bool) -> Calc:
        return lambda mm, cur: mm.open_until(cur, _month_bounds(mm.today())[1], income=income)

    def budget_left(mm: AboManager, cur: str) -> float | None:
        if mm.monthly_budget is None:
            return None
        budget = mm.convert(mm.monthly_budget, mm.base_currency, cur)
        spent = mm.period_total(cur, False, *_month_bounds(mm.today()))
        return _diff(budget, spent)

    specs: list[tuple[str, Calc, str]] = [
        ("income_monthly", avg(True, 1), "mdi:cash-plus"),
        ("balance_monthly", avg_balance(1), "mdi:scale-balance"),
        ("income_yearly", avg(True, 12), "mdi:cash-plus"),
        ("balance_yearly", avg_balance(12), "mdi:scale-balance"),
        ("this_month_income", actual(True, _month_bounds), "mdi:calendar-arrow-left"),
        ("this_month_expenses", actual(False, _month_bounds), "mdi:calendar-arrow-right"),
        ("this_month_balance", actual_balance(_month_bounds), "mdi:calendar-check"),
        ("this_month_open", open_month(False), "mdi:calendar-alert"),
        ("this_year_income", actual(True, _year_bounds), "mdi:calendar-arrow-left"),
        ("this_year_expenses", actual(False, _year_bounds), "mdi:calendar-arrow-right"),
        ("this_year_balance", actual_balance(_year_bounds), "mdi:calendar-check"),
        ("budget_remaining", budget_left, "mdi:wallet"),
    ]
    return [BudgetSensor(m, key, calc, icon) for key, calc, icon in specs]


def _scale(value: float | None, factor: int) -> float | None:
    return None if value is None else round(value * factor, 2)


class BudgetSensor(AboEntity, SensorEntity):
    """A money figure in the base currency; both currencies as attributes."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2

    def __init__(self, manager: AboManager, key: str, calc: Calc, icon: str) -> None:
        super().__init__(manager, key)
        self._calc = calc
        self._attr_icon = icon
        self._attr_native_unit_of_measurement = manager.base_currency

    @property
    def native_value(self) -> float | None:
        return self._calc(self.manager, self.manager.base_currency)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "chf": self._calc(self.manager, CURRENCY_CHF),
            "thb": self._calc(self.manager, CURRENCY_THB),
        }


class SavingsRateSensor(AboEntity, SensorEntity):
    """Share of average monthly income left after expenses."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:piggy-bank"

    def __init__(self, manager: AboManager) -> None:
        super().__init__(manager, "savings_rate")

    @property
    def native_value(self) -> float | None:
        cur = self.manager.base_currency
        income = self.manager.monthly_total(cur, income=True)
        expenses = self.manager.monthly_total(cur, income=False)
        if not income or expenses is None:
            return None
        return round((income - expenses) / income * 100, 1)


class BudgetUsedSensor(AboEntity, SensorEntity):
    """How much of the monthly budget this month's expenses use."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:chart-donut"

    def __init__(self, manager: AboManager) -> None:
        super().__init__(manager, "budget_used")

    @property
    def native_value(self) -> float | None:
        m = self.manager
        if not m.monthly_budget:
            return None
        spent = m.period_total(m.base_currency, False, *_month_bounds(m.today()))
        return None if spent is None else round(spent / m.monthly_budget * 100, 1)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"budget": self.manager.monthly_budget, "currency": self.manager.base_currency}
