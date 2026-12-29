"""Schalter für zentrale Freigaben."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .circuit import CircuitController
from .const import (
    CONF_AUTO_START,
    CONF_RAIN_PAST_CHECK,
    CONF_RAIN_TODAY_CHECK,
    CONF_RAIN_TOMORROW_CHECK,
    CONF_SOAK,
    CONF_SUN_ADJUST,
    CONF_TAP_WATER,
    CONF_TEMP_ADJUST,
    CONF_TEMP_CHECK,
    CONF_WEEKDAYS,
    SECTION_ADJUST,
    SECTION_CIRCUITS,
    SECTION_RAIN,
    SECTION_TRANSFERS,
    SECTION_WEATHER,
    WEEKDAYS,
    Trigger,
    conf_rain_active,
)
from .entity import CentralEntity, RunEntity, SettingEntity, TankEntity
from .manager import GartenbewaesserungConfigEntry, IrrigationManager
from .settings import Setting, settings
from .tanks import Tank
from .transfer import TransferController

PARALLEL_UPDATES = 0

CHECK_SWITCHES = {
    CONF_TEMP_CHECK: "temperature",
    CONF_RAIN_TODAY_CHECK: "rain_today",
    CONF_RAIN_TOMORROW_CHECK: "rain_tomorrow",
    CONF_RAIN_PAST_CHECK: "rain_past",
}
ADJUST_SWITCHES = {CONF_TEMP_ADJUST: "temperature", CONF_SUN_ADJUST: "sun"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GartenbewaesserungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Schalter anlegen."""
    manager = entry.runtime_data
    async_add_entities(
        [
            ReleaseSwitch(manager),
            TapWaterSwitch(manager),
            *(CheckSwitch(manager, key) for key in CHECK_SWITCHES),
            *(AdjustSwitch(manager, key) for key in ADJUST_SWITCHES),
            *(SoakSwitch(manager, circuit) for circuit in manager.used_circuits),
            *(
                WeekdaySwitch(manager, circuit, day)
                for circuit in manager.used_circuits
                for day in WEEKDAYS
            ),
            *(RainSwitch(manager, *item) for item in manager.rain_tanks.items()),
            *(TransferSwitch(manager, transfer) for transfer in manager.usable_transfers),
            *(
                AutoStartSwitch(manager, transfer)
                for transfer in manager.usable_transfers
                if transfer.config.can_auto_start
            ),
            *(
                SettingSwitch(manager, item)
                for item in settings(manager, Platform.SWITCH)
            ),
        ]
    )


class SettingSwitch(SettingEntity, SwitchEntity):
    """Schalter aus dem Zahnrad-Menü."""

    def __init__(self, manager: IrrigationManager, setting: Setting) -> None:
        """Schalter anlegen."""
        super().__init__(
            manager, setting, SwitchEntityDescription(key=setting.entity_key)
        )

    @property
    def is_on(self) -> bool:
        """Ob die Einstellung eingeschaltet ist."""
        return bool(self.value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Einschalten."""
        self.save(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Ausschalten."""
        self.save(False)


class ReleaseSwitch(CentralEntity, SwitchEntity):
    """Globale Bewässerungsfreigabe."""

    def __init__(self, manager: IrrigationManager) -> None:
        """Schalter anlegen."""
        super().__init__(manager, "switch", SwitchEntityDescription(key="freigabe"))

    @property
    def is_on(self) -> bool:
        """Ob die Bewässerung freigegeben ist."""
        return self.manager.config.general.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Freigeben."""
        self.manager.async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Sperren und laufende Bewässerungen beenden."""
        self.manager.async_set_enabled(False)


class TapWaterSwitch(CentralEntity, SwitchEntity):
    """Bewässern mit Leitungsdruck statt aus den Fässern."""

    def __init__(self, manager: IrrigationManager) -> None:
        """Schalter anlegen."""
        super().__init__(manager, "switch", SwitchEntityDescription(key=CONF_TAP_WATER))

    @property
    def is_on(self) -> bool:
        """Ob Leitungswasser genutzt wird."""
        return self.manager.config.tap_water

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Pumpen sperren, nur noch Ventile schalten."""
        self.manager.async_set_tap_water(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Wieder aus den Fässern bewässern."""
        self.manager.async_set_tap_water(False)


class CheckSwitch(CentralEntity, SwitchEntity):
    """Aktiviert ein Wetterkriterium."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: IrrigationManager, key: str) -> None:
        """Schalter anlegen."""
        super().__init__(manager, "switch", SwitchEntityDescription(key=key))

    @property
    def is_on(self) -> bool:
        """Ob das Kriterium geprüft wird."""
        name = CHECK_SWITCHES[self.entity_description.key]
        return getattr(self.manager.config.weather, name).enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Kriterium prüfen."""
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Kriterium nicht berücksichtigen."""
        self._set(False)

    def _set(self, value: bool) -> None:
        self.manager.async_set_option(
            (SECTION_WEATHER, self.entity_description.key), value
        )


class AdjustSwitch(CentralEntity, SwitchEntity):
    """Schaltet eine Einflussgröße der Wasserautomatik."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: IrrigationManager, key: str) -> None:
        """Schalter anlegen."""
        super().__init__(manager, "switch", SwitchEntityDescription(key=key))

    @property
    def is_on(self) -> bool:
        """Ob die Dauer angepasst wird."""
        name = ADJUST_SWITCHES[self.entity_description.key]
        return getattr(self.manager.config.adjust, name).enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Dauer anpassen."""
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Eingestellte Dauer verwenden."""
        self._set(False)

    def _set(self, value: bool) -> None:
        self.manager.async_set_option(
            (SECTION_ADJUST, self.entity_description.key), value
        )


class SoakSwitch(RunEntity[CircuitController], SwitchEntity):
    """In Etappen gießen. Gilt ab dem nächsten Start."""

    def __init__(self, manager: IrrigationManager, circuit: CircuitController) -> None:
        """Schalter anlegen."""
        super().__init__(
            manager, "switch", circuit, SwitchEntityDescription(key=CONF_SOAK)
        )

    @property
    def is_on(self) -> bool:
        """Ob nach jeder Minute eine Pause folgt."""
        return self.controller.config.soak

    async def async_turn_on(self, **kwargs: Any) -> None:
        """In Etappen gießen."""
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Durchgehend gießen."""
        self._set(False)

    def _set(self, value: bool) -> None:
        self.manager.async_set_option(
            (SECTION_CIRCUITS, self.controller.key, CONF_SOAK), value
        )


class RainSwitch(TankEntity, SwitchEntity):
    """Regen vom Dach in dieses Fass rechnen."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: IrrigationManager, tank_id: str, tank: Tank) -> None:
        """Schalter anlegen."""
        super().__init__(
            manager, "switch", tank_id, tank, SwitchEntityDescription(key="regen")
        )

    @property
    def is_on(self) -> bool:
        """Ob Regen den Inhalt erhöht."""
        return self.manager.config.rain.enabled[self.tank_id]

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Regen einrechnen."""
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Regen nicht einrechnen."""
        self._set(False)

    def _set(self, value: bool) -> None:
        self.manager.async_set_option(
            (SECTION_RAIN, conf_rain_active(self.tank_id)), value
        )


class WeekdaySwitch(RunEntity[CircuitController], SwitchEntity):
    """Bewässerungstag eines Kreises."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, manager: IrrigationManager, circuit: CircuitController, day: str
    ) -> None:
        """Schalter anlegen."""
        super().__init__(
            manager, "switch", circuit, SwitchEntityDescription(key=f"wochentag_{day}")
        )
        self._index = WEEKDAYS.index(day)

    @property
    def is_on(self) -> bool:
        """Ob an diesem Tag automatisch bewässert werden darf."""
        return self._index in self.controller.config.weekdays

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Tag freigeben."""
        self._set(self.controller.config.weekdays | {self._index})

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Tag sperren."""
        self._set(self.controller.config.weekdays - {self._index})

    def _set(self, days: frozenset[int]) -> None:
        self.manager.async_set_option(
            (SECTION_CIRCUITS, self.controller.key, CONF_WEEKDAYS),
            [WEEKDAYS[day] for day in sorted(days)],
        )


class TransferSwitch(RunEntity[TransferController], SwitchEntity):
    """Umpumpen ein- und ausschalten."""

    _unrecorded_attributes = frozenset({"anzeige"})

    def __init__(self, manager: IrrigationManager, transfer: TransferController) -> None:
        """Schalter anlegen."""
        super().__init__(
            manager, "switch", transfer, SwitchEntityDescription(key="aktiv")
        )

    @property
    def is_on(self) -> bool:
        """Ob gerade umgepumpt wird."""
        return self.controller.is_active and not self.controller.is_stopping

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Kurzer Stand für das Dashboard."""
        return {"anzeige": self.controller.summary}

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Umpumpen starten."""
        self.manager.async_start_transfer(self.controller.key, Trigger.MANUAL)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Umpumpen beenden."""
        self.manager.async_stop_transfer(self.controller.key)


class AutoStartSwitch(RunEntity[TransferController], SwitchEntity):
    """Automatisch umpumpen, sobald das Ausgangsfass voll ist."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: IrrigationManager, transfer: TransferController) -> None:
        """Schalter anlegen."""
        super().__init__(
            manager, "switch", transfer, SwitchEntityDescription(key=CONF_AUTO_START)
        )

    @property
    def is_on(self) -> bool:
        """Ob der automatische Start eingeschaltet ist."""
        return self.controller.config.auto_start

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Automatischen Start einschalten."""
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Automatischen Start ausschalten."""
        self._set(False)

    def _set(self, value: bool) -> None:
        self.manager.async_set_option(
            (SECTION_TRANSFERS, self.controller.key, CONF_AUTO_START), value
        )
