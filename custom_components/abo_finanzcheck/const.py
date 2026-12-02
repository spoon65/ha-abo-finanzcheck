"""Constants for the Abo-Finanzcheck integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "abo_finanzcheck"
SUBENTRY_TYPE: Final = "subscription"

CURRENCY_CHF: Final = "CHF"
CURRENCY_THB: Final = "THB"
CURRENCIES: Final = [CURRENCY_CHF, CURRENCY_THB]

# Hub settings (stored in entry.options)
CONF_REMINDER_TIME: Final = "reminder_time"
CONF_NOTIFY_ACTION: Final = "notify_action"
CONF_PERSISTENT: Final = "persistent_notification"
CONF_MANUAL_RATE: Final = "manual_rate"

DEFAULT_REMINDER_TIME: Final = "09:00:00"

# Subscription fields (stored in subentry.data)
CONF_AMOUNT: Final = "amount"
CONF_CURRENCY: Final = "currency"
CONF_INTERVAL: Final = "interval"
CONF_START_DATE: Final = "start_date"
CONF_CATEGORY: Final = "category"
CONF_REMINDER_DAYS: Final = "reminder_days"
CONF_AUTO_ADVANCE: Final = "auto_advance"
CONF_NOTES: Final = "notes"

DEFAULT_REMINDER_DAYS: Final = 3

INTERVAL_WEEKS: Final = {"weekly": 1, "biweekly": 2}
INTERVAL_MONTHS: Final = {"monthly": 1, "quarterly": 3, "semiannual": 6, "yearly": 12}
INTERVALS: Final = [*INTERVAL_WEEKS, *INTERVAL_MONTHS]

# Factor to normalise one payment to a monthly amount
MONTHLY_FACTOR: Final = {
    "weekly": 52 / 12,
    "biweekly": 26 / 12,
    "monthly": 1.0,
    "quarterly": 1 / 3,
    "semiannual": 1 / 6,
    "yearly": 1 / 12,
}

CATEGORIES: Final = [
    "streaming",
    "software",
    "insurance",
    "utilities",
    "telecom",
    "housing",
    "mobility",
    "health",
    "other",
]

DUE_SOON_DAYS: Final = 7

EVENT_PAYMENT_DUE: Final = f"{DOMAIN}_payment_due"
SIGNAL_UPDATE: Final = f"{DOMAIN}_update_{{}}"

STORAGE_VERSION: Final = 1
RATE_API_URL: Final = "https://api.frankfurter.dev/v1/latest?base=CHF&symbols=THB"
