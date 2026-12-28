"""Basisklassen der Entitäten."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription

from .const import DOMAIN, MANUFACTURER
from .manager import SCOPE_CENTRAL, IrrigationManager
from .runner import PumpController
from .tanks import Tank


class IrrigationEntity(Entity):
    """Gemeinsames Verhalten: keine Abfrage, stabile IDs, Aktualisierung je Bereich."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        manager: IrrigationManager,
        platform: str,
        scope: str,
        description: EntityDescription,
    ) -> None:
        """Entität anlegen."""
        self.manager = manager
        self.entity_description = description
        self._scope = scope
        entry_id = manager.entry.entry_id
        self._attr_translation_key = description.translation_key or description.key
        self._attr_unique_id = f"{entry_id}_{scope}_{description.key}"
        manager.unique_ids.add(self._attr_unique_id)
        # Vorschlag mit festem Aufbau, damit das Beispiel-Dashboard unabhängig von
        # den gewählten Namen passt. Umbenennen bleibt möglich.
        middle = "" if scope == SCOPE_CENTRAL else f"{scope}_"
        self.entity_id = f"{platform}.{DOMAIN}_{middle}{description.key}"

    async def async_added_to_hass(self) -> None:
        """Bei der Steuerung anmelden."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.manager.async_add_listener(self._scope, self.async_write_ha_state)
        )

    @callback
    def async_entity_id_changed(self, old_entity_id: str) -> None:
        """Umbenennen ist ohne Neuanlage möglich, nichts hängt an der Entity-ID."""


class CentralEntity(IrrigationEntity):
    """Entität der zentralen Steuerung."""

    def __init__(
        self, manager: IrrigationManager, platform: str, description: EntityDescription
    ) -> None:
        """Entität anlegen."""
        super().__init__(manager, platform, SCOPE_CENTRAL, description)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, manager.entry.entry_id)},
            name=manager.config.general.name,
        )


class RunEntity[ControllerT: PumpController](IrrigationEntity):
    """Entität eines Bewässerungskreises oder eines Umpumpvorgangs."""

    def __init__(
        self,
        manager: IrrigationManager,
        platform: str,
        controller: ControllerT,
        description: EntityDescription,
    ) -> None:
        """Entität anlegen."""
        super().__init__(manager, platform, controller.key, description)
        self.controller = controller
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{manager.entry.entry_id}_{controller.key}")},
            manufacturer=MANUFACTURER,
            model=controller.model,
            name=controller.config.name,
            via_device_id=manager.device_id,
        )


class TankEntity(IrrigationEntity):
    """Entität eines Wasserbehälters."""

    def __init__(
        self,
        manager: IrrigationManager,
        platform: str,
        tank_id: str,
        tank: Tank,
        description: EntityDescription,
    ) -> None:
        """Entität anlegen."""
        super().__init__(manager, platform, tank_id, description)
        self.tank_id = tank_id
        self.tank = tank
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{manager.entry.entry_id}_{tank_id}")},
            manufacturer=MANUFACTURER,
            model="Wasserbehälter",
            name=tank.config.name,
            via_device_id=manager.device_id,
        )
