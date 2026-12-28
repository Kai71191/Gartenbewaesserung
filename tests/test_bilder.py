"""Bannerbilder der Kreise."""

from __future__ import annotations

from uuid import uuid4

from homeassistant.components.image import async_get_image
from homeassistant.data_entry_flow import FlowResultType
from PIL import Image
import pytest

from custom_components.gartenbewaesserung.pictures import FOLDER

from .test_oberflaeche import circuit_input

ENTITY = "image.gartenbewaesserung_kreis_1_bild"


class _Collection:
    """Bilderablage von Home Assistant."""

    def __init__(self, folder):
        self.image_dir = folder
        self.data = {}

    def add(self, content) -> str:
        """Bild ablegen und seine Adresse liefern."""
        key = uuid4().hex
        path = self.image_dir / key / "original"
        path.parent.mkdir(parents=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            content.save(path, "PNG")
        self.data[key] = {}
        return f"/api/image/serve/{key}/original"

    async def async_delete_item(self, key):
        """Eintrag entfernen."""
        del self.data[key]


@pytest.fixture
def uploads(plant, tmp_path):
    """Hochgeladene Dateien bereitstellen, ohne den Weg über HTTP."""
    plant.hass.config.config_dir = str(tmp_path)
    collection = _Collection(tmp_path / "image")
    plant.hass.data["image_upload"] = collection
    return collection


async def _shown(plant):
    """Bild, das im Formular vorausgewählt ist."""
    options = plant.hass.config_entries.options
    result = await options.async_init(plant.entry.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "kreis_1"})
    return _suggested(result)


def _suggested(result):
    key = next(k for k in result["data_schema"].schema if k == "bild_hochladen")
    return (key.description or {}).get("suggested_value")


async def _save(plant, **changes):
    options = plant.hass.config_entries.options
    result = await options.async_init(plant.entry.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "kreis_1"})
    result = await options.async_configure(
        result["flow_id"], circuit_input(1) | {"name": "Beeren"} | changes
    )
    if result["type"] is FlowResultType.CREATE_ENTRY:
        await plant.advance(3)
    return result


def _files(tmp_path):
    folder = tmp_path / FOLDER
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


async def test_bild_hochladen_ersetzen_entfernen(plant, uploads, tmp_path):
    """Es liegt immer nur das aktuelle Bild im Ordner."""
    entry = await plant.setup()
    assert plant.hass.states.get(ENTITY) is None
    await _save(plant, bild_hochladen=uploads.add(Image.new("RGBA", (4000, 1000), "red")))
    first = _files(tmp_path)
    assert first == [entry.options["kreise"]["kreis_1"]["bild"]]
    assert plant.hass.states.get(ENTITY).state not in ("unknown", "unavailable")
    image = await async_get_image(plant.hass, ENTITY)
    assert image.content_type == "image/jpeg"
    with Image.open(tmp_path / FOLDER / first[0]) as saved:
        assert saved.size == (1280, 320)

    # Speichern mit dem angezeigten Bild behält das Bild.
    shown = await _shown(plant)
    assert shown.startswith("data:image/jpeg;base64,")
    await _save(plant, name="Himbeeren", bild_hochladen=shown)
    assert _files(tmp_path) == first
    assert entry.options["kreise"]["kreis_1"]["name"] == "Himbeeren"

    await _save(plant, bild_hochladen=uploads.add(Image.new("RGB", (800, 200), "blue")))
    assert len(_files(tmp_path)) == 1
    assert _files(tmp_path) != first

    assert not uploads.data

    await _save(plant)
    assert await _shown(plant) is None
    assert _files(tmp_path) == []
    assert plant.hass.states.get(ENTITY) is None


async def test_unbrauchbare_datei(plant, uploads, tmp_path):
    """Keine Bilddatei: Hinweis am Feld, nichts gespeichert."""
    entry = await plant.setup()
    before = dict(entry.options)
    result = await _save(plant, bild_hochladen=uploads.add(b"kein Bild"))
    assert result["errors"] == {"bild_hochladen": "invalid_picture"}
    result = await _save(plant, bild_hochladen=f"/api/image/serve/{uuid4().hex}/original")
    assert result["errors"] == {"bild_hochladen": "invalid_picture"}
    assert entry.options == before
    assert _files(tmp_path) == []


async def test_bild_uebersteht_fehler_in_anderem_feld(plant, uploads):
    """Nach einer Korrektur muss das Bild nicht noch einmal hochgeladen werden."""
    entry = await plant.setup()
    result = await _save(
        plant,
        pumpe="input_boolean.ventil_1a",
        bild_hochladen=uploads.add(Image.new("RGB", (800, 200), "blue")),
    )
    assert result["type"] is FlowResultType.FORM
    shown = _suggested(result)
    assert shown.startswith("data:")
    await plant.hass.config_entries.options.async_configure(
        result["flow_id"], circuit_input(1) | {"bild_hochladen": shown}
    )
    await plant.advance(3)
    assert entry.options["kreise"]["kreis_1"]["bild"]


async def test_loeschen_der_integration_raeumt_bilder_auf(plant, uploads, tmp_path):
    """Mit dem Eintrag verschwindet auch der Ordner."""
    entry = await plant.setup()
    await _save(plant, bild_hochladen=uploads.add(Image.new("RGB", (800, 200), "blue")))
    assert await plant.hass.config_entries.async_remove(entry.entry_id)
    assert not (tmp_path / FOLDER).exists()


async def test_hochkant_foto_wird_gedreht(plant, uploads, tmp_path):
    """Die Drehung aus den Bilddaten wird übernommen."""
    await plant.setup()
    path = tmp_path / "quer.jpg"
    photo = Image.new("RGB", (400, 200), "green")
    exif = photo.getexif()
    exif[0x0112] = 6
    photo.save(path, exif=exif)
    await _save(plant, bild_hochladen=uploads.add(path.read_bytes()))
    with Image.open(tmp_path / FOLDER / _files(tmp_path)[0]) as saved:
        assert saved.size == (200, 400)
