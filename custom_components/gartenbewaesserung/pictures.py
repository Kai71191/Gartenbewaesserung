"""Bannerbilder der Kreise.

Hochgeladene Bilder werden verkleinert und im Konfigurationsordner abgelegt. So laden sie
auch am Handy schnell und sind in jeder Sicherung von Home Assistant enthalten.
"""

from __future__ import annotations

from base64 import b64encode
from collections.abc import Iterable
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from typing import Any

from homeassistant.components.image_upload import DOMAIN as IMAGE_UPLOAD
from homeassistant.core import HomeAssistant
from homeassistant.helpers.selector import Selector
from PIL import Image, ImageOps
import voluptuous as vol

from .const import LOGGER

FOLDER = "gartenbewaesserung_bilder"
PATTERN = "kreis_*.jpg"
MAX_EDGE = 1280
# Breite zu Höhe, wie die Karte im Dashboard.
ASPECT_RATIO = 4
UPLOADED = re.compile(r"/api/image/serve/([0-9a-f]{32})/")


class InvalidPictureError(Exception):
    """Die Datei ist kein lesbares Bild."""


def picture_path(hass: HomeAssistant, name: str) -> Path:
    """Ablageort eines Bildes."""
    return Path(hass.config.path(FOLDER)) / name


class PictureSelector(Selector[dict[str, Any]]):
    """Bildfeld mit Vorschau und Zuschneiden, gezeichnet von frontend/bildfeld.js.

    Der Wert ist die Adresse des angezeigten Bildes, leer bedeutet kein Bild.
    """

    selector_type = "gartenbewaesserung_bild"
    CONFIG_SCHEMA = vol.Schema({vol.Required("aspect_ratio", default=ASPECT_RATIO): int})

    def __init__(self) -> None:
        """Feld anlegen."""
        super().__init__({})

    def __call__(self, data: Any) -> str:
        """Eingabe prüfen."""
        if not isinstance(data, str):
            raise vol.Invalid("Bildadresse erwartet")
        return data


def preview(hass: HomeAssistant, name: str) -> str | None:
    """Kleine Vorschau eines gespeicherten Bildes als Daten-Adresse."""
    try:
        with Image.open(picture_path(hass, name)) as picture:
            picture.thumbnail((512, 512))
            buffer = BytesIO()
            picture.save(buffer, "JPEG", quality=80)
    except OSError as err:
        LOGGER.warning("Bild %s nicht lesbar: %s", name, err)
        return None
    return f"data:image/jpeg;base64,{b64encode(buffer.getvalue()).decode()}"


async def async_take_upload(hass: HomeAssistant, circuit_id: str, address: str) -> str:
    """Zugeschnittenes Bild aus der Ablage von Home Assistant übernehmen.

    Dort wird es danach gelöscht, damit nichts doppelt liegen bleibt.
    """
    match = UPLOADED.search(address)
    collection = hass.data.get(IMAGE_UPLOAD)
    if match is None or collection is None or match[1] not in collection.data:
        raise InvalidPictureError(f"Unbekanntes Bild: {address[:80]}")
    path = collection.image_dir / match[1] / "original"
    name = await hass.async_add_executor_job(_save, hass, circuit_id, path)
    await collection.async_delete_item(match[1])
    return name


def _save(hass: HomeAssistant, circuit_id: str, path: Path) -> str:
    """Bild verkleinern, speichern und den Dateinamen liefern."""
    try:
        with Image.open(path) as source:
            # Handyfotos speichern die Drehung nur als Hinweis.
            picture = ImageOps.exif_transpose(source).convert("RGB")
            picture.thumbnail((MAX_EDGE, MAX_EDGE))
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as err:
        raise InvalidPictureError(str(err)) from err
    buffer = BytesIO()
    picture.save(buffer, "JPEG", quality=85)
    content = buffer.getvalue()
    # Der Name hängt vom Inhalt ab, so gilt ein neues Bild sofort als Änderung.
    name = f"{circuit_id}_{sha256(content).hexdigest()[:12]}.jpg"
    target = picture_path(hass, name)
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(content)
    return name


def remove_unused(hass: HomeAssistant, used: Iterable[str]) -> None:
    """Ersetzte und entfernte Bilder löschen."""
    folder = Path(hass.config.path(FOLDER))
    keep = set(used)
    try:
        for path in folder.glob(PATTERN):
            if path.name not in keep:
                path.unlink()
        if not keep and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    except OSError as err:
        LOGGER.warning("Alte Bilder konnten nicht gelöscht werden: %s", err)
