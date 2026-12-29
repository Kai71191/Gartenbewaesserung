"""Umpumpen von einem Fass ins andere."""

from __future__ import annotations

from datetime import datetime

from .const import CheckKey, CircuitState, MeterType, NotifyEvent, StopReason, Trigger
from .metering import ConsumptionMeter
from .models import TransferConfig
from .release import Check, blocked
from .runner import Persists, PumpController, Run
from .tanks import Tank
from .texts import clock, duration, liters


class TransferController(PumpController):
    """Pumpt Wasser, bis das Zielfass voll ist oder die Zeit abläuft."""

    model = "Umpumpen"
    completed_event = NotifyEvent.TRANSFER
    amount_label = "Umgepumpt"
    tank_suffix = ""
    # Ausschalten von Hand ist hier die übliche Art aufzuhören.
    completed_reasons = frozenset(
        {StopReason.COMPLETED, StopReason.TARGET_FULL, StopReason.USER}
    )

    @property
    def config(self) -> TransferConfig:
        """Aktuelle Einstellungen."""
        return self._manager.config.transfers[self.key]

    @property
    def label(self) -> str:
        """Bezeichnung des Vorgangs in Meldungen."""
        return f"Umpumpen {self.config.name}"

    @property
    def target(self) -> Tank | None:
        """Fass, in das gepumpt wird."""
        return self._manager.tanks.tanks.get(self.config.target)

    def _new_meter(self) -> ConsumptionMeter:
        meter = super()._new_meter()
        if self.config.meter_type is MeterType.ESTIMATE:
            source = self._manager.tanks.tanks.get(self.config.source)
            if source is not None and source.calculated:
                meter.limit = lambda: source.data.level
        return meter

    @property
    def summary(self) -> str:
        """Kurzer Stand für die Kachel im Dashboard."""
        if self.is_settling:
            return "Aus, wartet auf Zählerstand"
        if self.is_stopping:
            return "Wird beendet"
        if self.is_running:
            parts = [f"Noch {clock(self.remaining)}"]
            if self.has_meter:
                parts.append(liters(self.current_liters, 0))
            return " · ".join(parts)
        if self.is_active:
            return "Startet"
        if self.data.faults:
            return "Störung"
        if self._manager.config.tap_water:
            return "Gesperrt: Leitungswasser"
        run = self.data.last_run
        if run is None or run.liters is None:
            return "Aus"
        return f"Aus · zuletzt {liters(run.liters, 0)}"

    def blockers(self, trigger: Trigger) -> list[Check]:
        """Alles, was einen Start verhindert.

        Wetter, Wochentag und die Freigabe der Bewässerung spielen keine Rolle.
        """
        manager = self._manager
        checks = [manager.release.fault(self), manager.release.devices(self)]
        found = [check for check in checks if not check.ok]
        if self.config.pump is None:
            return found
        if manager.config.tap_water:
            text = "Leitungswasser ist eingeschaltet, die Pumpen sind gesperrt"
            found.append(blocked(CheckKey.TRANSFER, text))
        target = self.target
        if target is not None and target.config.full_sensor:
            name = target.config.name
            if target.full_reported is None:
                found.append(blocked(CheckKey.TRANSFER, f"Vollmeldung fehlt: {name}"))
            elif target.full_reported:
                found.append(blocked(CheckKey.TRANSFER, f"{name} ist voll"))
        user = manager.device_user(self)
        if user is not None:
            found.append(blocked(CheckKey.TRANSFER, f"{user} hat Vorrang"))
        if not manager.refresh.busy.isdisjoint(self.config.switches):
            found.append(blocked(CheckKey.TRANSFER, "Zähler werden gerade aufgefrischt"))
        for other in manager.transfers.values():
            if other is self or not other.is_active:
                continue
            if self.config.conflicts(other.config):
                text = f"{other.config.name} läuft noch"
                found.append(blocked(CheckKey.TRANSFER, text))
        return found

    def _idle_state(self) -> CircuitState:
        return CircuitState.OFF

    def _book(self, liters: float) -> None:
        self._manager.tanks.book(self.config.source, -liters)
        self._manager.tanks.book(self.config.target, liters)

    def _check_more(self, persists: Persists) -> None:
        """Ohne Vollmeldung könnte das Zielfass überlaufen."""
        target = self.target
        if target is None or not target.config.full_sensor:
            return
        if target.data.full:
            self.async_request_stop(StopReason.TARGET_FULL)
        missing = target.full_reported is None
        if persists("target", missing, self.config.sensor_timeout):
            self.async_request_stop(StopReason.TARGET_UNKNOWN)

    def async_record_skip(self, checks: list[Check], planned: datetime | None) -> None:
        """Ausgelassenen Start festhalten und melden."""
        self._skip([check.text for check in checks], planned, (NotifyEvent.TRANSFER,))

    def _notify_started(self, run: Run) -> None:
        auto = run.trigger is Trigger.AUTO
        source = self._manager.tanks.name(self.config.source)
        self._manager.notifier.send(
            (NotifyEvent.TRANSFER,),
            f"{self.label} gestartet",
            [
                f"Endet spätestens nach {duration(run.duration)}",
                f"Auslöser: {f'{source} ist voll' if auto else 'manuell'}",
            ],
        )
