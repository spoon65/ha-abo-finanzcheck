"""Data model and date math for subscriptions."""

from __future__ import annotations

import calendar
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .const import (
    CONF_AMOUNT,
    CONF_AUTO_ADVANCE,
    CONF_CATEGORY,
    CONF_CURRENCY,
    CONF_ENTRY_TYPE,
    CONF_INTERVAL,
    CONF_NOTES,
    CONF_REMINDER_DAYS,
    CONF_REMINDERS,
    CONF_START_DATE,
    DEFAULT_REMINDER_DAYS,
    INTERVAL_MONTHS,
    INTERVAL_WEEKS,
    MONTHLY_FACTOR,
    TYPE_EXPENSE,
    TYPE_INCOME,
)


def add_months(day: date, months: int, anchor_day: int) -> date:
    """Add months, keeping the anchor day (clamped to the month length)."""
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(anchor_day, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True, slots=True)
class Subscription:
    """One recurring payment."""

    subentry_id: str
    name: str
    amount: float
    currency: str
    interval: str
    start_date: date
    category: str
    reminder_days: int
    auto_advance: bool
    notes: str
    entry_type: str = TYPE_EXPENSE
    reminders: bool = True

    @classmethod
    def from_data(cls, subentry_id: str, title: str, data: Mapping[str, Any]) -> Subscription:
        """Build from subentry data."""
        return cls(
            subentry_id=subentry_id,
            name=title,
            amount=float(data[CONF_AMOUNT]),
            currency=data[CONF_CURRENCY],
            interval=data[CONF_INTERVAL],
            start_date=date.fromisoformat(data[CONF_START_DATE]),
            category=data.get(CONF_CATEGORY, "other"),
            reminder_days=int(data.get(CONF_REMINDER_DAYS, DEFAULT_REMINDER_DAYS)),
            auto_advance=bool(data.get(CONF_AUTO_ADVANCE, True)),
            notes=data.get(CONF_NOTES, ""),
            entry_type=data.get(CONF_ENTRY_TYPE, TYPE_EXPENSE),
            reminders=bool(data.get(CONF_REMINDERS, True)),
        )

    @property
    def is_income(self) -> bool:
        return self.entry_type == TYPE_INCOME

    @property
    def monthly_amount(self) -> float:
        """Payment normalised to one month."""
        return self.amount * MONTHLY_FACTOR[self.interval]

    def next_after(self, day: date) -> date:
        """Return the occurrence that follows ``day`` (``day`` must be an occurrence)."""
        if self.interval in INTERVAL_WEEKS:
            return day + timedelta(weeks=INTERVAL_WEEKS[self.interval])
        return add_months(day, INTERVAL_MONTHS[self.interval], self.start_date.day)

    def occurrences(self, start: date, end: date) -> Iterator[date]:
        """Yield all due dates in [start, end]."""
        current = self.start_date
        index = 0
        while current <= end:
            if current >= start:
                yield current
            index += 1
            if self.interval in INTERVAL_WEEKS:
                current = self.start_date + timedelta(
                    weeks=INTERVAL_WEEKS[self.interval] * index
                )
            else:
                current = add_months(
                    self.start_date,
                    INTERVAL_MONTHS[self.interval] * index,
                    self.start_date.day,
                )
