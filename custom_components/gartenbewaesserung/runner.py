"""Zustandsmaschine für Pumpe und Ventile, gemeinsam für Kreise und Umpumpen.

Jeder Vorgang läuft in genau einer Aufgabe. Alle Gründe für ein Ende (Zeitablauf,
Stopp, Störung, Entladen) erfüllen dieselbe Future „_stop“. Danach läuft immer
dieselbe Ausschaltreihenfolge ab: Pumpe aus, Verzögerung, Ventile aus.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import time
from typing import TYPE_CHECKING

from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF
from homeassistant.core import CALLBACK_TYPE, CoreState, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .adjustment import Plan, pauses_after
from .const import (
    CHECKPOINT_INTERVAL,
    LOGGER,
    LONG_RUN,
    MAX_RUNTIME_GRACE,
    NO_FLOW_THRESHOLD,
    OFF_ATTEMPTS,
    OFF_RETRY_INTERVAL,
    RELOAD_GRACE,
    RESULT_DISPLAY_TIME,
    STAGE_MIN_REST,
    STAGE_SECONDS,
    STARTUP_GRACE,
    STOP_REASON_TEXTS,
    TICK_INTERVAL,
    UPDATE_INTERVAL,
    UPDATE_INTERVAL_AMOUNTS,
    UPDATE_INTERVAL_LONG,
    CircuitState,
    FaultCode,
    MeterType,
    NotifyEvent,
    RunResult,
    StopReason,
    Trigger,
)
from .metering import ConsumptionMeter
from .models import RunConfig
from .release import Check
from .storage import ActiveRun, CircuitData, Fault, LastRun
from .switching import (
    Outcome,
    SwitchResult,
    async_switch,
    async_wait_for_state,
    is_reachable,
    switch_state,
)
from .texts import date_time, duration, liters, number

if TYPE_CHECKING:
    from .manager import IrrigationManager

type Persists = Callable[..., bool]

FAULT_EVENTS = {
    FaultCode.NO_FLOW: NotifyEvent.NO_FLOW,
    FaultCode.FLOW_HIGH: NotifyEvent.HIGH_CONSUMPTION,
    FaultCode.MAX_VOLUME: NotifyEvent.HIGH_CONSUMPTION,
    FaultCode.DEVICE_UNREACHABLE: NotifyEvent.SWITCH_ERROR,
    FaultCode.SWITCH_ON_FAILED: NotifyEvent.SWITCH_ERROR,
    FaultCode.SWITCH_OFF_FAILED: NotifyEvent.SWITCH_ERROR,
    FaultCode.VALVE_CLOSED: NotifyEvent.SWITCH_ERROR,
}


@dataclass(frozen=True, slots=True)
class StopInfo:
    """Warum ein Vorgang endet."""

    reason: StopReason
    fault: Fault | None = None


@dataclass(slots=True)
class Run:
    """Laufender Vorgang."""

    trigger: Trigger
    planned: datetime | None
    duration: float
    meter: ConsumptionMeter
    begun_at: datetime
    # Ohne Pumpe läuft der Vorgang mit Leitungsdruck nur über die Ventile.
    pump: str | None
    touched: bool = False
    # Pause zwischen den Etappen in Sekunden, 0 heißt durchgehend.
    soak: float = 0.0
    notes: tuple[str, ...] = ()
    # Erster Start der Pumpe.
    started: float | None = None
    started_at: datetime | None = None
    # Laufende Etappe, dazu die Laufzeit aller Etappen davor.
    on_since: float | None = None
    on_since_at: datetime | None = None
    pumped: float = 0.0
    stage_begin: float = 0.0
    # Laufende Pause, dazu die Dauer aller Pausen davor.
    pause_since: float | None = None
    paused: float = 0.0
    since: dict[str, float] = field(default_factory=dict)

    def pump_on(self) -> None:
        """Die Pumpe läuft ab jetzt."""
        now = time.monotonic()
        if self.pause_since is not None:
            self.paused += now - self.pause_since
            self.pause_since = None
        self.on_since = now
        self.on_since_at = dt_util.utcnow()
        self.stage_begin = self.pumped
        if self.started is None:
            self.started, self.started_at = self.on_since, self.on_since_at

    def pump_off(self) -> None:
        """Die Pumpe steht ab jetzt, für eine Pause oder am Ende."""
        if self.on_since is None:
            return
        self.pumped = self.elapsed
        self.stage_begin = self.pumped
        self.on_since = self.on_since_at = None
        self.pause_since = time.monotonic()

    @property
    def elapsed(self) -> float:
        """Laufzeit der Pumpe in Sekunden, ohne Pausen.

        Die Systemzeit zählt mit, weil die monotone Uhr stehen bleibt, solange die
        virtuelle Maschine angehalten ist, die Pumpe aber weiterläuft.
        """
        if self.on_since is None or self.on_since_at is None:
            return self.pumped
        wall = (dt_util.utcnow() - self.on_since_at).total_seconds()
        return self.pumped + max(time.monotonic() - self.on_since, wall)

    @property
    def water_left(self) -> float:
        """Verbleibende Laufzeit der Pumpe in Sekunden."""
        return max(0.0, self.duration - self.elapsed)

    @property
    def stage_left(self) -> float:
        """Rest der laufenden Etappe. In einer Pause zählt schon die nächste."""
        return max(0.0, STAGE_SECONDS - (self.elapsed - self.stage_begin))

    @property
    def soak_due(self) -> bool:
        """Ob jetzt eine Pause folgt."""
        return bool(
            self.soak and self.stage_left <= 0 and self.water_left > STAGE_MIN_REST
        )

    @property
    def pause_left(self) -> float:
        """Rest der laufenden Pause."""
        if self.pause_since is None:
            return 0.0
        return max(0.0, self.soak - (time.monotonic() - self.pause_since))

    @property
    def pauses_ahead(self) -> float:
        """Dauer aller Pausen, die noch nicht begonnen haben."""
        if not self.soak:
            return 0.0
        return pauses_after(self.water_left, self.stage_left) * self.soak

    @property
    def remaining(self) -> float:
        """Restzeit in Sekunden, einschließlich der Pausen."""
        return self.water_left + self.pause_left + self.pauses_ahead

    @property
    def expected_end(self) -> datetime | None:
        """Voraussichtliches Ende, einschließlich der Pausen."""
        if self.started_at is None:
            return None
        current = 0.0 if self.pause_since is None else self.soak
        seconds = self.duration + self.paused + current + self.pauses_ahead
        return self.started_at + timedelta(seconds=seconds)


class PumpController:
    """Steuert eine Pumpe mit ihren Ventilen."""

    model = ""
    # Gründe, nach denen ein Vorgang als planmäßig beendet gilt.
    completed_reasons: frozenset[StopReason] = frozenset({StopReason.COMPLETED})
    completed_event = NotifyEvent.COMPLETED
    amount_label = "Wasserverbrauch"
    tank_suffix = " verbleibend"

    def __init__(
        self,
        hass: HomeAssistant,
        manager: IrrigationManager,
        key: str,
        data: CircuitData,
    ) -> None:
        """Steuerung anlegen."""
        self._hass = hass
        self._manager = manager
        self.key = key
        self.data = data
        self.recovering = False
        self.pending_off: set[str] = set()
        self._phase = CircuitState.CHECKING
        self._run: Run | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop: asyncio.Future[StopInfo] = hass.loop.create_future()
        self._inflight: asyncio.Task[list[SwitchResult]] | None = None
        self._result_state: CircuitState | None = None
        self._unsub_result: CALLBACK_TYPE | None = None
        self._unsub_max_runtime: CALLBACK_TYPE | None = None
        self._unsub_retry: CALLBACK_TYPE | None = None
        self._recover_task: asyncio.Task[None] | None = None
        self._retry_running = False
        self._closing = False
        self._last_update = 0.0
        self._last_amounts = 0.0
        self._last_checkpoint = 0.0

    # --- Eigenschaften für Entitäten ---

    @property
    def config(self) -> RunConfig:
        """Aktuelle Einstellungen."""
        raise NotImplementedError

    @property
    def label(self) -> str:
        """Bezeichnung des Vorgangs in Meldungen."""
        raise NotImplementedError

    def blockers(self, trigger: Trigger) -> list[Check]:
        """Alle Kriterien, die einen Start verhindern."""
        raise NotImplementedError

    def _idle_state(self) -> CircuitState:
        """Zustand, solange nichts läuft und keine Störung besteht."""
        raise NotImplementedError

    def _new_meter(self) -> ConsumptionMeter:
        """Messung für den nächsten Vorgang."""
        return ConsumptionMeter(self._hass, self.config)

    def _plan(self, trigger: Trigger) -> Plan:
        """Laufzeit des nächsten Vorgangs."""
        return Plan(min(self.config.duration, self.config.max_runtime) * 60)

    def _book(self, liters: float) -> None:
        """Gepumpte Menge auf die Fässer buchen."""
        raise NotImplementedError

    def _check_more(self, persists: Persists) -> None:
        """Zusätzliche Überwachung während des Betriebs."""

    @property
    def is_active(self) -> bool:
        """Ob ein Vorgang läuft, vom Prüfen bis zum Schließen der Ventile."""
        return self._run is not None

    @property
    def uses_devices(self) -> bool:
        """Ob der Vorgang Pumpe und Ventile schon geschaltet hat."""
        return self._run is not None and self._run.touched

    @property
    def devices(self) -> tuple[str, ...]:
        """Geräte, die der laufende Vorgang schaltet, die Pumpe zuerst."""
        if self._run is None:
            return ()
        return ((self._run.pump,) if self._run.pump else ()) + self.config.valves

    @property
    def uses_tap_water(self) -> bool:
        """Ob der laufende Vorgang Leitungswasser nutzt."""
        return self._run is not None and self._run.pump is None

    @property
    def trigger(self) -> Trigger | None:
        """Auslöser des laufenden Vorgangs."""
        return self._run.trigger if self._run else None

    @property
    def is_stopping(self) -> bool:
        """Ob ein laufender Vorgang schon beendet wird."""
        return self._run is not None and self._stop.done()

    @property
    def is_settling(self) -> bool:
        """Ob alles aus ist und nur noch der letzte Zählerstand fehlt."""
        return self._run is not None and self._phase is CircuitState.READING_METER

    @property
    def is_running(self) -> bool:
        """Ob der Vorgang planmäßig läuft, auch in einer Pause zwischen Etappen."""
        return self._run is not None and self._phase in (
            CircuitState.RUNNING,
            CircuitState.SOAKING,
        )

    @property
    def is_soaking(self) -> bool:
        """Ob die Pumpe zwischen zwei Etappen steht."""
        return self._run is not None and self._phase is CircuitState.SOAKING

    @property
    def state(self) -> CircuitState:
        """Zustand für die Anzeige."""
        if self.is_active:
            return self._phase
        if self._result_state is not None:
            return self._result_state
        if self.data.faults:
            return CircuitState.FAULT
        return self._idle_state()

    @property
    def remaining(self) -> float:
        """Restzeit in Sekunden."""
        return self._run.remaining if self._run and self.is_running else 0.0

    @property
    def progress(self) -> float:
        """Fortschritt in Prozent."""
        if self._run is None or self._run.started is None or not self._run.duration:
            return 0.0
        return min(100.0, self._run.elapsed / self._run.duration * 100)

    @property
    def expected_end(self) -> datetime | None:
        """Voraussichtliches Ende."""
        return self._run.expected_end if self._run and self.is_running else None

    @property
    def current_liters(self) -> float | None:
        """Verbrauch des laufenden Vorgangs."""
        if self._run is None:
            return 0.0 if self.has_meter else None
        return self._run.meter.liters if self.has_meter else None

    @property
    def current_flow(self) -> float | None:
        """Aktueller Durchfluss in l/min."""
        if not self.has_meter:
            return None
        if self._run is None or not self.is_running or self.is_soaking:
            return 0.0
        return self._run.meter.flow(time.monotonic())

    @property
    def average_flow(self) -> float | None:
        """Mittlerer Durchfluss des laufenden, sonst des letzten Vorgangs."""
        run = self._run
        if run is not None and run.started is not None and self.has_meter:
            return run.meter.liters / run.elapsed * 60 if run.elapsed > 0 else None
        return self.data.last_run.flow if self.data.last_run else None

    @property
    def last_start(self) -> datetime | None:
        """Letzter Start."""
        if self._run is not None and self._run.started_at is not None:
            return self._run.started_at
        return self.data.last_run.start if self.data.last_run else None

    @property
    def last_start_text(self) -> str:
        """Letzter Start wie „So 27.12.2026, 05:15 Uhr · 6 Minuten“."""
        start = self.last_start
        if start is None:
            return "Noch keine"
        if self._run is not None and self._run.started_at is not None:
            return f"{date_time(start)} · läuft"
        run = self.data.last_run
        assert run is not None
        parts = [date_time(start), duration(run.runtime)]
        if run.result is not RunResult.COMPLETED:
            parts.append("Störung" if run.result is RunResult.FAULT else "abgebrochen")
        return " · ".join(parts)

    @property
    def has_meter(self) -> bool:
        """Ob die Wassermenge gemessen oder geschätzt wird."""
        return self.config.meter_type is not MeterType.NONE

    # --- Bedienung ---

    @callback
    def async_begin(self, trigger: Trigger, planned: datetime | None) -> None:
        """Vorgang starten. Je Kreis ist höchstens einer möglich."""
        if self._run is not None:
            return
        config = self.config
        self._clear_result()
        self._stop = self._hass.loop.create_future()
        self._inflight = None
        plan = self._plan(trigger)
        self._run = Run(
            trigger=trigger,
            planned=planned,
            duration=plan.water,
            meter=self._new_meter(),
            begun_at=dt_util.utcnow(),
            pump=None if self._manager.config.tap_water else config.pump,
            soak=plan.soak,
            notes=plan.notes,
        )
        self._phase = CircuitState.CHECKING
        self._task = self._hass.async_create_background_task(
            self._async_run(self._run), f"gartenbewaesserung {self.key}"
        )

    @callback
    def async_request_stop(self, reason: StopReason, fault: Fault | None = None) -> None:
        """Kontrolliertes Ende anfordern. Nur die erste Anforderung zählt."""
        if self._run is not None and not self._stop.done():
            LOGGER.debug("%s: Stopp angefordert (%s)", self.config.name, reason)
            self._stop.set_result(StopInfo(reason, fault))

    async def async_acknowledge(self) -> None:
        """Störung quittieren. Vorher muss das Ausschalten bestätigt sein."""
        if self.pending_off:
            await self._async_retry_off()
        if self.pending_off:
            raise HomeAssistantError(
                f"{self.config.name}: Störung kann nicht quittiert werden. "
                f"Ausschalten nicht bestätigt: {', '.join(sorted(self.pending_off))}"
            )
        if self.data.faults:
            self.data.faults.clear()
            self._clear_result()
            await self._manager.store.async_save()
        self._manager.async_refresh()

    @callback
    def async_auto_reset(self) -> None:
        """Störung nach der eingestellten Zeit zurücksetzen."""
        minutes = self.config.fault_auto_reset
        if minutes is None or not self.data.faults or self.pending_off:
            return
        newest = max(fault.time for fault in self.data.faults)
        if dt_util.utcnow() - newest >= timedelta(minutes=minutes):
            LOGGER.info("%s: Störung automatisch zurückgesetzt", self.config.name)
            self.data.faults.clear()
            self._manager.store.async_schedule_save()
            self._manager.async_refresh()

    def async_record_skip(self, checks: list[Check], planned: datetime | None) -> None:
        """Ausgelassenen Start festhalten und melden."""
        raise NotImplementedError

    def _skip(
        self,
        reasons: list[str],
        planned: datetime | None,
        events: tuple[NotifyEvent, ...],
    ) -> None:
        LOGGER.info("%s: Start ausgelassen: %s", self.config.name, "; ".join(reasons))
        self.data.last_skip = {
            "zeitpunkt": dt_util.now().isoformat(),
            "geplant": dt_util.as_local(planned).isoformat() if planned else None,
            "gruende": reasons,
        }
        self._manager.store.async_schedule_save()
        self._manager.notifier.send(
            events, f"{self.label} ausgelassen", [*reasons, *self._extra_lines()]
        )

    def _extra_lines(self) -> list[str]:
        """Zusätzliche Zeilen am Ende einer Meldung."""
        return []

    # --- Ablauf ---

    async def _async_run(self, run: Run) -> None:
        """Ein vollständiger Vorgang."""
        failed: list[SwitchResult] = []
        try:
            blockers = self.blockers(run.trigger)
            if blockers:
                self._run = None
                self.async_record_skip(blockers, run.planned)
                self._manager.async_run_finished()
                return
            try:
                await self._async_switch_on_sequence(run)
            except Exception as err:
                LOGGER.exception("%s: Fehler in der Ablaufsteuerung", self.config.name)
                self.async_request_stop(
                    StopReason.FAULT, self._fault(FaultCode.INTERNAL, str(err))
                )
            if not self._stop.done():
                self.async_request_stop(StopReason.COMPLETED)
            info = self._stop.result()
            if run.touched:
                failed = await self._async_switch_off_sequence(run, info)
        except asyncio.CancelledError:
            if run.touched:
                await self._async_emergency_off(run)
            raise
        except Exception as err:
            LOGGER.exception("%s: Fehler beim Beenden des Vorgangs", self.config.name)
            info = StopInfo(StopReason.FAULT, self._fault(FaultCode.INTERNAL, str(err)))
            if run.touched:
                await self._async_emergency_off(run)
                failed = [
                    SwitchResult(entity_id, Outcome.NOT_CONFIRMED)
                    for entity_id in self.devices
                ]
        await self._async_finish(run, info, failed)

    async def _async_switch_on_sequence(self, run: Run) -> None:
        """Ventile öffnen, warten, Pumpe einschalten, überwachen."""
        config = self.config
        if self._stop.done():
            return

        self.data.active_run = ActiveRun(
            run.trigger, run.begun_at, run.begun_at, 0.0, 0.0 if self.has_meter else None
        )
        await self._manager.store.async_save()

        run.touched = True
        self._set_phase(CircuitState.OPENING_VALVES)
        if run.pump is None:
            # Mit Leitungsdruck fließt das Wasser schon beim Öffnen.
            self._start_meter(run)
        if not await self._async_switch_on(config.valves):
            return
        if run.pump is not None and not await self._async_start_pump(run, run.pump):
            return

        run.pump_on()
        assert run.started is not None
        run.meter.mark_running(run.started)
        self._last_checkpoint = run.started
        self._last_update = self._last_amounts = 0.0
        self._arm_max_runtime(run)
        self._set_phase(CircuitState.RUNNING)
        self._notify_started(run)

        while not self._stop.done():
            if run.water_left <= 0:
                return
            if run.pump is not None and run.soak_due:
                await self._async_soak(run, run.pump)
                continue
            waits = [TICK_INTERVAL, run.water_left]
            if run.soak and run.stage_left > 0:
                waits.append(run.stage_left)
            await self._async_pause(min(waits))
            self._async_tick(run)

    async def _async_soak(self, run: Run, pump: str) -> None:
        """Zwischen zwei Etappen nur die Pumpe anhalten, die Ventile bleiben offen."""
        self._account(run)
        self._cancel_max_runtime()
        run.pump_off()
        self._set_phase(CircuitState.SOAKING)
        result = await self._async_switch_off(pump, quick=False)
        self._account(run)
        run.meter.pause(time.monotonic())
        if not result.ok:
            self.async_request_stop(
                StopReason.FAULT, self._switch_fault([result], turn_on=False)
            )
            return
        while run.pause_left > 0:
            if not await self._async_pause(min(TICK_INTERVAL, run.pause_left)):
                return
            self._async_tick(run)
        if not self._valves_open() or not await self._async_switch_on((pump,)):
            return
        run.pump_on()
        run.meter.resume(time.monotonic())
        self._arm_max_runtime(run)
        self._set_phase(CircuitState.RUNNING)

    def _arm_max_runtime(self, run: Run) -> None:
        """Unabhängige Zeitgrenze, solange die Pumpe läuft."""
        self._unsub_max_runtime = async_call_later(
            self._hass,
            max(0.0, self.config.max_runtime * 60 - run.elapsed) + MAX_RUNTIME_GRACE,
            self._async_max_runtime_reached,
        )

    def _start_meter(self, run: Run) -> None:
        run.meter.start(
            time.monotonic(), self._manager.meter_outdated(self.config.meter_entity)
        )

    async def _async_start_pump(self, run: Run, pump: str) -> bool:
        """Pumpe nach der Verzögerung einschalten, wenn die Ventile noch offen sind."""
        if not await self._async_pause(self._manager.config.general.on_delay):
            return False
        if not self._valves_open():
            return False
        self._set_phase(CircuitState.STARTING_PUMP)
        self._start_meter(run)
        return await self._async_switch_on((pump,))

    def _valves_open(self) -> bool:
        """Unmittelbar vor der Pumpe: Inzwischen kann ein Ventil geschlossen haben."""
        for valve in self.config.valves:
            if switch_state(self._hass.states.get(valve)) is False:
                self.async_request_stop(
                    StopReason.FAULT, self._fault(FaultCode.VALVE_CLOSED, valve)
                )
        return not self._stop.done()

    async def _async_switch_off_sequence(
        self, run: Run, info: StopInfo
    ) -> list[SwitchResult]:
        """Pumpe aus, warten, Ventile zu. Läuft bei jedem Ende vollständig ab."""
        config = self.config
        general = self._manager.config.general
        quick = info.reason is StopReason.SHUTDOWN
        failed: list[SwitchResult] = []
        pump = run.pump

        self._cancel_max_runtime()
        self._account(run)
        run.pump_off()
        result: SwitchResult | None = None
        if pump is not None:
            self._set_phase(CircuitState.STOPPING_PUMP)
            result = await self._async_switch_off(pump, quick)
        if self._inflight is not None:
            # Ein beim Stopp noch laufender Einschaltbefehl kann nachträglich wirken.
            await asyncio.wait({self._inflight})
            if pump is not None and switch_state(self._hass.states.get(pump)):
                result = await self._async_switch_off(pump, quick)
            self._inflight = None
        self._account(run)
        run.meter.freeze_flow(time.monotonic())
        if result is not None:
            if not result.ok:
                failed.append(result)
            await asyncio.sleep(general.off_delay)

        self._set_phase(CircuitState.CLOSING_VALVES)
        results = await asyncio.gather(
            *(self._async_switch_off(valve, quick) for valve in config.valves)
        )
        failed.extend(result for result in results if not result.ok)

        leaving = info.reason in (StopReason.SHUTDOWN, StopReason.UNLOAD)
        if self.has_meter and run.started is not None and not leaving:
            # Zähler melden den letzten Stand oft mit Verzögerung.
            if not failed and config.meter_settle:
                self._set_phase(CircuitState.READING_METER)
            await asyncio.sleep(config.meter_settle)
            self._account(run)
        return failed

    async def _async_finish(
        self, run: Run, info: StopInfo, failed: list[SwitchResult]
    ) -> None:
        """Ergebnis speichern, melden und den Kreis freigeben."""
        self._cancel_max_runtime()
        faults = [info.fault] if info.fault else []
        if failed:
            self.pending_off.update(result.entity_id for result in failed)
            fault = self._switch_fault(failed, turn_on=False)
            if all(fault.text != known.text for known in faults):
                faults.append(fault)
            self._schedule_retry()
        for fault in faults:
            LOGGER.error("%s: %s", self.config.name, fault.text)
            self.data.faults.append(fault)

        if faults:
            result = RunResult.FAULT
        elif info.reason in self.completed_reasons:
            result = RunResult.COMPLETED
        else:
            result = RunResult.ABORTED
        now = dt_util.utcnow()
        reason = (
            "; ".join(fault.text for fault in faults)
            if faults
            else STOP_REASON_TEXTS[info.reason]
        )
        self.data.active_run = None
        if run.touched:
            self.data.last_run = LastRun(
                trigger=run.trigger,
                start=run.started_at or run.begun_at,
                end=now,
                runtime=round(run.elapsed, 1),
                liters=round(run.meter.liters, 2) if self.has_meter else None,
                result=result,
                reason=reason,
                incomplete=run.meter.incomplete,
            )
            if result is RunResult.COMPLETED:
                self.data.last_completed = now
        LOGGER.info(
            "%s: Vorgang beendet, Ergebnis %s, Laufzeit %s (%s)",
            self.config.name,
            result,
            duration(run.elapsed),
            reason,
        )

        self._run = None
        self._task = None
        if not self._closing:
            self._result_state = CircuitState(result.value)
            self._unsub_result = async_call_later(
                self._hass, RESULT_DISPLAY_TIME, self._async_result_expired
            )
        await self._manager.store.async_save()
        if run.touched:
            self._notify_finished(result, faults, reason)
        self._manager.async_run_finished()

    async def _async_switch_on(self, entities: Iterable[str]) -> bool:
        """Einschalten, aber bei einer Stoppanforderung sofort zurückkehren."""
        timeout = self._manager.config.general.confirm_timeout
        task = self._hass.async_create_background_task(
            _async_switch_all(self._hass, tuple(entities), timeout),
            f"gartenbewaesserung {self.key} einschalten",
        )
        self._inflight = task
        await asyncio.wait({task, self._stop}, return_when=asyncio.FIRST_COMPLETED)
        if self._stop.done():
            return False
        self._inflight = None
        failed = [result for result in task.result() if not result.ok]
        if failed:
            self.async_request_stop(
                StopReason.FAULT, self._switch_fault(failed, turn_on=True)
            )
            return False
        return True

    async def _async_switch_off(self, entity_id: str, quick: bool) -> SwitchResult:
        timeout = self._manager.config.general.confirm_timeout
        attempts = OFF_ATTEMPTS
        if quick:
            timeout, attempts = min(timeout, 5.0), 1
        result = SwitchResult(entity_id, Outcome.NOT_CONFIRMED)
        for _ in range(attempts):
            result = await async_switch(self._hass, entity_id, False, timeout)
            if result.ok or result.outcome is Outcome.UNREACHABLE:
                break
        return result

    async def _async_pause(self, seconds: float) -> bool:
        """Warten. Liefert False, wenn ein Stopp angefordert wurde."""
        await asyncio.wait({self._stop}, timeout=seconds)
        return not self._stop.done()

    async def _async_emergency_off(self, run: Run) -> None:
        """Letzter Versuch, wenn der geordnete Ablauf nicht mehr möglich ist."""
        LOGGER.error("%s: Ablauf gestört, stoppe das Wasser", self.config.name)
        # Ohne Pumpe hält nur ein geschlossenes Ventil das Wasser auf.
        for entity_id in (run.pump,) if run.pump else self.config.valves:
            await self._hass.services.async_call(
                entity_id.partition(".")[0],
                SERVICE_TURN_OFF,
                {ATTR_ENTITY_ID: entity_id},
                blocking=False,
            )

    # --- Überwachung ---

    @callback
    def _async_tick(self, run: Run) -> None:
        self._account(run)
        self._check_safety(run)
        now = time.monotonic()
        long = run.remaining > LONG_RUN
        if now - self._last_update >= (UPDATE_INTERVAL_LONG if long else UPDATE_INTERVAL):
            self._last_update = now
            pause = UPDATE_INTERVAL_LONG if long else UPDATE_INTERVAL_AMOUNTS
            amounts = now - self._last_amounts >= pause
            if amounts:
                self._last_amounts = now
            self._manager.async_update_run(self.key, amounts)
        if now - self._last_checkpoint >= CHECKPOINT_INTERVAL:
            self._last_checkpoint = now
            self.data.active_run = ActiveRun(
                run.trigger,
                run.started_at or run.begun_at,
                dt_util.utcnow(),
                round(run.elapsed, 1),
                round(run.meter.liters, 2) if self.has_meter else None,
            )
            self._manager.store.async_schedule_save()

    def _account(self, run: Run) -> None:
        """Verbrauch sofort dem laufenden Tag zurechnen."""
        if delta := run.meter.update(time.monotonic()):
            self.data.totals.add(delta, dt_util.now().date())
            if run.pump is not None:
                self._book(delta)

    @callback
    def async_meter_changed(self) -> None:
        """Neuer Messwert des Verbrauchssensors."""
        # Auch nach dem Ausschalten, bis der Nachlauf der Messung vorbei ist.
        if self._run is not None and self._run.started is not None:
            self._account(self._run)
            if self.is_running:
                self._check_safety(self._run)

    @callback
    def async_device_changed(self, entity_id: str) -> None:
        """Zustandswechsel einer Pumpe oder eines Ventils."""
        if self._run is not None:
            if self.is_running:
                self._check_safety(self._run)
            return
        if entity_id not in self.pending_off:
            return
        state = switch_state(self._hass.states.get(entity_id))
        if state is False:
            self.pending_off.discard(entity_id)
        elif state:
            self._start_retry()

    def _check_safety(self, run: Run) -> None:
        """Alle Sicherheitsgrenzen während der Bewässerung prüfen."""
        if self._stop.done() or run.started is None:
            return
        config = self.config
        now = time.monotonic()
        states = self._hass.states

        def persists(
            key: str, condition: bool, seconds: float, clock: float | None = None
        ) -> bool:
            if not condition:
                run.since.pop(key, None)
                return False
            at = now if clock is None else clock
            return at - run.since.setdefault(key, at) >= seconds

        def fault(code: FaultCode, detail: str = "") -> None:
            self.async_request_stop(StopReason.FAULT, self._fault(code, detail))

        off = run.pump and switch_state(states.get(run.pump)) is False
        if off and not self.is_soaking:
            self.async_request_stop(StopReason.PUMP_EXTERNAL_OFF)
        for valve in config.valves:
            if switch_state(states.get(valve)) is False:
                fault(FaultCode.VALVE_CLOSED, valve)
        lost = [e for e in self.devices if not is_reachable(self._hass, e)]
        if persists("devices", bool(lost), config.sensor_timeout):
            fault(FaultCode.DEVICE_UNREACHABLE, ", ".join(lost))

        if run.elapsed > config.max_runtime * 60 + MAX_RUNTIME_GRACE:
            fault(FaultCode.MAX_RUNTIME)
        self._check_more(persists)
        self._check_flow(run, now, persists, fault)

    def _check_flow(
        self,
        run: Run,
        now: float,
        persists: Persists,
        fault: Callable[[FaultCode, str], None],
    ) -> None:
        config = self.config
        meter = run.meter
        if not config.supervises_flow or run.started is None:
            return
        if config.max_volume is not None and meter.liters > config.max_volume:
            fault(
                FaultCode.MAX_VOLUME,
                f"{number(meter.liters)} l, erlaubt {number(config.max_volume)} l",
            )
        if persists("meter", not meter.available, config.sensor_timeout):
            fault(FaultCode.METER_UNAVAILABLE, config.meter_entity or "")
        if not meter.available or self.is_soaking:
            return
        if (
            config.no_flow_timeout is not None
            and meter.seconds_without_flow(now) >= config.no_flow_timeout
        ):
            fault(FaultCode.NO_FLOW, "")
        flow = meter.supervised_flow(now, run.started)
        if flow is None:
            return
        # Pausen zwischen Etappen zählen nicht zur Toleranzzeit.
        clock = run.elapsed
        high = config.flow_max is not None and flow > config.flow_max
        if persists("high", high, config.flow_tolerance, clock):
            fault(FaultCode.FLOW_HIGH, f"{number(flow)} l/min")
        # Ganz ohne Durchfluss entscheidet die eigene Prüfung mit ihrer Wartezeit.
        stalled = flow <= NO_FLOW_THRESHOLD and config.no_flow_timeout is not None
        low = config.flow_min is not None and flow < config.flow_min and not stalled
        if persists("low", low, config.flow_tolerance, clock):
            fault(FaultCode.FLOW_LOW, f"{number(flow)} l/min")

    def _cancel_max_runtime(self) -> None:
        if self._unsub_max_runtime is not None:
            self._unsub_max_runtime()
            self._unsub_max_runtime = None

    @callback
    def _async_max_runtime_reached(self, _now: datetime) -> None:
        self._unsub_max_runtime = None
        self.async_request_stop(StopReason.FAULT, self._fault(FaultCode.MAX_RUNTIME))

    # --- Sicherer Zustand ---

    @callback
    def async_start_recovery(self) -> None:
        """Nach dem Laden Pumpe und Ventile prüfen und ausschalten."""
        self._close_interrupted_run()
        if self.config.pump is None:
            return
        self.recovering = True
        self._recover_task = self._hass.async_create_background_task(
            self._async_recover(), f"gartenbewaesserung {self.key} Startprüfung"
        )

    def _close_interrupted_run(self) -> None:
        """Einen durch Neustart unterbrochenen Vorgang als abgebrochen eintragen."""
        run = self.data.active_run
        if run is None:
            return
        self.data.active_run = None
        reason = STOP_REASON_TEXTS[StopReason.INTERRUPTED]
        self.data.last_run = LastRun(
            trigger=run.trigger,
            start=run.start,
            end=run.saved,
            runtime=run.runtime,
            liters=run.liters,
            result=RunResult.ABORTED,
            reason=reason,
            incomplete=True,
        )
        self._manager.store.async_schedule_save()
        self._manager.notifier.send(
            (NotifyEvent.ABORTED,),
            f"{self.label} abgebrochen",
            [reason, "Der Vorgang wird nicht automatisch fortgesetzt."],
        )

    async def _async_recover(self) -> None:
        config = self.config
        assert config.pump is not None
        results = [await self._async_make_safe(config.pump)]
        await asyncio.sleep(self._manager.config.general.off_delay)
        results += await asyncio.gather(
            *(self._async_make_safe(valve) for valve in config.valves)
        )
        failed = [result for result in results if not result.ok]
        if self._manager.config.tap_water:
            # Eine abgezogene Pumpe stört hier nicht. Kommt sie zurück, greift die Sperre.
            failed = [
                result
                for result in failed
                if result.entity_id != config.pump
                or result.outcome is not Outcome.UNREACHABLE
            ]
        if failed:
            self.pending_off.update(result.entity_id for result in failed)
            fault = self._switch_fault(failed, turn_on=False)
            LOGGER.error("%s: Startprüfung: %s", config.name, fault.text)
            self.data.faults = [f for f in self.data.faults if f.text != fault.text]
            self.data.faults.append(fault)
            self._manager.store.async_schedule_save()
            self._schedule_retry()
            self._manager.notifier.send(
                (NotifyEvent.SWITCH_ERROR,),
                f"Störung {config.name}",
                [fault.text, "Bitte Pumpe und Ventile prüfen."],
            )
        self.recovering = False
        self._recover_task = None
        self._manager.async_refresh()

    async def _async_make_safe(self, entity_id: str) -> SwitchResult:
        """Auf die Entität warten und sie bei Bedarf ausschalten."""
        running = self._hass.state is CoreState.running
        grace = RELOAD_GRACE if running else STARTUP_GRACE
        # Sofort versuchen: Ein bereits erreichbares Gerät soll nicht weiterlaufen.
        deadline: float | None = None
        while not is_reachable(self._hass, entity_id):
            if self._hass.state is CoreState.running:
                # Die Frist zählt erst, wenn alle Integrationen geladen sind.
                deadline = deadline or time.monotonic() + grace
                if time.monotonic() >= deadline:
                    break
            if await async_wait_for_state(self._hass, entity_id, False, 1.0):
                return SwitchResult(entity_id, Outcome.OK)
        if switch_state(self._hass.states.get(entity_id)) is False:
            return SwitchResult(entity_id, Outcome.OK)
        LOGGER.warning(
            "%s: %s war nach dem Start eingeschaltet und wird ausgeschaltet",
            self.config.name,
            entity_id,
        )
        return await self._async_switch_off(entity_id, quick=False)

    def _schedule_retry(self) -> None:
        """Ausschalten wiederholen, bis es bestätigt ist."""
        if self._unsub_retry is None and self.pending_off and not self._closing:
            self._unsub_retry = async_call_later(
                self._hass, OFF_RETRY_INTERVAL, self._async_retry_timer
            )

    @callback
    def _async_retry_timer(self, _now: datetime) -> None:
        self._unsub_retry = None
        self._start_retry()

    def _start_retry(self) -> None:
        self._hass.async_create_background_task(
            self._async_retry_off(), f"gartenbewaesserung {self.key} aus"
        )

    async def _async_retry_off(self) -> None:
        if self._retry_running or self.is_active:
            return
        self._retry_running = True
        try:
            pump = self.config.pump
            for entity_id in sorted(self.pending_off, key=lambda item: item != pump):
                result = await self._async_switch_off(entity_id, quick=True)
                if result.ok:
                    LOGGER.info("%s: %s ist jetzt aus", self.config.name, entity_id)
                    self.pending_off.discard(entity_id)
        finally:
            self._retry_running = False
        self._schedule_retry()
        self._manager.async_refresh()

    async def async_shutdown(self, reason: StopReason) -> None:
        """Laufenden Vorgang kontrolliert beenden und Timer entfernen."""
        self._closing = True
        if self._recover_task is not None:
            self._recover_task.cancel()
            self.recovering = False
        if self._task is not None:
            self.async_request_stop(reason)
            await asyncio.wait({self._task})
        self._clear_result()
        if self._unsub_retry is not None:
            self._unsub_retry()
            self._unsub_retry = None

    # --- Hilfen ---

    def _set_phase(self, phase: CircuitState) -> None:
        self._phase = phase
        LOGGER.debug("%s: %s", self.config.name, phase)
        self._manager.async_update(self.key, "zentral", amounts=False)

    @callback
    def _async_result_expired(self, _now: datetime) -> None:
        self._unsub_result = None
        self._result_state = None
        self._manager.async_refresh()

    def _clear_result(self) -> None:
        self._result_state = None
        if self._unsub_result is not None:
            self._unsub_result()
            self._unsub_result = None

    @staticmethod
    def _fault(code: FaultCode, detail: str = "") -> Fault:
        return Fault(code, detail, dt_util.utcnow())

    def _switch_fault(self, failed: list[SwitchResult], turn_on: bool) -> Fault:
        unreachable = all(r.outcome is Outcome.UNREACHABLE for r in failed)
        if unreachable:
            code = FaultCode.DEVICE_UNREACHABLE
        elif turn_on:
            code = FaultCode.SWITCH_ON_FAILED
        else:
            code = FaultCode.SWITCH_OFF_FAILED
        detail = ", ".join(result.entity_id for result in failed)
        if not turn_on:
            detail += " (Schaltzustand unbekannt, bitte vor Ort prüfen)"
        return self._fault(code, detail)

    def _notify_started(self, run: Run) -> None:
        raise NotImplementedError

    def _notify_finished(
        self, result: RunResult, faults: list[Fault], reason: str
    ) -> None:
        run = self.data.last_run
        if run is None:
            return
        lines = [f"Grund: {reason}"] if result is not RunResult.COMPLETED else []
        lines.append(f"Laufzeit: {duration(run.runtime)}")
        if run.liters is not None:
            note = " (unvollständig gemessen)" if run.incomplete else ""
            lines.append(f"{self.amount_label}: {liters(run.liters)}{note}")
        lines.extend(
            f"{tank.config.name}: {liters(tank.content, 0)}{self.tank_suffix}"
            for tank in self._manager.tanks.tanks.values()
            if tank.content is not None
        )
        lines.extend(self._extra_lines())

        if result is RunResult.COMPLETED:
            events: tuple[NotifyEvent, ...] = (self.completed_event,)
            title = f"{self.label} abgeschlossen"
        elif result is RunResult.FAULT:
            specific = [FAULT_EVENTS[f.code] for f in faults if f.code in FAULT_EVENTS]
            events = (*specific, NotifyEvent.ABORTED)
            title = f"Störung {self.config.name}"
        else:
            events = (NotifyEvent.ABORTED,)
            title = f"{self.label} abgebrochen"
        self._manager.notifier.send(events, title, lines)


async def _async_switch_all(
    hass: HomeAssistant, entities: tuple[str, ...], timeout: float
) -> list[SwitchResult]:
    return list(
        await asyncio.gather(
            *(async_switch(hass, entity, True, timeout) for entity in entities)
        )
    )
