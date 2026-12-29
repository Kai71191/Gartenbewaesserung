"""Sensoren."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    MATCH_ALL,
    PERCENTAGE,
    EntityCategory,
    UnitOfPrecipitationDepth,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .circuit import CircuitController
from .const import CIRCUIT_IDS, CheckKey, CheckStatus, CircuitState, RunResult
from .entity import CentralEntity, IrrigationEntity, RunEntity, TankEntity, device_info
from .manager import (
    SCOPE_CENTRAL,
    GartenbewaesserungConfigEntry,
    IrrigationManager,
)
from .release import Check
from .runner import PumpController
from .settings import CENTRAL_STEPS
from .tanks import Tank
from .texts import clock, number

PARALLEL_UPDATES = 0
MAX_STATE_LENGTH = 255

type Value = str | float | datetime | None


@dataclass(frozen=True, kw_only=True)
class CentralSensorDescription(SensorEntityDescription):
    """Zentraler Sensor."""

    value: Callable[[IrrigationManager], Value]
    amount: bool = False


@dataclass(frozen=True, kw_only=True)
class RunSensorDescription(SensorEntityDescription):
    """Sensor eines Kreises oder Umpumpvorgangs."""

    value: Callable[[PumpController], Value]
    needs_meter: bool = False
    amount: bool = False


@dataclass(frozen=True, kw_only=True)
class TankSensorDescription(SensorEntityDescription):
    """Sensor eines Fasses."""

    value: Callable[[Tank], Value]


def _rounded(value: Value) -> Value:
    """Rechenungenauigkeiten nicht in den Verlauf schreiben."""
    return round(value, 2) if isinstance(value, float) else value


def _water(key: str, total: bool = True) -> dict[str, Any]:
    """Gemeinsame Angaben für Verbrauchswerte."""
    return {
        "key": key,
        "device_class": SensorDeviceClass.WATER,
        "native_unit_of_measurement": UnitOfVolume.LITERS,
        "state_class": SensorStateClass.TOTAL_INCREASING if total else None,
        "suggested_display_precision": 1,
        "amount": True,
    }


def _volume(key: str) -> dict[str, Any]:
    """Gemeinsame Angaben für gespeicherte Wassermengen."""
    return {
        "key": key,
        "device_class": SensorDeviceClass.VOLUME_STORAGE,
        "native_unit_of_measurement": UnitOfVolume.LITERS,
        "suggested_display_precision": 0,
    }


def _forecast(
    key: str, check: CheckKey, temperature: bool = False
) -> CentralSensorDescription:
    return CentralSensorDescription(
        key=key,
        device_class=(
            SensorDeviceClass.TEMPERATURE
            if temperature
            else SensorDeviceClass.PRECIPITATION
        ),
        native_unit_of_measurement=(
            UnitOfTemperature.CELSIUS
            if temperature
            else UnitOfPrecipitationDepth.MILLIMETERS
        ),
        suggested_display_precision=1,
        value=lambda manager: manager.central_checks[check].value,
    )


def _used_circuits(manager: IrrigationManager) -> str:
    """Nummern der verwendeten Kreise, zum Beispiel „2, 3“. Steuert das Dashboard."""
    used = {circuit.key for circuit in manager.used_circuits}
    return ", ".join(str(n) for n, key in enumerate(CIRCUIT_IDS, 1) if key in used)


CENTRAL_SENSORS: tuple[CentralSensorDescription, ...] = (
    CentralSensorDescription(
        key="verwendete_kreise",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=_used_circuits,
    ),
    _forecast("temperaturprognose", CheckKey.TEMPERATURE, temperature=True),
    _forecast("niederschlag_heute", CheckKey.RAIN_TODAY),
    _forecast("niederschlag_morgen", CheckKey.RAIN_TOMORROW),
    _forecast("niederschlag_24h", CheckKey.RAIN_PAST),
    CentralSensorDescription(
        key="wartende_kreise",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda manager: len(manager.waiting),
    ),
    CentralSensorDescription(
        key="naechster_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda manager: min(
            (
                start
                for circuit_id in manager.circuits
                if (start := manager.next_start(circuit_id))
            ),
            default=None,
        ),
    ),
    CentralSensorDescription(
        **_water("verbrauch_heute"), value=lambda manager: manager.total("day")
    ),
    CentralSensorDescription(
        **_water("verbrauch_monat"), value=lambda manager: manager.total("month")
    ),
    CentralSensorDescription(
        **_water("verbrauch_jahr"), value=lambda manager: manager.total("year")
    ),
    CentralSensorDescription(
        **_water("verbrauch_gesamt"), value=lambda manager: manager.total("total")
    ),
    CentralSensorDescription(
        **_volume("wasserinhalt_gesamt"),
        amount=True,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda manager: manager.tanks.total_content,
    ),
    CentralSensorDescription(
        **_volume("kapazitaet_gesamt"),
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda manager: manager.tanks.total_capacity,
    ),
    CentralSensorDescription(
        key="fuellstand_gesamt",
        amount=True,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value=lambda manager: manager.tanks.total_percent,
    ),
)


END = RunSensorDescription(
    key="ende",
    device_class=SensorDeviceClass.TIMESTAMP,
    value=lambda run: run.expected_end,
)
LAST_START = RunSensorDescription(
    key="letzter_start",
    device_class=SensorDeviceClass.TIMESTAMP,
    value=lambda run: run.last_start,
)
LAST_DURATION = RunSensorDescription(
    key="letzte_dauer",
    device_class=SensorDeviceClass.DURATION,
    native_unit_of_measurement=UnitOfTime.SECONDS,
    suggested_unit_of_measurement=UnitOfTime.MINUTES,
    suggested_display_precision=1,
    value=lambda run: run.data.last_run.runtime if run.data.last_run else None,
)


def _amounts(prefix: str) -> tuple[RunSensorDescription, ...]:
    """Gepumpte Mengen: aktueller und letzter Vorgang sowie Summen."""
    return (
        RunSensorDescription(
            **_water(f"{prefix}_aktuell", total=False),
            needs_meter=True,
            value=lambda run: run.current_liters,
        ),
        RunSensorDescription(
            **_water(f"{prefix}_letzter", total=False),
            needs_meter=True,
            value=lambda run: run.data.last_run.liters if run.data.last_run else None,
        ),
        RunSensorDescription(
            **_water(f"{prefix}_heute"),
            needs_meter=True,
            value=lambda run: run.data.totals.day,
        ),
        RunSensorDescription(
            **_water(f"{prefix}_monat"),
            needs_meter=True,
            value=lambda run: run.data.totals.month,
        ),
        RunSensorDescription(
            **_water(f"{prefix}_jahr"),
            needs_meter=True,
            value=lambda run: run.data.totals.year,
        ),
        RunSensorDescription(
            **_water(f"{prefix}_gesamt"),
            needs_meter=True,
            value=lambda run: run.data.totals.total,
        ),
    )


def _flow(
    key: str, value: Callable[[PumpController], Value], amount: bool = False
) -> RunSensorDescription:
    return RunSensorDescription(
        key=key,
        amount=amount,
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        native_unit_of_measurement=UnitOfVolumeFlowRate.LITERS_PER_MINUTE,
        suggested_display_precision=1,
        needs_meter=True,
        value=value,
    )


CIRCUIT_SENSORS: tuple[RunSensorDescription, ...] = (
    RunSensorDescription(
        key="fortschritt",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value=lambda run: round(run.progress, 1),
    ),
    END,
    LAST_START,
    RunSensorDescription(
        key="letzter_abschluss",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda run: run.data.last_completed,
    ),
    LAST_DURATION,
    *_amounts("verbrauch"),
    _flow("durchfluss", lambda run: run.current_flow),
    _flow("durchfluss_mittel", lambda run: run.average_flow, amount=True),
)
TRANSFER_SENSORS = (END, LAST_START, LAST_DURATION, *_amounts("menge"))


LEVEL_DESCRIPTION = TankSensorDescription(
    key="fuellstand",
    native_unit_of_measurement=PERCENTAGE,
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=0,
    value=lambda tank: tank.percent,
)

TANK_SENSORS: tuple[TankSensorDescription, ...] = (
    TankSensorDescription(
        **_volume("frei"),
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda tank: tank.free,
    ),
    TankSensorDescription(
        **_volume("kapazitaet"),
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda tank: tank.config.capacity,
    ),
)


RAIN_SENSOR = TankSensorDescription(
    **_volume("regen_heute"), value=lambda tank: tank.rain_today
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GartenbewaesserungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensoren anlegen."""
    manager = entry.runtime_data
    entities: list[SensorEntity] = [
        CentralReasonSensor(manager),
        ActiveSensor(manager),
        WaterwaySensor(manager),
    ]
    entities += [CentralSensor(manager, item) for item in CENTRAL_SENSORS]
    for circuit in manager.used_circuits:
        entities += [
            StateSensor(manager, circuit),
            CircuitReasonSensor(manager, circuit),
            NextStartSensor(manager, circuit),
            NextDurationSensor(manager, circuit),
            RemainingSensor(manager, circuit),
            ResultSensor(manager, circuit),
        ]
        entities += [_run_sensor(manager, circuit, item) for item in CIRCUIT_SENSORS]
    for transfer in manager.usable_transfers:
        entities += [
            StateSensor(manager, transfer, "status_umpumpen"),
            RemainingSensor(manager, transfer),
            ResultSensor(manager, transfer),
        ]
        entities += [_run_sensor(manager, transfer, item) for item in TRANSFER_SENSORS]
    for tank_id, tank in manager.tanks.tanks.items():
        entities += [
            ContentSensor(manager, tank_id, tank),
            LevelPercentSensor(manager, tank_id, tank, LEVEL_DESCRIPTION),
        ]
        entities += [TankSensor(manager, tank_id, tank, item) for item in TANK_SENSORS]
    entities += [
        TankSensor(manager, tank_id, tank, RAIN_SENSOR)
        for tank_id, tank in manager.rain_tanks.items()
    ]
    entities += [
        SettingsSensor(manager, scope)
        for scope in (
            SCOPE_CENTRAL,
            *manager.tanks.tanks,
            *(item.key for item in manager.used_circuits),
            *(item.key for item in manager.usable_transfers),
        )
    ]
    async_add_entities(entities)


class CentralSensor(CentralEntity, SensorEntity):
    """Zentraler Sensor."""

    entity_description: CentralSensorDescription

    def __init__(
        self, manager: IrrigationManager, description: CentralSensorDescription
    ) -> None:
        """Sensor anlegen."""
        super().__init__(manager, "sensor", description)
        self._amount = description.amount

    @property
    def native_value(self) -> Value:
        """Aktueller Wert."""
        return _rounded(self.entity_description.value(self.manager))


class WaterwaySensor(CentralEntity, SensorEntity):
    """Laufende Pumpe und offene Ventile, dazu der fertige Text für die Karte."""

    _unrecorded_attributes = frozenset({"anzeige"})

    def __init__(self, manager: IrrigationManager) -> None:
        """Sensor anlegen."""
        super().__init__(manager, "sensor", SensorEntityDescription(key="wasserweg"))

    @property
    def native_value(self) -> str:
        """Weg des Wassers."""
        return self.manager.waterway.summary()[0][:MAX_STATE_LENGTH]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Alle beteiligten Geräte mit ihrem Zustand."""
        return {"anzeige": self.manager.waterway.summary()[1]}


class RunSensor(RunEntity[PumpController], SensorEntity):
    """Sensor eines Kreises oder Umpumpvorgangs."""

    entity_description: RunSensorDescription

    def __init__(
        self,
        manager: IrrigationManager,
        controller: PumpController,
        description: RunSensorDescription,
    ) -> None:
        """Sensor anlegen."""
        super().__init__(manager, "sensor", controller, description)
        self._amount = description.amount

    @property
    def available(self) -> bool:
        """Ohne Verbrauchssensor gibt es keine Verbrauchswerte."""
        return self.controller.has_meter or not self.entity_description.needs_meter

    @property
    def native_value(self) -> Value:
        """Aktueller Wert."""
        return _rounded(self.entity_description.value(self.controller))


class LastStartSensor(RunSensor):
    """Letzter Start, dazu ein fertiger Text mit Datum für die Karte.

    Die Oberfläche zeigt Zeitpunkte sonst nur als „vor 2 Stunden“.
    """

    _unrecorded_attributes = frozenset({"anzeige"})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Datum, Uhrzeit und Laufzeit."""
        return {"anzeige": self.controller.last_start_text}


def _run_sensor(
    manager: IrrigationManager,
    controller: PumpController,
    description: RunSensorDescription,
) -> RunSensor:
    kind = LastStartSensor if description is LAST_START else RunSensor
    return kind(manager, controller, description)


class TankSensor(TankEntity, SensorEntity):
    """Sensor eines Fasses."""

    entity_description: TankSensorDescription
    _amount = True

    def __init__(
        self,
        manager: IrrigationManager,
        tank_id: str,
        tank: Tank,
        description: TankSensorDescription,
    ) -> None:
        """Sensor anlegen."""
        super().__init__(manager, "sensor", tank_id, tank, description)

    @property
    def native_value(self) -> Value:
        """Aktueller Wert."""
        return _rounded(self.entity_description.value(self.tank))


class LevelPercentSensor(TankSensor):
    """Füllstand in Prozent, dazu die Menge als fertiger Text für Karten."""

    _unrecorded_attributes = frozenset({"menge"})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Inhalt in Litern."""
        content = self.tank.content
        return {"menge": None if content is None else f"{number(content, 0)} l"}


class ContentSensor(TankSensor):
    """Inhalt mit Angaben zur Korrektur und Plausibilität."""

    _unrecorded_attributes = frozenset({"gemessen", "korrigiert"})

    def __init__(self, manager: IrrigationManager, tank_id: str, tank: Tank) -> None:
        """Sensor anlegen."""
        super().__init__(
            manager,
            tank_id,
            tank,
            TankSensorDescription(
                **_volume("inhalt"),
                state_class=SensorStateClass.MEASUREMENT,
                value=lambda item: item.content,
            ),
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Messwert vor der Korrektur."""
        return {
            "gemessen": self.tank.status.measured,
            "korrigiert": self.tank.status.corrected,
            "berechnet": self.tank.calculated,
            "kapazitaet": self.tank.config.capacity,
            "warnschwelle": self.tank.config.warn_level,
        }


def _reason_text(checks: list[Check]) -> str:
    """Alle Sperrgründe, gekürzt auf die Höchstlänge eines Zustands."""
    if not checks:
        return "Freigegeben"
    text = "; ".join(check.text for check in checks)
    if len(text) > MAX_STATE_LENGTH:
        return text[: MAX_STATE_LENGTH - 1] + "…"
    return text


def _reason_attributes(checks: list[Check]) -> dict[str, Any]:
    return {
        "sperrgruende": [check.text for check in checks if not check.ok],
        "nicht_beruecksichtigt": [
            check.text for check in checks if check.status is CheckStatus.IGNORED
        ],
        "kriterien": [check.as_dict() for check in checks],
    }


class CentralReasonSensor(CentralEntity, SensorEntity):
    """Alle zentralen Sperrgründe."""

    _unrecorded_attributes = frozenset(
        {"sperrgruende", "nicht_beruecksichtigt", "kriterien"}
    )

    def __init__(self, manager: IrrigationManager) -> None:
        """Sensor anlegen."""
        super().__init__(manager, "sensor", SensorEntityDescription(key="sperrgrund"))

    @property
    def native_value(self) -> str:
        """Alle Sperrgründe als Text."""
        return _reason_text([c for c in self.manager.central_checks.values() if not c.ok])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Alle Kriterien einzeln."""
        return _reason_attributes(list(self.manager.central_checks.values()))


class ActiveSensor(CentralEntity, SensorEntity):
    """Name des laufenden Kreises."""

    def __init__(self, manager: IrrigationManager) -> None:
        """Sensor anlegen."""
        super().__init__(
            manager, "sensor", SensorEntityDescription(key="laufender_kreis")
        )

    @property
    def native_value(self) -> str:
        """Laufende Kreise oder „Keiner“."""
        return ", ".join(self.manager.active) or "Keiner"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Reihenfolge der Warteschlange."""
        return {"wartend": self.manager.waiting}


class StateSensor(RunEntity[PumpController], SensorEntity):
    """Zustand der Ablaufsteuerung."""

    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(
        self,
        manager: IrrigationManager,
        controller: PumpController,
        translation_key: str = "status",
    ) -> None:
        """Sensor anlegen."""
        super().__init__(
            manager,
            "sensor",
            controller,
            SensorEntityDescription(key="status", translation_key=translation_key),
        )
        self._attr_options = [state.value for state in CircuitState]

    @property
    def native_value(self) -> str:
        """Zustand."""
        return self.controller.state.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Ob der Kreis in der Warteschlange steht."""
        return {"in_warteschlange": self.manager.is_queued(self.controller.key)}


class CircuitReasonSensor(RunEntity[CircuitController], SensorEntity):
    """Alle Sperrgründe eines Kreises."""

    _unrecorded_attributes = frozenset(
        {"sperrgruende", "nicht_beruecksichtigt", "kriterien", "letzte_auslassung"}
    )

    def __init__(self, manager: IrrigationManager, circuit: CircuitController) -> None:
        """Sensor anlegen."""
        super().__init__(
            manager, "sensor", circuit, SensorEntityDescription(key="sperrgrund")
        )

    @property
    def native_value(self) -> str:
        """Alle Sperrgründe als Text."""
        return _reason_text([c for c in self.controller.checks.values() if not c.ok])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Alle Kriterien einzeln und der zuletzt ausgelassene Start."""
        return {
            **_reason_attributes(list(self.controller.checks.values())),
            "letzte_auslassung": self.controller.data.last_skip,
        }


class NextStartSensor(RunEntity[CircuitController], SensorEntity):
    """Nächster geplanter Start, unabhängig von der Wetterfreigabe."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, manager: IrrigationManager, circuit: CircuitController) -> None:
        """Sensor anlegen."""
        super().__init__(
            manager, "sensor", circuit, SensorEntityDescription(key="naechster_start")
        )

    @property
    def native_value(self) -> datetime | None:
        """Zeitpunkt."""
        return self.manager.next_start(self.controller.key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Aktuelle Freigabe zum Termin."""
        return {
            "aktuell_freigegeben": all(c.ok for c in self.controller.checks.values()),
            "startzeiten": [
                f"{start:%H:%M}" for start in self.controller.config.start_times
            ],
        }


class SettingsSensor(IrrigationEntity, SensorEntity):
    """Kurzinfo zu den Einstellungen eines Geräts für das Dashboard."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset({MATCH_ALL})

    def __init__(self, manager: IrrigationManager, scope: str) -> None:
        """Sensor anlegen."""
        description = SensorEntityDescription(key="einstellungen")
        super().__init__(manager, "sensor", scope, description)
        self._attr_device_info = device_info(manager, scope)

    @property
    def native_value(self) -> str:
        """Kurzinfo des Geräts, zentral die der allgemeinen Einstellungen."""
        central = self._scope == SCOPE_CENTRAL
        return self.manager.summary.brief("allgemein" if central else self._scope)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Ausgewählte Geräte, zentral dazu die Kurzinfo jedes Bereichs."""
        summary = self.manager.summary
        if self._scope != SCOPE_CENTRAL:
            return {"geraete": summary.devices(self._scope)}
        result = {}
        for step in CENTRAL_STEPS:
            result[step] = summary.brief(step)
            result[f"geraete_{step}"] = summary.devices(step)
        return result


class NextDurationSensor(RunEntity[CircuitController], SensorEntity):
    """Laufzeit der nächsten Bewässerung nach den heutigen Wetterwerten."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_suggested_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 1
    _unrecorded_attributes = frozenset({"anzeige"})

    def __init__(self, manager: IrrigationManager, circuit: CircuitController) -> None:
        """Sensor anlegen."""
        super().__init__(
            manager, "sensor", circuit, SensorEntityDescription(key="naechste_dauer")
        )

    @property
    def native_value(self) -> float:
        """Reine Gießzeit in Sekunden, ohne Pausen."""
        return round(self.controller.next_plan.water)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Zusammensetzung der Laufzeit, dazu der fertige Text für die Karte."""
        plan = self.controller.next_plan
        text = f"**Nächste Dauer:** {plan.text}"
        if plan.notes:
            text += f"<br>{', '.join(plan.notes)}"
        return {
            "mit_pausen": round(plan.total),
            "anpassung": round(plan.percent, 1),
            "anzeige": text,
        }


class RemainingSensor(RunEntity[PumpController], SensorEntity):
    """Restzeit der laufenden Bewässerung."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_suggested_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 1
    _unrecorded_attributes = frozenset({"anzeige"})

    def __init__(self, manager: IrrigationManager, controller: PumpController) -> None:
        """Sensor anlegen."""
        super().__init__(
            manager, "sensor", controller, SensorEntityDescription(key="restzeit")
        )

    @property
    def native_value(self) -> float:
        """Restzeit in Sekunden."""
        return round(self.controller.remaining)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Restzeit als mm:ss."""
        return {"anzeige": clock(self.controller.remaining)}


class ResultSensor(RunEntity[PumpController], SensorEntity):
    """Ergebnis des letzten Vorgangs."""

    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, manager: IrrigationManager, controller: PumpController) -> None:
        """Sensor anlegen."""
        super().__init__(
            manager, "sensor", controller, SensorEntityDescription(key="letztes_ergebnis")
        )
        self._attr_options = [result.value for result in RunResult]

    @property
    def native_value(self) -> str | None:
        """Ergebnis."""
        run = self.controller.data.last_run
        return run.result if run else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Grund und Auslöser."""
        run = self.controller.data.last_run
        if run is None:
            return None
        return {
            "grund": run.reason,
            "ausloeser": run.trigger,
            "messung_unvollstaendig": run.incomplete,
        }
