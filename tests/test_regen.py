"""Regen vom Dach in die Fässer rechnen."""

from __future__ import annotations

from homeassistant.data_entry_flow import FlowResultType
import pytest

GAUGE = "sensor.regenmesser"
LEVEL = "sensor.fass_2_inhalt"


@pytest.fixture
def rain(plant):
    """300-l-Fass mit 100 l, 40 m² Dach. Das große Fass rechnet ohne Regen."""
    plant.set(GAUGE, 3, "mm")
    for key, level in (("fass_1", 1000), ("fass_2", 100)):
        tank = plant.options["faesser"][key]
        del tank["inhalt_entitaet"]
        tank["startinhalt"] = level
    plant.options["regen"] = {
        "regenmesser": GAUGE,
        "fass_1_regen": False,
        "fass_1_dachflaeche": 25,
        "fass_2_regen": True,
        "fass_2_dachflaeche": 40,
    }
    return plant


async def _measure(plant, *values) -> None:
    for value in values:
        plant.set(GAUGE, value)
        await plant.settle()


def _level(plant, entity: str = LEVEL) -> float:
    return float(plant.value(entity))


async def test_anstieg_fuellt_nur_das_gewaehlte_fass(rain):
    """Der Stand beim Einrichten zählt nicht, jeder Anstieg danach schon."""
    await rain.setup()
    assert _level(rain) == 100
    await _measure(rain, 3.5, 4)
    assert _level(rain) == pytest.approx(140)
    assert _level(rain, "sensor.fass_2_regen_heute") == pytest.approx(40)
    assert _level(rain, "sensor.fass_1_inhalt") == 1000


async def test_ruecksetzen_um_ein_uhr(rain):
    """Nach dem Zurücksetzen zählt der neue Tag von null an."""
    await rain.setup()
    await _measure(rain, 4)
    rain.freezer.move_to("2026-06-16 01:00:00+02:00")
    await _measure(rain, 0)
    assert _level(rain) == pytest.approx(140)
    assert _level(rain, "sensor.fass_2_regen_heute") == 0
    rain.freezer.move_to("2026-06-16 03:00:00+02:00")
    await _measure(rain, 1, 2.5)
    assert _level(rain) == pytest.approx(240)
    assert _level(rain, "sensor.fass_2_regen_heute") == pytest.approx(100)


async def test_ruecksetzen_ohne_null(rain):
    """Regnet es beim Zurücksetzen, ist der erste neue Wert schon größer als null."""
    await rain.setup()
    await _measure(rain, 0.5)
    assert _level(rain) == pytest.approx(120)


@pytest.mark.parametrize(
    "values", [("unavailable", 3), ("unknown", 0, 3), (0, 3), (2.8, 3), (400, 3)]
)
async def test_aussetzer_zaehlen_nicht(rain, values):
    """Ausfall, kurze Null, kleine Korrektur und Messfehler sind kein Regen."""
    await rain.setup()
    await _measure(rain, *values)
    assert _level(rain) == pytest.approx(100, abs=8.1)
    await _measure(rain, 4)
    assert _level(rain) == pytest.approx(140, abs=8.1)


async def test_ueberlauf(rain):
    """Mehr als die Kapazität passt nicht hinein."""
    await rain.setup()
    await _measure(rain, 23)
    assert _level(rain) == 300
    assert _level(rain, "sensor.fass_2_regen_heute") == 200


async def test_regen_waehrend_des_neustarts(rain):
    """Der letzte Stand ist gespeichert, der Anstieg wird nachgeholt."""
    await rain.setup()
    await _measure(rain, 4)
    await rain.unload()
    rain.set(GAUGE, 5)
    assert await rain.hass.config_entries.async_setup(rain.entry.entry_id)
    await rain.advance(2)
    assert _level(rain) == pytest.approx(180)
    assert _level(rain, "sensor.fass_2_regen_heute") == pytest.approx(80)


async def test_schalter_und_flaeche_ueber_entitaeten(rain):
    """Abgeschaltet ändert Regen nichts und wird später nicht nachgeholt."""
    await rain.setup()
    call = rain.hass.services.async_call
    switch = {"entity_id": "switch.gartenbewaesserung_fass_2_regen"}
    await call("switch", "turn_off", switch, blocking=True)
    await _measure(rain, 5)
    await call("switch", "turn_on", switch, blocking=True)
    assert _level(rain) == 100
    await call(
        "number",
        "set_value",
        {"entity_id": "number.gartenbewaesserung_fass_2_dachflaeche", "value": 10},
        blocking=True,
    )
    await _measure(rain, 6)
    assert _level(rain) == pytest.approx(110)


async def test_ohne_regenmesser_keine_entitaeten(plant):
    """Nach dem Update bleibt alles wie bisher."""
    await plant.setup()
    states = plant.hass.states
    assert states.get("switch.gartenbewaesserung_fass_2_regen") is None
    assert states.get("number.gartenbewaesserung_fass_2_dachflaeche") is None


async def test_einstellungsseite(rain):
    """Fehlende und unpassende Angaben werden gemeldet, sonst wird gespeichert."""
    rain.options.pop("regen")
    rain.options["faesser"]["fass_1"]["inhalt_entitaet"] = "sensor.fass_1"
    rain.set("sensor.staerke", 1, "mm/h")
    entry = await rain.setup()
    options = rain.hass.config_entries.options
    menu = await options.async_init(entry.entry_id)
    form = await options.async_configure(menu["flow_id"], {"next_step_id": "regen"})
    assert form["description_placeholders"]["fass_2"] == "Kleines Fass"

    async def send(gauge, first, second):
        data = {
            "fass_1": {"fass_1_regen": first[0], "fass_1_dachflaeche": first[1]},
            "fass_2": {"fass_2_regen": second[0], "fass_2_dachflaeche": second[1]},
        }
        if gauge:
            data["regenmesser"] = gauge
        return await options.async_configure(form["flow_id"], data)

    off, on = (False, 0), (True, 40)
    assert (await send(None, off, on))["errors"] == {"regenmesser": "entity_required"}
    result = await send("sensor.staerke", off, on)
    assert result["errors"] == {"regenmesser": "rain_unit"}
    result = await send(GAUGE, off, (True, 0))
    assert result["errors"] == {"base": "roof_area_missing"}
    result = await send(GAUGE, on, off)
    assert result["errors"] == {"base": "rain_measured_tank"}
    result = await send(GAUGE, off, on)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await rain.advance(3)
    await _measure(rain, 4)
    assert _level(rain) == pytest.approx(140)
    states = rain.hass.states
    assert states.get("switch.gartenbewaesserung_fass_1_regen") is None
