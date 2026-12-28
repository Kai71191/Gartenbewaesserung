"""Sonnenstunden des Tages.

Viele Wetterdienste melden nur die noch verbleibenden Stunden, der Wert sinkt also im
Laufe des Tages. Deshalb gilt ab der eingestellten Uhrzeit der Wert von dieser Uhrzeit.
Vorher zählt der aktuelle Wert.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import SUN_GRACE
from .storage import SunReading
from .values import read_sun_hours

if TYPE_CHECKING:
    from .manager import IrrigationManager


class SunHours:
    """Hält den Morgenwert fest, auch über einen Neustart hinweg."""

    def __init__(self, hass: HomeAssistant, manager: IrrigationManager) -> None:
        """Anzeige anlegen."""
        self._hass = hass
        self._manager = manager

    @property
    def fixed(self) -> bool:
        """Ob heute schon der Wert der eingestellten Uhrzeit gilt."""
        return self._seconds_past >= 0

    @property
    def _seconds_past(self) -> float:
        now = dt_util.now()
        at = self._manager.config.adjust.sun_time
        return (
            now - now.replace(hour=at.hour, minute=at.minute, second=0)
        ).total_seconds()

    def hours(self) -> float | None:
        """Sonnenstunden, nach denen jetzt gegossen wird."""
        config = self._manager.config.adjust
        entity = config.sun.entity
        live = read_sun_hours(self._hass, entity)
        if entity is None or not self.fixed:
            return live
        store = self._manager.store
        day, at = dt_util.now().date().isoformat(), f"{config.sun_time:%H:%M}"
        saved = store.sun
        if saved and (saved.entity, saved.day, saved.time) == (entity, day, at):
            return saved.hours
        if live is None or self._seconds_past > SUN_GRACE:
            # Ein später Wert wäre zu niedrig, dann lieber nicht anpassen.
            return None
        store.sun = SunReading(entity, day, at, live)
        store.async_schedule_save()
        return live
