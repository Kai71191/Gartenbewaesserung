"""Binärsensoren."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CheckKey
from .entity import CentralEntity, RunEntity, TankEntity
from .manager import GartenbewaesserungConfigEntry, IrrigationManager
from .models import LevelSensorConfig
from .runner import PumpController
from .tanks import Tank

PARALLEL_UPDATES = 0

CENTRAL_CHECKS: dict[str, CheckKey] = {
    "temperatur_erfuellt": CheckKey.TEMPERATURE,
    "niederschlag_heute_erfuellt": CheckKey.RAIN_TODAY,
    "niederschlag_morgen_erfuellt": CheckKey.RAIN_TOMORROW,
    "niederschlag_24h_erfuellt": CheckKey.RAIN_PAST,
}


@dataclass(frozen=True, kw_only=True)
class CentralBinaryDescription(BinarySensorEntityDescription):
    """Zentraler Binärsensor."""

    value: Callable[[IrrigationManager], bool]
    attributes: Callable[[IrrigationManager], dict[str, Any]] | None = None


@dataclass(frozen=True, kw_only=True)
class RunBinaryDescription(BinarySensorEntityDescription):
    """Binärsensor eines Kreises."""

    value: Callable[[Any], bool]
    attributes: Callable[[Any], dict[str, Any]] | None = None


@dataclass(frozen=True, kw_only=True)
class TankBinaryDescription(BinarySensorEntityDescription):
    """Binärsensor eines Fasses."""

    value: Callable[[Tank], bool | None]
    attributes: Callable[[Tank], dict[str, Any]] | None = None


CENTRAL_SENSORS: tuple[CentralBinaryDescription, ...] = (
    CentralBinaryDescription(
        key="wetterfreigabe", value=lambda manager: manager.weather_released
    ),
    CentralBinaryDescription(
        key="gesamtfreigabe", value=lambda manager: manager.released
    ),
    CentralBinaryDescription(
        key="sammelstoerung",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda manager: any(c.data.faults for c in manager.controllers),
        attributes=lambda manager: {
            "stoerungen": [
                f"{controller.config.name}: {fault.text}"
                for controller in manager.controllers
                for fault in controller.data.faults
            ]
        },
    ),
)

FAULT = RunBinaryDescription(
    key="stoerung",
    device_class=BinarySensorDeviceClass.PROBLEM,
    value=lambda run: bool(run.data.faults),
    attributes=lambda run: {
        "stoerungen": [
            {"meldung": fault.text, "zeitpunkt": fault.time.isoformat()}
            for fault in run.data.faults
        ]
    },
)

CIRCUIT_SENSORS: tuple[RunBinaryDescription, ...] = (
    RunBinaryDescription(
        key="laeuft",
        device_class=BinarySensorDeviceClass.RUNNING,
        value=lambda circuit: circuit.is_running,
    ),
    RunBinaryDescription(
        key="freigabe",
        value=lambda circuit: all(check.ok for check in circuit.checks.values()),
    ),
    FAULT,
)


TANK_SENSORS: tuple[TankBinaryDescription, ...] = (
    TankBinaryDescription(
        key="fuellstand_niedrig",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda tank: tank.low,
    ),
    TankBinaryDescription(
        key="unplausibel",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda tank: tank.implausible,
        attributes=lambda tank: {"widersprueche": tank.status.issues},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GartenbewaesserungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Binärsensoren anlegen."""
    manager = entry.runtime_data
    entities: list[BinarySensorEntity] = [
        CheckSensor(manager, key, check) for key, check in CENTRAL_CHECKS.items()
    ]
    entities += [CentralBinarySensor(manager, item) for item in CENTRAL_SENSORS]
    entities += [
        RunBinarySensor(manager, circuit, item)
        for circuit in manager.used_circuits
        for item in CIRCUIT_SENSORS
    ]
    entities += [
        RunBinarySensor(manager, transfer, FAULT) for transfer in manager.usable_transfers
    ]
    for tank_id, tank in manager.tanks.tanks.items():
        entities += [
            TankBinarySensor(manager, tank_id, tank, item) for item in TANK_SENSORS
        ]
        entities += [
            LevelSensor(manager, tank_id, tank, sensor) for sensor in tank.config.sensors
        ]
    async_add_entities(entities)


class CheckSensor(CentralEntity, BinarySensorEntity):
    """Ein zentrales Freigabekriterium.

    Nicht berücksichtigte Kriterien sperren nicht und stehen deshalb auf „an“. Das
    Attribut „bewertung“ kennzeichnet sie.
    """

    def __init__(self, manager: IrrigationManager, key: str, check: CheckKey) -> None:
        """Sensor anlegen."""
        super().__init__(manager, "binary_sensor", BinarySensorEntityDescription(key=key))
        self._check = check

    @property
    def is_on(self) -> bool:
        """Ob das Kriterium nicht sperrt."""
        return self.manager.central_checks[self._check].ok

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Bewertung mit Mess- und Grenzwert."""
        check = self.manager.central_checks[self._check]
        attributes: dict[str, Any] = {
            "bewertung": check.status.value,
            "hinweis": check.text,
        }
        if check.limit is not None:
            attributes |= {"wert": check.value, "grenzwert": check.limit}
        return attributes


class CentralBinarySensor(CentralEntity, BinarySensorEntity):
    """Zusammenfassung über alle Kreise."""

    entity_description: CentralBinaryDescription

    def __init__(
        self, manager: IrrigationManager, description: CentralBinaryDescription
    ) -> None:
        """Sensor anlegen."""
        super().__init__(manager, "binary_sensor", description)

    @property
    def is_on(self) -> bool:
        """Zustand."""
        return self.entity_description.value(self.manager)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Einzelheiten."""
        attributes = self.entity_description.attributes
        return attributes(self.manager) if attributes else None


class RunBinarySensor(RunEntity[Any], BinarySensorEntity):
    """Binärsensor eines Kreises."""

    entity_description: RunBinaryDescription

    def __init__(
        self,
        manager: IrrigationManager,
        controller: PumpController,
        description: RunBinaryDescription,
    ) -> None:
        """Sensor anlegen."""
        super().__init__(manager, "binary_sensor", controller, description)

    @property
    def is_on(self) -> bool:
        """Zustand."""
        return self.entity_description.value(self.controller)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Einzelheiten."""
        attributes = self.entity_description.attributes
        return attributes(self.controller) if attributes else None


class TankBinarySensor(TankEntity, BinarySensorEntity):
    """Binärsensor eines Fasses."""

    entity_description: TankBinaryDescription
    _unrecorded_attributes = frozenset({"widersprueche"})

    def __init__(
        self,
        manager: IrrigationManager,
        tank_id: str,
        tank: Tank,
        description: TankBinaryDescription,
    ) -> None:
        """Sensor anlegen."""
        super().__init__(manager, "binary_sensor", tank_id, tank, description)

    @property
    def is_on(self) -> bool | None:
        """Zustand."""
        return self.entity_description.value(self.tank)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Einzelheiten."""
        attributes = self.entity_description.attributes
        return attributes(self.tank) if attributes else None


class LevelSensor(TankEntity, BinarySensorEntity):
    """Zustand eines diskreten Füllstandssensors."""

    def __init__(
        self,
        manager: IrrigationManager,
        tank_id: str,
        tank: Tank,
        sensor: LevelSensorConfig,
    ) -> None:
        """Sensor anlegen."""
        super().__init__(
            manager,
            "binary_sensor",
            tank_id,
            tank,
            BinarySensorEntityDescription(key=f"sensor_{sensor.key}"),
        )
        self._sensor = sensor

    @property
    def is_on(self) -> bool | None:
        """Ob am Sensor Wasser ansteht."""
        return self.tank.status.levels.get(self._sensor.key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Schaltpunkt in Litern."""
        return {"schaltpunkt": self._sensor.point}
