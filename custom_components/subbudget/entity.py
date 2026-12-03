"""Base entity."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_UPDATE
from .manager import SubBudgetManager
from .models import Account, Bank, Card, Subscription

ACCOUNT_TOTAL = "total"


class SubBudgetEntity(Entity):
    """Shared behaviour: device info + update on dispatcher/coordinator.

    Devices: the hub, one per account (CHF / THB), one for the converted total,
    and one per entry (subentry).
    """

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        manager: SubBudgetManager,
        key: str,
        sub: Subscription | None = None,
        account: str | None = None,
        obj: Bank | Account | Card | None = None,
    ) -> None:
        self.manager = manager
        self.sub = sub
        self.account = account
        self.obj = obj
        entry_id = manager.entry.entry_id
        self._attr_translation_key = key
        if obj is not None:
            self._attr_unique_id = f"{entry_id}_{obj.id}_{key}"
            self._attr_device_info = device_info(manager, obj)
            return
        if sub:
            scope = sub.subentry_id
        elif account:
            scope = f"account_{account.lower()}"
        else:
            scope = "hub"
        self._attr_unique_id = f"{entry_id}_{scope}_{key}"

        if sub:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, sub.subentry_id)},
                name=sub.name,
                manufacturer="SubBudget",
                model=(
                    f"{'Einnahme' if sub.is_income else 'Ausgabe'} ({sub.currency})"
                    + (f" · {label}" if (label := manager.source_label(sub.payment_source)) else "")
                ),
                entry_type=DeviceEntryType.SERVICE,
                via_device_id=manager.device_ids.get(entry_id),
            )
        elif account:
            name = "Gesamt" if account == ACCOUNT_TOTAL else f"Konto {account}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, f"{entry_id}_{account}")},
                name=name,
                manufacturer="SubBudget",
                model="Budget",
                entry_type=DeviceEntryType.SERVICE,
                via_device_id=manager.device_ids.get(entry_id),
            )
        else:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, entry_id)},
                name="SubBudget",
                manufacturer="SubBudget",
                model="Übersicht",
                entry_type=DeviceEntryType.SERVICE,
            )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_UPDATE.format(self.manager.entry.entry_id), self._handle_update
            )
        )
        self.async_on_remove(self.manager.coordinator.async_add_listener(self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()


def device_info(manager: SubBudgetManager, obj: Bank | Account | Card) -> DeviceInfo:
    """Devices: bank -> account -> card, all below the hub."""
    entry_id = manager.entry.entry_id
    if isinstance(obj, Bank):
        return DeviceInfo(
            identifiers={(DOMAIN, obj.id)},
            name=obj.name,
            manufacturer="SubBudget",
            model="Bank",
            entry_type=DeviceEntryType.SERVICE,
            via_device_id=manager.device_ids.get(entry_id),
        )
    if isinstance(obj, Account):
        bank = manager.banks.get(obj.bank_id)
        return DeviceInfo(
            identifiers={(DOMAIN, obj.id)},
            # Bank in the name keeps entity ids unique ("UBS Privatkonto" vs "Kbank Privatkonto")
            name=f"{bank.name} {obj.name}" if bank else obj.name,
            manufacturer=bank.name if bank else "SubBudget",
            model=f"Konto ({obj.currency})",
            entry_type=DeviceEntryType.SERVICE,
            via_device_id=manager.device_ids.get(obj.bank_id if bank else entry_id),
        )
    parent = obj.account_id if obj.account_id in manager.accounts else entry_id
    return DeviceInfo(
        identifiers={(DOMAIN, obj.id)},
        name=obj.name,
        manufacturer="SubBudget",
        model="Kreditkarte",
        entry_type=DeviceEntryType.SERVICE,
        via_device_id=manager.device_ids.get(parent),
    )


def async_register_parent_devices(manager: SubBudgetManager) -> None:
    """Register hub, banks and accounts before the platforms set up.

    Child devices link to their parent by device id (via_device_id), so each
    parent has to be in the device registry first: hub -> bank -> account.
    """
    registry = dr.async_get(manager.hass)
    entry_id = manager.entry.entry_id
    ids = manager.device_ids
    ids.clear()
    ids[entry_id] = registry.async_get_or_create(
        config_entry_id=entry_id,
        identifiers={(DOMAIN, entry_id)},
        name="SubBudget",
        manufacturer="SubBudget",
        model="Übersicht",
        entry_type=DeviceEntryType.SERVICE,
    ).id
    for bank in manager.banks.values():
        ids[bank.id] = registry.async_get_or_create(
            config_entry_id=entry_id,
            config_subentry_id=bank.id,
            identifiers={(DOMAIN, bank.id)},
            name=bank.name,
            manufacturer="SubBudget",
            model="Bank",
            entry_type=DeviceEntryType.SERVICE,
            via_device_id=ids[entry_id],
        ).id
    for account in manager.accounts.values():
        bank = manager.banks.get(account.bank_id)
        ids[account.id] = registry.async_get_or_create(
            config_entry_id=entry_id,
            config_subentry_id=account.id,
            identifiers={(DOMAIN, account.id)},
            name=f"{bank.name} {account.name}" if bank else account.name,
            manufacturer=bank.name if bank else "SubBudget",
            model=f"Konto ({account.currency})",
            entry_type=DeviceEntryType.SERVICE,
            via_device_id=ids[account.bank_id if bank else entry_id],
        ).id
