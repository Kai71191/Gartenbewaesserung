"""Startzeiten eines Kreises als Text, zum Beispiel „05:15, 19:00“."""

from __future__ import annotations

import re

from homeassistant.components.text import TextEntity, TextEntityDescription
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .entity import SettingEntity
from .manager import GartenbewaesserungConfigEntry, IrrigationManager
from .settings import Setting, settings

PARALLEL_UPDATES = 0
TIME = re.compile(r"([01]?\d|2[0-3])[:.]([0-5]\d)")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GartenbewaesserungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Startzeiten je Kreis anlegen."""
    manager = entry.runtime_data
    async_add_entities(
        StartTimesText(manager, item) for item in settings(manager, Platform.TEXT)
    )


class StartTimesText(SettingEntity, TextEntity):
    """Startzeiten, durch Komma getrennt. Leer heißt: kein geplanter Start."""

    _attr_native_max = 255

    def __init__(self, manager: IrrigationManager, setting: Setting) -> None:
        """Textfeld anlegen."""
        super().__init__(manager, setting, TextEntityDescription(key=setting.entity_key))

    @property
    def native_value(self) -> str:
        """Alle Startzeiten."""
        circuit = self.manager.config.circuits[self.setting.form.step]
        return ", ".join(f"{item:%H:%M}" for item in circuit.start_times)

    async def async_set_value(self, value: str) -> None:
        """Startzeiten ändern."""
        times = set()
        for part in re.split(r"[,;\s]+", value.replace("Uhr", " ").strip()):
            if not part:
                continue
            if not (match := TIME.fullmatch(part)):
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="start_times_format"
                )
            times.add(f"{int(match[1]):02}:{match[2]}:00")
        self.save([{"zeit": item} for item in sorted(times)])
