"""Auswahl der Betriebsart."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .circuit import CircuitController
from .const import CONF_MODE, Mode
from .entity import RunEntity
from .manager import GartenbewaesserungConfigEntry, IrrigationManager

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GartenbewaesserungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Auswahl je Kreis anlegen."""
    manager = entry.runtime_data
    async_add_entities(
        ModeSelect(manager, circuit) for circuit in manager.circuits.values()
    )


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
