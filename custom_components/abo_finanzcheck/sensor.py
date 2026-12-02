"""Sensors."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTime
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
        total = self.manager.monthly_total(self._currency)
        return None if total is None else round(total * self._factor, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        by_cat: dict[str, float] = {}
        for sub in self.manager.subscriptions.values():
            value = self.manager.convert(sub.monthly_amount, sub.currency, self._currency)
            if value is not None:
                by_cat[sub.category] = by_cat.get(sub.category, 0) + value * self._factor
        return {
            "subscriptions": len(self.manager.subscriptions),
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
        upcoming = self.manager.upcoming()
        return self.manager.next_due(upcoming[0].subentry_id) if upcoming else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        upcoming = self.manager.upcoming()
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
