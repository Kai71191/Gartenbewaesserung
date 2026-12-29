"""Regen in die Fässer rechnen.

Der Regenmesser zählt die mm des Tages und beginnt einmal am Tag wieder bei null. Jeder
Anstieg läuft über das Dach ins Fass: 1 mm auf 1 m² ist 1 Liter.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import LOGGER, RAIN_GLITCH_TIME, RAIN_MAX_STEP
from .storage import RainReading
from .values import read_precipitation

if TYPE_CHECKING:
    from .manager import IrrigationManager


class RainCollector:
    """Bucht den Zulauf vom Dach."""

    def __init__(self, hass: HomeAssistant, manager: IrrigationManager) -> None:
        """Berechnung anlegen."""
        self._hass = hass
        self._manager = manager

    def update(self) -> None:
        """Neuen Regen seit dem letzten Aufruf auf die Fässer verteilen."""
        fallen = self._fallen()
        if fallen <= 0:
            return
        config = self._manager.config.rain
        for tank_id, tank in self._manager.tanks.tanks.items():
            if config.enabled[tank_id]:
                tank.book_rain(fallen * config.area[tank_id])

    def _fallen(self) -> float:
        """Neuer Regen in mm. Merkt sich den Stand auch, wenn kein Fass ihn nutzt."""
        gauge = self._manager.config.rain.gauge
        value = read_precipitation(self._hass, gauge)
        if gauge is None or value is None or value < 0:
            return 0.0
        store = self._manager.store
        last = store.rain
        if last is None or last.entity != gauge:
            # Der erste Stand ist nur der Anfang. Wann dieser Regen fiel, ist unbekannt.
            store.rain = RainReading(gauge, value)
            store.async_schedule_save()
            return 0.0
        if value == last.value:
            return 0.0
        now = dt_util.utcnow().timestamp()
        fallen = value - last.value
        if fallen > RAIN_MAX_STEP:
            # Den alten Stand behalten, bis der Messer wieder glaubhafte Werte liefert.
            LOGGER.debug("%s: %.1f mm auf einmal, nicht gezählt", gauge, fallen)
            return 0.0
        if fallen < 0:
            # Ein kleiner Rückgang ist eine Korrektur, sonst beginnt ein neuer Tag.
            reset = value < last.value / 2
            fallen = value if reset else 0.0
            if reset:
                last.before, last.reset = last.value, now
        elif last.before is not None:
            if now - last.reset <= RAIN_GLITCH_TIME and value >= last.before:
                fallen = value - last.before
            last.before = None
        last.value = value
        store.async_schedule_save()
        return fallen
