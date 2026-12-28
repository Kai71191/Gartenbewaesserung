"""Bannerbilder der Kreise.

Hochgeladene Bilder werden verkleinert und im Konfigurationsordner abgelegt. So laden sie
auch am Handy schnell und sind in jeder Sicherung von Home Assistant enthalten.
"""

from __future__ import annotations

from collections.abc import Iterable
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.core import HomeAssistant
from PIL import Image, ImageOps

from .const import LOGGER

FOLDER = "gartenbewaesserung_bilder"
PATTERN = "kreis_*.jpg"
MAX_EDGE = 1280


class InvalidPictureError(Exception):
    """Die Datei ist kein lesbares Bild."""


def picture_path(hass: HomeAssistant, name: str) -> Path:
    """Ablageort eines Bildes."""
    return Path(hass.config.path(FOLDER)) / name


def save_upload(hass: HomeAssistant, circuit_id: str, upload_id: str) -> str:
    """Hochgeladenes Bild verkleinern, speichern und den Dateinamen liefern."""
    try:
        with (
            process_uploaded_file(hass, upload_id) as path,
            Image.open(path) as source,
        ):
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
