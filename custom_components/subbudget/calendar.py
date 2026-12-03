"""Calendar with all upcoming subscription payments."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import SubBudgetConfigEntry
from .entity import SubBudgetEntity
from .manager import SubBudgetManager
from .models import Subscription


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SubBudgetConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([PaymentCalendar(entry.runtime_data)])


class PaymentCalendar(SubBudgetEntity, CalendarEntity):
    _attr_icon = "mdi:calendar-cash"

    def __init__(self, manager: SubBudgetManager) -> None:
        super().__init__(manager, "payments")

    def _event(self, sub: Subscription, day) -> CalendarEvent:
        return CalendarEvent(
            start=day,
            end=day + timedelta(days=1),
            summary=f"{'💰' if sub.is_income else '💸'} {sub.name}: {sub.amount:,.2f} {sub.currency}",
            description=sub.notes or None,
            uid=f"{sub.subentry_id}_{day.isoformat()}",
        )

    @property
    def event(self) -> CalendarEvent | None:
        upcoming = self.manager.upcoming(income=False)
        if not upcoming:
            return None
        sub = upcoming[0]
        return self._event(sub, self.manager.next_due(sub.subentry_id))

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        start = dt_util.as_local(start_date).date()
        end = dt_util.as_local(end_date).date()
        events = [
            self._event(sub, day)
            for sub in self.manager.subscriptions.values()
            for day in sub.occurrences(start, end)
        ]
        return sorted(events, key=lambda e: e.start)
