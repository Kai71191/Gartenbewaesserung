"""Fass ohne Sensoren mit eigener Pumpe und erneutes Umpumpen bei vollem Fass."""

from __future__ import annotations

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
import pytest

from .test_umpumpen import FULL, GUTTER, IBC_TOP, PUMP_TERRACE, garden, switch

__all__ = ["garden"]

EXTRA = "umpumpen_3"
PROPOSED = "switch.pumpe_dachrinne"


@pytest.fixture
def gutter(garden):
    """Zur Anlage kommt das Fass an der Dachrinne mit 600 l und 60 l/min."""
    garden.options["faesser"]["fass_3"] = {
        "verwendet": True,
        "name": "IBC Dachrinne",
        "kapazitaet": 1200,
        "startinhalt": 600,
        "warnschwelle": 0,
    }
    garden.options["umpumpen"][EXTRA] = {
        "name": "Dachrinne → IBC",
        "pumpe": GUTTER,
        "nach": "fass_1",
        "dauer": 20,
        "foerdermenge": 60,
    }
    return garden


def _levels(plant) -> list[int]:
    return [round(float(plant.value(f"sensor.fass_{n}_inhalt"))) for n in (1, 3)]


async def test_umpumpen_von_hand(gutter):
    """Der Schalter pumpt, die Liter ergeben sich aus der Laufzeit."""
    await gutter.setup()
    assert _levels(gutter) == [1000, 600]
    assert (
        gutter.hass.states.get("switch.gartenbewaesserung_umpumpen_3_autostart") is None
    )
    await switch(gutter, EXTRA, True)
    await gutter.advance(120)
    assert gutter.is_on(GUTTER)
    gutter.show()
    assert _levels(gutter) == [pytest.approx(1118, abs=4), pytest.approx(482, abs=4)]
    await switch(gutter, EXTRA, False)
    await gutter.advance(3)
    assert not gutter.is_on(GUTTER)
    assert gutter.value("switch.umpumpen_3_aktiv") == "off"
    assert "zuletzt 1" in gutter.attr("switch.umpumpen_3_aktiv", "anzeige")
    assert sum(_levels(gutter)) == pytest.approx(1600, abs=1)


async def test_nicht_mehr_als_im_fass_ist(gutter):
    """Der Schwimmerschalter stoppt die Pumpe unbemerkt, die Rechnung bleibt richtig."""
    await gutter.setup()
    await switch(gutter, EXTRA, True)
    await gutter.advance(20 * 60 + 10, 2)
    assert not gutter.is_on(GUTTER)
    assert _levels(gutter) == [1600, 0]
    assert float(gutter.value("sensor.umpumpen_3_menge_letzter")) == pytest.approx(600)


async def test_volles_ziel_beendet(gutter):
    """Meldet der IBC voll, geht die Pumpe aus und nicht wieder an."""
    await gutter.setup()
    await switch(gutter, EXTRA, True)
    await gutter.advance(10)
    gutter.set(IBC_TOP, "on")
    await gutter.advance(5)
    assert not gutter.is_on(GUTTER)
    with pytest.raises(ServiceValidationError, match="ist voll"):
        await switch(gutter, EXTRA, True)


async def test_ohne_foerdermenge(gutter):
    """Ohne Angabe wird gepumpt, aber nichts gerechnet."""
    del gutter.options["umpumpen"][EXTRA]["foerdermenge"]
    await gutter.setup()
    await switch(gutter, EXTRA, True)
    await gutter.advance(60)
    assert gutter.is_on(GUTTER)
    assert _levels(gutter) == [1000, 600]
    assert gutter.value("sensor.umpumpen_3_menge_heute") == "unavailable"


async def test_laeuft_neben_dem_vollen_fass(gutter):
    """Das volle Terrassenfass pumpt gleichzeitig ab und lässt diese Pumpe an."""
    await gutter.setup()
    await switch(gutter, EXTRA, True)
    await gutter.advance(5)
    gutter.set(FULL, "on")
    await gutter.advance(12)
    assert gutter.is_on(PUMP_TERRACE)
    assert gutter.is_on(GUTTER)
    with pytest.raises(ServiceValidationError, match="läuft noch"):
        await switch(gutter, "umpumpen_2", True)


async def test_leitungswasser_sperrt(gutter):
    """Auch diese Pumpe darf bei Leitungswasser nicht an."""
    gutter.options["betrieb"] = {"leitungswasser": True}
    await gutter.setup()
    with pytest.raises(ServiceValidationError, match="Leitungswasser"):
        await switch(gutter, EXTRA, True)
    gutter.set(GUTTER, "on")
    await gutter.advance(3)
    assert not gutter.is_on(GUTTER)


async def test_volles_fass_versucht_es_erneut(garden):
    """Bleibt der Schalter belegt, folgt nach fünf Minuten der nächste Lauf."""
    garden.options["umpumpen"]["umpumpen_1"].update({"dauer": 2, "zaehler_nachlauf": 0})
    garden.options["umpumpen"]["umpumpen_1"].pop("kein_durchfluss_zeit", None)
    await garden.setup()
    garden.set(FULL, "on")
    await garden.advance(12)
    assert garden.is_on(PUMP_TERRACE)
    await garden.advance(200)
    assert not garden.is_on(PUMP_TERRACE)
    await garden.advance(260)
    assert garden.is_on(PUMP_TERRACE)
    # Höchstens ein erster Lauf und sechs Wiederholungen.
    await garden.advance(2 * 3600, 5)
    starts = [s for _, entity, s in garden.log if entity == PUMP_TERRACE and s == "on"]
    assert len(starts) == 7
    assert not garden.is_on(PUMP_TERRACE)


async def test_kein_neuer_versuch_nach_stopp_oder_leerem_fass(garden):
    """Von Hand beendet heißt beendet, ein freier Schalter ebenso."""
    await garden.setup()
    garden.set(FULL, "on")
    await garden.advance(12)
    assert garden.is_on(PUMP_TERRACE)
    await switch(garden, "umpumpen_1", False)
    await garden.advance(900, 5)
    assert not garden.is_on(PUMP_TERRACE)
    garden.set(FULL, "off")
    await garden.advance(5)
    garden.set(FULL, "on")
    await garden.advance(12)
    assert garden.is_on(PUMP_TERRACE)


async def test_gesperrter_start_wird_nachgeholt(garden):
    """Fällt die Sperre weg, beginnt das Umpumpen ohne neue Vollmeldung."""
    garden.set(IBC_TOP, "on")
    await garden.setup()
    garden.set(FULL, "on")
    await garden.advance(30)
    assert not garden.is_on(PUMP_TERRACE)
    messages = len(garden.messages)
    await garden.advance(120, 5)
    assert len(garden.messages) == messages
    garden.set(IBC_TOP, "off")
    await garden.advance(25)
    assert garden.is_on(PUMP_TERRACE)


async def test_hinzufuegen_und_entfernen(plant):
    """Zwei vorbelegte Seiten hintereinander, danach Schalter und Füllstand."""
    plant.set(PROPOSED, "off")
    entry = await plant.setup()
    options = plant.hass.config_entries.options
    menu = await options.async_init(entry.entry_id)
    assert menu["menu_options"]["fass_3"] == "Weiteren Wasserbehälter hinzufügen"
    assert "umpumpen_3" not in menu["menu_options"]
    form = await options.async_configure(menu["flow_id"], {"next_step_id": "fass_3"})
    form = await options.async_configure(form["flow_id"], {"startinhalt": 500})
    assert form["step_id"] == "umpumpen_3"
    pump = next(key for key in form["data_schema"].schema if key == "pumpe")
    assert pump.description == {"suggested_value": PROPOSED}
    result = await options.async_configure(form["flow_id"], {"pumpe": PROPOSED})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await plant.advance(5)
    assert plant.value("switch.umpumpen_3_aktiv") == "off"
    assert plant.value("sensor.fass_3_inhalt") == "500.0"
    assert plant.value("sensor.fass_3_kapazitaet") == "1200.0"
    assert plant.value("binary_sensor.fass_3_fuellstand_niedrig") == "off"

    menu = await options.async_init(entry.entry_id)
    assert menu["menu_options"]["fass_3"] == "Wasserbehälter: IBC Dachrinne"
    assert menu["menu_options"]["umpumpen_3"] == "Umpumpen: Dachrinne → IBC"
    form = await options.async_configure(menu["flow_id"], {"next_step_id": "fass_3"})
    result = await options.async_configure(form["flow_id"], {"verwendet": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await plant.advance(5)
    assert plant.hass.states.get("switch.gartenbewaesserung_umpumpen_3_aktiv") is None
    assert plant.hass.states.get("sensor.gartenbewaesserung_fass_3_inhalt") is None
