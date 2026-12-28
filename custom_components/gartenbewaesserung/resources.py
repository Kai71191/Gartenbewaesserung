"""Eigenes Formularfeld für die Oberfläche."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN, LOGGER

FILE = Path(__file__).parent / "frontend" / "bildfeld.js"
ADDRESS = f"/{DOMAIN}/{FILE.name}"


async def async_register_field(hass: HomeAssistant) -> None:
    """Bildfeld ausliefern. Ohne das Feld läuft die Steuerung trotzdem."""
    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(ADDRESS, str(FILE), cache_headers=True)]
        )
        # Erst hier laden: Ein Fehler darin darf die Integration nicht aufhalten.
        from homeassistant.components import frontend  # noqa: PLC0415

        integration = await async_get_integration(hass, DOMAIN)
        if frontend.DATA_EXTRA_MODULE_URL in hass.data:
            # Mit der Version in der Adresse lädt der Browser nach Updates neu.
            url = f"{ADDRESS}?v={integration.version}"
            frontend.add_extra_js_url(hass, url)
    except Exception:
        LOGGER.warning("Das Bildfeld steht nicht zur Verfügung", exc_info=True)
