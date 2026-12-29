"""Uhrzeiten aus dem Zahnrad-Menü."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity, TimeEntityDescription
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import SettingEntity
from .manager import GartenbewaesserungConfigEntry, IrrigationManager
from .settings import Setting, settings

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GartenbewaesserungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Uhrzeiten anlegen."""
    manager = entry.runtime_data
    async_add_entities(
        SettingTime(manager, item) for item in settings(manager, Platform.TIME)
    )


class SettingTime(SettingEntity, TimeEntity):
    """Eine Uhrzeit."""

    def __init__(self, manager: IrrigationManager, setting: Setting) -> None:
        """Uhrzeit anlegen."""
        super().__init__(manager, setting, TimeEntityDescription(key=setting.entity_key))

    @property
    def native_value(self) -> time:
        """Eingestellte Uhrzeit."""
        return time.fromisoformat(self.value)

    async def async_set_value(self, value: time) -> None:
        """Uhrzeit ändern."""
        self.save(value.replace(microsecond=0).isoformat())
