"""Einstellbare Zahlenwerte."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    Platform,
    UnitOfArea,
    UnitOfPrecipitationDepth,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .circuit import CircuitController
from .const import (
    CONF_DURATION,
    CONF_MIN_DURATION,
    CONF_RAIN_PAST_MAX,
    CONF_RAIN_TODAY_MAX,
    CONF_RAIN_TOMORROW_MAX,
    CONF_SOAK_PAUSE,
    CONF_SUN_NORMAL,
    CONF_SUN_STEP,
    CONF_TEMP_MIN,
    CONF_TEMP_NORMAL,
    CONF_TEMP_STEP,
    CONF_WARN_LEVEL,
    MAX_TRANSFER_MINUTES,
    SECTION_ADJUST,
    SECTION_CIRCUITS,
    SECTION_RAIN,
    SECTION_TANKS,
    SECTION_TRANSFERS,
    SECTION_WEATHER,
    conf_roof_area,
)
from .entity import CentralEntity, RunEntity, SettingEntity, TankEntity
from .manager import GartenbewaesserungConfigEntry, IrrigationManager
from .runner import PumpController
from .settings import UNITS, Setting, settings
from .tanks import Tank

PARALLEL_UPDATES = 0


def _rain(key: str) -> NumberEntityDescription:
    return NumberEntityDescription(
        key=key,
        device_class=NumberDeviceClass.PRECIPITATION,
        native_unit_of_measurement=UnitOfPrecipitationDepth.MILLIMETERS,
        native_min_value=0.1,
        native_max_value=200,
        native_step=0.1,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    )


LIMITS: dict[str, tuple[NumberEntityDescription, str]] = {
    CONF_TEMP_MIN: (
        NumberEntityDescription(
            key=CONF_TEMP_MIN,
            device_class=NumberDeviceClass.TEMPERATURE,
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            native_min_value=-20,
            native_max_value=50,
            native_step=0.5,
            mode=NumberMode.BOX,
            entity_category=EntityCategory.CONFIG,
        ),
        "temperature",
    ),
    CONF_RAIN_TODAY_MAX: (_rain(CONF_RAIN_TODAY_MAX), "rain_today"),
    CONF_RAIN_TOMORROW_MAX: (_rain(CONF_RAIN_TOMORROW_MAX), "rain_tomorrow"),
    CONF_RAIN_PAST_MAX: (_rain(CONF_RAIN_PAST_MAX), "rain_past"),
}


def _factor(key: str, unit: str, maximum: float) -> NumberEntityDescription:
    return NumberEntityDescription(
        key=key,
        native_unit_of_measurement=unit,
        native_min_value=0,
        native_max_value=maximum,
        native_step=0.5,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    )


# Einflussgröße und Feld in der Konfiguration der Wasserautomatik.
FACTORS: tuple[tuple[NumberEntityDescription, str, str], ...] = (
    (
        _factor(CONF_TEMP_NORMAL, UnitOfTemperature.CELSIUS, 45),
        "temperature",
        "normal",
    ),
    (_factor(CONF_TEMP_STEP, PERCENTAGE, 50), "temperature", "step"),
    (_factor(CONF_SUN_NORMAL, UnitOfTime.HOURS, 24), "sun", "normal"),
    (_factor(CONF_SUN_STEP, PERCENTAGE, 50), "sun", "step"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GartenbewaesserungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Zahlenwerte anlegen."""
    manager = entry.runtime_data
    async_add_entities(
        [
            *(LimitNumber(manager, *item) for item in LIMITS.values()),
            *(FactorNumber(manager, *item) for item in FACTORS),
            *(
                DurationNumber(manager, item, SECTION_CIRCUITS)
                for item in manager.used_circuits
            ),
            *(
                kind(manager, item)
                for item in manager.used_circuits
                for kind in (MinDurationNumber, SoakPauseNumber)
            ),
            *(
                DurationNumber(manager, item, SECTION_TRANSFERS)
                for item in manager.usable_transfers
            ),
            *(
                LevelNumber(manager, tank_id, tank)
                for tank_id, tank in manager.tanks.tanks.items()
                if tank.calculated
            ),
            *(RoofAreaNumber(manager, *item) for item in manager.rain_tanks.items()),
            *(
                WarnLevelNumber(manager, tank_id, tank)
                for tank_id, tank in manager.tanks.tanks.items()
            ),
            *(
                SettingNumber(manager, item)
                for item in settings(manager, Platform.NUMBER)
            ),
        ]
    )


class SettingNumber(SettingEntity, NumberEntity):
    """Zahl aus dem Zahnrad-Menü mit denselben Grenzen wie dort."""

    _attr_mode = NumberMode.BOX

    def __init__(self, manager: IrrigationManager, setting: Setting) -> None:
        """Zahlenwert anlegen."""
        super().__init__(
            manager, setting, NumberEntityDescription(key=setting.entity_key)
        )
        config = setting.field.selector.config
        step = config.get("step", 1)
        self._attr_native_min_value = config["min"]
        self._attr_native_max_value = config["max"]
        self._attr_native_step = 0.001 if step == "any" else step
        unit = config.get("unit_of_measurement")
        self._attr_native_unit_of_measurement = UNITS.get(unit, unit)

    @property
    def native_value(self) -> float:
        """Eingestellter Wert."""
        return self.value

    async def async_set_native_value(self, value: float) -> None:
        """Wert ändern."""
        self.save(value)


class LimitNumber(CentralEntity, NumberEntity):
    """Zentraler Wettergrenzwert."""

    def __init__(
        self,
        manager: IrrigationManager,
        description: NumberEntityDescription,
        check: str,
    ) -> None:
        """Zahlenwert anlegen."""
        super().__init__(manager, "number", description)
        self._check = check

    @property
    def native_value(self) -> float:
        """Grenzwert."""
        return getattr(self.manager.config.weather, self._check).limit

    async def async_set_native_value(self, value: float) -> None:
        """Grenzwert ändern."""
        self.manager.async_set_option(
            (SECTION_WEATHER, self.entity_description.key), value
        )


class FactorNumber(CentralEntity, NumberEntity):
    """Normalwert oder Änderung je Einheit in der Wasserautomatik."""

    def __init__(
        self,
        manager: IrrigationManager,
        description: NumberEntityDescription,
        factor: str,
        field: str,
    ) -> None:
        """Zahlenwert anlegen."""
        super().__init__(manager, "number", description)
        self._factor = factor
        self._field = field

    @property
    def native_value(self) -> float:
        """Eingestellter Wert."""
        return getattr(getattr(self.manager.config.adjust, self._factor), self._field)

    async def async_set_native_value(self, value: float) -> None:
        """Wert ändern."""
        self.manager.async_set_option(
            (SECTION_ADJUST, self.entity_description.key), value
        )


class DurationNumber(RunEntity[PumpController], NumberEntity):
    """Dauer. Gilt ab dem nächsten Start."""

    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = 1
    _attr_native_step = 0.5
    _attr_mode = NumberMode.BOX

    def __init__(
        self, manager: IrrigationManager, controller: PumpController, section: str
    ) -> None:
        """Zahlenwert anlegen."""
        key = "dauer_umpumpen" if section == SECTION_TRANSFERS else CONF_DURATION
        super().__init__(
            manager,
            "number",
            controller,
            NumberEntityDescription(key=CONF_DURATION, translation_key=key),
        )
        self._section = section

    @property
    def native_max_value(self) -> float:
        """Bei Kreisen nie länger als die maximale Sicherheitslaufzeit."""
        if self._section == SECTION_TRANSFERS:
            return MAX_TRANSFER_MINUTES
        return self.controller.config.max_runtime

    @property
    def native_value(self) -> float:
        """Dauer in Minuten."""
        return self.controller.config.duration

    async def async_set_native_value(self, value: float) -> None:
        """Dauer ändern."""
        self.manager.async_set_option(
            (self._section, self.controller.key, CONF_DURATION), value
        )


class MinDurationNumber(RunEntity[CircuitController], NumberEntity):
    """Kürzeste Dauer, auf die die Wasserautomatik verkürzt."""

    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = 0.5
    _attr_native_step = 0.5
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: IrrigationManager, circuit: CircuitController) -> None:
        """Zahlenwert anlegen."""
        super().__init__(
            manager, "number", circuit, NumberEntityDescription(key=CONF_MIN_DURATION)
        )

    @property
    def native_max_value(self) -> float:
        """Nie länger als die maximale Sicherheitslaufzeit."""
        return self.controller.config.max_runtime

    @property
    def native_value(self) -> float:
        """Mindestzeit in Minuten."""
        return self.controller.config.min_duration

    async def async_set_native_value(self, value: float) -> None:
        """Mindestzeit ändern."""
        self.manager.async_set_option(
            (SECTION_CIRCUITS, self.controller.key, CONF_MIN_DURATION), value
        )


class SoakPauseNumber(RunEntity[CircuitController], NumberEntity):
    """Pause zwischen zwei Etappen. Gilt ab dem nächsten Start."""

    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_native_min_value = 5
    _attr_native_max_value = 600
    _attr_native_step = 5
    _attr_mode = NumberMode.BOX

    def __init__(self, manager: IrrigationManager, circuit: CircuitController) -> None:
        """Zahlenwert anlegen."""
        super().__init__(
            manager, "number", circuit, NumberEntityDescription(key=CONF_SOAK_PAUSE)
        )

    @property
    def native_value(self) -> float:
        """Pause in Sekunden."""
        return self.controller.config.soak_pause

    async def async_set_native_value(self, value: float) -> None:
        """Pause ändern."""
        self.manager.async_set_option(
            (SECTION_CIRCUITS, self.controller.key, CONF_SOAK_PAUSE), value
        )


class WarnLevelNumber(TankEntity, NumberEntity):
    """Schwelle für die Warnung „Füllstand niedrig“."""

    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_native_min_value = 0
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: IrrigationManager, tank_id: str, tank: Tank) -> None:
        """Zahlenwert anlegen."""
        super().__init__(
            manager, "number", tank_id, tank, NumberEntityDescription(key=CONF_WARN_LEVEL)
        )

    @property
    def native_max_value(self) -> float:
        """Höchstens die Kapazität."""
        return self.tank.config.capacity

    @property
    def native_value(self) -> float:
        """Schwelle in Litern."""
        return self.tank.config.warn_level

    async def async_set_native_value(self, value: float) -> None:
        """Schwelle ändern."""
        self.manager.async_set_option(
            (SECTION_TANKS, self.tank_id, CONF_WARN_LEVEL), value
        )


class RoofAreaNumber(TankEntity, NumberEntity):
    """Dachfläche, die in dieses Fass entwässert."""

    _attr_native_unit_of_measurement = UnitOfArea.SQUARE_METERS
    _attr_native_min_value = 0
    _attr_native_max_value = 2000
    _attr_native_step = 0.5
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: IrrigationManager, tank_id: str, tank: Tank) -> None:
        """Zahlenwert anlegen."""
        super().__init__(
            manager, "number", tank_id, tank, NumberEntityDescription(key="dachflaeche")
        )

    @property
    def native_value(self) -> float:
        """Fläche in m²."""
        return self.manager.config.rain.area[self.tank_id]

    async def async_set_native_value(self, value: float) -> None:
        """Fläche ändern."""
        self.manager.async_set_option((SECTION_RAIN, conf_roof_area(self.tank_id)), value)


class LevelNumber(TankEntity, NumberEntity):
    """Berechneten Inhalt von Hand richtigstellen."""

    _amount = True
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_native_min_value = 0
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, manager: IrrigationManager, tank_id: str, tank: Tank) -> None:
        """Zahlenwert anlegen."""
        super().__init__(
            manager, "number", tank_id, tank, NumberEntityDescription(key="inhalt")
        )

    @property
    def native_max_value(self) -> float:
        """Höchstens die Kapazität."""
        return self.tank.config.capacity

    @property
    def native_value(self) -> float | None:
        """Inhalt in Litern."""
        content = self.tank.content
        return None if content is None else round(content)

    async def async_set_native_value(self, value: float) -> None:
        """Inhalt setzen."""
        self.manager.async_set_level(self.tank_id, value)
