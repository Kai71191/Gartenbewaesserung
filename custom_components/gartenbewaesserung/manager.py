"""Zentrale Steuerung: Zeitplan, Warteschlange und Aktualisierung."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HassJob,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .circuit import CircuitController
from .const import (
    CONF_ENABLED,
    CONF_MODE,
    CONF_TAP_WATER,
    FULL_RETRY_LIMIT,
    FULL_RETRY_PAUSE,
    LOGGER,
    MISSED_START_GRACE,
    SECTION_ADJUST,
    SECTION_CIRCUITS,
    SECTION_GENERAL,
    SECTION_OPERATION,
    WEATHER_CHECKS,
    CheckKey,
    MeterType,
    Mode,
    NotifyEvent,
    StopReason,
    Trigger,
)
from .models import IrrigationConfig
from .notifications import Notifier
from .rain import RainCollector
from .refresh import MeterRefresh
from .release import Check, ReleaseEvaluator
from .runner import PumpController
from .schedule import next_start
from .settings import SettingsSummary
from .storage import IrrigationStore, MeterReading
from .sun import SunHours
from .switching import async_switch, switch_state
from .tanks import Tank, TankGroup
from .texts import liters
from .transfer import TransferController
from .values import state_number
from .waterway import Waterway

type GartenbewaesserungConfigEntry = ConfigEntry[IrrigationManager]

SCOPE_CENTRAL = "zentral"
HOUSEKEEPING_INTERVAL = timedelta(seconds=15)


@dataclass(slots=True)
class StartRequest:
    """Wartende Startanforderung."""

    circuit_id: str
    trigger: Trigger
    requested: float
    planned: datetime | None


class IrrigationManager:
    """Verbindet Kreise, Fässer, Freigabe und Warteschlange."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Steuerung anlegen."""
        self.device_id: str | None = None
        self.hass = hass
        self.entry = entry
        self.config = IrrigationConfig.from_options(entry.options)
        self.store = IrrigationStore(hass, entry.entry_id)
        self.notifier = Notifier(hass, self)
        self.release = ReleaseEvaluator(hass, self)
        self.tanks: TankGroup
        self.circuits: dict[str, CircuitController] = {}
        self.transfers: dict[str, TransferController] = {}
        self.refresh = MeterRefresh(hass, self)
        self.sun = SunHours(hass, self)
        self.rain = RainCollector(hass, self)
        self.central_checks: dict[CheckKey, Check] = {}
        self._queue: list[StartRequest] = []
        self._listeners: dict[str, list[tuple[Callable[[], None], bool]]] = {}
        self._schedules: dict[str, CALLBACK_TYPE] = {}
        self._unsubs: list[CALLBACK_TYPE] = []
        self._watched: set[str] = set()
        self._low_alerts: dict[str, bool] = {}
        self._level_alerts: dict[str, bool] = {}
        self._full_timers: dict[str, CALLBACK_TYPE] = {}
        # Versuche, die ein volles Fass noch hat, und der früheste Zeitpunkt.
        self._full_retries: dict[str, tuple[int, float]] = {}
        self._daily_meters: set[str] = set()
        # Pumpen, die gerade gesperrt werden, und solche, bei denen es nicht gelang.
        self._locking: set[str] = set()
        self._lock_failed: set[str] = set()
        # Alle angelegten Entitäten, um überzählige aus der Verwaltung zu entfernen.
        self.unique_ids: set[str] = set()
        self.waterway = Waterway(self)
        self.summary = SettingsSummary(hass, self)
        self._closing = False

    # --- Lebenszyklus ---

    async def async_setup(self) -> None:
        """Daten laden, sicheren Zustand herstellen und Zeitplan starten."""
        await self.store.async_load(
            list(self.config.circuits),
            list(self.config.transfers),
            list(self.config.tanks),
        )
        await self.summary.async_load()
        self.tanks = TankGroup(self.hass, self.config, self.store.tanks)
        for key, data in self.store.circuits.items():
            self.circuits[key] = CircuitController(self.hass, self, key, data)
        for key, data in self.store.transfers.items():
            self.transfers[key] = TransferController(self.hass, self, key, data)
        today = dt_util.now().date()
        for controller in self.controllers:
            controller.data.totals.roll(today)

        self._watched = self.config.weather.entities.union(
            self.config.adjust.entities,
            self.config.rain.entities,
            *(tank.entities for tank in self.config.tanks.values()),
            self.waterway.devices,
        )
        configs = [controller.config for controller in self.controllers]
        meters = {config.meter_entity for config in configs if config.meter_entity}
        self._daily_meters = {
            config.meter_entity
            for config in configs
            if config.meter_entity and config.meter_type is MeterType.DAILY
        }
        for entity_id in self._daily_meters:
            self._note_meter(entity_id)
        if entities := self._watched | meters:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, entities, self._async_state_changed
                )
            )
        self._unsubs += [
            async_track_time_change(
                self.hass, self._async_midnight, hour=0, minute=0, second=0
            ),
            async_track_time_interval(
                self.hass, self._async_housekeeping, HOUSEKEEPING_INTERVAL
            ),
            self.hass.bus.async_listen(
                EVENT_CORE_CONFIG_UPDATE, self._async_core_config_changed
            ),
            self.hass.async_add_shutdown_job(
                HassJob(self._async_hass_stopping, "gartenbewaesserung stop")
            ),
        ]

        for controller in self.controllers:
            controller.async_start_recovery()
        self.refresh.async_start()
        self._reschedule()
        self.async_refresh()

    async def async_shutdown(self, reason: StopReason) -> None:
        """Alle Vorgänge kontrolliert beenden und Listener entfernen."""
        self._closing = True
        self._queue.clear()
        for unsub in (
            *self._schedules.values(),
            *self._full_timers.values(),
            *self._unsubs,
        ):
            unsub()
        self._schedules.clear()
        self._full_timers.clear()
        self._unsubs.clear()
        await self._async_stop_controllers(reason)
        await self.store.async_save()

    async def _async_hass_stopping(self) -> None:
        """Vor dem Beenden von Home Assistant, solange die Geräte erreichbar sind."""
        self._closing = True
        self._queue.clear()
        await self._async_stop_controllers(StopReason.SHUTDOWN)

    async def _async_stop_controllers(self, reason: StopReason) -> None:
        await asyncio.gather(
            self.refresh.async_shutdown(),
            *(controller.async_shutdown(reason) for controller in self.controllers),
        )

    @property
    def used_circuits(self) -> list[CircuitController]:
        """Verwendete Kreise. Die übrigen haben keine Entitäten und laufen nie."""
        return [item for item in self.circuits.values() if item.config.used]

    @property
    def rain_tanks(self) -> dict[str, Tank]:
        """Fässer, für die sich Regen einrechnen lässt."""
        if not self.config.rain.gauge:
            return {}
        return {key: tank for key, tank in self.tanks.tanks.items() if tank.calculated}

    @property
    def usable_transfers(self) -> list[TransferController]:
        """Eingerichtete Umpumpvorgänge. Ohne Pumpe gibt es keine Entitäten."""
        return [item for item in self.transfers.values() if item.config.pump]

    @property
    def controllers(self) -> list[PumpController]:
        """Alle Kreise und Umpumpvorgänge."""
        return [*self.circuits.values(), *self.transfers.values()]

    # --- Entitäten benachrichtigen ---

    @callback
    def async_add_listener(
        self, scope: str, update: Callable[[], None], amount: bool
    ) -> CALLBACK_TYPE:
        """Entität für einen Bereich anmelden, Mengen getrennt vom Rest."""
        listeners = self._listeners.setdefault(scope, [])
        listeners.append((update, amount))
        return partial(listeners.remove, (update, amount))

    @callback
    def async_update(self, *scopes: str, amounts: bool = True) -> None:
        """Entitäten der genannten Bereiche aktualisieren, auf Wunsch ohne Mengen."""
        for scope in scopes:
            for update, amount in list(self._listeners.get(scope, ())):
                if amounts or not amount:
                    update()

    @callback
    def async_update_run(self, key: str, amounts: bool) -> None:
        """Laufenden Vorgang aktualisieren, Mengen und Füllstände seltener."""
        self.tanks.evaluate()
        self.async_update(key, SCOPE_CENTRAL, *self.tanks.tanks, amounts=amounts)

    @callback
    def async_refresh(self, amounts: bool = True) -> None:
        """Alles neu bewerten und die Entitäten aktualisieren, auf Wunsch ohne Mengen."""
        self.tanks.evaluate()
        self.rain.update()
        self.tanks.evaluate()
        self.central_checks = self.release.central()
        for circuit in self.circuits.values():
            circuit.checks = self.release.circuit(circuit)
            trigger = Trigger.AUTO if circuit.config.mode is Mode.AUTO else Trigger.MANUAL
            circuit.locked = bool(self.release.blockers(circuit, trigger))
        # Auch bei ausgeschalteter Wasserautomatik, damit der Wert später bereitsteht.
        self.sun.hours()
        self._check_full()
        self._lock_pumps()
        self._send_tank_alerts()
        self.async_update(*list(self._listeners), amounts=amounts)

    # --- Einstellungen ---

    @callback
    def async_set_option(self, path: tuple[str, ...], value: Any) -> None:
        """Einstellung aus einer Entität übernehmen, ohne neu zu laden.

        Ein Neuladen würde laufende Bewässerungen beenden. Der Konfigurationseintrag
        bleibt die einzige Quelle der Einstellungen.
        """
        options = deepcopy(dict(self.entry.options))
        target = options
        for key in path[:-1]:
            target = target.setdefault(key, {})
        target[path[-1]] = value
        self.config = IrrigationConfig.from_options(options)
        self.tanks.apply(self.config)
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self._reschedule()
        self.async_refresh()

    @callback
    def async_set_enabled(self, enabled: bool) -> None:
        """Globale Freigabe schalten. Ohne Freigabe endet jede Bewässerung."""
        self.async_set_option((SECTION_GENERAL, CONF_ENABLED), enabled)
        if not enabled:
            self._stop_all(StopReason.GLOBAL_OFF)

    @callback
    def async_set_tap_water(self, enabled: bool) -> None:
        """Zwischen Fass und Leitungswasser umschalten.

        Alles, was läuft, endet vorher geordnet: Danach muss von Hand der Hahn
        umgestellt werden, und kein Vorgang darf die Quelle mittendrin wechseln.
        """
        if enabled == self.config.tap_water:
            return
        LOGGER.info("Leitungswasser %s", "eingeschaltet" if enabled else "ausgeschaltet")
        self._queue.clear()
        for controller in self.controllers:
            controller.async_request_stop(StopReason.WATER_SOURCE)
        self.async_set_option((SECTION_OPERATION, CONF_TAP_WATER), enabled)

    def _lock_pumps(self) -> None:
        """Bei Leitungswasser jede laufende Pumpe wieder ausschalten.

        Das gilt auch für Pumpen, die von Hand oder von einer anderen Automation
        eingeschaltet wurden. Ein auslaufender Vorgang schaltet seine Pumpe selbst aus.
        """
        if not self.config.tap_water or self._closing:
            self._lock_failed.clear()
            return
        pumps = {c.config.pump for c in (*self.used_circuits, *self.usable_transfers)}
        for pump in pumps - self.devices_in_use() - self._locking - {None}:
            if switch_state(self.hass.states.get(pump)):
                self._locking.add(pump)
                self.hass.async_create_background_task(
                    self._async_lock_pump(pump), f"gartenbewaesserung {pump} sperren"
                )

    async def _async_lock_pump(self, pump: str) -> None:
        LOGGER.warning("%s wird ausgeschaltet: Leitungswasser ist an", pump)
        timeout = self.config.general.confirm_timeout
        try:
            result = await async_switch(self.hass, pump, False, timeout)
        finally:
            self._locking.discard(pump)
        if result.ok:
            self._lock_failed.discard(pump)
        elif pump not in self._lock_failed:
            self._lock_failed.add(pump)
            self.notifier.send(
                (NotifyEvent.SWITCH_ERROR,),
                "Pumpe läuft trotz Leitungswasser",
                [f"Ausschalten nicht bestätigt: {pump}"],
            )

    @callback
    def async_set_mode(self, circuit_id: str, mode: Mode) -> None:
        """Betriebsart wechseln und nicht mehr erlaubte Vorgänge beenden."""
        circuit = self.circuits[circuit_id]
        automatic = circuit.is_active and circuit.trigger is Trigger.AUTO
        self.async_set_option((SECTION_CIRCUITS, circuit_id, CONF_MODE), mode.value)
        request = self._queued(circuit_id)
        if request and (
            mode is Mode.OFF or (mode is Mode.MANUAL and request.trigger is Trigger.AUTO)
        ):
            self._queue.remove(request)
        if mode is Mode.OFF or (mode is Mode.MANUAL and automatic):
            circuit.async_request_stop(StopReason.MODE_CHANGE)
        self.async_refresh()

    # --- Zeitplan ---

    def next_start(self, circuit_id: str) -> datetime | None:
        """Nächster geplanter Termin, unabhängig von der Wetterfreigabe."""
        circuit = self.config.circuits[circuit_id]
        if circuit.mode is not Mode.AUTO or not circuit.used:
            return None
        return next_start(
            dt_util.utcnow(),
            circuit.start_times,
            circuit.weekdays,
            dt_util.get_default_time_zone(),
        )

    @callback
    def _reschedule(self) -> None:
        for circuit_id in self.circuits:
            self._schedule(circuit_id)
        if unsub := self._schedules.pop(SECTION_ADJUST, None):
            unsub()
        if not self._closing:
            at = self.config.adjust.sun_time
            self._schedules[SECTION_ADJUST] = async_track_time_change(
                self.hass,
                self._async_sun_time,
                hour=at.hour,
                minute=at.minute,
                second=0,
            )
        self.refresh.async_reschedule()

    @callback
    def _schedule(self, circuit_id: str) -> None:
        """Timer für die nächste Startzeit setzen.

        Der Timer läuft an allen Wochentagen. So kann auch ein wegen des Wochentags
        ausgelassener Start gemeldet werden.
        """
        if unsub := self._schedules.pop(circuit_id, None):
            unsub()
        circuit = self.config.circuits[circuit_id]
        if circuit.mode is not Mode.AUTO or not circuit.used or self._closing:
            return
        planned = next_start(
            dt_util.utcnow(),
            circuit.start_times,
            range(7),
            dt_util.get_default_time_zone(),
        )
        if planned is not None:
            self._schedules[circuit_id] = async_track_point_in_utc_time(
                self.hass,
                partial(self._async_schedule_fired, circuit_id, planned),
                planned,
            )

    @callback
    def _async_schedule_fired(
        self, circuit_id: str, planned: datetime, _now: datetime
    ) -> None:
        self._schedules.pop(circuit_id, None)
        circuit = self.circuits[circuit_id]
        late = (dt_util.utcnow() - planned).total_seconds()
        if late > MISSED_START_GRACE:
            circuit.async_record_drop("Termin verpasst, kein Nachholen", planned)
        else:
            self.async_request_start(circuit_id, Trigger.AUTO, planned)
        self._schedule(circuit_id)
        self.async_refresh()

    # --- Warteschlange ---

    def is_queued(self, circuit_id: str) -> bool:
        """Ob der Kreis auf seinen Start wartet."""
        return self._queued(circuit_id) is not None

    @property
    def waiting(self) -> list[str]:
        """Namen der wartenden Kreise in der Reihenfolge der Abarbeitung."""
        return [
            self.config.circuits[request.circuit_id].name for request in self._ordered()
        ]

    @property
    def active(self) -> list[str]:
        """Namen der laufenden Kreise."""
        return [c.config.name for c in self.circuits.values() if c.is_active]

    @callback
    def async_request_start(
        self, circuit_id: str, trigger: Trigger, planned: datetime | None = None
    ) -> None:
        """Start anfordern. Ein manueller Start meldet Hindernisse als Fehler."""
        circuit = self.circuits[circuit_id]
        if self._closing:
            return
        if circuit.is_active:
            LOGGER.info("%s läuft bereits, Start ignoriert", circuit.config.name)
            return
        blockers = self.release.blockers(circuit, trigger)
        if blockers:
            if trigger is Trigger.AUTO:
                circuit.async_record_skip(blockers, planned)
                return
            reasons = "; ".join(check.text for check in blockers)
            raise ServiceValidationError(
                f"{circuit.config.name} kann nicht starten: {reasons}"
            )
        if queued := self._queued(circuit_id):
            # Ein manueller Start übergeht ab jetzt Wetter und Wochentag.
            if trigger is Trigger.MANUAL:
                queued.trigger = trigger
            return
        # Umpumpen und Auffrischen machen gleich Platz, darauf wird immer gewartet.
        if not self.config.general.queue and not self._slot_free(circuit):
            reason = "Ein anderer Kreis läuft und die Warteschlange ist ausgeschaltet"
            if trigger is Trigger.AUTO:
                circuit.async_record_drop(reason, planned)
                return
            raise ServiceValidationError(f"{circuit.config.name}: {reason}")
        self._queue.append(StartRequest(circuit_id, trigger, time.monotonic(), planned))
        self._process_queue()
        self.async_refresh()

    @callback
    def async_request_stop(self, circuit_id: str) -> None:
        """Kreis stoppen oder aus der Warteschlange nehmen."""
        if request := self._queued(circuit_id):
            self._queue.remove(request)
        self.circuits[circuit_id].async_request_stop(StopReason.USER)
        self.async_refresh()

    @callback
    def async_stop_all(self) -> None:
        """Zentraler Stopp."""
        self._full_retries.clear()
        self._stop_all(StopReason.STOP_ALL)

    def _stop_all(self, reason: StopReason) -> None:
        self._queue.clear()
        for controller in self.controllers:
            # Die Freigabe betrifft nur die Bewässerung, der zentrale Stopp alles.
            if reason is StopReason.STOP_ALL or controller.key in self.circuits:
                controller.async_request_stop(reason)
        self.async_refresh()

    @callback
    def async_run_finished(self) -> None:
        """Nach dem Ende eines Vorgangs den nächsten Kreis starten."""
        self._process_queue()
        self.async_refresh()

    def _queued(self, circuit_id: str) -> StartRequest | None:
        return next((r for r in self._queue if r.circuit_id == circuit_id), None)

    def _ordered(self) -> list[StartRequest]:
        """Höhere Priorität zuerst, sonst in der Reihenfolge der Anforderung."""
        return sorted(
            self._queue,
            key=lambda r: (-self.config.circuits[r.circuit_id].priority, r.requested),
        )

    def _slot_free(self, circuit: CircuitController) -> bool:
        """Ob der Kreis neben den laufenden Kreisen starten darf."""
        active = [c for c in self.circuits.values() if c.is_active and c is not circuit]
        if not active:
            return True
        if not self.config.general.parallel:
            return False
        # Gemeinsamer Zähler, gemeinsame Pumpe oder gemeinsames Ventil:
        # nur nacheinander, sonst ist die Messung nicht eindeutig.
        return all(
            circuit.config.entities.isdisjoint(other.config.entities) for other in active
        )

    def _devices_free(self, circuit: CircuitController) -> bool:
        """Geräte für die Bewässerung freimachen.

        Benutzt ein Umpumpvorgang dieselben Geräte, wird er beendet: Die Bewässerung
        hat Vorrang. Der Kreis startet, sobald alles geschlossen ist.
        """
        needed = circuit.config.entities
        free = needed.isdisjoint(self.refresh.busy)
        for transfer in self.transfers.values():
            if transfer.is_active and not needed.isdisjoint(transfer.config.entities):
                transfer.async_request_stop(StopReason.IRRIGATION)
                free = False
        return free

    @callback
    def _process_queue(self) -> None:
        if self._closing:
            return
        self._drop_expired()
        for request in self._ordered():
            circuit = self.circuits[request.circuit_id]
            if self._slot_free(circuit) and self._devices_free(circuit):
                self._queue.remove(request)
                # Der Kreis prüft die Freigabe unmittelbar vor dem Start erneut.
                circuit.async_begin(request.trigger, request.planned)
            elif not self.config.general.parallel:
                break

    def _drop_expired(self) -> None:
        limit = self.config.general.queue_max_wait * 60
        now = time.monotonic()
        expired = [item for item in self._queue if now - item.requested > limit]
        for request in expired:
            self._queue.remove(request)
            self.circuits[request.circuit_id].async_record_drop(
                "Maximale Wartezeit in der Warteschlange überschritten",
                request.planned,
            )
        if expired:
            self.async_refresh()

    # --- Umpumpen und volle Fässer ---

    def devices_in_use(self) -> set[str]:
        """Pumpen und Ventile laufender Vorgänge."""
        return {
            entity_id
            for controller in self.controllers
            for entity_id in controller.devices
        }

    def device_user(self, transfer: TransferController) -> str | None:
        """Laufender oder wartender Kreis, der dieselben Geräte braucht."""
        for circuit in self.circuits.values():
            needed = circuit.is_active or self.is_queued(circuit.key)
            shared = not circuit.config.entities.isdisjoint(transfer.config.entities)
            if needed and shared:
                return circuit.config.name
        return None

    @callback
    def async_start_transfer(self, key: str, trigger: Trigger) -> None:
        """Umpumpen starten. Von Hand werden Hindernisse als Fehler gemeldet."""
        transfer = self.transfers[key]
        if self._closing or (transfer.is_active and not transfer.is_stopping):
            return
        if transfer.is_stopping:
            raise ServiceValidationError(f"{transfer.config.name} wird noch beendet.")
        self.tanks.evaluate()
        if blockers := transfer.blockers(trigger):
            if trigger is Trigger.AUTO:
                transfer.async_record_skip(blockers, None)
                return
            reasons = "; ".join(check.text for check in blockers)
            raise ServiceValidationError(
                f"{transfer.config.name} kann nicht starten: {reasons}"
            )
        transfer.async_begin(trigger, None)
        self.async_refresh()

    @callback
    def async_stop_transfer(self, key: str) -> None:
        """Umpumpen von Hand beenden."""
        self.transfers[key].async_request_stop(StopReason.USER)
        self._full_retries.pop(self.transfers[key].config.source, None)
        self.async_refresh()

    def _check_full(self) -> None:
        """Vollmeldung nach der Wartezeit übernehmen."""
        for tank_id, tank in self.tanks.tanks.items():
            reported = tank.full_reported
            if reported and tank.data.full is None:
                # Beim allerersten Laden schon voll: kein Ereignis, nichts starten.
                tank.data.full = True
                tank.evaluate()
            elif reported and not tank.data.full and tank_id not in self._full_timers:
                self._full_timers[tank_id] = async_call_later(
                    self.hass,
                    tank.config.full_delay,
                    partial(self._async_full_confirmed, tank_id),
                )
            elif not reported:
                if unsub := self._full_timers.pop(tank_id, None):
                    unsub()
                if reported is False:
                    self._full_retries.pop(tank_id, None)
                if reported is False and tank.data.full is not False:
                    tank.data.full = False
                    self.store.async_schedule_save()

    @callback
    def _async_full_confirmed(self, tank_id: str, _now: datetime) -> None:
        self._full_timers.pop(tank_id, None)
        if any(transfer.recovering for transfer in self.transfers.values()):
            # Während der Startprüfung könnte kein Umpumpen starten: später erneut.
            self._check_full()
            return
        tank = self.tanks.tanks[tank_id]
        tank.data.full = True
        self.store.async_schedule_save()
        self.async_refresh()
        self._handle_full(tank_id, tank)

    def _handle_full(self, tank_id: str, tank: Tank) -> None:
        """Zulauf beenden, melden und auf Wunsch weiterpumpen."""
        name = tank.config.name
        LOGGER.info("%s ist voll", name)
        for transfer in self.transfers.values():
            if transfer.config.target == tank_id:
                transfer.async_request_stop(StopReason.TARGET_FULL)
        lines = [] if tank.content is None else [f"Inhalt: {liters(tank.content, 0)}"]
        self.notifier.send((NotifyEvent.TANK_FULL,), f"{name} ist voll", lines)
        self._full_retries[tank_id] = (FULL_RETRY_LIMIT, 0.0)
        for key in self._emptying(tank_id):
            self.async_start_transfer(key, Trigger.AUTO)
        if tank.config.full_switch_off:
            self.hass.async_create_background_task(
                self._async_switch_off_inflow(tank),
                f"gartenbewaesserung {tank_id} voll",
            )

    def _emptying(self, tank_id: str) -> list[str]:
        """Umpumpvorgänge, die ein volles Fass jetzt selbst starten soll."""
        if self.config.tap_water:
            return []
        running = [item.config for item in self.transfers.values() if item.is_active]
        return [
            key
            for key, transfer in self.transfers.items()
            if transfer.config.source == tank_id
            and transfer.config.auto_start
            and transfer.config.pump
            and not transfer.is_active
            and not any(transfer.config.conflicts(other) for other in running)
        ]

    def _retry_full(self) -> None:
        """Ein Fass, das voll geblieben ist, erneut leer pumpen.

        Bei Starkregen läuft Wasser nach, oder der erste Versuch war gesperrt. Von Hand
        beendetes Umpumpen beginnt erst wieder, wenn das Fass neu voll wird.
        """
        now = time.monotonic()
        for tank_id, (left, earliest) in list(self._full_retries.items()):
            tank = self.tanks.tanks[tank_id]
            sources = [t for t in self.transfers.values() if t.config.source == tank_id]
            if any(transfer.is_active for transfer in sources):
                self._full_retries[tank_id] = (left, now + FULL_RETRY_PAUSE)
                continue
            if left <= 0 or now < earliest or not tank.full_reported:
                continue
            for key in self._emptying(tank_id):
                if not self.transfers[key].blockers(Trigger.AUTO):
                    LOGGER.info("%s ist noch voll, neuer Versuch", tank.config.name)
                    self._full_retries[tank_id] = (left - 1, now + FULL_RETRY_PAUSE)
                    self.async_start_transfer(key, Trigger.AUTO)

    async def _async_switch_off_inflow(self, tank: Tank) -> None:
        """Eingestellte Geräte der Reihe nach ausschalten.

        Geräte laufender Vorgänge bleiben unberührt: Eine Bewässerung läuft weiter,
        und das Umpumpen beendet sich selbst in der richtigen Reihenfolge.
        """
        timeout = self.config.general.confirm_timeout
        failed: list[str] = []
        for entity_id in tank.config.full_switch_off:
            if entity_id in self.devices_in_use():
                continue
            result = await async_switch(self.hass, entity_id, False, timeout)
            if not result.ok:
                failed.append(entity_id)
        if failed:
            names = ", ".join(failed)
            LOGGER.error("%s ist voll, nicht ausgeschaltet: %s", tank.config.name, names)
            self.notifier.send(
                (NotifyEvent.SWITCH_ERROR,),
                f"{tank.config.name} ist voll",
                [f"Ausschalten nicht bestätigt: {names}"],
            )

    @callback
    def async_set_level(self, tank_id: str, liters_: float) -> None:
        """Berechneten Inhalt von Hand setzen."""
        self.tanks.tanks[tank_id].set_level(liters_)
        self.store.async_schedule_save()
        self.async_refresh()

    # --- Tageszähler ---

    def _note_meter(self, entity_id: str) -> None:
        """Festhalten, seit welchem Tag ein Tageszähler seinen Stand zeigt."""
        value = state_number(self.hass.states.get(entity_id))
        known = self.store.meters.get(entity_id)
        if value is None or (known is not None and known.value == value):
            return
        today = dt_util.now().date().isoformat()
        self.store.meters[entity_id] = MeterReading(value, today)
        self.store.async_schedule_save()

    def meter_outdated(self, entity_id: str | None) -> bool:
        """Ob ein Tageszähler noch den Stand eines früheren Tages zeigt."""
        known = self.store.meters.get(entity_id or "")
        return known is not None and known.day < dt_util.now().date().isoformat()

    # --- Ereignisse ---

    @callback
    def _async_state_changed(self, event: Event[EventStateChangedData]) -> None:
        entity_id = event.data["entity_id"]
        for controller in self.controllers:
            if entity_id in controller.config.switches:
                controller.async_device_changed(entity_id)
            if entity_id == controller.config.meter_entity:
                controller.async_meter_changed()
        if entity_id in self._daily_meters:
            self._note_meter(entity_id)
        if entity_id in self._watched:
            # Eine Etappe schaltet die Pumpe zweimal, die Mengen folgen im eigenen Takt.
            self.async_refresh(amounts=entity_id not in self.waterway.devices)

    @callback
    def _async_midnight(self, _now: datetime) -> None:
        for controller in self.controllers:
            controller.data.totals.roll(dt_util.now().date())
        self.store.async_schedule_save()
        self.async_refresh()

    @callback
    def _async_sun_time(self, _now: datetime) -> None:
        """Sonnenstunden für den Rest des Tages festhalten."""
        self.async_refresh()

    @callback
    def _async_housekeeping(self, _now: datetime) -> None:
        for controller in self.controllers:
            controller.async_auto_reset()
        if self._queue:
            self._process_queue()
        self._retry_full()
        self._lock_pumps()
        implausible = {t: tank.implausible for t, tank in self.tanks.tanks.items()}
        if implausible != self._level_alerts:
            self.async_refresh()

    @callback
    def _async_core_config_changed(self, _event: Event) -> None:
        """Zeitzone geändert."""
        self._reschedule()
        self.async_refresh()

    def _send_tank_alerts(self) -> None:
        """Nur den Wechsel in einen schlechten Zustand melden."""
        for tank_id, tank in self.tanks.tanks.items():
            if tank.low is not None:
                self._send_low_level(tank_id, tank)
            implausible = tank.implausible
            if implausible and not self._level_alerts.get(tank_id):
                LOGGER.warning("%s: %s", tank.config.name, "; ".join(tank.status.issues))
                self.notifier.send(
                    (NotifyEvent.IMPLAUSIBLE,),
                    f"Füllstand unplausibel: {tank.config.name}",
                    tank.status.issues,
                )
            self._level_alerts[tank_id] = implausible

    def _send_low_level(self, tank_id: str, tank: Tank) -> None:
        """Niedrigen Füllstand einmal melden, erst nach deutlichem Anstieg erneut."""
        assert tank.content is not None
        config = tank.config
        if tank.low:
            # Beim ersten Wert nach dem Laden nur merken, sonst käme die Meldung
            # nach jedem Neustart wieder.
            if self._low_alerts.get(tank_id) is False:
                text = f"Noch {liters(tank.content, 0)} im Fass."
                self.notifier.send(
                    (NotifyEvent.LOW_LEVEL,),
                    f"Füllstand niedrig: {config.name}",
                    [text, *self._refill_hint(tank_id)],
                )
            self._low_alerts[tank_id] = True
        elif (
            tank_id not in self._low_alerts
            or tank.content >= config.warn_level + 0.02 * config.capacity
        ):
            self._low_alerts[tank_id] = False

    def _refill_hint(self, tank_id: str) -> list[str]:
        if self.config.tap_water:
            return []
        return [
            f"Auffüllen: Umpumpen „{transfer.config.name}“ einschalten."
            for transfer in self.transfers.values()
            if transfer.config.target == tank_id and transfer.config.pump
        ]

    # --- Zusammenfassungen für Entitäten ---

    @property
    def released(self) -> bool:
        """Ob alle zentralen Kriterien erfüllt sind."""
        return all(check.ok for check in self.central_checks.values())

    @property
    def weather_released(self) -> bool:
        """Ob alle aktivierten Wetterkriterien erfüllt sind."""
        return all(
            check.ok
            for key, check in self.central_checks.items()
            if key in WEATHER_CHECKS
        )

    def total(self, period: str) -> float:
        """Verbrauch aller Kreise in einem Zeitraum."""
        return sum(getattr(c.data.totals, period) for c in self.circuits.values())
