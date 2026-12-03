from datetime import date
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant import config_entries
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.subbudget.const import DOMAIN, EVENT_PAYMENT_DUE, RATE_API_URL
from custom_components.subbudget.models import Subscription, add_months


def test_add_months_anchor():
    assert add_months(date(2026, 1, 31), 1, 31) == date(2026, 2, 28)
    assert add_months(date(2026, 2, 28), 1, 31) == date(2026, 3, 31)
    assert add_months(date(2026, 11, 15), 3, 15) == date(2027, 2, 15)


async def test_config_and_subentry_flow(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker):
    aioclient_mock.get(RATE_API_URL, json={"rates": {"THB": 40.0}})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"notify_action": "foo"})
    assert result["errors"] == {"notify_action": "invalid_notify"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"reminder_time": "09:00:00", "persistent_notification": True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()

    result = await hass.config_entries.subentries.async_init((entry.entry_id, "subscription"), context={"source": "user"})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Netflix", "amount": 419.0, "currency": "THB", "interval": "monthly",
         "start_date": "2026-12-05", "category": "streaming", "reminder_days": 3, "mode": "auto",
         "reminders": "default", "abo": True},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    state = hass.states.get("sensor.netflix_betrag") or hass.states.get("sensor.netflix_amount")
    assert state is not None, [s.entity_id for s in hass.states.async_all()]
    assert float(state.state) == 419.0


async def test_entities_reminders(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory):
    freezer.move_to("2026-12-02 08:00:00+00:00")
    await hass.config.async_set_time_zone("UTC")
    aioclient_mock.get(RATE_API_URL, json={"rates": {"THB": 40.0}})
    entry = MockConfigEntry(
        domain=DOMAIN, title="SubBudget", data={},
        options={"reminder_time": "09:00:00", "persistent_notification": True},
        subentries_data=[
            ConfigSubentryData(subentry_type="subscription", title="Lohn", unique_id=None,
                data={"entry_type": "income", "amount": 5000.0, "currency": "CHF", "interval": "monthly",
                      "start_date": "2026-11-25", "category": "salary", "reminder_days": 0,
                      "reminders": False, "auto_advance": True}),
            ConfigSubentryData(subentry_type="subscription", title="Swisscom", unique_id=None,
                data={"amount": 60.0, "currency": "CHF", "interval": "monthly", "start_date": "2026-10-05",
                      "category": "telecom", "reminder_days": 3, "auto_advance": True, "reminders": True}),
            ConfigSubentryData(subentry_type="subscription", title="Condo", unique_id=None,
                data={"amount": 12000.0, "currency": "THB", "interval": "yearly", "start_date": "2026-11-30",
                      "category": "housing", "reminder_days": 7, "auto_advance": False}),
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ids = sorted(s.entity_id for s in hass.states.async_all())
    print(ids)

    # auto-advanced: Oct 5 -> Dec 5
    assert hass.states.get("sensor.swisscom_next_payment").state == "2026-12-05"
    assert hass.states.get("sensor.swisscom_days_until_payment").state == "3"
    # manual one stays overdue
    assert hass.states.get("sensor.condo_next_payment").state == "2026-11-30"
    def val(eid):
        st = hass.states.get(f"sensor.{eid}")
        assert st is not None, eid
        return None if st.state in ("unknown", "unavailable") else float(st.state)

    # CHF account (own currency, no conversion)
    assert val("chf_income_avg_month") == 5000.0
    assert val("chf_expenses_avg_month") == 60.0
    assert val("chf_savings_rate") == 98.8
    assert val("chf_income_this_month") == 5000.0
    assert val("chf_expenses_this_month") == 60.0
    assert val("chf_balance_this_month") == 4940.0
    assert val("chf_still_open_this_month") == 60.0
    assert val("chf_balance_this_year") == 9820.0
    # THB account
    assert val("thb_expenses_avg_month") == 1000.0
    assert val("thb_expenses_this_month") == 0.0
    assert val("thb_still_open_this_month") == 12000.0
    assert val("thb_expenses_this_year") == 12000.0
    assert val("thb_savings_rate") is None
    # combined, converted to CHF (rate 40)
    assert val("gesamt_balance_avg_month") == 4915.0
    assert val("gesamt_still_open_this_month") == 360.0
    assert val("gesamt_balance_this_year") == 9520.0
    assert hass.states.get("sensor.gesamt_balance_this_year").attributes["thb"] == 380800.0
    assert hass.states.get("sensor.subbudget_due_within_7_days").state == "2"

    # budget from the dashboard
    # nothing typed in: the budget is the plan (Swisscom 60 per month)
    assert hass.states.get("number.chf_monthly_budget").state == "60.0"
    assert hass.states.get("number.chf_monthly_budget").attributes["automatic"] is True
    assert val("chf_budget_remaining") == 60.0
    await hass.services.async_call("number", "set_value", {"entity_id": "number.chf_monthly_budget", "value": 1000}, blocking=True)
    await hass.async_block_till_done()
    # actual = booked (nothing yet), forecast includes Swisscom still due
    assert val("chf_budget_remaining") == 1000.0
    assert val("chf_budget_used") == 6.0  # Swisscom 60 still due this month
    assert hass.states.get("sensor.chf_budget_used").attributes["forecast"] == 60.0
    assert hass.states.get("number.chf_monthly_budget").attributes["automatic"] is False
    # 0 switches back to the plan
    await hass.services.async_call("number", "set_value", {"entity_id": "number.chf_monthly_budget", "value": 0}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get("number.chf_monthly_budget").state == "60.0"
    await hass.services.async_call("number", "set_value", {"entity_id": "number.chf_monthly_budget", "value": 1000}, blocking=True)
    await hass.async_block_till_done()

    # open payments to-do list
    # only the manual one is a to-do; the direct debit (Swisscom) is booked by itself
    todo = hass.states.get("todo.subbudget_open_payments")
    assert todo.state == "1"
    resp = await hass.services.async_call("todo", "get_items", {"entity_id": "todo.subbudget_open_payments"}, blocking=True, return_response=True)
    items = resp["todo.subbudget_open_payments"]["items"]
    assert [i["summary"] for i in items] == ["Condo – 12'000.00 THB"]
    print(items)

    events = async_capture_events(hass, EVENT_PAYMENT_DUE)
    await hass.services.async_call("button", "press", {"entity_id": "button.subbudget_check_reminders_now"}, blocking=True)
    await hass.async_block_till_done()
    names = sorted(e.data["name"] for e in events)
    assert names == ["Condo", "Swisscom"], names
    print([e.data["message"] for e in events])

    await hass.services.async_call("todo", "update_item", {"entity_id": "todo.subbudget_open_payments", "item": "Condo – 12'000.00 THB", "status": "completed"}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.condo_next_payment").state == "2027-11-30"
    assert hass.states.get("todo.subbudget_open_payments").state == "0"
    assert val("thb_still_open_this_month") == 0.0

    # calendar
    from homeassistant.util import dt as dt_util
    cal = hass.data["calendar"].get_entity("calendar.subbudget_subscription_payments")
    evs = await cal.async_get_events(hass, dt_util.parse_datetime("2026-12-01T00:00:00+00:00"), dt_util.parse_datetime("2027-03-01T00:00:00+00:00"))
    assert [e.start.isoformat() for e in evs if "Swisscom" in e.summary] == ["2026-12-05", "2027-01-05", "2027-02-05"]
    assert [e.summary for e in evs if "Lohn" in e.summary][0].startswith("💰")

    # scheduled daily check at 09:00 fires reminder again
    events.clear()
    freezer.move_to("2026-12-02 09:00:01+00:00")
    from pytest_homeassistant_custom_component.common import async_fire_time_changed
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [e.data["name"] for e in events] == ["Swisscom"]

    assert await hass.config_entries.async_unload(entry.entry_id)
