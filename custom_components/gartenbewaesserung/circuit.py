"""Ein Bewässerungskreis."""

from __future__ import annotations

from datetime import datetime

from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError

from .adjustment import Plan, plan_run
from .const import (
    WEATHER_CHECKS,
    CheckKey,
    CircuitState,
    Mode,
    NotifyEvent,
    Trigger,
)
from .models import CircuitConfig
from .release import Check
from .runner import PumpController, Run
from .texts import moment, number


class CircuitController(PumpController):
    """Steuert einen Bewässerungskreis."""

    model = "Bewässerungskreis"
    checks: dict[CheckKey, Check]
    locked = False

    @property
    def config(self) -> CircuitConfig:
        """Aktuelle Einstellungen."""
        return self._manager.config.circuits[self.key]

    @property
    def label(self) -> str:
        """Bezeichnung des Vorgangs in Meldungen."""
        return f"Bewässerung {self.config.name}"

    def blockers(self, trigger: Trigger) -> list[Check]:
        """Alle Kriterien, die einen Start verhindern."""
        return self._manager.release.blockers(self, trigger)

    def _idle_state(self) -> CircuitState:
        if self.config.mode is Mode.OFF:
            return CircuitState.OFF
        if self._manager.is_queued(self.key):
            return CircuitState.WAITING
        return CircuitState.LOCKED if self.locked else CircuitState.WAITING

    def _book(self, liters: float) -> None:
        self._manager.tanks.book(self.config.tank, -liters)

    def _plan(self, trigger: Trigger) -> Plan:
        """Dauer nach Wetter, aber nur bei geplanten Starts.

        Von Hand gilt die eingestellte Dauer. Pausen gibt es nur mit Pumpe, denn mit
        Leitungswasser müssten dafür die Ventile schließen.
        """
        config = self._manager.config
        return plan_run(
            self._hass,
            self.config,
            config.adjust if trigger is Trigger.AUTO else None,
            self._manager.sun,
            self.config.soak and not config.tap_water,
        )

    @property
    def next_plan(self) -> Plan:
        """Laufzeit, die ein Start jetzt hätte."""
        automatic = self.config.mode is Mode.AUTO
        return self._plan(Trigger.AUTO if automatic else Trigger.MANUAL)

    @callback
    def async_extend(self, minutes: float) -> None:
        """Laufzeit bis höchstens zur maximalen Sicherheitslaufzeit verlängern."""
        if self._run is None or not self.is_running:
            raise ServiceValidationError(
                f"{self.config.name}: Es läuft keine Bewässerung."
            )
        limit = self.config.max_runtime * 60
        if self._run.duration >= limit:
            raise ServiceValidationError(
                f"{self.config.name}: Die maximale Sicherheitslaufzeit von "
                f"{number(self.config.max_runtime)} Minuten ist erreicht."
            )
        self._run.duration = min(self._run.duration + minutes * 60, limit)
        self._manager.async_update(self.key)

    def async_record_skip(self, checks: list[Check], planned: datetime | None) -> None:
        """Ausgelassenen Start festhalten und melden."""
        keys = {check.key for check in checks}
        if keys <= {CheckKey.WEEKDAY}:
            event = NotifyEvent.SKIPPED_WEEKDAY
        elif keys <= WEATHER_CHECKS | {CheckKey.WEEKDAY}:
            event = NotifyEvent.SKIPPED_WEATHER
        else:
            event = NotifyEvent.SKIPPED_OTHER
        self._skip([check.text for check in checks], planned, (event,))

    @callback
    def async_record_drop(self, reason: str, planned: datetime | None) -> None:
        """Start auslassen, der nichts mit den Freigabekriterien zu tun hat."""
        self._skip([reason], planned, (NotifyEvent.SKIPPED_OTHER,))

    def _extra_lines(self) -> list[str]:
        planned = self._manager.next_start(self.key)
        return [f"Nächster geplanter Start: {moment(planned)}"]

    def _notify_started(self, run: Run) -> None:
        lines = [
            f"Geplante Laufzeit: {Plan(run.duration, run.soak).text}",
            f"Auslöser: {'Zeitplan' if run.trigger is Trigger.AUTO else 'manuell'}",
        ]
        if run.notes:
            lines.append(f"Angepasst: {', '.join(run.notes)}")
        if self.uses_tap_water:
            lines.append("Mit Leitungswasser, ohne Pumpe")
        self._manager.notifier.send(
            (NotifyEvent.STARTED,), f"{self.label} gestartet", lines
        )
