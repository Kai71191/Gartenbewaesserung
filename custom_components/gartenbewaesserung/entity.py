"""Basisklassen der Entitäten."""

from __future__ import annotations

from typing import Any

from homeassistant.const import EntityCategory
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription

from .const import DOMAIN, MANUFACTURER
from .manager import SCOPE_CENTRAL, IrrigationManager
from .runner import PumpController
from .settings import Setting
from .tanks import Tank


def device_info(manager: IrrigationManager, scope: str) -> DeviceInfo:
    """Gerät der zentralen Steuerung, eines Kreises, Fasses oder Umpumpvorgangs."""
    entry_id = manager.entry.entry_id
    if scope == SCOPE_CENTRAL:
        return DeviceInfo(
            identifiers={(DOMAIN, entry_id)}, name=manager.config.general.name
        )
    if tank := manager.tanks.tanks.get(scope):
        name, model = tank.config.name, "Wasserbehälter"
    else:
        controller = manager.circuits.get(scope) or manager.transfers[scope]
        name, model = controller.config.name, controller.model
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry_id}_{scope}")},
        manufacturer=MANUFACTURER,
        model=model,
        name=name,
        via_device_id=manager.device_id,
    )


class IrrigationEntity(Entity):
    """Gemeinsames Verhalten: keine Abfrage, stabile IDs, Aktualisierung je Bereich."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    # Mengen ändern sich beim Pumpen ständig und werden seltener geschrieben.
    _amount = False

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
            self.manager.async_add_listener(
                self._scope, self.async_write_ha_state, self._amount
            )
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
        self._attr_device_info = device_info(manager, SCOPE_CENTRAL)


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
        self._attr_device_info = device_info(manager, controller.key)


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
        self._attr_device_info = device_info(manager, tank_id)


class SettingEntity(IrrigationEntity):
    """Einstellung aus dem Zahnrad-Menü. Wirkt sofort, ohne neu zu laden."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, manager: IrrigationManager, setting: Setting, description: EntityDescription
    ) -> None:
        """Entität anlegen."""
        form = setting.form
        super().__init__(manager, setting.field.platform or "", form.scope, description)
        self.setting = setting
        self._attr_device_info = device_info(manager, form.scope)

    @property
    def value(self) -> Any:
        """Gespeicherter Wert."""
        return self.setting.value(self.manager)

    def save(self, value: Any) -> None:
        """Wert prüfen und übernehmen."""
        self.setting.save(self.manager, value)
