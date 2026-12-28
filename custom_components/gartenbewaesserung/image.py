"""Bannerbild eines Kreises für das Dashboard."""

from __future__ import annotations

from homeassistant.components.image import ImageEntity, ImageEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .circuit import CircuitController
from .const import LOGGER
from .entity import RunEntity
from .manager import GartenbewaesserungConfigEntry, IrrigationManager
from .pictures import picture_path

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GartenbewaesserungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Bilder der Kreise anlegen, die eines haben."""
    manager = entry.runtime_data
    async_add_entities(
        CircuitPicture(hass, manager, circuit, circuit.config.picture)
        for circuit in manager.used_circuits
        if circuit.config.picture
    )


class CircuitPicture(RunEntity[CircuitController], ImageEntity):
    """Bild, das den Kreis im Dashboard kennzeichnet."""

    _attr_content_type = "image/jpeg"

    def __init__(
        self,
        hass: HomeAssistant,
        manager: IrrigationManager,
        circuit: CircuitController,
        name: str,
    ) -> None:
        """Bild anlegen."""
        ImageEntity.__init__(self, hass)
        super().__init__(
            manager,
            "image",
            circuit,
            ImageEntityDescription(key="bild", entity_category=EntityCategory.DIAGNOSTIC),
        )
        self._path = picture_path(hass, name)
        self._attr_image_last_updated = dt_util.utcnow()

    async def async_image(self) -> bytes | None:
        """Bilddatei lesen."""
        try:
            return await self.hass.async_add_executor_job(self._path.read_bytes)
        except OSError as err:
            LOGGER.warning("Bild %s nicht lesbar: %s", self._path, err)
            return None
