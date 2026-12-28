"""Freigabelogik: bewertet alle Kriterien und liefert alle Sperrgründe."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    CHECK_NAMES,
    MANUAL_BYPASS,
    WEEKDAY_NAMES,
    CheckKey,
    CheckStatus,
    Mode,
    TomorrowMode,
    Trigger,
)
from .models import WeatherCheckConfig
from .switching import is_reachable, switch_state
from .texts import number
from .values import read_precipitation, read_temperature

if TYPE_CHECKING:
    from .circuit import CircuitController
    from .manager import IrrigationManager
    from .runner import PumpController


@dataclass(frozen=True, slots=True)
class Check:
    """Ergebnis eines Kriteriums."""

    key: CheckKey
    status: CheckStatus
    text: str
    value: float | None = None
    limit: float | None = None

    @property
    def ok(self) -> bool:
        """Ob das Kriterium die Bewässerung nicht verhindert."""
        return self.status is not CheckStatus.BLOCKED

    def as_dict(self) -> dict[str, Any]:
        """Darstellung für Attribute."""
        result: dict[str, Any] = {
            "kriterium": CHECK_NAMES[self.key],
            "status": self.status.value,
            "hinweis": self.text,
        }
        if self.value is not None:
            result["wert"] = round(self.value, 2)
        if self.limit is not None:
            result["grenzwert"] = self.limit
        return result


def blocked(key: CheckKey, text: str) -> Check:
    """Nicht erfülltes Kriterium."""
    return Check(key, CheckStatus.BLOCKED, text)


def _check(key: CheckKey, ok: bool, text: str) -> Check:
    return Check(key, CheckStatus.OK if ok else CheckStatus.BLOCKED, text)


class ReleaseEvaluator:
    """Bewertet die Freigabe zentral und je Kreis."""

    def __init__(self, hass: HomeAssistant, manager: IrrigationManager) -> None:
        """Bewertung anlegen."""
        self._hass = hass
        self._manager = manager

    # --- Einzelne Kriterien ---

    def _global_enabled(self) -> Check:
        enabled = self._manager.config.general.enabled
        text = (
            "Globale Bewässerungsfreigabe ist aktiv"
            if enabled
            else "Globale Bewässerungsfreigabe ist ausgeschaltet"
        )
        return _check(CheckKey.GLOBAL, enabled, text)

    def _weekday(self, circuit: CircuitController | None) -> Check:
        today = dt_util.now().weekday()
        name = WEEKDAY_NAMES[today]
        if today not in self._manager.config.general.weekdays:
            return _check(
                CheckKey.WEEKDAY, False, f"Wochentag nicht freigegeben ({name})"
            )
        if circuit is not None and today not in circuit.config.weekdays:
            return _check(
                CheckKey.WEEKDAY,
                False,
                f"Wochentag für diesen Kreis nicht freigegeben ({name})",
            )
        return _check(CheckKey.WEEKDAY, True, f"{name} ist freigegeben")

    def _temperature(self, override: float | None) -> Check:
        config = self._manager.config.weather.temperature
        limit = config.limit if override is None else override
        return self._limit_check(
            CheckKey.TEMPERATURE,
            config,
            config.enabled,
            read_temperature(self._hass, config.entity),
            limit,
            "Temperaturprognose",
            "°C",
            lambda value: value > limit,
            "zu niedrig",
        )

    def _rain(
        self,
        key: CheckKey,
        config: WeatherCheckConfig,
        label: str,
        override: float | None,
        enabled: bool | None = None,
    ) -> Check:
        limit = config.limit if override is None else override
        return self._limit_check(
            key,
            config,
            config.enabled if enabled is None else enabled,
            read_precipitation(self._hass, config.entity),
            limit,
            label,
            "mm",
            lambda value: value < limit,
            "zu hoch",
        )

    @staticmethod
    def _limit_check(
        key: CheckKey,
        config: WeatherCheckConfig,
        enabled: bool,
        value: float | None,
        limit: float,
        label: str,
        unit: str,
        passes: Callable[[float], bool],
        problem: str,
    ) -> Check:
        if not enabled:
            return Check(
                key, CheckStatus.IGNORED, f"{label} nicht berücksichtigt", value, limit
            )
        if value is None:
            reason = "nicht verfügbar" if config.entity else "keine Entität ausgewählt"
            return Check(key, CheckStatus.BLOCKED, f"{label}: {reason}", None, limit)
        detail = f"{number(value)} {unit}, Grenzwert {number(limit)} {unit}"
        if passes(value):
            return Check(key, CheckStatus.OK, f"{label}: {detail}", value, limit)
        return Check(
            key, CheckStatus.BLOCKED, f"{label} {problem} ({detail})", value, limit
        )

    def _weather(self, circuit: CircuitController | None) -> list[Check]:
        weather = self._manager.config.weather
        config = circuit.config if circuit is not None else None
        own = config if config is not None and config.weather_override else None
        tomorrow: bool | None = None
        if own is not None and own.tomorrow_mode is not TomorrowMode.GLOBAL:
            tomorrow = own.tomorrow_mode is TomorrowMode.ON
        return [
            self._temperature(own.temp_min if own else None),
            self._rain(
                CheckKey.RAIN_TODAY,
                weather.rain_today,
                "Niederschlagsprognose für heute",
                own.rain_today_max if own else None,
            ),
            self._rain(
                CheckKey.RAIN_TOMORROW,
                weather.rain_tomorrow,
                "Niederschlagsprognose für morgen",
                own.rain_tomorrow_max if own else None,
                tomorrow,
            ),
            self._rain(
                CheckKey.RAIN_PAST,
                weather.rain_past,
                "Niederschlag der letzten 24 Stunden",
                own.rain_past_max if own else None,
            ),
        ]

    def _mode(self, circuit: CircuitController, trigger: Trigger) -> Check:
        mode = circuit.config.mode
        if mode is Mode.OFF:
            return _check(CheckKey.MODE, False, "Betriebsart ist „Aus“")
        if trigger is Trigger.AUTO and mode is not Mode.AUTO:
            return _check(CheckKey.MODE, False, "Betriebsart ist nicht „Automatik“")
        return _check(CheckKey.MODE, True, "Betriebsart passt")

    @staticmethod
    def fault(controller: PumpController) -> Check:
        """Gespeicherte Störungen eines Kreises oder beim Umpumpen."""
        faults = controller.data.faults
        if faults:
            text = "Störung: " + "; ".join(fault.text for fault in faults)
            return _check(CheckKey.FAULT, False, text)
        return _check(CheckKey.FAULT, True, "Keine Störung gespeichert")

    def devices(self, controller: PumpController) -> Check:
        """Ob Pumpe und Ventile geschaltet werden können."""
        config = controller.config
        tap_water = self._manager.config.tap_water
        if config.pump is None:
            return _check(CheckKey.DEVICES, False, "Keine Pumpe eingerichtet")
        if tap_water and not config.valves:
            text = "Leitungswasser braucht mindestens ein Ventil"
            return _check(CheckKey.DEVICES, False, text)
        if controller.recovering:
            return _check(
                CheckKey.DEVICES,
                False,
                "Startprüfung von Pumpe und Ventilen läuft",
            )
        problems = [
            f"{'Pumpe' if entity == config.pump else 'Ventil'} nicht erreichbar "
            f"({entity})"
            for entity in (config.valves if tap_water else config.switches)
            if not is_reachable(self._hass, entity)
        ]
        for other in self._manager.controllers:
            stuck = other.pending_off & set(config.switches)
            problems.extend(
                f"Ausschalten nicht bestätigt ({entity})" for entity in sorted(stuck)
            )
        in_use = {
            entity
            for other in self._manager.controllers
            if other.uses_devices
            for entity in other.devices
        }
        if config.pump not in in_use and switch_state(self._hass.states.get(config.pump)):
            problems.append(
                f"Pumpe ist bereits außerhalb der Steuerung eingeschaltet ({config.pump})"
            )
        if problems:
            return _check(CheckKey.DEVICES, False, "; ".join(problems))
        return _check(CheckKey.DEVICES, True, "Pumpe und Ventile erreichbar")

    # --- Zusammenfassung ---

    def central(self) -> dict[CheckKey, Check]:
        """Zentrale Kriterien ohne kreisspezifische Einstellungen."""
        checks = [
            self._global_enabled(),
            self._weekday(None),
            *self._weather(None),
        ]
        return {check.key: check for check in checks}

    def circuit(
        self, circuit: CircuitController, trigger: Trigger = Trigger.AUTO
    ) -> dict[CheckKey, Check]:
        """Alle Kriterien eines Kreises."""
        checks = [
            self._global_enabled(),
            self._mode(circuit, trigger),
            self._weekday(circuit),
            *self._weather(circuit),
            self.fault(circuit),
            self.devices(circuit),
        ]
        return {check.key: check for check in checks}

    def blockers(self, circuit: CircuitController, trigger: Trigger) -> list[Check]:
        """Alle Kriterien, die einen Start verhindern."""
        return [
            check
            for key, check in self.circuit(circuit, trigger).items()
            if not check.ok and not (trigger is Trigger.MANUAL and key in MANUAL_BYPASS)
        ]
