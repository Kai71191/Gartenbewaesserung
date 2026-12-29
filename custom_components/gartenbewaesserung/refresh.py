"""Nächtliches Auffrischen der Tageszähler.

Manche Ventile melden den zurückgesetzten Tageszähler erst, wenn sie das nächste Mal
schalten. Deshalb werden sie nachts ohne Pumpe kurz geöffnet und wieder geschlossen.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .const import LOGGER, MISSED_START_GRACE, OFF_RETRY_INTERVAL, NotifyEvent
from .schedule import next_start
from .switching import async_switch, switch_state

if TYPE_CHECKING:
    from .manager import IrrigationManager


class MeterRefresh:
    """Öffnet die Ventile kurz und stellt sicher, dass sie wieder schließen."""

    def __init__(self, hass: HomeAssistant, manager: IrrigationManager) -> None:
        """Auffrischen anlegen."""
        self._hass = hass
        self._manager = manager
        self._unsub: CALLBACK_TYPE | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        # Solange belegt, wartet ein Kreis mit einem dieser Ventile.
        self.busy: set[str] = set()

    @callback
    def async_start(self) -> None:
        """Nach dem Laden: offen gebliebene Ventile schließen und Termin setzen."""
        if self._manager.store.open_valves:
            self._run_task(self._async_close())
        self._schedule()

    def _run_task(self, coro) -> None:
        self._task = self._hass.async_create_background_task(
            coro, "gartenbewaesserung Zähler auffrischen"
        )

    @callback
    def async_reschedule(self) -> None:
        """Nach einer geänderten Uhrzeit den Termin neu setzen."""
        if self._unsub is not None:
            self._unsub()
        if not self._stop.is_set():
            self._schedule()

    @callback
    def _schedule(self) -> None:
        config = self._manager.config.refresh
        self._unsub = None
        if not config.enabled or not config.valves:
            return
        planned = next_start(
            dt_util.utcnow(),
            [config.time],
            range(7),
            dt_util.get_default_time_zone(),
        )
        assert planned is not None

        @callback
        def _fired(_now: datetime) -> None:
            late = (dt_util.utcnow() - planned).total_seconds()
            self._schedule()
            if late <= MISSED_START_GRACE and (self._task is None or self._task.done()):
                self._run_task(self._async_refresh())

        self._unsub = async_track_point_in_utc_time(self._hass, _fired, planned)

    async def _async_refresh(self) -> None:
        manager = self._manager
        config = manager.config.refresh
        if manager.config.tap_water:
            # Mit Leitungsdruck würde beim Öffnen Wasser fließen.
            LOGGER.debug("Auffrischen entfällt, solange Leitungswasser an ist")
            return
        in_use = manager.devices_in_use()
        # Ein offenes Ventil wird gerade gebraucht und zählt ohnehin.
        valves = [
            valve
            for valve in config.valves
            if valve not in in_use and switch_state(self._hass.states.get(valve)) is False
        ]
        if not valves:
            return
        timeout = manager.config.general.confirm_timeout
        self.busy = set(valves)
        manager.store.open_valves = valves
        await manager.store.async_save()
        LOGGER.debug("Tageszähler auffrischen: %s", ", ".join(valves))
        try:
            await asyncio.gather(
                *(async_switch(self._hass, valve, True, timeout) for valve in valves)
            )
            await self._async_pause(config.seconds)
        finally:
            await self._async_close()

    async def _async_close(self) -> None:
        """Schließen und wiederholen, bis jedes Ventil als geschlossen bestätigt ist."""
        manager = self._manager
        timeout = manager.config.general.confirm_timeout
        reported = False
        while manager.store.open_valves:
            in_use = manager.devices_in_use()
            # Ein inzwischen gestarteter Vorgang schließt sein Ventil selbst.
            valves = [v for v in manager.store.open_valves if v not in in_use]
            results = await asyncio.gather(
                *(async_switch(self._hass, valve, False, timeout) for valve in valves)
            )
            manager.store.open_valves = [r.entity_id for r in results if not r.ok]
            self.busy = set()
            await manager.store.async_save()
            manager.async_run_finished()
            if not manager.store.open_valves:
                return
            if not reported:
                reported = True
                names = ", ".join(manager.store.open_valves)
                LOGGER.error("Ventil nach dem Auffrischen nicht geschlossen: %s", names)
                manager.notifier.send(
                    (NotifyEvent.SWITCH_ERROR,),
                    "Ventil schließt nicht",
                    [f"Nach dem Auffrischen der Zähler noch offen: {names}"],
                )
            if self._stop.is_set():
                return
            await self._async_pause(OFF_RETRY_INTERVAL)

    async def _async_pause(self, seconds: float) -> None:
        """Warten, beim Entladen sofort weiter."""
        try:
            async with asyncio.timeout(seconds):
                await self._stop.wait()
        except TimeoutError:
            pass

    async def async_shutdown(self) -> None:
        """Beenden und geöffnete Ventile schließen."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        self._stop.set()
        if self._task is not None and not self._task.done():
            await asyncio.wait({self._task})
