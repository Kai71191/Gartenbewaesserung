"""Dauer nach Temperatur und Sonnenstunden."""

from __future__ import annotations

from homeassistant.data_entry_flow import FlowResultType
import pytest

SUN = "sensor.sonne"


@pytest.fixture
def auto(plant):
    """Beide Anpassungen eingeschaltet, 30 °C und 12 Stunden Sonne."""
    plant.set("sensor.temperatur", 30, "°C")
    plant.set(SUN, 12, "h")
    plant.options["wasserautomatik"] = {
        "temperatur_anpassen": True,
        "sonne_anpassen": True,
        "sonne_entitaet": SUN,
    }
    plant.options["kreise"]["kreis_1"].update({"dauer": 10, "mindestdauer": 4})
    return plant


def _minutes(plant) -> float:
    return float(plant.value("sensor.kreis_1_naechste_dauer"))


async def test_ist_zuerst_aus(plant):
    """Nach dem Update ändert sich nichts, auch nicht bei großer Hitze."""
    plant.set("sensor.temperatur", 38)
    await plant.setup()
    assert plant.value("switch.temperatur_anpassen") == "off"
    assert plant.value("switch.sonne_anpassen") == "off"
    assert _minutes(plant) == 30
    assert plant.attr("sensor.kreis_1_naechste_dauer", "anzeige") == (
        "**Nächste Dauer:** 30 Minuten"
    )


@pytest.mark.parametrize(
    ("temperature", "sun", "minutes"),
    [
        (20, 8, 10),
        (30, 8, 15),
        (30, 12, 17),
        (16, 8, 8),
        (20, 0, 6),
        (5, 0, 4),
        (21, 8, 10.5),
        ("unavailable", 12, 12),
        (30, "unknown", 15),
        (30, 30000, 15),
    ],
)
async def test_dauer_nach_wetter(auto, temperature, sun, minutes):
    """5 % je Grad über 20 °C und je Stunde über 8, nie unter der Mindestzeit."""
    await auto.setup()
    auto.set("sensor.temperatur", temperature)
    auto.set(SUN, sun)
    await auto.settle()
    assert _minutes(auto) == pytest.approx(minutes)


async def test_grenzen(auto):
    """Die Sicherheitslaufzeit deckelt, eine kurze Dauer wächst nicht."""
    auto.options["kreise"]["kreis_1"]["max_laufzeit"] = 12
    auto.options["kreise"]["kreis_2"].update({"dauer": 2, "mindestdauer": 5})
    await auto.setup()
    assert _minutes(auto) == 12
    assert "Sicherheitslaufzeit" in auto.attr("sensor.kreis_1_naechste_dauer", "anzeige")
    auto.set("sensor.temperatur", 5)
    await auto.settle()
    assert float(auto.value("sensor.kreis_2_naechste_dauer")) == 2


async def test_sekunden_als_einheit(auto):
    """Wetterdienste liefern die Sonnenscheindauer oft in Sekunden."""
    auto.set(SUN, 12 * 3600, "s")
    await auto.setup()
    assert _minutes(auto) == pytest.approx(17)


async def test_zeitplan_nutzt_die_angepasste_dauer(auto):
    """Der geplante Start läuft länger, der von Hand wie eingestellt."""
    auto.options["kreise"]["kreis_1"]["etappen"] = True
    await auto.setup()
    assert "17 Minuten, mit Pausen 25 Minuten" in auto.attr(
        "sensor.kreis_1_naechste_dauer", "anzeige"
    )
    auto.freezer.move_to("2026-06-16 04:59:58+02:00")
    await auto.advance(8)
    message = auto.messages[-1]["message"]
    assert "17 Minuten, mit Pausen 25 Minuten" in message
    assert "30 °C: +50 %, 12 h Sonne: +20 %" in message
    await auto.press("kreis_1_stoppen")
    await auto.advance(5)
    await auto.press("kreis_1_starten")
    await auto.advance(5)
    assert "Angepasst" not in auto.messages[-1]["message"]
    assert "10 Minuten, mit Pausen 14 Minuten 30 Sekunden" in auto.messages[-1]["message"]


async def test_werte_ueber_entitaeten(auto):
    """Schwelle, Prozentsatz, Mindestzeit und Schalter wirken sofort."""
    await auto.setup()
    call = auto.hass.services.async_call
    for name, value in (
        ("temperatur_normal", 25),
        ("temperatur_schritt", 10),
        ("sonne_normal", 10),
        ("sonne_schritt", 0),
    ):
        await call(
            "number",
            "set_value",
            {"entity_id": f"number.gartenbewaesserung_{name}", "value": value},
            blocking=True,
        )
    assert _minutes(auto) == pytest.approx(15)
    await call(
        "switch",
        "turn_off",
        {"entity_id": "switch.gartenbewaesserung_temperatur_anpassen"},
        blocking=True,
    )
    assert _minutes(auto) == 10


async def test_wert_von_sieben_uhr_gilt_den_ganzen_tag(auto):
    """Sinkende Werte ändern nach 7 Uhr nichts mehr, auch nicht nach einem Neuladen."""
    await auto.setup()
    auto.set(SUN, 10)
    await auto.settle()
    assert _minutes(auto) == pytest.approx(16)
    auto.freezer.move_to("2026-06-15 06:59:58+02:00")
    await auto.advance(4)
    auto.set(SUN, 1)
    await auto.settle()
    assert _minutes(auto) == pytest.approx(16)
    assert "10 h Sonne (07:00 Uhr): +10 %" in auto.attr(
        "sensor.kreis_1_naechste_dauer", "anzeige"
    )
    auto.freezer.move_to("2026-06-15 20:00:00+02:00")
    assert await auto.hass.config_entries.async_reload(auto.entry.entry_id)
    await auto.advance(3)
    assert _minutes(auto) == pytest.approx(16)
    # Am nächsten Tag zählt bis 7 Uhr wieder der aktuelle Wert.
    auto.freezer.move_to("2026-06-15 23:59:58+02:00")
    await auto.advance(4)
    auto.set(SUN, 12)
    await auto.settle()
    assert _minutes(auto) == pytest.approx(17)


async def test_start_genau_um_sieben(auto):
    """Fallen Uhrzeit und Startzeit zusammen, passt der Wert trotzdem."""
    auto.options["kreise"]["kreis_1"]["startzeiten"] = [{"zeit": "07:00:00"}]
    await auto.setup()
    auto.freezer.move_to("2026-06-15 06:59:58+02:00")
    await auto.advance(6)
    assert "17 Minuten" in auto.messages[-1]["message"]
    assert "12 h Sonne (07:00 Uhr)" in auto.messages[-1]["message"]


async def test_sensor_fehlt_um_sieben(auto):
    """Ein kurz verspäteter Wert zählt, ein Wert vom Nachmittag nicht."""
    auto.set(SUN, "unavailable")
    auto.options["wasserautomatik"]["sonne_uhrzeit"] = "08:30:00"
    await auto.setup()
    auto.freezer.move_to("2026-06-15 09:00:00+02:00")
    auto.set(SUN, 11)
    await auto.settle()
    auto.set(SUN, 3)
    await auto.settle()
    assert _minutes(auto) == pytest.approx(16.5)
    auto.set(SUN, "unavailable")
    auto.freezer.move_to("2026-06-16 08:29:58+02:00")
    await auto.advance(4)
    auto.freezer.move_to("2026-06-16 15:00:00+02:00")
    auto.set(SUN, 2)
    await auto.settle()
    assert _minutes(auto) == pytest.approx(15)
    assert "Sonnenstunden (08:30 Uhr): kein Wert" in auto.attr(
        "sensor.kreis_1_naechste_dauer", "anzeige"
    )


async def _open(plant):
    """Seite „Wasserautomatik“ öffnen."""
    options = plant.hass.config_entries.options
    menu = await options.async_init(plant.entry.entry_id)
    assert menu["menu_options"]["wasserautomatik"] == "Wasserautomatik"
    return await options.async_configure(
        menu["flow_id"], {"next_step_id": "wasserautomatik"}
    )


async def test_einstellungsseite(plant):
    """Ohne Messwert gibt es einen Fehler am Feld, sonst wird gespeichert."""
    plant.set(SUN, 12, "h")
    plant.set("sensor.wind", 12, "km/h")
    plant.options["wetter"].update({"temperatur_pruefen": False})
    del plant.options["wetter"]["temperatur_entitaet"]
    entry = await plant.setup()
    configure = plant.hass.config_entries.options.async_configure
    form = await _open(plant)
    both = {"temperatur_anpassen": True, "sonne_anpassen": True}
    result = await configure(form["flow_id"], both)
    assert result["errors"] == {
        "temperatur_anpassen": "temperature_missing",
        "sonne_entitaet": "entity_required",
    }
    result = await configure(
        form["flow_id"], {"sonne_anpassen": True, "sonne_entitaet": "sensor.wind"}
    )
    assert result["errors"] == {"sonne_entitaet": "sun_unit"}
    result = await configure(
        form["flow_id"], {"sonne_anpassen": True, "sonne_entitaet": SUN}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await plant.advance(3)
    assert entry.options["wasserautomatik"]["temperatur_schritt"] == 5
    assert plant.value("switch.sonne_anpassen") == "on"
    assert _minutes(plant) == 36
