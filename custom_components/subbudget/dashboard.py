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


def _tx_table(entity_id: str, empty: str = "Keine Buchungen.") -> str:
    """Markdown table of the ``transactions`` attribute of a sensor."""
    return (
        f"{{% set txs = state_attr('{entity_id}', 'transactions') or [] %}}\n"
        f"{{% if txs %}}| Datum | Text | Konto | Betrag |\n|:--|:--|:--|--:|\n"
        "{% for t in txs %}| {{ t.date[8:10] }}.{{ t.date[5:7] }}. | {{ t.description or t.category }}"
        "{% if t.original %} ({{ t.original }}){% endif %} | {{ t.card or t.account }} | "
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
        "{{ s.attributes.paid_from or '–' }} |\n{% endfor %}"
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
            ids.hub("select", "form_source"),
            ids.hub("select", "form_entry_type"),
            ids.hub("number", "form_amount"),
            ids.hub("select", "form_currency"),
            ids.hub("select", "form_category"),
            ids.hub("text", "form_description"),
            ids.hub("date", "form_date"),
            ids.hub("button", "save_booking"),
            {"type": "section", "label": "Als Abo (Beschreibung = Name, Datum = erste Fälligkeit)"},
            ids.hub("select", "form_interval"),
            ids.hub("button", "save_subscription"),
        ],
    )
    budgets = _entities(
        "🎯 Monatsbudgets",
        [
            *(ids.cur("number", c, "monthly_budget") for c in CURRENCIES),
            {"type": "section", "label": "Kategorie-Budget setzen (0 = entfernen)"},
            ids.hub("select", "budget_currency"),
            ids.hub("select", "budget_category"),
            ids.hub("number", "budget_amount"),
            ids.hub("button", "save_budget"),
        ],
    )
    tx_sensor = ids.hub("sensor", "transactions_this_month")
    tx_list = (
        {
            "type": "vertical-stack",
            "cards": [
                _entities("📒 Buchungen", [ids.hub("select", "booking_month")]),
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
        summary = [ids.get("sensor", bank.id, "bank_balance")]
        for a in accounts:
            summary.append({"entity": acc_balance(a.id), "name": f"{a.name} ({a.currency})"})
            for card in (c for c in m.cards.values() if c.account_id == a.id):
                summary.append(
                    {"entity": ids.get("sensor", card.id, "card_spent_this_month"), "name": f"💳 {card.name}, Monat", "icon": "mdi:credit-card"}
                )
        if c := _entities(f"🏦 {bank.name}", summary):
            cards.append(c)
        for a in accounts:
            if eid := acc_balance(a.id):
                cards.append(
                    {"type": "markdown", "title": f"{a.name}: Buchungen diesen Monat", "content": _tx_table(eid)}
                )
        bank_views.append(
            {"title": bank.name, "path": f"bank-{slugify(bank.name)}", "icon": "mdi:bank", "cards": cards}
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
            f"**{cur}**: {{{{ '%.2f' % (b.spent or 0) }}}} von "
            "{{ ('%.2f' % b.budget) if b.budget else '–' }} gebucht, Prognose {{ '%.2f' % (b.forecast or 0) }}\n\n"
            "{% if b.categories %}| Kategorie | Budget | Aktuell | Rest | % |\n|:--|--:|--:|--:|--:|\n"
            "{% for k, v in b.categories.items() %}| {{ k }} | {{ '%.0f' % v.budget }} | {{ '%.2f' % v.spent }} | "
            "{{ '%.2f' % v.remaining }} | {{ '%.0f' % v.percent }}% {% if v.percent >= 100 %}🔴{% elif v.percent >= 80 %}🟡{% else %}🟢{% endif %} |\n"
            "{% endfor %}{% endif %}\n"
        )
    return "\n".join(parts) or "Noch keine Budgets."
