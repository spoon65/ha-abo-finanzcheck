"""Lovelace dashboard generator (overview, budget & input, one view per bank).

Only built-in cards are used. Entity ids are looked up in the entity registry,
so the result fits whatever ids Home Assistant generated (language, renames).
"""

from __future__ import annotations

import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify

from .export import FLAGS_URL
from .const import CONF_NOTIFY_ACTION, CURRENCIES, DOMAIN, INTERVAL_LABELS_DE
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


def _help(summary: str, lines: list[str]) -> str:
    """Collapsed help: one line on the dashboard, details on tap."""
    body = "\n".join(f"- {line}" for line in lines)
    return f"<details><summary>ℹ️ {summary}</summary>\n\n{body}\n\n</details>"


def _entities(title: str | None, rows: list[Any], **extra: Any) -> dict[str, Any] | None:
    rows = [r for r in rows if r]
    if not rows:
        return None
    return {"type": "entities", **({"title": title} if title else {}), "entities": rows, **extra}


def _row(entity_id: str | None, name: str) -> dict[str, Any] | None:
    """Entities-card row with a German label (instead of the entity name)."""
    return {"entity": entity_id, "name": name} if entity_id else None


def _press(
    entity_id: str | None, name: str, label: str, icon: str = "mdi:content-save", confirm: str | None = None
) -> dict[str, Any] | None:
    """Button row that presses a button entity, with a readable label."""
    if not entity_id:
        return None
    action: dict[str, Any] = {
        "action": "perform-action",
        "perform_action": "button.press",
        "target": {"entity_id": entity_id},
    }
    if confirm:
        action["confirmation"] = {"text": confirm}
    return {"type": "button", "name": name, "icon": icon, "action_name": label, "tap_action": action}


def _edit_card(ids: Any, title: str, booking: bool = False) -> dict[str, Any] | None:
    """Pick a fixed cost (or a booking), change the fields, save or delete."""
    rows = (
        [
            _row(ids.hub("select", "edit_booking"), "Buchung auswählen"),
            _row(ids.hub("select", "form_entry_type"), "Art (Ausgabe / Einnahme)"),
            _row(ids.hub("number", "form_amount"), "Betrag"),
            _row(ids.hub("select", "form_currency"), "Währung"),
            _row(ids.hub("text", "form_description"), "Beschreibung"),
            _row(ids.hub("date", "form_date"), "Datum"),
        ]
        if booking
        else [
            _row(ids.hub("select", "edit_target"), "Posten auswählen"),
            _row(ids.hub("number", "form_amount"), "Betrag"),
            _row(ids.hub("text", "form_description"), "Name"),
            _row(ids.hub("date", "form_date"), "Nächste Fälligkeit"),
            _row(ids.hub("select", "form_interval"), "Intervall"),
            _row(ids.hub("select", "form_mode"), "Ausführung"),
            _row(ids.hub("select", "form_abo"), "Abo?"),
            _row(ids.hub("select", "form_reminder"), "Erinnerung"),
        ]
    )
    return _entities(
        title,
        [
            *rows,
            _row(ids.hub("select", "form_source"), "Konto / Karte"),
            _row(ids.hub("select", "form_category"), "Kategorie"),
            _press(ids.hub("button", "save_edit"), "Änderung speichern", "Speichern", "mdi:content-save-edit"),
            _press(
                ids.hub("button", "delete_edit"), "Löschen", "Löschen", "mdi:delete",
                "Den gewählten Eintrag wirklich löschen?",
            ),
        ],
    )


_NUM_JS = "Number(x).toLocaleString('de-CH', {minimumFractionDigits: 2, maximumFractionDigits: 2})"


def _only(entity_id: str) -> dict[str, str]:
    return {"include": f"^{re.escape(entity_id)}$"}


def _flex_tx(entity_id: str, title: str | None = None) -> dict[str, Any]:
    """flex-table-card listing the ``transactions`` attribute of a sensor."""
    card: dict[str, Any] = {
        "type": "custom:flex-table-card",
        "entities": _only(entity_id),
        "sort_by": "date-",
        "display_footer": True,
        "columns": [
            {"name": "Datum", "id": "date", "data": "transactions.date", "sort_unmodified": True,
             "modify": "x.substr(8,2) + '.' + x.substr(5,2) + '.' + x.substr(0,4)", "footer_type": "text", "footer_text": "Total"},
            {"name": "Text", "data": "transactions.text"},
            {"name": "Konto / Karte", "data": "transactions.via"},
            {"name": "Betrag", "data": "transactions.signed_amount", "align": "right", "sort_unmodified": True,
             "modify": _NUM_JS, "footer_type": "sum", "footer_modify": _NUM_JS},
            {"name": "", "data": "transactions.currency"},
        ],
    }
    if title:
        card["title"] = title
    return card


def _flex_fixed(entity_id: str, currency: str, group: str, title: str) -> dict[str, Any]:
    """flex-table-card for one currency's yearly or monthly fixed costs."""
    key = f"{currency.lower()}_{group}"
    columns: list[dict[str, Any]] = []
    if group == "yearly":
        columns += [
            {"id": "sort", "data": f"{key}.sort", "hidden": True},
            {"name": "Monat", "data": f"{key}.month", "footer_type": "text", "footer_text": "Total pro Jahr"},
        ]
    columns += [
        {"name": "Posten", "data": f"{key}.name",
         **({} if group == "yearly" else {"footer_type": "text", "footer_text": "Total pro Monat"})},
        {"name": f"Betrag {currency}", "data": f"{key}.amount", "align": "right", "sort_unmodified": True,
         "modify": _NUM_JS, "footer_type": "sum", "footer_modify": _NUM_JS},
        {"name": "An / von", "data": f"{key}.to"},
        {"name": "", "data": f"{key}.status", "align": "center"},
    ]
    return {
        "type": "custom:flex-table-card",
        "title": title,
        "entities": _only(entity_id),
        "display_footer": True,
        **({"sort_by": "sort+"} if group == "yearly" else {}),
        "columns": columns,
    }


def _flex_abos(entity_id: str, currency: str) -> dict[str, Any]:
    """flex-table-card listing every subscription of one currency, next due first."""
    key = f"{currency.lower()}_abos"
    return {
        "type": "custom:flex-table-card",
        "title": "📺 Abos einzeln",
        "entities": _only(entity_id),
        "sort_by": "sort+",
        "display_footer": True,
        "columns": [
            {"id": "sort", "data": f"{key}.sort", "hidden": True},
            {"name": "Fällig", "data": f"{key}.next_due", "footer_type": "text", "footer_text": "Ø pro Monat"},
            {"name": "Abo", "data": f"{key}.name"},
            {"name": "Intervall", "data": f"{key}.interval"},
            {"name": f"Betrag {currency}", "data": f"{key}.amount", "align": "right", "modify": _NUM_JS},
            {"name": "Ø / Monat", "data": f"{key}.per_month", "align": "right", "sort_unmodified": True,
             "modify": _NUM_JS, "footer_type": "sum", "footer_modify": _NUM_JS},
            {"name": "Von", "data": f"{key}.to"},
            {"name": "", "data": f"{key}.status", "align": "center"},
        ],
    }


def _abo_table(entity_id: str, currency: str) -> str:
    return (
        _FMT.format()
        + f"{{% set rows = (state_attr('{entity_id}', '{currency.lower()}_abos') or []) | sort(attribute='sort') %}}"
        "{% if rows %}| Fällig | Abo | Intervall | Betrag | Ø / Monat | Von | |\n|:--|:--|:--|--:|--:|:--|:-:|\n"
        "{% for r in rows %}| {{ r.next_due }} | {{ r.name }} | {{ r.interval }} | {{ f(r.amount) }} | "
        "{{ f(r.per_month) }} | {{ r.to }} | {{ r.status }} |\n{% endfor %}"
        "{% else %}Keine Abos.{% endif %}"
    )


# Jinja: number with Swiss thousands separator and two decimals; %s = expression.
_SWISS = "{{ '{:,.2f}'.format(%s) | replace(',', \"'\") }}"


def _balance_md(rows: list[tuple[str, str, str]]) -> str:
    """Two-column HTML table: label | amount (Swiss format, 2 decimals) + unit.

    Each row is (label, Jinja expression for the number, unit).
    """
    body = "".join(
        f'<tr><td>{label}</td><td align="right">' + _SWISS % expr + f" {unit}</td></tr>"
        for label, expr, unit in rows
    )
    return f'<table width="100%">{body}</table>'


def _mushroom_balances(m: SubBudgetManager, ids: Any, net_worth: str | None, acc_balance: Any) -> dict[str, Any]:
    """Balances as Mushroom cards: totals on top, then one grid per bank."""
    fmt = "{{ '{:,.2f}'.format(state_attr(entity, '%s') or 0) | replace(',', \"'\") }} %s"
    cards: list[Any] = [{"type": "heading", "heading": "💰 Kontostände"}]
    if net_worth:
        cards.append(
            {
                "type": "grid",
                "columns": 2,
                "square": False,
                "cards": [
                    {
                        "type": "custom:mushroom-template-card",
                        "entity": net_worth,
                        "primary": fmt % (f"total_{cur.lower()}", cur),
                        "secondary": "Gesamt (umgerechnet)",
                        "icon": "mdi:cash-multiple",
                        "color": "green" if cur == "CHF" else "teal",
                        "tap_action": {"action": "more-info"},
                    }
                    for cur in CURRENCIES
                ],
            }
        )
    for bank in m.banks.values():
        accounts = [
            eid for a in m.accounts.values() if a.bank_id == bank.id and (eid := acc_balance(a.id))
        ]
        if not accounts:
            continue
        cards.append({"type": "heading", "heading": bank.name, "heading_style": "subtitle"})
        cards.append(
            {
                "type": "grid",
                "columns": 2,
                "square": False,
                "cards": [
                    {
                        # template card: Swiss number format (1'234.50) whatever the HA locale
                        "type": "custom:mushroom-template-card",
                        "entity": eid,
                        "primary": _SWISS % "states(entity) | float(0)" + f" {m.accounts[aid].currency}",
                        "secondary": m.accounts[aid].name,
                        "icon": "mdi:bank",
                        "color": "blue" if m.accounts[aid].currency == "CHF" else "amber",
                        "tap_action": {"action": "more-info"},
                    }
                    for aid in (a.id for a in m.accounts.values() if a.bank_id == bank.id)
                    if (eid := acc_balance(aid))
                ],
            }
        )
    if rate := ids.hub("sensor", "exchange_rate"):
        cards.append(
            {"type": "custom:mushroom-entity-card", "entity": rate, "name": "Kurs CHF → THB",
             "icon": "mdi:swap-horizontal", "icon_color": "grey"}
        )
    return {"type": "vertical-stack", "cards": cards}


def _month_heading(entity_id: str) -> str:
    """Bold "Monat MM.YYYY" line from the sensor's ``month`` attribute."""
    return (
        f"{{% set mo = state_attr('{entity_id}', 'month') or '' %}}"
        "{% if mo %}**{{ mo[5:7] }}.{{ mo[0:4] }}**\n\n{% endif %}"
    )


def _tx_table(entity_id: str, empty: str = "Keine Buchungen.") -> str:
    """Full-width HTML table of the ``transactions`` attribute of a sensor.

    Totals per currency count real bookings only (expenses and income separately);
    balance corrections (⚙️) and own transfers (↔️) are listed but left out.
    """
    num = "{{ '{:,.2f}'.format(@X) | replace(',', \"'\") }}"
    sel = "txs | selectattr('currency', 'eq', cur) | selectattr('kind', 'eq', 'booking') | map(attribute='signed_amount')"
    return (
        f"{{% set txs = state_attr('{entity_id}', 'transactions') or [] %}}"
        "{% set mark = {'adjustment': '⚙️ ', 'transfer': '↔️ '} %}"
        '{% if txs %}<table width="100%"><tr><th align="left">Datum</th><th align="left">Text</th>'
        '<th align="left">Konto / Karte</th><th align="right">Betrag</th><th align="left"></th></tr>'
        "{% for t in txs | sort(attribute='date', reverse=true) %}"
        "<tr><td>{{ t.date[8:10] }}.{{ t.date[5:7] }}.{{ t.date[:4] }}</td>"
        "<td>{{ mark.get(t.get('kind'), '') }}{{ t.get('text') or t.get('description') or t.category }}</td>"
        "<td>{{ t.get('via') or t.get('card') or t.get('account') or '–' }}</td>"
        '<td align="right">' + num.replace("@X", "t.signed_amount") + "</td><td>{{ t.currency }}</td></tr>{% endfor %}"
        "{% for cur in txs | map(attribute='currency') | unique | sort %}"
        f"{{% set vals = {sel} | list %}}"
        "{% set out = vals | select('lt', 0) | sum %}{% set inc = vals | select('gt', 0) | sum %}"
        "{% if out %}<tr><td><b>Ausgaben</b></td><td></td><td></td>"
        '<td align="right"><b>' + num.replace("@X", "out") + "</b></td><td><b>{{ cur }}</b></td></tr>{% endif %}"
        "{% if inc %}<tr><td><b>Einnahmen</b></td><td></td><td></td>"
        '<td align="right"><b>' + num.replace("@X", "inc") + "</b></td><td><b>{{ cur }}</b></td></tr>{% endif %}"
        "{% endfor %}</table>"
        "{% if txs | rejectattr('kind', 'eq', 'booking') | list %}\n\n"
        + _help("Symbole", ["⚙️ Saldo-Korrektur · ↔️ Überweisung zwischen eigenen Konten: in der Liste, aber nicht in den Summen."])
        + "{% endif %}"
        f"{{% else %}}{empty}{{% endif %}}"
    )


def build_dashboard(
    hass: HomeAssistant, manager: SubBudgetManager, style: str = "basic"
) -> dict[str, Any]:
    """Return a Lovelace config ``{"title", "views"}`` for the current setup.

    ``style="enhanced"`` uses the HACS cards flex-table-card (tables) and
    Mushroom (balances); ``basic`` sticks to core cards.
    """
    enhanced = style == "enhanced"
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

    upcoming_md = (
        "{% set ns = namespace(rows=[]) %}"
        "{% for e in integration_entities('subbudget') | select('match', 'sensor[.].*_next_payment$') %}"
        "{% set s = states[e] %}{% if s and s.state not in ['unknown','unavailable'] %}"
        "{% set ns.rows = ns.rows + [s] %}{% endif %}{% endfor %}"
        "{% set rows = ns.rows | sort(attribute='state') %}"
        "{% if rows %}| Fällig | Was | Betrag | Art |\n|:--|:--|--:|:--|\n"
        "{% for s in rows[:12] %}{% set a = s.attributes %}{% set auto = a.get('mode') == 'auto' %}"
        "| {{ s.state[8:10] }}.{{ s.state[5:7] }}.{{ s.state[:4] }} "
        "{% if not auto and a.days_until < 0 %}⚠️{% elif not auto and a.days_until <= 3 %}⏰{% endif %} | "
        "{{ a.name }}{{ ' 📺' if a.get('abo') }} | {{ '≈ ' if a.get('mode') == 'variable' }}"
        + _SWISS % "a.amount" + " {{ a.currency }} | "
        "{{ a.get('badge') or a.get('paid_from') or '–' }} |\n{% endfor %}"
        "\n\n" + _help("Symbole", [
            "🔄 wird automatisch abgebucht · ✋ selbst zahlen · 🧾 Schätzung (Betrag variabel)",
            "📺 Abo · ≈ geschätzter Betrag · ⏰ bald fällig · ⚠️ überfällig",
        ]) + 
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
        "cards": [
            c
            for c in [
                _mushroom_balances(m, ids, net_worth, acc_balance)
                if enhanced
                else _entities("💰 Kontostände", balances, state_color=False),
                {"type": "markdown", "title": "📅 Nächste Zahlungen", "content": upcoming_md},
                {"type": "todo-list", "entity": ids.hub("todo", "open_payments"), "title": "✅ Zu erledigen"}
                if ids.hub("todo", "open_payments") else None,
                {"type": "horizontal-stack", "cards": gauges} if gauges else None,
                {"type": "markdown", "title": "📊 Monat im Griff", "content": budget_md},
            ]
            if c
        ],
    }

    # -------------------------------------------------- budget & input
    form = _entities(
        "✍️ Neu erfassen",
        [
            _row(ids.hub("select", "form_source"), "Konto / Karte"),
            _row(ids.hub("select", "form_entry_type"), "Art (Ausgabe / Einnahme)"),
            _row(ids.hub("number", "form_amount"), "Betrag"),
            _row(ids.hub("select", "form_currency"), "Währung"),
            _row(ids.hub("select", "form_recent"), "Letzte Beschreibungen"),
            _row(ids.hub("select", "form_category"), "Kategorie"),
            _row(ids.hub("text", "form_description"), "Beschreibung"),
            _row(ids.hub("date", "form_date"), "Datum"),
            _press(ids.hub("button", "save_booking"), "Buchung speichern", "Speichern"),
            {"type": "section", "label": "Als Fixkosten-Posten"},
            _row(ids.hub("select", "form_interval"), "Intervall"),
            _row(ids.hub("select", "form_mode"), "Ausführung"),
            _row(ids.hub("select", "form_abo"), "Abo?"),
            _row(ids.hub("select", "form_reminder"), "Erinnerung"),
            _press(ids.hub("button", "save_subscription"), "Als Abo / Fixkosten speichern", "Speichern"),
        ],
    )
    budgets = _entities(
        "🎯 Monatsbudgets",
        [
            *(_row(ids.cur("number", c, "monthly_budget"), f"Gesamtbudget {c} pro Monat") for c in CURRENCIES),
            {"type": "section", "label": "Pro Kategorie"},
            _row(ids.hub("select", "budget_currency"), "Währung"),
            _row(ids.hub("select", "budget_category"), "Kategorie"),
            _row(ids.hub("number", "budget_amount"), "Betrag pro Monat"),
            _press(ids.hub("button", "save_budget"), "Kategorie-Budget speichern", "Speichern"),
        ],
    )
    tx_sensor = ids.hub("sensor", "transactions_this_month")
    saved_md = (
        f"{{% set ls = state_attr('{tx_sensor}', 'last_saved') %}}"
        "{% if ls %}✅ **Gespeichert** ({{ ls.time }}): {{ ls.text }}"
        "{% endif %}\n\n"
        + _help("Hilfe zum Erfassen", [
            "**Buchung:** Konto, Betrag, Beschreibung, Datum → *Buchung speichern*. Danach steht oben, was gespeichert wurde, und das Formular leert sich.",
            "**Letzte Beschreibungen:** übernimmt Text, Kategorie, Art und Konto, damit dieselbe Firma immer gleich heißt.",
            "**Fixkosten-Posten:** Beschreibung = Name, Datum = erste Fälligkeit, dazu Intervall, Ausführung und Erinnerung → *Als Abo / Fixkosten speichern*.",
            "**Gesamtbudget:** rechnet sich aus den Fixkosten (jährliche durch 12). Eigene Zahl eintippen = fest, 0 = wieder automatisch.",
            "**Kategorie-Budget:** Betrag 0 entfernt es.",
            "**Export:** Links kommen als Benachrichtigung (1 Stunde gültig). Gesichert ist alles auch im HA-Backup.",
            "**Ändern oder löschen:** Fixkosten im Tab *Fixkosten*, Buchungen neben der Buchungsliste.",
        ])
        if tx_sensor else None
    )
    export_card = _entities(
        "💾 Sichern & Exportieren",
        [
            _press(ids.hub("button", "export"), "Export erstellen (CSV/JSON)", "Exportieren"),
        ]
        if ids.hub("button", "export") else [],
    )

    def _section(cards: list[Any], **extra: Any) -> dict[str, Any] | None:
        cards = [c for c in cards if c]
        return {"type": "grid", **extra, "cards": cards} if cards else None

    planning = {
        "title": "Budget & Erfassung",
        "path": "budget",
        "type": "sections",
        "max_columns": 3,
        "sections": [
            sec
            for sec in [
                _section([form, {"type": "markdown", "content": saved_md} if saved_md else None]),
                _section([budgets, export_card]),
                _section([{"type": "markdown", "title": "📊 Monat im Griff", "content": budget_md}]),
                _section(
                    [
                        {"type": "heading", "heading": "📒 Buchungen"},
                        _entities(None, [
                            _row(ids.hub("select", "booking_month"), "Monat"),
                            _row(ids.hub("select", "booking_filter"), "Konto / Karte"),
                        ]),
                        # Plain markdown here: flex-table-card showed "Configuration error" in this tab.
                        {"type": "markdown", "content": _tx_table(tx_sensor)},
                    ],
                    column_span=2,
                )
                if tx_sensor
                else None,
                _section([_edit_card(ids, "✏️ Buchung ändern / löschen", booking=True)]),
            ]
            if sec
        ],
    }

    # -------------------------------------------------------- fixed costs
    fixed = ids.hub("sensor", "fixed_costs")
    notify_label = (
        m.entry.options.get(CONF_NOTIFY_ACTION)
        or "nichts eingestellt (Integration → Konfigurieren → Benachrichtigungs-Ziel)"
    )
    fixed_view = (
        {
            "title": "Fixkosten",
            "path": "fixkosten",
            "type": "sections",
            "max_columns": 3,
            "sections": [
                # Row 1: totals + next payments (wide), editing (narrow)
                {
                    "type": "grid",
                    "column_span": 2,
                    "cards": [c for c in [
                        {"type": "markdown", "title": "📆 Fixkosten im Überblick", "content": _fixed_overview(fixed)},
                        {"type": "markdown", "title": "📅 Als Nächstes fällig", "content": _fixed_next(fixed)},
                        _entities(
                            "🔔 Erinnerungen",
                            [_press(ids.hub("button", "check_reminders"), "Fällige jetzt prüfen", "Prüfen", "mdi:bell-check")]
                            if ids.hub("button", "check_reminders") else [],
                        ),
                        {"type": "markdown", "content": _help("Wie Erinnerungen funktionieren", [
                            f"Push an: {notify_label}",
                            "🔄 **Automatisch:** wird am Fälligkeitstag selbst verbucht, ohne Meldung (einschaltbar: dann ein einmaliger Hinweis).",
                            "✋ **Manuell** / 🧾 **Schätzung:** Erinnerung am Fälligkeitstag (oder X Tage vorher) und täglich, bis abgehakt.",
                            "🧾 **Schätzung:** echten Betrag als Buchung erfassen (Text = Name des Postens), dann abhaken.",
                            "Erinnerung und Ausführung stellst du pro Posten unter *Posten bearbeiten* ein.",
                        ])},
                    ] if c],
                },
                _section([
                    _edit_card(ids, "✏️ Posten bearbeiten"),
                    {"type": "markdown", "content": saved_md} if saved_md else None,
                ]),
                # Then one full-width list per currency
                *(
                    {
                        "type": "grid",
                        "column_span": 3,
                        "cards": [{"type": "markdown", "content": _fixed_list(fixed, cur)}],
                    }
                    for cur in CURRENCIES
                ),
            ],
        }
        if fixed
        else None
    )

    # ----------------------------------------------------------- per bank
    bank_views = []
    for bank in m.banks.values():
        cards: list[Any] = []
        accounts = [a for a in m.accounts.values() if a.bank_id == bank.id]
        bank_total = ids.get("sensor", bank.id, "bank_balance")
        currencies = sorted({a.currency for a in accounts}) or list(CURRENCIES)
        rows: list[tuple[str, str, str]] = []
        if bank_total:
            rows += (
                [("<b>Gesamt</b>", f"states('{bank_total}') | float(0)", currencies[0])]
                if len(currencies) == 1
                else [
                    ("<b>Gesamt</b> (umgerechnet)", f"state_attr('{bank_total}', 'total_{cur.lower()}') | float(0)", cur)
                    for cur in currencies
                ]
            )
        for a in accounts:
            if eid := acc_balance(a.id):
                rows.append((a.name, f"states('{eid}') | float(0)", a.currency))
            for card in (c for c in m.cards.values() if c.account_id == a.id):
                if cid := ids.get("sensor", card.id, "card_spent_this_month"):
                    rows.append((f"💳 {card.name}, Monat", f"states('{cid}') | float(0)", m.source_currency(card.id) or a.currency))
        # Layout: bookings left and wide (2 columns), totals + month right.
        bookings: list[Any] = []
        for a in accounts:
            if eid := acc_balance(a.id):
                bookings.append(
                    _flex_tx(eid, f"{a.name}: Buchungen")
                    if enhanced
                    else {
                        "type": "markdown",
                        "title": f"{a.name}: Buchungen",
                        "content": _month_heading(eid) + _tx_table(eid),
                    }
                )
        if rows:
            cards.append({"type": "markdown", "title": f"🏦 {bank.name}", "content": _balance_md(rows)})
        # Month picker sits under the totals so the left column holds only bookings.
        if c := _entities(
            "📅 Monat",
            [_row(ids.hub("select", "booking_month"), "Buchungen anzeigen für")],
        ):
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
                "type": "sections",
                "max_columns": 3,
                "sections": sections,
            }
        )

    views = [v for v in (overview, planning, fixed_view, *bank_views) if v]
    # Cards in a wider section would otherwise take only one column of it.
    for view in views:
        for sec in view.get("sections", []):
            if sec.get("column_span", 1) > 1:
                for card in sec["cards"]:
                    card.setdefault("grid_options", {"columns": "full"})
    return {"title": "SubBudget", "views": views}


_FMT = "{{% macro f(x) %}}{{{{ '{{:,.2f}}'.format(x or 0) | replace(',', \"'\") }}}}{{% endmacro %}}"
_MONTHS = "['', 'Jan', 'Feb', 'März', 'April', 'Mai', 'Juni', 'Juli', 'Aug', 'Sept', 'Okt', 'Nov', 'Dez']"
_STATUS = "{'paid': '✅', 'open': '⏳', 'overdue': '⚠️', 'none': '📅'}"
_INTERVALS = str(INTERVAL_LABELS_DE)
_MODES = str({"auto": "🔄 Auto", "manual": "✋ Manuell", "variable": "🧾 Variabel"})


def _fixed_table(entity_id: str, group: str, currency: str) -> str:
    """Markdown table of one currency's fixed-cost items of one group.

    Subscriptions (streaming/software) are left out here and shown as a
    single "Abos" line in the monthly table.
    """
    yearly = group == "yearly"
    head = "| Monat | Posten | Betrag | An / von | |\n|:--|:--|--:|:--|:-:|\n" if yearly else (
        "| Posten | Betrag | An / von | |\n|:--|--:|:--|:-:|\n"
    )
    month_col = (
        "{% for mo in i.months %}{{ mn[mo] }}{% if not loop.last %}, {% endif %}{% endfor %} | "
        if yearly else ""
    )
    abo_row = "" if yearly else (
        f"{{% set ab = (state_attr('{entity_id}', 'abos') or {{}}).get('{currency}') %}}"
        "{% if ab %}| Abos ({{ ab.count }}, Ø pro Monat) | {{ f(ab.per_month) }} | – | {{ st[ab.status] }} |\n{% endif %}"
    )
    return (
        _FMT.format()
        + f"{{% set mn = {_MONTHS} %}}{{% set st = {_STATUS} %}}"
        f"{{% set items = (state_attr('{entity_id}', 'items') or []) | selectattr('group', 'eq', '{group}')"
        f" | selectattr('currency', 'eq', '{currency}') | rejectattr('abo') | list %}}"
        + ("" if yearly else f"{{% set has_abos = (state_attr('{entity_id}', 'abos') or {{}}).get('{currency}') %}}")
        + ("{% if items %}" if yearly else "{% if items or has_abos %}")
        + head
        + "{% for i in items %}| " + month_col
        + "{{ i.name }} | {{ f(i.amount) }} | {{ i.get('payee') or i.get('paid_from') or '–' }} | {{ st[i.status] }} |\n{% endfor %}"
        + abo_row
        + "{% else %}Keine Posten.{% endif %}"
    )


def _fixed_overview(entity_id: str) -> str:
    """Totals of both currencies side by side (full-width HTML table), plus the payees."""
    td = '<td align="right">'
    return (
        _FMT.format()
        + f"{{% set t = state_attr('{entity_id}', 'totals') or {{}} %}}"
        f"{{% set c = state_attr('{entity_id}', 'converted') or {{}} %}}"
        f"{{% set py = state_attr('{entity_id}', 'payees') or {{}} %}}"
        "{% set a, b, g = t.get('CHF') or {}, t.get('THB') or {}, c.get('CHF') or {} %}"
        "{% if a or b %}"
        '<table width="100%"><tr><th align="left"></th><th align="right">@CH CHF</th>'
        '<th align="right">@TH THB</th><th align="right">Gesamt in CHF</th></tr>'
        "<tr><td>🔁 Monatlich fix</td>@TD{{ f(a.monthly) }}</td>@TD{{ f(b.monthly) }}</td><td></td></tr>"
        "<tr><td>📆 Jahresposten (pro Jahr)</td>@TD{{ f(a.yearly) }}</td>@TD{{ f(b.yearly) }}</td><td></td></tr>"
        "<tr><td><b>Pro Monat</b> (Jahresposten umgelegt)</td>@TD<b>{{ f(a.per_month) }}</b></td>"
        "@TD<b>{{ f(b.per_month) }}</b></td>@TD<b>{{ f(g.per_month) }}</b></td></tr>"
        "<tr><td><b>Pro Jahr</b></td>@TD<b>{{ f(a.per_year) }}</b></td>@TD<b>{{ f(b.per_year) }}</b></td>"
        "@TD<b>{{ f(g.per_year) }}</b></td></tr>"
        "<tr><td>✅ Diesen Monat bezahlt</td>@TD{{ f(a.paid_month) }} / {{ f(a.planned_month) }}</td>"
        "@TD{{ f(b.paid_month) }} / {{ f(b.planned_month) }}</td><td></td></tr></table>"
        "{% if py %}\n\n**Empfänger** (pro Monat, Jahresposten umgelegt): "
        "{% for name, v in py.items() %}{{ name }} {% for cur, val in v.items() if val %}{{ f(val) }} {{ cur }}"
        "{% if not loop.last %} + {% endif %}{% endfor %}{% if not loop.last %} · {% endif %}{% endfor %}{% endif %}"
        "{% else %}Noch keine Fixkosten erfasst.{% endif %}"
    ).replace("@CH", _flag("CHF")).replace("@TH", _flag("THB")).replace("@TD", td)


def _fixed_next(entity_id: str, count: int = 6) -> str:
    """The next due fixed costs of both currencies."""
    return (
        _FMT.format()
        + f"{{% set items = (state_attr('{entity_id}', 'items') or []) | sort(attribute='next_due') | list %}}"
        "{% if items %}<table width=\"100%\">"
        f"{{% for i in items[:{count}] %}}{{% set d = i.next_due %}}"
        "<tr><td>{{ d[8:10] }}.{{ d[5:7] }}.{{ d[:4] }}</td><td>{{ i.name }}</td>"
        '<td align="right">{{ "≈ " if i.variable }}{{ f(i.amount) }} {{ i.currency }}</td><td>{{ i.badge }}</td></tr>{% endfor %}</table>'
        "{% else %}Keine Fixkosten.{% endif %}"
    )


def _fixed_list(entity_id: str, currency: str) -> str:
    """All fixed costs of one currency in one full-width HTML table, next due first."""
    r = '<td align="right">'
    return (
        f"### {_flag(currency)} {currency}\n\n"
        + _FMT.format()
        + f"{{% set iv = {_INTERVALS} %}}{{% set st = {_STATUS} %}}{{% set md = {_MODES} %}}"
        f"{{% set items = (state_attr('{entity_id}', 'items') or []) | selectattr('currency', 'eq', '{currency}')"
        " | sort(attribute='next_due') | list %}"
        '{% if items %}<table width="100%"><tr><th align="left">Fällig</th><th align="left">Posten</th>'
        '<th align="left">Intervall</th><th align="right">Betrag</th><th align="right">Ø / Monat</th>'
        '<th align="left">An / von</th><th align="left">Art</th><th align="center">Status</th></tr>'
        "{% for i in items %}{% set d = i.next_due %}"
        "<tr><td>{{ d[8:10] }}.{{ d[5:7] }}.{{ d[:4] }}</td><td>{{ '📺 ' if i.abo }}{{ i.name }}</td>"
        "<td>{{ iv.get(i.interval, i.interval) }}</td>@R{{ '≈ ' if i.variable }}{{ f(i.amount) }}</td>@R{{ f(i.per_month) }}</td>"
        "<td>{{ ('→ ' ~ i.payee) if i.payee else ((i.paid_from or '–').split(' · ') | last) }}</td>"
        "<td>{{ md.get(i.mode, '') }}</td>"
        '<td align="center">{{ st[i.status] }}</td></tr>{% endfor %}'
        "<tr><td><b>Total</b></td><td></td><td></td><td></td>@R<b>{{ f(items | sum(attribute='per_month')) }}</b></td>"
        "<td></td><td></td><td></td></tr></table>"
        "\n\n" + _help("Symbole", [
            "✅ bezahlt · ⏳ offen · ⚠️ überfällig · 📅 noch nicht fällig · 📺 Abo",
            "🔄 automatisch · ✋ manuell · 🧾 Schätzung (≈ Ø der echten Zahlungen bzw. Schätzung)",
        ]) + "{% else %}Keine Fixkosten in " + currency + ".{% endif %}"
    ).replace("@R", r)


def _fixed_summary(entity_id: str, currency: str) -> str:
    """Totals of one currency."""
    return (
        _FMT.format()
        + f"{{% set x = (state_attr('{entity_id}', 'totals') or {{}}).get('{currency}') %}}"
        "{% if x and x.per_year %}| | |\n|:--|--:|\n"
        "| Monatlich fix | {{ f(x.monthly) }} |\n"
        "| Jahresposten | {{ f(x.yearly) }} / Jahr |\n"
        "| **Pro Monat** (Jahresposten umgelegt) | **{{ f(x.per_month) }}** |\n"
        "| **Pro Jahr** | **{{ f(x.per_year) }}** |\n"
        "| Diesen Monat bezahlt | {{ f(x.paid_month) }} von {{ f(x.planned_month) }} |\n"
        "| Dieses Jahr bezahlt | {{ f(x.paid_year) }} von {{ f(x.planned_year) }} |\n"
        "{% else %}Keine Fixkosten.{% endif %}"
    )


def _fixed_total(entity_id: str) -> str:
    """Payees and everything converted."""
    return (
        _FMT.format()
        + f"{{% set c = state_attr('{entity_id}', 'converted') or {{}} %}}"
        f"{{% set py = state_attr('{entity_id}', 'payees') or {{}} %}}"
        "{% if c.get('CHF') and c.CHF.per_year is not none %}| | CHF | THB |\n|:--|--:|--:|\n"
        "| Pro Monat | {{ f(c.CHF.per_month) }} | {{ f(c.THB.per_month) }} |\n"
        "| Pro Jahr | {{ f(c.CHF.per_year) }} | {{ f(c.THB.per_year) }} |\n"
        "{% else %}Noch keine Fixkosten erfasst.{% endif %}"
        "{% if py %}\n\n**Empfänger (pro Monat, Jahresposten umgelegt)**\n\n{% for name, v in py.items() %}"
        "- {{ name }}: {% for cur, val in v.items() if val %}{{ f(val) }} {{ cur }}{% if not loop.last %} + {% endif %}{% endfor %}\n"
        "{% endfor %}{% endif %}"
        "\n\n" + _help("Symbole", ["✅ bezahlt · ⏳ offen · ⚠️ überfällig"])
    )


_BAR = (
    "{% macro bar(p) %}{% set n = [[((p or 0) / 10) | round(0, 'floor') | int, 0] | max, 10] | min %}"
    "{{ '▓' * n }}{{ '░' * (10 - n) }}{% endmacro %}"
)
def _flag(currency: str) -> str:
    """Small flag image (emoji flags show as letters on Windows)."""
    code = {"CHF": "ch", "THB": "th"}.get(currency)
    return f'<img src="{FLAGS_URL}/{code}.svg" height="16" alt="{currency}">' if code else ""


def _cur_heading(currency: str) -> dict[str, Any]:
    return {"type": "markdown", "text_only": True, "content": f"### {_flag(currency)} {currency}"}


def _month_block(entity_id: str, currency: str) -> str:
    """One currency: fixed costs paid vs. planned, variable spending, what is left."""
    body = (
        "{% set o = state_attr('@E', 'month_overview') or {} %}"
        "{% if o %}### @F @C\n\n| | | |\n|:--|--:|:--|\n"
        "| 📌 Fixkosten bezahlt | {{ f(o.fixed_paid) }} / {{ f(o.fixed_planned) }} | "
        "{% if o.fixed_planned %}{{ bar(o.fixed_percent) }} {{ '%.0f' % o.fixed_percent }}%{% else %}keine diesen Monat{% endif %} |\n"
        "| 🛒 Variabel ausgegeben | {{ f(o.variable) }} | |\n"
        "{% if o.budget %}"
        "| 🎯 Budget verplant{% if o.budget_auto %} (Ø Fixkosten){% endif %} | {{ f(o.fixed_planned + o.variable) }} / {{ f(o.budget) }} | "
        "{{ bar(o.used_percent) }} {{ '%.0f' % o.used_percent }}% "
        "{% if o.used_percent >= 100 %}🔴{% elif o.used_percent >= 85 %}🟡{% else %}🟢{% endif %} |\n"
        "{% if o.free >= 0 %}| **💚 Frei diesen Monat** | **{{ f(o.free) }}** | "
        "{{ f(o.free_per_day) }} pro Tag, noch {{ o.days_left }} Tage |\n"
        "{% else %}| **🔴 Über Budget** | **{{ f(-o.free) }}** | |\n{% endif %}"
        "{% else %}| 🎯 Budget | – | kein Monatsbudget gesetzt (Tab Budget & Erfassung) |\n{% endif %}"
        "{% if o.categories %}\n| Kategorie (ohne Fixkosten) | Ausgegeben | Budget | |\n|:--|--:|--:|:--|\n"
        "{% for c in o.categories %}| {{ c.label }} | {{ f(c.spent) }} | "
        "{{ f(c.budget) if c.budget else '–' }} | "
        "{% if c.budget %}{{ bar(c.percent) }} {{ '%.0f' % c.percent }}%"
        "{% if c.percent >= 100 %} 🔴{% endif %}{% endif %} |\n{% endfor %}{% endif %}"
        "{% endif %}"
    )
    return body.replace("@E", entity_id).replace("@F", _flag(currency)).replace("@C", currency)


def _budget_markdown(ids: _Ids) -> str:
    parts = [
        _month_block(eid, cur)
        for cur in CURRENCIES
        if (eid := ids.cur("sensor", cur, "budget_used"))
    ]
    if not parts:
        return "Noch keine Konten."
    return _FMT.format() + _BAR + "\n\n".join(parts)
