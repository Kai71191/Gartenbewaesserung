"""Typisierte Sicht auf die gespeicherten Optionen."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import time
from typing import Any, Self

from . import const as c


def _float(data: Mapping[str, Any], key: str, default: float) -> float:
    value = data.get(key)
    return default if value is None else float(value)


def _optional(data: Mapping[str, Any], key: str) -> float | None:
    value = data.get(key)
    return None if value is None else float(value)


def _weekdays(data: Mapping[str, Any]) -> frozenset[int]:
    selected = data.get(c.CONF_WEEKDAYS, c.WEEKDAYS)
    return frozenset(i for i, key in enumerate(c.WEEKDAYS) if key in selected)


def parse_start_times(values: Any) -> tuple[time, ...]:
    """Startzeiten sortiert und ohne Doppelte einlesen."""
    times: set[time] = set()
    for value in values or ():
        text = value["zeit"] if isinstance(value, Mapping) else value
        parsed = time.fromisoformat(text)
        times.add(parsed.replace(second=0, microsecond=0, tzinfo=None))
    return tuple(sorted(times))


@dataclass(frozen=True, slots=True)
class GeneralConfig:
    """Allgemeine Einstellungen."""

    name: str
    enabled: bool
    parallel: bool
    queue: bool
    queue_max_wait: float
    on_delay: float
    off_delay: float
    confirm_timeout: float
    extend_minutes: float
    dashboard: bool

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Aus den Optionen erzeugen."""
        return cls(
            name=data.get(c.CONF_NAME) or c.DEFAULT_NAME,
            enabled=bool(data.get(c.CONF_ENABLED, True)),
            parallel=bool(data.get(c.CONF_PARALLEL, False)),
            queue=bool(data.get(c.CONF_QUEUE, True)),
            queue_max_wait=_float(data, c.CONF_QUEUE_MAX_WAIT, 120),
            on_delay=_float(data, c.CONF_ON_DELAY, 1),
            off_delay=_float(data, c.CONF_OFF_DELAY, 1),
            confirm_timeout=_float(data, c.CONF_CONFIRM_TIMEOUT, 10),
            extend_minutes=_float(data, c.CONF_EXTEND_MINUTES, 5),
            dashboard=bool(data.get(c.CONF_DASHBOARD, True)),
        )


@dataclass(frozen=True, slots=True)
class WeatherCheckConfig:
    """Ein einzelnes Wetterkriterium."""

    enabled: bool
    entity: str | None
    limit: float


@dataclass(frozen=True, slots=True)
class WeatherConfig:
    """Zentrale Wetterkriterien."""

    temperature: WeatherCheckConfig
    rain_today: WeatherCheckConfig
    rain_tomorrow: WeatherCheckConfig
    rain_past: WeatherCheckConfig

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Aus den Optionen erzeugen."""

        def check(
            enabled: str, entity: str, limit: str, default: float
        ) -> WeatherCheckConfig:
            return WeatherCheckConfig(
                bool(data.get(enabled, False)),
                data.get(entity) or None,
                _float(data, limit, default),
            )

        return cls(
            temperature=check(c.CONF_TEMP_CHECK, c.CONF_TEMP_ENTITY, c.CONF_TEMP_MIN, 20),
            rain_today=check(
                c.CONF_RAIN_TODAY_CHECK,
                c.CONF_RAIN_TODAY_ENTITY,
                c.CONF_RAIN_TODAY_MAX,
                3,
            ),
            rain_tomorrow=check(
                c.CONF_RAIN_TOMORROW_CHECK,
                c.CONF_RAIN_TOMORROW_ENTITY,
                c.CONF_RAIN_TOMORROW_MAX,
                5,
            ),
            rain_past=check(
                c.CONF_RAIN_PAST_CHECK,
                c.CONF_RAIN_PAST_ENTITY,
                c.CONF_RAIN_PAST_MAX,
                5,
            ),
        )

    @property
    def entities(self) -> set[str]:
        """Alle verwendeten Wetterentitäten."""
        checks = (
            self.temperature,
            self.rain_today,
            self.rain_tomorrow,
            self.rain_past,
        )
        return {check.entity for check in checks if check.entity}


@dataclass(frozen=True, slots=True)
class FactorConfig:
    """Eine Einflussgröße der Wasserautomatik.

    Beim Normalwert gilt die eingestellte Dauer, je Einheit darüber oder darunter
    ändert sie sich um „step“ Prozent.
    """

    enabled: bool
    entity: str | None
    normal: float
    step: float


@dataclass(frozen=True, slots=True)
class AdjustConfig:
    """Wasserautomatik: Dauer nach Temperatur und Sonnenstunden."""

    temperature: FactorConfig
    sun: FactorConfig
    # Der Wert von dieser Uhrzeit gilt für den Rest des Tages.
    sun_time: time

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], temperature: str | None) -> Self:
        """Aus den Optionen erzeugen. Die Temperatur kommt aus dem Bereich Wetter."""
        return cls(
            temperature=FactorConfig(
                bool(data.get(c.CONF_TEMP_ADJUST, False)),
                temperature,
                _float(data, c.CONF_TEMP_NORMAL, 20),
                _float(data, c.CONF_TEMP_STEP, 5),
            ),
            sun=FactorConfig(
                bool(data.get(c.CONF_SUN_ADJUST, False)),
                data.get(c.CONF_SUN_ENTITY) or None,
                _float(data, c.CONF_SUN_NORMAL, 8),
                _float(data, c.CONF_SUN_STEP, 5),
            ),
            sun_time=time.fromisoformat(data.get(c.CONF_SUN_TIME) or "07:00:00"),
        )

    @property
    def active(self) -> bool:
        """Ob mindestens eine Anpassung eingeschaltet ist."""
        return self.temperature.enabled or self.sun.enabled

    @property
    def entities(self) -> set[str]:
        """Zusätzlich beobachtete Entitäten."""
        return {self.sun.entity} if self.sun.entity else set()


@dataclass(frozen=True, slots=True)
class LevelSensorConfig:
    """Ein diskreter Füllstandssensor."""

    key: str
    entity: str
    point: float
    invert: bool


@dataclass(frozen=True, slots=True)
class TankConfig:
    """Ein Wasserbehälter."""

    tank_id: str
    name: str
    capacity: float
    content_entity: str | None
    warn_level: float
    plausibility: bool
    tolerance: float
    correction: c.Correction
    start_level: float | None
    start_entity: str | None
    full_delay: float
    full_switch_off: tuple[str, ...]
    sensors: tuple[LevelSensorConfig, ...]

    @classmethod
    def from_dict(cls, tank_id: str, data: Mapping[str, Any]) -> Self:
        """Aus den Optionen erzeugen."""
        sensors = tuple(
            LevelSensorConfig(
                key,
                data[c.conf_level_entity(key)],
                _float(data, c.conf_level_point(key), 0),
                bool(data.get(c.conf_level_invert(key), False)),
            )
            for key in c.TANK_LEVEL_SENSORS[tank_id]
            if data.get(c.conf_level_entity(key))
        )
        return cls(
            tank_id=tank_id,
            name=data.get(c.CONF_NAME) or tank_id,
            capacity=_float(data, c.CONF_CAPACITY, 1000),
            content_entity=data.get(c.CONF_CONTENT_ENTITY) or None,
            warn_level=_float(data, c.CONF_WARN_LEVEL, 0),
            plausibility=bool(data.get(c.CONF_PLAUSIBILITY, False)),
            tolerance=_float(data, c.CONF_PLAUSIBILITY_TOLERANCE, 50),
            correction=c.Correction(data.get(c.CONF_CORRECTION, c.Correction.MIN)),
            start_level=_optional(data, c.CONF_START_LEVEL),
            start_entity=data.get(c.CONF_START_ENTITY) or None,
            full_delay=_float(data, c.CONF_FULL_DELAY, 5),
            full_switch_off=tuple(data.get(c.CONF_FULL_SWITCH_OFF) or ()),
            sensors=sensors,
        )

    @property
    def entities(self) -> set[str]:
        """Alle verwendeten Entitäten."""
        found = {sensor.entity for sensor in self.sensors}
        found.update(filter(None, (self.content_entity, self.start_entity)))
        return found

    @property
    def full_sensor(self) -> str | None:
        """Schlüssel des obersten Sensors, wenn er eingerichtet ist."""
        top = c.TANK_LEVEL_SENSORS[self.tank_id][:1]
        return next((s.key for s in self.sensors if s.key in top), None)


@dataclass(frozen=True, slots=True)
class RainConfig:
    """Regen, der über das Dach in die Fässer läuft."""

    gauge: str | None
    # Eingeschaltet und Dachfläche in m², je Fass.
    enabled: Mapping[str, bool]
    area: Mapping[str, float]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Aus den Optionen erzeugen."""
        return cls(
            gauge=data.get(c.CONF_RAIN_GAUGE) or None,
            enabled={
                tank_id: bool(data.get(c.conf_rain_active(tank_id), False))
                for tank_id in c.TANK_IDS
            },
            area={
                tank_id: _float(data, c.conf_roof_area(tank_id), 0)
                for tank_id in c.TANK_IDS
            },
        )

    @property
    def entities(self) -> set[str]:
        """Zusätzlich beobachtete Entitäten."""
        return {self.gauge} if self.gauge else set()


@dataclass(frozen=True, slots=True, kw_only=True)
class RunConfig:
    """Gemeinsame Angaben für alles, was mit Pumpe und Ventilen läuft."""

    key: str
    name: str
    pump: str | None
    valves: tuple[str, ...]
    duration: float
    max_runtime: float
    meter_type: c.MeterType
    meter_entity: str | None
    liters_per_pulse: float
    meter_settle: float
    # Geschätzte Fördermenge in l/min, nur ohne Verbrauchssensor.
    pump_rate: float
    max_volume: float | None
    flow_min: float | None
    flow_max: float | None
    no_flow_timeout: float | None
    startup_time: float
    flow_tolerance: float
    sensor_timeout: float
    fault_auto_reset: float | None

    @staticmethod
    def common(key: str, data: Mapping[str, Any], duration: float) -> dict[str, Any]:
        """Gemeinsame Felder aus den Optionen lesen."""
        meter_type = c.MeterType(data.get(c.CONF_METER_TYPE, c.MeterType.NONE))
        meter_entity = data.get(c.CONF_METER_ENTITY) or None
        if meter_entity is None:
            meter_type = c.MeterType.NONE
        return {
            "key": key,
            "name": data.get(c.CONF_NAME) or key,
            "pump": data.get(c.CONF_PUMP) or None,
            "valves": tuple(data[name] for name in c.CONF_VALVES if data.get(name)),
            "duration": _float(data, c.CONF_DURATION, duration),
            "meter_type": meter_type,
            "meter_entity": meter_entity,
            "liters_per_pulse": _float(data, c.CONF_LITERS_PER_PULSE, 1),
            "meter_settle": _float(data, c.CONF_METER_SETTLE, 3),
            "pump_rate": 0.0,
            "max_volume": _optional(data, c.CONF_MAX_VOLUME),
            "flow_min": _optional(data, c.CONF_FLOW_MIN),
            "flow_max": _optional(data, c.CONF_FLOW_MAX),
            "no_flow_timeout": _optional(data, c.CONF_NO_FLOW_TIMEOUT),
            "startup_time": _float(data, c.CONF_STARTUP_TIME, 30),
            "flow_tolerance": _float(data, c.CONF_FLOW_TOLERANCE, 15),
            "sensor_timeout": _float(data, c.CONF_SENSOR_TIMEOUT, 30),
            "fault_auto_reset": _optional(data, c.CONF_FAULT_AUTO_RESET),
        }

    @property
    def switches(self) -> tuple[str, ...]:
        """Pumpe und Ventile, die Pumpe zuerst."""
        return ((self.pump,) if self.pump else ()) + self.valves

    @property
    def entities(self) -> set[str]:
        """Alle verwendeten Entitäten."""
        found = set(self.switches)
        if self.meter_entity:
            found.add(self.meter_entity)
        return found

    @property
    def supervises_flow(self) -> bool:
        """Ob eine Sicherheitsgrenze vom Verbrauchssensor abhängt."""
        return self.meter_type is not c.MeterType.NONE and any(
            limit is not None
            for limit in (
                self.max_volume,
                self.flow_min,
                self.flow_max,
                self.no_flow_timeout,
            )
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CircuitConfig(RunConfig):
    """Ein Bewässerungskreis."""

    # Nicht verwendete Kreise behalten ihre Angaben, haben aber keine Entitäten.
    used: bool
    picture: str | None
    mode: c.Mode
    tank: str | None
    priority: int
    start_times: tuple[time, ...]
    weekdays: frozenset[int]
    weather_override: bool
    temp_min: float | None
    rain_today_max: float | None
    rain_tomorrow_max: float | None
    rain_past_max: float | None
    tomorrow_mode: c.TomorrowMode
    # Kürzer wird die Wasserautomatik nie.
    min_duration: float
    # In Etappen gießen, dazwischen steht die Pumpe so viele Sekunden.
    soak: bool
    soak_pause: float

    @classmethod
    def from_dict(cls, circuit_id: str, data: Mapping[str, Any], used: bool) -> Self:
        """Aus den Optionen erzeugen."""
        tank = data.get(c.CONF_TANK)
        return cls(
            **cls.common(circuit_id, data, 15),
            max_runtime=_float(data, c.CONF_MAX_RUNTIME, 60),
            used=used,
            picture=data.get(c.CONF_PICTURE) or None,
            mode=c.Mode(data.get(c.CONF_MODE, c.Mode.OFF)),
            tank=tank if tank in c.TANK_IDS else None,
            priority=int(_float(data, c.CONF_PRIORITY, 0)),
            start_times=parse_start_times(data.get(c.CONF_START_TIMES)),
            weekdays=_weekdays(data),
            weather_override=bool(data.get(c.CONF_WEATHER_OVERRIDE, False)),
            temp_min=_optional(data, c.CONF_TEMP_MIN),
            rain_today_max=_optional(data, c.CONF_RAIN_TODAY_MAX),
            rain_tomorrow_max=_optional(data, c.CONF_RAIN_TOMORROW_MAX),
            rain_past_max=_optional(data, c.CONF_RAIN_PAST_MAX),
            tomorrow_mode=c.TomorrowMode(
                data.get(c.CONF_TOMORROW_MODE, c.TomorrowMode.GLOBAL)
            ),
            min_duration=_float(data, c.CONF_MIN_DURATION, 3),
            soak=bool(data.get(c.CONF_SOAK, False)),
            soak_pause=_float(data, c.CONF_SOAK_PAUSE, 30),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class TransferConfig(RunConfig):
    """Umpumpen von einem Fass ins andere."""

    source: str
    target: str
    auto_start: bool

    @classmethod
    def from_dict(cls, transfer_id: str, data: Mapping[str, Any]) -> Self:
        """Aus den Optionen erzeugen."""
        source, target, duration = c.TRANSFER_DEFAULTS[transfer_id]
        common = cls.common(transfer_id, data, duration)
        rate = _float(data, c.CONF_PUMP_RATE, 0)
        if rate > 0 and common["meter_type"] is c.MeterType.NONE:
            common |= {
                "meter_type": c.MeterType.ESTIMATE,
                "pump_rate": rate,
                # Es gibt keinen Zähler, der noch etwas nachmelden könnte.
                "meter_settle": 0.0,
            }
        return cls(
            **common,
            # Die Dauer ist hier zugleich die Sicherheitslaufzeit.
            max_runtime=common["duration"],
            source=data.get(c.CONF_FROM) or source,
            target=data.get(c.CONF_TO) or target,
            auto_start=bool(data.get(c.CONF_AUTO_START, False)),
        )

    @property
    def can_auto_start(self) -> bool:
        """Ob das Ausgangsfass überhaupt melden kann, dass es voll ist."""
        return bool(c.TANK_LEVEL_SENSORS[self.source])

    def conflicts(self, other: TransferConfig) -> bool:
        """Ob beide Vorgänge nicht gleichzeitig laufen dürfen."""
        opposite = self.source == other.target and self.target == other.source
        return opposite or not self.entities.isdisjoint(other.entities)


@dataclass(frozen=True, slots=True)
class RefreshConfig:
    """Nächtliches Auffrischen der Tageszähler."""

    enabled: bool
    time: time
    valves: tuple[str, ...]
    seconds: float

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Aus den Optionen erzeugen."""
        return cls(
            enabled=bool(data.get(c.CONF_REFRESH_ENABLED, False)),
            time=time.fromisoformat(data.get(c.CONF_REFRESH_TIME) or "03:00:00"),
            valves=tuple(data.get(c.CONF_REFRESH_VALVES) or ()),
            seconds=_float(data, c.CONF_REFRESH_SECONDS, 5),
        )


@dataclass(frozen=True, slots=True)
class NotificationConfig:
    """Benachrichtigungen."""

    enabled: bool
    targets: tuple[str, ...]
    events: frozenset[str]
    announce_targets: tuple[str, ...]
    announce_events: frozenset[str]
    announce_from: time
    announce_to: time
    local_events: frozenset[str]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Aus den Optionen erzeugen."""
        return cls(
            enabled=bool(data.get(c.CONF_NOTIFY_ENABLED, False)),
            targets=tuple(data.get(c.CONF_NOTIFY_TARGETS) or ()),
            events=frozenset(data.get(c.CONF_NOTIFY_EVENTS) or ()),
            announce_targets=tuple(data.get(c.CONF_ANNOUNCE_TARGETS) or ()),
            announce_events=frozenset(data.get(c.CONF_ANNOUNCE_EVENTS) or ()),
            announce_from=time.fromisoformat(
                data.get(c.CONF_ANNOUNCE_FROM) or "09:00:00"
            ),
            announce_to=time.fromisoformat(data.get(c.CONF_ANNOUNCE_TO) or "19:00:00"),
            local_events=frozenset(data.get(c.CONF_LOCAL_EVENTS) or ()),
        )


def used_circuits(options: Mapping[str, Any]) -> tuple[str, ...]:
    """Kreise, die verwendet und angezeigt werden.

    Einrichtungen vor Version 1.5 kennen die Auswahl nicht. Dort gelten alle Kreise mit
    Pumpe als verwendet.
    """
    chosen = options.get(c.SECTION_GENERAL, {}).get(c.CONF_USED_CIRCUITS)
    if chosen is None:
        saved = options.get(c.SECTION_CIRCUITS, {})
        chosen = [key for key, data in saved.items() if data.get(c.CONF_PUMP)]
        chosen = chosen or c.CIRCUIT_IDS
    return tuple(key for key in c.CIRCUIT_IDS if key in chosen)


def used_tanks(options: Mapping[str, Any]) -> list[str]:
    """Eingerichtete Fässer. Das dritte lässt sich wieder abwählen."""
    tanks = options.get(c.SECTION_TANKS, {})
    return [
        tank_id
        for tank_id in c.TANK_IDS
        if tank_id in tanks and tanks[tank_id].get(c.CONF_TANK_USED, True)
    ]


@dataclass(frozen=True, slots=True)
class IrrigationConfig:
    """Gesamte Konfiguration der Anlage."""

    general: GeneralConfig
    weather: WeatherConfig
    adjust: AdjustConfig
    rain: RainConfig
    tanks: dict[str, TankConfig]
    circuits: dict[str, CircuitConfig]
    transfers: dict[str, TransferConfig]
    refresh: RefreshConfig
    notifications: NotificationConfig
    # Wasser kommt aus der Leitung: Pumpen gesperrt, nur Ventile schalten.
    tap_water: bool

    @classmethod
    def from_options(cls, options: Mapping[str, Any]) -> Self:
        """Aus den Optionen des Konfigurationseintrags erzeugen."""
        tanks = options.get(c.SECTION_TANKS, {})
        circuits = options.get(c.SECTION_CIRCUITS, {})
        transfers = dict(options.get(c.SECTION_TRANSFERS, {}))
        used = used_circuits(options)
        tank_ids = used_tanks(options)
        if c.EXTRA_TANK not in tank_ids:
            # Ohne das Fass bleibt auch seine Pumpe unbenutzt.
            transfers.pop(c.EXTRA_TRANSFER, None)
        weather = WeatherConfig.from_dict(options.get(c.SECTION_WEATHER, {}))
        return cls(
            general=GeneralConfig.from_dict(options.get(c.SECTION_GENERAL, {})),
            weather=weather,
            adjust=AdjustConfig.from_dict(
                options.get(c.SECTION_ADJUST, {}), weather.temperature.entity
            ),
            rain=RainConfig.from_dict(options.get(c.SECTION_RAIN, {})),
            tanks={
                tank_id: TankConfig.from_dict(tank_id, tanks[tank_id])
                for tank_id in tank_ids
            },
            circuits={
                circuit_id: CircuitConfig.from_dict(
                    circuit_id, circuits[circuit_id], circuit_id in used
                )
                for circuit_id in c.CIRCUIT_IDS
                if circuit_id in circuits
            },
            # Anders als Kreise gibt es sie immer: Nach einem Update fehlen sie in
            # den Optionen und bleiben ohne Pumpe einfach unbenutzt.
            transfers={
                transfer_id: TransferConfig.from_dict(
                    transfer_id, transfers.get(transfer_id, {})
                )
                for transfer_id in c.TRANSFER_IDS
            },
            refresh=RefreshConfig.from_dict(options.get(c.SECTION_REFRESH, {})),
            notifications=NotificationConfig.from_dict(
                options.get(c.SECTION_NOTIFICATIONS, {})
            ),
            tap_water=bool(options.get(c.SECTION_OPERATION, {}).get(c.CONF_TAP_WATER)),
        )
