"""Auswahl der Betriebsart und weiterer Einstellungen."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .circuit import CircuitController
from .const import CONF_MODE, Mode
from .entity import RunEntity, SettingEntity
from .manager import GartenbewaesserungConfigEntry, IrrigationManager
from .settings import Setting, settings

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GartenbewaesserungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Auswahl je Kreis anlegen."""
    manager = entry.runtime_data
    async_add_entities(
        [
            *(ModeSelect(manager, circuit) for circuit in manager.used_circuits),
            *(
                SettingSelect(manager, item)
                for item in settings(manager, Platform.SELECT)
            ),
        ]
    )


class SettingSelect(SettingEntity, SelectEntity):
    """Auswahl aus dem Zahnrad-Menü."""

    def __init__(self, manager: IrrigationManager, setting: Setting) -> None:
        """Auswahl anlegen."""
        super().__init__(
            manager, setting, SelectEntityDescription(key=setting.entity_key)
        )
        # Feste Werte übersetzt Home Assistant, Fässer stehen mit ihrem Namen da.
        self._values = {
            option["label"] if isinstance(option, dict) else option: (
                option["value"] if isinstance(option, dict) else option
            )
            for option in setting.field.selector.config["options"]
        }
        self._attr_options = list(self._values)

    @property
    def current_option(self) -> str | None:
        """Aktuelle Auswahl."""
        value = self.value
        return next((key for key, item in self._values.items() if item == value), None)

    async def async_select_option(self, option: str) -> None:
        """Auswahl ändern."""
        self.save(self._values[option])


class ModeSelect(RunEntity[CircuitController], SelectEntity):
    """Betriebsart eines Kreises."""

    def __init__(self, manager: IrrigationManager, circuit: CircuitController) -> None:
        """Auswahl anlegen."""
        super().__init__(
            manager, "select", circuit, SelectEntityDescription(key=CONF_MODE)
        )
        self._attr_options = [mode.value for mode in Mode]

    @property
    def current_option(self) -> str:
        """Aktuelle Betriebsart."""
        return self.controller.config.mode.value

    async def async_select_option(self, option: str) -> None:
        """Betriebsart wechseln."""
        self.manager.async_set_mode(self.controller.key, Mode(option))
