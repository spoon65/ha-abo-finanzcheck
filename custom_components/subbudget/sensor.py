"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SubBudgetConfigEntry
from .const import CURRENCIES, CURRENCY_CHF, CURRENCY_THB, DUE_SOON_DAYS
from .entity import ACCOUNT_TOTAL, SubBudgetEntity
from .manager import SubBudgetManager
from .models import Subscription


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SubBudgetConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    manager = entry.runtime_data
    entities: list[SensorEntity] = [
        ExchangeRateSensor(manager),
        UpcomingPaymentSensor(manager),
        DueSoonSensor(manager),
    ]
    for account in [*CURRENCIES, ACCOUNT_TOTAL]:
        for key in METRICS:
            entities.append(MoneySensor(manager, account, key))
        entities.append(SavingsRateSensor(manager, account))
        if account != ACCOUNT_TOTAL:
            entities.append(MoneySensor(manager, account, "budget_remaining"))
            entities.append(BudgetUsedSensor(manager, account))
    async_add_entities(entities)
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
class NextPaymentSensor(SubBudgetEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, manager: SubBudgetManager, sub: Subscription) -> None:
        super().__init__(manager, "next_payment", sub)

    @property
    def native_value(self) -> date:
        return self.manager.next_due(self.sub.subentry_id)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.manager.payment_info(self.sub)


class DaysUntilSensor(SubBudgetEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.DAYS
    _attr_icon = "mdi:timer-sand"

    def __init__(self, manager: SubBudgetManager, sub: Subscription) -> None:
        super().__init__(manager, "days_until", sub)

    @property
    def native_value(self) -> int:
        return self.manager.days_until(self.sub.subentry_id)


class AmountSensor(SubBudgetEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2

    def __init__(self, manager: SubBudgetManager, sub: Subscription) -> None:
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
class ExchangeRateSensor(SubBudgetEntity, SensorEntity):
    _attr_native_unit_of_measurement = "THB/CHF"
    _attr_suggested_display_precision = 4
    _attr_icon = "mdi:swap-horizontal"

    def __init__(self, manager: SubBudgetManager) -> None:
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


class UpcomingPaymentSensor(SubBudgetEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:calendar-alert"

    def __init__(self, manager: SubBudgetManager) -> None:
        super().__init__(manager, "upcoming_payment")

    @property
    def native_value(self) -> date | None:
        upcoming = self.manager.upcoming(income=False)
        return self.manager.next_due(upcoming[0].subentry_id) if upcoming else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        upcoming = self.manager.upcoming(income=False)
        return self.manager.payment_info(upcoming[0]) if upcoming else {}


class DueSoonSensor(SubBudgetEntity, SensorEntity):
    _attr_icon = "mdi:bell-ring"

    def __init__(self, manager: SubBudgetManager) -> None:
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
def month_bounds(today: date) -> tuple[date, date]:
    start = today.replace(day=1)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return start, nxt - timedelta(days=1)


def year_bounds(today: date) -> tuple[date, date]:
    return date(today.year, 1, 1), date(today.year, 12, 31)


def _diff(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else round(a - b, 2)


# metric -> fn(manager, target currency, account filter or None)
Calc = Callable[[SubBudgetManager, str, str | None], float | None]


def _avg(income: bool) -> Calc:
    return lambda m, cur, acc: m.monthly_total(cur, income, acc)


def _actual(income: bool, bounds) -> Calc:
    return lambda m, cur, acc: m.period_total(cur, income, *bounds(m.today()), acc)


def _balance(inc: Calc, exp: Calc) -> Calc:
    return lambda m, cur, acc: _diff(inc(m, cur, acc), exp(m, cur, acc))


def _budget_left(m: SubBudgetManager, cur: str, acc: str | None) -> float | None:
    budget = m.budget(acc) if acc else None
    if budget is None:
        return None
    return _diff(budget, m.period_total(cur, False, *month_bounds(m.today()), acc))


METRICS: dict[str, tuple[Calc, str]] = {
    "income_avg_month": (_avg(True), "mdi:cash-plus"),
    "expenses_avg_month": (_avg(False), "mdi:cash-minus"),
    "balance_avg_month": (_balance(_avg(True), _avg(False)), "mdi:scale-balance"),
    "income_this_month": (_actual(True, month_bounds), "mdi:calendar-arrow-left"),
    "expenses_this_month": (_actual(False, month_bounds), "mdi:calendar-arrow-right"),
    "balance_this_month": (
        _balance(_actual(True, month_bounds), _actual(False, month_bounds)),
        "mdi:calendar-check",
    ),
    "open_this_month": (
        lambda m, cur, acc: m.open_until(cur, month_bounds(m.today())[1], False, acc),
        "mdi:calendar-alert",
    ),
    "income_this_year": (_actual(True, year_bounds), "mdi:calendar-arrow-left"),
    "expenses_this_year": (_actual(False, year_bounds), "mdi:calendar-arrow-right"),
    "balance_this_year": (
        _balance(_actual(True, year_bounds), _actual(False, year_bounds)),
        "mdi:calendar-check",
    ),
}
EXTRA: dict[str, tuple[Calc, str]] = {"budget_remaining": (_budget_left, "mdi:wallet")}


class MoneySensor(SubBudgetEntity, SensorEntity):
    """Money figure for one account (own currency) or the converted total."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2

    def __init__(self, manager: SubBudgetManager, account: str, key: str) -> None:
        super().__init__(manager, key, account=account)
        self._calc, self._attr_icon = {**METRICS, **EXTRA}[key]
        self._filter = None if account == ACCOUNT_TOTAL else account
        self._currency = manager.base_currency if account == ACCOUNT_TOTAL else account
        self._attr_native_unit_of_measurement = self._currency

    @property
    def native_value(self) -> float | None:
        return self._calc(self.manager, self._currency, self._filter)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._filter is not None:
            return None
        return {
            "chf": self._calc(self.manager, CURRENCY_CHF, None),
            "thb": self._calc(self.manager, CURRENCY_THB, None),
        }


class SavingsRateSensor(SubBudgetEntity, SensorEntity):
    """Share of average monthly income left after expenses."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:piggy-bank"

    def __init__(self, manager: SubBudgetManager, account: str) -> None:
        super().__init__(manager, "savings_rate", account=account)
        self._filter = None if account == ACCOUNT_TOTAL else account
        self._currency = manager.base_currency if account == ACCOUNT_TOTAL else account

    @property
    def native_value(self) -> float | None:
        income = self.manager.monthly_total(self._currency, True, self._filter)
        expenses = self.manager.monthly_total(self._currency, False, self._filter)
        if not income or expenses is None:
            return None
        return round((income - expenses) / income * 100, 1)


class BudgetUsedSensor(SubBudgetEntity, SensorEntity):
    """How much of the account's monthly budget this month's expenses use."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:chart-donut"

    def __init__(self, manager: SubBudgetManager, account: str) -> None:
        super().__init__(manager, "budget_used", account=account)

    @property
    def native_value(self) -> float | None:
        m = self.manager
        budget = m.budget(self.account)
        if not budget:
            return None
        spent = m.period_total(self.account, False, *month_bounds(m.today()), self.account)
        return None if spent is None else round(spent / budget * 100, 1)
