"""Füllstände der Wasserbehälter.

Ohne Füllstandsmesser rechnet die Integration selbst: Entnahmen und Umpumpen
verändern den gespeicherten Inhalt, die Füllstandssensoren korrigieren ihn.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import time

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import LEVEL_SENSOR_LABELS, PLAUSIBILITY_DELAY, Correction
from .models import IrrigationConfig, LevelSensorConfig, TankConfig
from .storage import TankData
from .switching import switch_state
from .texts import number
from .values import read_content


def _today() -> str:
    return dt_util.now().date().isoformat()


@dataclass(slots=True)
class TankStatus:
    """Berechnete Werte eines Fasses."""

    content: float | None = None
    measured: float | None = None
    corrected: bool = False
    levels: dict[str, bool | None] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)


class Tank:
    """Ein Wasserbehälter."""

    def __init__(self, hass: HomeAssistant, config: TankConfig, data: TankData) -> None:
        """Fass anlegen."""
        self._hass = hass
        self.config = config
        self.data = data
        self.status = TankStatus()
        self._issue_since: float | None = None

    @property
    def content(self) -> float | None:
        """Inhalt in Litern."""
        return self.status.content

    @property
    def percent(self) -> float | None:
        """Füllstand in Prozent der Kapazität."""
        if self.content is None or self.config.capacity <= 0:
            return None
        return min(100.0, self.content / self.config.capacity * 100)

    @property
    def free(self) -> float | None:
        """Freie Kapazität in Litern."""
        if self.content is None:
            return None
        return max(0.0, self.config.capacity - self.content)

    @property
    def low(self) -> bool | None:
        """Füllstand unter der Warnschwelle."""
        if self.content is None:
            return None
        return self.content < self.config.warn_level

    @property
    def implausible(self) -> bool:
        """Widerspruch, der länger als die Beruhigungszeit besteht."""
        return (
            self._issue_since is not None
            and time.monotonic() - self._issue_since >= PLAUSIBILITY_DELAY
        )

    @property
    def calculated(self) -> bool:
        """Ob die Integration den Inhalt selbst berechnet."""
        return self.config.content_entity is None

    @property
    def full_reported(self) -> bool | None:
        """Meldung des obersten Sensors, None ohne Sensor oder ohne Wert."""
        key = self.config.full_sensor
        return self.status.levels.get(key) if key else None

    def book(self, liters: float) -> None:
        """Zulauf oder Entnahme buchen."""
        if self.calculated and self.data.level is not None:
            self.set_level(self.data.level + liters)

    def book_rain(self, liters: float) -> None:
        """Zulauf vom Dach buchen. Was nicht mehr hineinpasst, läuft über."""
        before = self.data.level
        if not self.calculated or before is None:
            return
        self.book(liters)
        assert self.data.level is not None
        self.data.rain = self.rain_today + self.data.level - before
        self.data.rain_day = _today()

    @property
    def rain_today(self) -> float:
        """Heute aus Regen dazugekommene Liter."""
        return self.data.rain if self.data.rain_day == _today() else 0.0

    def set_level(self, liters: float) -> None:
        """Berechneten Inhalt setzen."""
        self.data.level = min(max(0.0, liters), self.config.capacity)

    def evaluate(self) -> None:
        """Alle Werte aus den aktuellen Zuständen neu berechnen."""
        config = self.config
        levels = {sensor.key: self._level(sensor) for sensor in config.sensors}
        measured = read_content(self._hass, config.content_entity, config.capacity)
        issues = self._find_issues(measured, levels) if config.plausibility else []
        if self.calculated:
            content = self._calculate(levels)
        else:
            content = None if measured is None else self._corrected(measured, levels)
        self.status = TankStatus(
            content=content,
            measured=measured,
            corrected=not self.calculated and content != measured,
            levels=levels,
            issues=issues,
        )
        if not issues:
            self._issue_since = None
        elif self._issue_since is None:
            self._issue_since = time.monotonic()

    def _calculate(self, levels: dict[str, bool | None]) -> float | None:
        """Gespeicherten Inhalt mit den Sensoren abgleichen."""
        level = self.data.level
        if level is None:
            level = self._start_level()
        top = self.config.full_sensor
        if top and levels.get(top) and not self.data.full:
            # „Voll“ gilt erst nach der Wartezeit, damit Spritzer nicht zählen.
            levels = {**levels, top: None}
        if level is None:
            wet = [s.point for s in self.config.sensors if levels[s.key] is True]
            if not wet or self.config.correction is Correction.OFF:
                return None
            level = max(wet)
        self.data.level = self._corrected(level, levels)
        return self.data.level

    def _start_level(self) -> float | None:
        """Anfangswert aus der Einrichtung oder einem früheren Helfer."""
        config = self.config
        if config.start_level is not None:
            return min(config.start_level, config.capacity)
        return read_content(self._hass, config.start_entity, config.capacity)

    def _level(self, sensor: LevelSensorConfig) -> bool | None:
        wet = switch_state(self._hass.states.get(sensor.entity))
        return wet if wet is None else wet is not sensor.invert

    def _find_issues(
        self, measured: float | None, levels: dict[str, bool | None]
    ) -> list[str]:
        """Widersprüche der Sensoren untereinander und zum gemessenen Inhalt."""
        issues: list[str] = []
        sensors = self.config.sensors
        for index, upper in enumerate(sensors):
            for lower in sensors[index + 1 :]:
                if levels[upper.key] is True and levels[lower.key] is False:
                    issues.append(
                        f"{LEVEL_SENSOR_LABELS[upper.key]} meldet Wasser, "
                        f"{LEVEL_SENSOR_LABELS[lower.key]} nicht"
                    )
        if measured is None:
            return issues
        tolerance = self.config.tolerance
        for sensor in sensors:
            label = LEVEL_SENSOR_LABELS[sensor.key]
            if levels[sensor.key] is True and measured < sensor.point - tolerance:
                issues.append(
                    f"{label} meldet Wasser (ab {number(sensor.point)} l), "
                    f"gemessen sind nur {number(measured)} l"
                )
            if levels[sensor.key] is False and measured > sensor.point + tolerance:
                issues.append(
                    f"{label} meldet kein Wasser (unter {number(sensor.point)} l), "
                    f"gemessen sind {number(measured)} l"
                )
        return issues

    def _corrected(self, liters: float, levels: dict[str, bool | None]) -> float:
        """Inhalt auf den Bereich begrenzen, den die Sensoren zulassen.

        Ein Sensor liefert nur eine Grenze: Wasser am Sensor heißt „mindestens“,
        kein Wasser heißt „höchstens“ so viel wie sein Schaltpunkt.
        """
        mode = self.config.correction
        if mode is Correction.OFF:
            return liters
        points = {sensor.key: sensor.point for sensor in self.config.sensors}
        lower = max((points[k] for k, wet in levels.items() if wet is True), default=0.0)
        upper = min(
            (points[k] for k, wet in levels.items() if wet is False),
            default=float("inf"),
        )
        if mode is Correction.MIN:
            return max(liters, lower)
        if lower > upper:
            return liters
        return min(max(liters, lower), upper)


class TankGroup:
    """Alle Fässer. Sie dienen nur der Anzeige und beeinflussen keine Bewässerung."""

    def __init__(
        self,
        hass: HomeAssistant,
        config: IrrigationConfig,
        data: dict[str, TankData],
    ) -> None:
        """Fässer anlegen."""
        self.tanks = {
            tank_id: Tank(hass, tank, data[tank_id])
            for tank_id, tank in config.tanks.items()
        }

    def apply(self, config: IrrigationConfig) -> None:
        """Geänderte Einstellungen übernehmen."""
        for tank_id, tank in self.tanks.items():
            tank.config = config.tanks[tank_id]

    def evaluate(self) -> None:
        """Alle Fässer neu bewerten."""
        for tank in self.tanks.values():
            tank.evaluate()

    def name(self, tank_id: str) -> str:
        """Anzeigename eines Fasses."""
        tank = self.tanks.get(tank_id)
        return tank.config.name if tank else tank_id

    def book(self, tank_id: str | None, liters: float) -> None:
        """Zulauf (positiv) oder Entnahme (negativ) buchen."""
        if tank_id in self.tanks:
            self.tanks[tank_id].book(liters)

    @property
    def total_content(self) -> float | None:
        """Gemeinsamer Inhalt, None sobald ein Fass unbekannt ist."""
        contents = [tank.content for tank in self.tanks.values()]
        if not contents or None in contents:
            return None
        return sum(value for value in contents if value is not None)

    @property
    def total_capacity(self) -> float:
        """Gemeinsame Kapazität."""
        return sum(tank.config.capacity for tank in self.tanks.values())

    @property
    def total_percent(self) -> float | None:
        """Gemeinsamer Füllstand in Prozent."""
        content = self.total_content
        if content is None or self.total_capacity <= 0:
            return None
        return min(100.0, content / self.total_capacity * 100)
