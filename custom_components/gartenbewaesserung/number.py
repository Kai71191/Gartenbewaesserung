"""Einstellbare Zahlenwerte."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfPrecipitationDepth,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_DURATION,
    CONF_RAIN_PAST_MAX,
    CONF_RAIN_TODAY_MAX,
    CONF_RAIN_TOMORROW_MAX,
    CONF_TEMP_MIN,
    CONF_WARN_LEVEL,
    MAX_TRANSFER_MINUTES,
    SECTION_CIRCUITS,
    SECTION_TANKS,
    SECTION_TRANSFERS,
    SECTION_WEATHER,
)
from .entity import CentralEntity, RunEntity, TankEntity
from .manager import GartenbewaesserungConfigEntry, IrrigationManager
from .runner import PumpController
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
            *(
                DurationNumber(manager, item, SECTION_CIRCUITS)
                for item in manager.circuits.values()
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
            *(
                WarnLevelNumber(manager, tank_id, tank)
                for tank_id, tank in manager.tanks.tanks.items()
            ),
        ]
    )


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


class LevelNumber(TankEntity, NumberEntity):
    """Berechneten Inhalt von Hand richtigstellen."""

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
