"""State handling, currency conversion and reminders."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import Any

import aiohttp

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BASE_CURRENCY,
    CONF_MANUAL_RATE,
    CONF_NOTIFY_ACTION,
    CONF_PERSISTENT,
    CURRENCY_CHF,
    CURRENCY_THB,
    DOMAIN,
    DUE_SOON_DAYS,
    EVENT_PAYMENT_DUE,
    RATE_API_URL,
    SIGNAL_UPDATE,
    SUBENTRY_TYPE,
)
from .models import Subscription

_LOGGER = logging.getLogger(__name__)


class RateCoordinator(DataUpdateCoordinator[float]):
    """Fetches the CHF -> THB exchange rate (ECB data via frankfurter)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, manager: SubBudgetManager) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} exchange rate",
            update_interval=timedelta(hours=6),
        )
        self._manager = manager

    async def _async_update_data(self) -> float:
        manual = self.config_entry.options.get(CONF_MANUAL_RATE)
        if manual:
            return float(manual)
        try:
            session = async_get_clientsession(self.hass)
            async with session.get(
                RATE_API_URL, timeout=aiohttp.ClientTimeout(total=20)
            ) as resp:
                resp.raise_for_status()
                payload = await resp.json()
            rate = float(payload["rates"][CURRENCY_THB])
        except (aiohttp.ClientError, TimeoutError, KeyError, ValueError, TypeError) as err:
            if self._manager.last_rate:
                _LOGGER.warning(
                    "Exchange rate fetch failed (%s), using last known rate %s",
                    err,
                    self._manager.last_rate,
                )
                return self._manager.last_rate
            raise UpdateFailed(f"Exchange rate fetch failed: {err}") from err
        await self._manager.async_set_last_rate(rate)
        return rate


class SubBudgetManager:
    """Keeps next-due dates and does conversions/reminders."""

    coordinator: RateCoordinator

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, store: Store) -> None:
        self.hass = hass
        self.entry = entry
        self._store = store
        self._state: dict[str, dict[str, Any]] = {}
        self.last_rate: float | None = None
        self.budgets: dict[str, float] = {}
        self.subscriptions: dict[str, Subscription] = {}

    # ---------------------------------------------------------------- storage
    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.last_rate = data.get("last_rate")
        self.budgets = data.get("budgets", {})
        stored: dict[str, dict[str, Any]] = data.get("subscriptions", {})

        self.subscriptions = {
            sid: Subscription.from_data(sid, sub.title, sub.data)
            for sid, sub in self.entry.subentries.items()
            if sub.subentry_type == SUBENTRY_TYPE
        }
        self._state = {}
        for sid, sub in self.subscriptions.items():
            st = stored.get(sid)
            # New subscription or start date changed -> reset schedule
            if not st or st.get("start") != sub.start_date.isoformat():
                st = {"start": sub.start_date.isoformat(), "next_due": sub.start_date.isoformat(), "last_paid": None}
            self._state[sid] = st
        self._roll_forward()
        await self._async_save()

    async def _async_save(self) -> None:
        await self._store.async_save(
            {"last_rate": self.last_rate, "budgets": self.budgets, "subscriptions": self._state}
        )

    async def async_set_last_rate(self, rate: float) -> None:
        if rate != self.last_rate:
            self.last_rate = rate
            await self._async_save()

    def _signal(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_UPDATE.format(self.entry.entry_id))

    # ------------------------------------------------------------------ dates
    @staticmethod
    def today() -> date:
        return dt_util.now().date()

    def next_due(self, sid: str) -> date:
        return date.fromisoformat(self._state[sid]["next_due"])

    def last_paid(self, sid: str) -> date | None:
        value = self._state[sid].get("last_paid")
        return date.fromisoformat(value) if value else None

    def days_until(self, sid: str) -> int:
        return (self.next_due(sid) - self.today()).days

    def _roll_forward(self) -> bool:
        """Advance auto-debited subscriptions whose due date has passed."""
        today = self.today()
        changed = False
        for sid, sub in self.subscriptions.items():
            if not sub.auto_advance:
                continue
            due = self.next_due(sid)
            while due < today:
                self._state[sid]["last_paid"] = due.isoformat()
                due = sub.next_after(due)
                changed = True
            self._state[sid]["next_due"] = due.isoformat()
        return changed

    async def async_mark_paid(self, sid: str) -> None:
        sub = self.subscriptions[sid]
        self._state[sid]["last_paid"] = self.today().isoformat()
        self._state[sid]["next_due"] = sub.next_after(self.next_due(sid)).isoformat()
        await self._async_save()
        self._signal()

    def upcoming(self, income: bool | None = None) -> list[Subscription]:
        subs = [s for s in self.subscriptions.values() if income is None or s.is_income == income]
        return sorted(subs, key=lambda s: self.next_due(s.subentry_id))

    def due_soon(self) -> list[Subscription]:
        return [
            s for s in self.upcoming(income=False)
            if self.days_until(s.subentry_id) <= DUE_SOON_DAYS
        ]

    # --------------------------------------------------------------- currency
    @property
    def rate(self) -> float | None:
        """THB per 1 CHF."""
        return self.coordinator.data if self.coordinator.data else self.last_rate

    def convert(self, amount: float, from_cur: str, to_cur: str) -> float | None:
        if from_cur == to_cur:
            return amount
        if not self.rate:
            return None
        if from_cur == CURRENCY_CHF and to_cur == CURRENCY_THB:
            return amount * self.rate
        if from_cur == CURRENCY_THB and to_cur == CURRENCY_CHF:
            return amount / self.rate
        return None

    @property
    def base_currency(self) -> str:
        return self.entry.options.get(CONF_BASE_CURRENCY, CURRENCY_CHF)

    def budget(self, account: str) -> float | None:
        value = self.budgets.get(account)
        return float(value) if value else None

    async def async_set_budget(self, account: str, value: float) -> None:
        self.budgets[account] = value
        await self._async_save()
        self._signal()

    def _subs(self, income: bool, account: str | None) -> list[Subscription]:
        """Entries of one kind, optionally only those booked on one account (currency)."""
        return [
            s for s in self.subscriptions.values()
            if s.is_income == income and (account is None or s.currency == account)
        ]

    def _sum(self, items: list[tuple[float, str]], currency: str) -> float | None:
        total = 0.0
        for amount, cur in items:
            value = self.convert(amount, cur, currency)
            if value is None:
                return None
            total += value
        return round(total, 2)

    def monthly_total(
        self, currency: str, income: bool = False, account: str | None = None
    ) -> float | None:
        """Normalised (average) monthly amount of all expenses or incomes."""
        return self._sum([(s.monthly_amount, s.currency) for s in self._subs(income, account)], currency)

    def period_total(
        self, currency: str, income: bool, start: date, end: date, account: str | None = None
    ) -> float | None:
        """Actual sum of all due dates in [start, end]."""
        return self._sum(
            [
                (s.amount, s.currency)
                for s in self._subs(income, account)
                for _ in s.occurrences(start, end)
            ],
            currency,
        )

    def open_items(self, end: date, income: bool = False, account: str | None = None) -> list[tuple[Subscription, date]]:
        """Outstanding due dates (incl. overdue) until ``end``."""
        items: list[tuple[Subscription, date]] = []
        for s in self._subs(income, account):
            due = self.next_due(s.subentry_id)
            for _ in range(400):
                if due > end:
                    break
                items.append((s, due))
                due = s.next_after(due)
        return sorted(items, key=lambda x: x[1])

    def open_until(
        self, currency: str, end: date, income: bool = False, account: str | None = None
    ) -> float | None:
        """Sum still outstanding (incl. overdue) until ``end``."""
        return self._sum([(s.amount, s.currency) for s, _ in self.open_items(end, income, account)], currency)

    def payment_info(self, sub: Subscription) -> dict[str, Any]:
        sid = sub.subentry_id
        chf = self.convert(sub.amount, sub.currency, CURRENCY_CHF)
        thb = self.convert(sub.amount, sub.currency, CURRENCY_THB)
        return {
            "subscription_id": sid,
            "name": sub.name,
            "amount": sub.amount,
            "currency": sub.currency,
            "amount_chf": round(chf, 2) if chf is not None else None,
            "amount_thb": round(thb, 2) if thb is not None else None,
            "entry_type": sub.entry_type,
            "interval": sub.interval,
            "category": sub.category,
            "due_date": self.next_due(sid).isoformat(),
            "days_until": self.days_until(sid),
            "last_paid": (lp.isoformat() if (lp := self.last_paid(sid)) else None),
            "auto_advance": sub.auto_advance,
            "notes": sub.notes,
        }

    # -------------------------------------------------------------- scheduled
    async def async_midnight(self, now: datetime | None = None) -> None:
        if self._roll_forward():
            await self._async_save()
        self._signal()

    async def async_daily_check(self, now: datetime | None = None) -> None:
        """Send reminders for upcoming / due / overdue payments."""
        if self._roll_forward():
            await self._async_save()
        for sub in self.upcoming():
            if not sub.reminders:
                continue
            days = self.days_until(sub.subentry_id)
            if days == sub.reminder_days or days == 0 or (days < 0 and not sub.auto_advance):
                await self._async_remind(sub, days)
        self._signal()

    async def _async_remind(self, sub: Subscription, days: int) -> None:
        info = self.payment_info(sub)
        due = self.next_due(sub.subentry_id)
        if days > 0:
            when = f"in {days} Tag{'en' if days != 1 else ''}"
        elif days == 0:
            when = "heute"
        else:
            when = f"überfällig seit {-days} Tag{'en' if days != -1 else ''}"

        other = CURRENCY_THB if sub.currency == CURRENCY_CHF else CURRENCY_CHF
        converted = info[f"amount_{other.lower()}"]
        extra = f" (≈ {converted:,.2f} {other})" if converted is not None else ""
        if sub.is_income:
            message = (
                f"{sub.name}: {sub.amount:,.2f} {sub.currency}{extra} "
                f"Eingang erwartet am {due:%d.%m.%Y} – {when}."
            )
            title = "💰 Einnahme erwartet"
        else:
            message = (
                f"{sub.name}: {sub.amount:,.2f} {sub.currency}{extra} "
                f"fällig am {due:%d.%m.%Y} – {when}."
            )
            title = "💸 Zahlungserinnerung"

        self.hass.bus.async_fire(EVENT_PAYMENT_DUE, {**info, "message": message})

        if self.entry.options.get(CONF_PERSISTENT, True):
            persistent_notification.async_create(
                self.hass,
                message,
                title=title,
                notification_id=f"{DOMAIN}_{sub.subentry_id}",
            )

        if action := self.entry.options.get(CONF_NOTIFY_ACTION):
            domain, _, service = action.partition(".")
            if self.hass.services.has_service(domain, service):
                await self.hass.services.async_call(
                    domain, service, {"title": title, "message": message}, blocking=False
                )
            else:
                _LOGGER.warning("Notify action %s not found", action)
