"""Lovelace dashboard generator (overview, budget & input, one view per bank).

Only built-in cards are used. Entity ids are looked up in the entity registry,
so the result fits whatever ids Home Assistant generated (language, renames).
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify

from .const import CURRENCIES, DOMAIN
from .entity import ACCOUNT_TOTAL
from .manager import SubBudgetManager


class _Ids:
    def __init__(self, hass: HomeAssistant, manager: SubBudgetManager) -> None:
        self._reg = er.async_get(hass)
        self._entry_id = manager.entry.entry_id

    def get(self, platform: str, scope: str, key: str) -> str | None:
        return self._reg.async_get_entity_id(platform, DOMAIN, f"{self._entry_id}_{scope}_{key}")

    def hub(self, platform: str, key: str) -> str | None:
        return self.get(platform, "hub", key)

    def cur(self, platform: str, currency: str, key: str) -> str | None:
        return self.get(platform, f"account_{currency.lower()}", key)


def _entities(title: str, rows: list[Any], **extra: Any) -> dict[str, Any] | None:
    rows = [r for r in rows if r]
    if not rows:
        return None
    return {"type": "entities", "title": title, "entities": rows, **extra}


def _row(entity_id: str | None, name: str) -> dict[str, Any] | None:
    """Entities-card row with a German label (instead of the entity name)."""
    return {"entity": entity_id, "name": name} if entity_id else None


def _press(entity_id: str | None, name: str, label: str) -> dict[str, Any] | None:
    """Button row that presses a button entity, with a readable label."""
    if not entity_id:
        return None
    return {
        "type": "button",
        "name": name,
        "icon": "mdi:content-save",
        "action_name": label,
        "tap_action": {
            "action": "perform-action",
            "perform_action": "button.press",
            "target": {"entity_id": entity_id},
        },
    }


def _month_heading(entity_id: str) -> str:
    """Bold "Monat MM.YYYY" line from the sensor's ``month`` attribute."""
    return (
        f"{{% set mo = state_attr('{entity_id}', 'month') or '' %}}"
        "{% if mo %}**{{ mo[5:7] }}.{{ mo[0:4] }}**\n\n{% endif %}"
    )


def _tx_table(entity_id: str, empty: str = "Keine Buchungen.") -> str:
    """Markdown table of the ``transactions`` attribute of a sensor."""
    return (
        f"{{% set txs = state_attr('{entity_id}', 'transactions') or [] %}}\n"
        f"{{% if txs %}}| Datum | Text | Konto | Betrag |\n|:--|:--|:--|--:|\n"
        "{% for t in txs %}| {{ t.date[8:10] }}.{{ t.date[5:7] }}. | {{ t.get('description') or t.category }}"
        "{% if t.get('original') %} ({{ t.original }}){% endif %} | {{ t.get('card') or t.get('account') }} | "
        "{{ '%+.2f' % t.signed_amount }} {{ t.currency }} |\n{% endfor %}"
        f"{{% else %}}{empty}{{% endif %}}"
    )


def build_dashboard(hass: HomeAssistant, manager: SubBudgetManager) -> dict[str, Any]:
    """Return a Lovelace config ``{"title", "views"}`` for the current setup."""
    ids = _Ids(hass, manager)
    m = manager

    def acc_balance(acc_id: str) -> str | None:
        return ids.get("sensor", acc_id, "balance")

    # ------------------------------------------------------------ overview
    net_worth = ids.hub("sensor", "net_worth")
    balances: list[Any] = [
        {
            "type": "attribute",
            "entity": net_worth,
            "attribute": f"total_{cur.lower()}",
            "name": f"Gesamt (umgerechnet, {cur})",
            "suffix": cur,
        }
        for cur in CURRENCIES
    ]
    for bank in m.banks.values():
        balances.append({"type": "section", "label": bank.name})
        balances += [
            {"entity": acc_balance(a.id), "name": f"{a.name} ({a.currency})"}
            for a in m.accounts.values()
            if a.bank_id == bank.id
        ]
    balances.append({"type": "section", "label": "Kurs"})
    balances.append({"entity": ids.hub("sensor", "exchange_rate"), "name": "CHF → THB"})
    balances = [b for b in balances if b.get("type") == "section" or b.get("entity")]

    next_payment_ids = [
        eid for sid in m.subscriptions if (eid := ids.get("sensor", sid, "next_payment"))
    ]
    upcoming_md = (
        "{% set ns = namespace(rows=[]) %}"
        f"{{% for e in {next_payment_ids!r} %}}"
        "{% set s = states[e] %}{% if s and s.state not in ['unknown','unavailable'] %}"
        "{% set ns.rows = ns.rows + [s] %}{% endif %}{% endfor %}"
        "{% set rows = ns.rows | sort(attribute='state') %}"
        "{% if rows %}| Fällig | Was | Betrag | Von |\n|:--|:--|--:|:--|\n"
        "{% for s in rows[:12] %}| {{ s.state[8:10] }}.{{ s.state[5:7] }}. "
        "{% if s.attributes.days_until < 0 %}⚠️{% elif s.attributes.days_until <= 3 %}⏰{% endif %} | "
        "{{ s.attributes.name }} | {{ '%.2f' % s.attributes.amount }} {{ s.attributes.currency }} | "
        "{{ s.attributes.get('paid_from') or '–' }} |\n{% endfor %}"
        "{% else %}Keine anstehenden Zahlungen.{% endif %}"
    )

    gauges = []
    for key, name in [*((c, c) for c in CURRENCIES), (ACCOUNT_TOTAL, "Gesamt")]:
        eid = ids.cur("sensor", key, "budget_used")
        if eid:
            # Hidden while no budget is set (state unknown) instead of an error.
            gauges.append(
                {
                    "type": "conditional",
                    "conditions": [
                        {"condition": "state", "entity": eid, "state_not": "unknown"},
                        {"condition": "state", "entity": eid, "state_not": "unavailable"},
                    ],
                    "card": {
                        "type": "gauge",
                        "entity": eid,
                        "name": f"Budget {name}",
                        "min": 0,
                        "max": 120,
                        "severity": {"green": 0, "yellow": 80, "red": 100},
                    },
                }
            )

    budget_md = _budget_markdown(ids)

    overview = {
        "title": "Übersicht",
        "path": "subbudget",
        "icon": "mdi:finance",
        "cards": [
            c
            for c in [
                _entities("💰 Kontostände", balances, state_color=False),
                {"type": "markdown", "title": "📅 Nächste Zahlungen", "content": upcoming_md},
                {"type": "todo-list", "entity": ids.hub("todo", "open_payments"), "title": "✅ Offen (abhaken = bezahlt)"}
                if ids.hub("todo", "open_payments") else None,
                {"type": "horizontal-stack", "cards": gauges} if gauges else None,
                {"type": "markdown", "title": "🎯 Budget: geplant vs. aktuell", "content": budget_md},
            ]
            if c
        ],
    }

    # -------------------------------------------------- budget & input
    form = _entities(
        "✍️ Neue Buchung / neues Abo",
        [
            _row(ids.hub("select", "form_source"), "Konto / Karte"),
            _row(ids.hub("select", "form_entry_type"), "Art (Ausgabe / Einnahme)"),
            _row(ids.hub("number", "form_amount"), "Betrag"),
            _row(ids.hub("select", "form_currency"), "Währung"),
            _row(ids.hub("select", "form_category"), "Kategorie"),
            _row(ids.hub("text", "form_description"), "Beschreibung"),
            _row(ids.hub("date", "form_date"), "Datum"),
            _press(ids.hub("button", "save_booking"), "Buchung speichern", "Speichern"),
            {"type": "section", "label": "Als Abo (Beschreibung = Name, Datum = erste Fälligkeit)"},
            _row(ids.hub("select", "form_interval"), "Intervall"),
            _press(ids.hub("button", "save_subscription"), "Als Abo speichern", "Speichern"),
        ],
    )
    budgets = _entities(
        "🎯 Monatsbudgets",
        [
            *(_row(ids.cur("number", c, "monthly_budget"), f"Gesamtbudget {c} pro Monat") for c in CURRENCIES),
            {"type": "section", "label": "Budget pro Kategorie (Betrag 0 = entfernen)"},
            _row(ids.hub("select", "budget_currency"), "Währung"),
            _row(ids.hub("select", "budget_category"), "Kategorie"),
            _row(ids.hub("number", "budget_amount"), "Betrag pro Monat"),
            _press(ids.hub("button", "save_budget"), "Kategorie-Budget speichern", "Speichern"),
        ],
    )
    tx_sensor = ids.hub("sensor", "transactions_this_month")
    tx_list = (
        {
            "type": "vertical-stack",
            "cards": [
                _entities("📒 Buchungen", [_row(ids.hub("select", "booking_month"), "Monat")]),
                {"type": "markdown", "content": _tx_table(tx_sensor)},
            ],
        }
        if tx_sensor
        else None
    )
    planning = {
        "title": "Budget & Erfassung",
        "path": "budget",
        "icon": "mdi:pencil-plus",
        "cards": [c for c in [form, budgets, {"type": "markdown", "title": "Kategorien", "content": budget_md}, tx_list] if c],
    }

    # ----------------------------------------------------------- per bank
    bank_views = []
    for bank in m.banks.values():
        cards: list[Any] = []
        accounts = [a for a in m.accounts.values() if a.bank_id == bank.id]
        bank_total = ids.get("sensor", bank.id, "bank_balance")
        currencies = sorted({a.currency for a in accounts}) or list(CURRENCIES)
        summary: list[Any] = [
            {
                "type": "attribute",
                "entity": bank_total,
                "attribute": f"total_{cur.lower()}",
                "name": "Gesamt" if len(currencies) == 1 else f"Gesamt (umgerechnet, {cur})",
                "suffix": cur,
                "icon": "mdi:bank-outline",
            }
            for cur in currencies
            if bank_total
        ]
        for a in accounts:
            summary.append({"entity": acc_balance(a.id), "name": f"{a.name} ({a.currency})"})
            for card in (c for c in m.cards.values() if c.account_id == a.id):
                summary.append(
                    {"entity": ids.get("sensor", card.id, "card_spent_this_month"), "name": f"💳 {card.name}, Monat", "icon": "mdi:credit-card"}
                )
        # Layout: bookings left and wide (2 columns), totals right.
        month_select = ids.hub("select", "booking_month")
        bookings: list[Any] = []
        if month_select:
            bookings.append(
                {
                    "type": "entities",
                    "entities": [
                        _row(month_select, "Monat (gilt für alle Buchungslisten)")
                    ],
                }
            )
        for a in accounts:
            if eid := acc_balance(a.id):
                bookings.append(
                    {
                        "type": "markdown",
                        "title": f"{a.name}: Buchungen",
                        "content": _month_heading(eid) + _tx_table(eid),
                    }
                )
        if c := _entities(f"🏦 {bank.name}", summary):
            cards.append(c)
        sections = []
        if bookings:
            sections.append({"type": "grid", "column_span": 2, "cards": bookings})
        if cards:
            sections.append({"type": "grid", "cards": cards})
        bank_views.append(
            {
                "title": bank.name,
                "path": f"bank-{slugify(bank.name)}",
                "icon": "mdi:bank",
                "type": "sections",
                "max_columns": 3,
                "sections": sections,
            }
        )

    return {"title": "SubBudget", "views": [overview, planning, *bank_views]}


def _budget_markdown(ids: _Ids) -> str:
    parts = []
    for cur in CURRENCIES:
        eid = ids.cur("sensor", cur, "budget_used")
        if not eid:
            continue
        parts.append(
            f"{{% set b = states['{eid}'].attributes if states['{eid}'] else {{}} %}}"
            f"**{cur}**: {{{{ '%.2f' % (b.get('spent') or 0) }}}} von "
            "{{ ('%.2f' % b.budget) if b.get('budget') else '–' }} gebucht, Prognose {{ '%.2f' % (b.get('forecast') or 0) }}\n\n"
            "{% if b.get('categories') %}| Kategorie | Budget | Aktuell | Rest | % |\n|:--|--:|--:|--:|--:|\n"
            "{% for k, v in b.categories.items() %}| {{ k }} | {{ '%.0f' % v.budget }} | {{ '%.2f' % v.spent }} | "
            "{{ '%.2f' % v.remaining }} | {{ '%.0f' % v.percent }}% {% if v.percent >= 100 %}🔴{% elif v.percent >= 80 %}🟡{% else %}🟢{% endif %} |\n"
            "{% endfor %}{% endif %}\n"
        )
    return "\n".join(parts) or "Noch keine Budgets."
