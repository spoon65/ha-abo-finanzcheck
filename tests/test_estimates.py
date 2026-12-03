"""Estimated budget entries: envelopes (many purchases) and bills, best-match linking."""

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant

from custom_components.subbudget.const import DOMAIN, RATE_API_URL


def _sub(sid: str, title: str, **data) -> ConfigSubentryData:
    base = {"currency": "CHF", "interval": "monthly", "category": "other", "reminder_days": 0,
            "mode": "variable", "payment_source": "acc"}
    return ConfigSubentryData(subentry_id=sid, subentry_type="subscription", title=title, unique_id=None, data={**base, **data})


async def _setup(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory) -> MockConfigEntry:
    freezer.move_to("2026-12-03 08:00:00+00:00")
    await hass.config.async_set_time_zone("UTC")
    aioclient_mock.get(RATE_API_URL, json={"rates": {"THB": 40.0}})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="SubBudget",
        data={},
        options={"reminder_time": "09:00:00", "persistent_notification": False},
        subentries_data=[
            ConfigSubentryData(subentry_id="bank", subentry_type="bank", title="UBS", unique_id=None, data={}),
            ConfigSubentryData(subentry_id="acc", subentry_type="account", title="Privat", unique_id=None,
                               data={"bank_id": "bank", "currency": "CHF", "opening_balance": 5000.0}),
            _sub("food", "Food", amount=1000.0, start_date="2026-12-28", category="food"),
            _sub("auto", "Auto", amount=300.0, start_date="2026-12-15", category="mobility"),
            _sub("autovers", "Auto Versicherung", amount=900.0, start_date="2027-03-01", category="insurance",
                 interval="yearly"),
            _sub("autoleasing", "Auto Leasing", amount=400.0, start_date="2027-01-20", category="mobility",
                 mode="auto"),
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _book(hass: HomeAssistant, amount: float, text: str, category: str = "other") -> None:
    await hass.services.async_call(DOMAIN, "add_transaction", {"source": "acc", "amount": amount, "category": category,
                                                               "description": text}, blocking=True, return_response=True)
    await hass.async_block_till_done()


async def test_envelope_and_best_match(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory):
    entry = await _setup(hass, aioclient_mock, freezer)
    m = entry.runtime_data

    # several purchases go to the food envelope; the longer name wins for the insurance
    await _book(hass, 120.0, "Food", "food")
    await _book(hass, 80.0, "Food", "food")
    await _book(hass, 900.0, "Auto Versicherung", "insurance")
    await _book(hass, 60.0, "Auto", "mobility")
    linked = {t.description: t.subscription_id for t in m.transactions}
    linked.pop("Auto Leasing Gebühr", None)
    assert linked == {"Food": "food", "Auto Versicherung": "autovers", "Auto": "auto"}
    assert [t.subscription_id for t in m.transactions].count("food") == 2
    # a fee for an automatic entry is not pulled into the estimated "Auto"
    await _book(hass, 25.0, "Auto Leasing Gebühr", "mobility")
    assert m.transactions[-1].subscription_id is None

    # running month, not ticked off: still the estimate, and the overview does not count twice
    assert m.subscriptions["food"].amount == 1000.0
    ov = m.month_overview("CHF")
    # food: max(200 spent, 1000 estimate) + auto: max(60, 300) + insurance paid early this month: 900
    assert ov["fixed_planned"] == 2200.0
    assert ov["fixed_paid"] == 1160.0

    # next month: December is complete -> food plans with the December total, not one purchase
    freezer.move_to("2027-01-02 08:00:00+00:00")
    await hass.services.async_call(DOMAIN, "mark_paid", {"subscription": "Auto"}, blocking=True)
    await hass.async_block_till_done()
    m._refresh_variable()
    assert m.subscriptions["food"].amount == 200.0
    assert m.subscriptions["auto"].amount == 60.0
    assert hass.states.get("sensor.food_next_payment").attributes["badge"].startswith("🧾 Ø echte Zahlungen")


async def test_envelope_ticked_early(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory):
    """Food is ticked off on the 1st and filled during the month: plan and budget keep the estimate."""
    entry = await _setup(hass, aioclient_mock, freezer)
    m = entry.runtime_data
    freezer.move_to("2026-12-28 08:00:00+00:00")
    await hass.services.async_call(DOMAIN, "mark_paid", {"subscription": "Food"}, blocking=True)
    await hass.async_block_till_done()
    await _book(hass, 150.0, "Food", "food")
    assert m.subscriptions["food"].amount == 1000.0
    assert m.budget("CHF") == round(1000 + 300 + 400 + 900 / 12)
    ov = m.month_overview("CHF")
    # food max(150, 1000) + auto max(0, 300): the ticked envelope still plans the estimate
    assert ov["fixed_planned"] == 1300.0 and ov["fixed_paid"] == 150.0
