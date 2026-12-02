"""Config flow, options flow and subscription subentry flow."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .const import (
    CATEGORIES,
    CONF_AMOUNT,
    CONF_AUTO_ADVANCE,
    CONF_BASE_CURRENCY,
    CONF_CATEGORY,
    CONF_CURRENCY,
    CONF_ENTRY_TYPE,
    CONF_INTERVAL,
    CONF_MANUAL_RATE,
    CONF_MONTHLY_BUDGET,
    CONF_NOTES,
    CONF_NOTIFY_ACTION,
    CONF_PERSISTENT,
    CONF_REMINDER_DAYS,
    CONF_REMINDER_TIME,
    CONF_REMINDERS,
    CONF_START_DATE,
    CURRENCIES,
    CURRENCY_CHF,
    DEFAULT_REMINDER_DAYS,
    DEFAULT_REMINDER_TIME,
    DOMAIN,
    ENTRY_TYPES,
    INTERVALS,
    SUBENTRY_TYPE,
    TYPE_EXPENSE,
)

_NOTIFY_RE = re.compile(r"^notify\.[a-z0-9_]+$")


def _settings_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_BASE_CURRENCY, default=CURRENCY_CHF): selector.SelectSelector(
                selector.SelectSelectorConfig(options=CURRENCIES, mode=selector.SelectSelectorMode.LIST)
            ),
            vol.Optional(CONF_MONTHLY_BUDGET): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, step="any", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Required(CONF_REMINDER_TIME, default=DEFAULT_REMINDER_TIME): selector.TimeSelector(),
            vol.Optional(CONF_NOTIFY_ACTION): selector.TextSelector(),
            vol.Required(CONF_PERSISTENT, default=True): selector.BooleanSelector(),
            vol.Optional(CONF_MANUAL_RATE): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, step="any", mode=selector.NumberSelectorMode.BOX
                )
            ),
        }
    )


def _validate_settings(hass: HomeAssistant, user_input: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    if action := user_input.get(CONF_NOTIFY_ACTION):
        if not _NOTIFY_RE.match(action):
            errors[CONF_NOTIFY_ACTION] = "invalid_notify"
        elif not hass.services.has_service("notify", action.split(".", 1)[1]):
            errors[CONF_NOTIFY_ACTION] = "notify_not_found"
    return errors


class AboFinanzcheckConfigFlow(ConfigFlow, domain=DOMAIN):
    """Main config flow (one hub)."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_settings(self.hass, user_input)
            if not errors:
                return self.async_create_entry(title="Abo-Finanzcheck", data={}, options=user_input)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_settings_schema(), user_input or {}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return AboOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_TYPE: SubscriptionSubentryFlow}


class AboOptionsFlow(OptionsFlow):
    """Change hub settings."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_settings(self.hass, user_input)
            if not errors:
                return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                _settings_schema(), user_input or dict(self.config_entry.options)
            ),
            errors=errors,
        )


def _subscription_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_ENTRY_TYPE, default=TYPE_EXPENSE): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=ENTRY_TYPES,
                    translation_key="entry_type",
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            vol.Required(CONF_NAME): selector.TextSelector(),
            vol.Required(CONF_AMOUNT): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, step=0.01, mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Required(CONF_CURRENCY, default=CURRENCY_CHF): selector.SelectSelector(
                selector.SelectSelectorConfig(options=CURRENCIES, mode=selector.SelectSelectorMode.LIST)
            ),
            vol.Required(CONF_INTERVAL, default="monthly"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=INTERVALS,
                    translation_key="interval",
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(CONF_START_DATE): selector.DateSelector(),
            vol.Required(CONF_CATEGORY, default="other"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=CATEGORIES,
                    translation_key="category",
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(CONF_REMINDER_DAYS, default=DEFAULT_REMINDER_DAYS): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=60, step=1, mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Required(CONF_REMINDERS, default=True): selector.BooleanSelector(),
            vol.Required(CONF_AUTO_ADVANCE, default=True): selector.BooleanSelector(),
            vol.Optional(CONF_NOTES): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
        }
    )


def _clean(user_input: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    data = dict(user_input)
    name = data.pop(CONF_NAME).strip()
    data[CONF_REMINDER_DAYS] = int(data[CONF_REMINDER_DAYS])
    return name, data


class SubscriptionSubentryFlow(ConfigSubentryFlow):
    """Add / edit one subscription."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONF_AMOUNT] <= 0:
                errors[CONF_AMOUNT] = "invalid_amount"
            else:
                name, data = _clean(user_input)
                return self.async_create_entry(title=name, data=data)
        suggested = user_input or {CONF_START_DATE: dt_util.now().date().isoformat()}
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_subscription_schema(), suggested),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONF_AMOUNT] <= 0:
                errors[CONF_AMOUNT] = "invalid_amount"
            else:
                name, data = _clean(user_input)
                return self.async_update_and_abort(
                    self._get_entry(), subentry, title=name, data=data
                )
        suggested = user_input or {CONF_NAME: subentry.title, **subentry.data}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(_subscription_schema(), suggested),
            errors=errors,
        )
