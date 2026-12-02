"""Base entity."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_UPDATE
from .manager import AboManager
from .models import Subscription

ACCOUNT_TOTAL = "total"


class AboEntity(Entity):
    """Shared behaviour: device info + update on dispatcher/coordinator.

    Devices: the hub, one per account (CHF / THB), one for the converted total,
    and one per entry (subentry).
    """

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        manager: AboManager,
        key: str,
        sub: Subscription | None = None,
        account: str | None = None,
    ) -> None:
        self.manager = manager
        self.sub = sub
        self.account = account
        entry_id = manager.entry.entry_id
        self._attr_translation_key = key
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
                manufacturer="Abo-Finanzcheck",
                model=f"{'Einnahme' if sub.is_income else 'Ausgabe'} ({sub.currency})",
                entry_type=DeviceEntryType.SERVICE,
                via_device=(DOMAIN, entry_id),
            )
        elif account:
            name = "Gesamt" if account == ACCOUNT_TOTAL else f"Konto {account}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, f"{entry_id}_{account}")},
                name=name,
                manufacturer="Abo-Finanzcheck",
                model="Budget",
                entry_type=DeviceEntryType.SERVICE,
                via_device=(DOMAIN, entry_id),
            )
        else:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, entry_id)},
                name="Abo-Finanzcheck",
                manufacturer="Abo-Finanzcheck",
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
