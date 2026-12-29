"""Verbrauchsmessung, Durchflussüberwachung und Fässer."""

from __future__ import annotations

import pytest

PUMP = "input_boolean.pumpe_1"
METER = "sensor.zaehler_1"


async def test_verbrauch_mit_wasserzaehler(plant):
    """62 Liter: Differenz der Zählerstände, Summen und Durchschnitt stimmen."""
    plant.options["kreise"]["kreis_1"]["dauer"] = 10
    await plant.setup()
    plant.consume(METER, 62 / 600, PUMP)
    await plant.press("kreis_1_starten")
    await plant.advance(300)
    plant.show()
    assert float(plant.value("sensor.kreis_1_verbrauch_aktuell")) == pytest.approx(
        31, abs=1
    )
    await plant.advance(305)
    for name in ("letzter", "heute", "monat", "jahr", "gesamt"):
        value = float(plant.value(f"sensor.kreis_1_verbrauch_{name}"))
        assert value == pytest.approx(62, abs=0.2), name
    assert float(plant.value("sensor.verbrauch_heute")) == pytest.approx(62, abs=0.2)
    assert float(plant.value("sensor.kreis_1_durchfluss_mittel")) == pytest.approx(
        6.2, abs=0.05
    )
    assert "Wasserverbrauch: 62 Liter" in plant.messages[-1]["message"]


async def test_zaehler_in_kubikmetern_mit_reset(plant):
    """Einheit wird umgerechnet, ein Reset verfälscht den Verbrauch nicht."""
    plant.set(METER, 812.4, "m³")
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    plant.set(METER, 812.42)
    await plant.advance(3)
    plant.set(METER, 0.005)
    await plant.advance(3)
    plant.set(METER, 0.015)
    await plant.advance(6)
    plant.show()
    assert float(plant.value("sensor.kreis_1_verbrauch_aktuell")) == pytest.approx(35)


async def test_zaehler_aussetzer_auf_null(plant):
    """Springt der Zähler kurz auf 0 und zurück, zählt der Sprung nicht."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    plant.set(METER, 1010)
    await plant.advance(2)
    plant.set(METER, 0)
    await plant.advance(2)
    plant.set(METER, 1012)
    await plant.advance(6)
    plant.show()
    assert float(plant.value("sensor.kreis_1_verbrauch_aktuell")) == pytest.approx(12)


async def test_durchflusssensor_mit_luecke(plant):
    """Zeitlich integriert, Lücken zählen nicht und werden gekennzeichnet."""
    plant.options["kreise"]["kreis_1"] |= {"messverfahren": "durchfluss", "dauer": 5}
    plant.set(METER, 0, "m³/h")
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(2)
    plant.set(METER, 0.6)  # 10 l/min
    await plant.advance(120)
    plant.set(METER, "unavailable")
    await plant.advance(60)
    plant.set(METER, 0.6)
    await plant.advance(130)
    liters = float(plant.value("sensor.kreis_1_verbrauch_letzter"))
    assert liters == pytest.approx((300 - 60) / 6, abs=0.5)
    assert plant.attr("sensor.kreis_1_letztes_ergebnis", "messung_unvollstaendig")


async def test_impulszaehler(plant):
    """Impulse mal Umrechnungsfaktor."""
    plant.options["kreise"]["kreis_1"] |= {
        "messverfahren": "impulse",
        "liter_pro_impuls": 2.5,
    }
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    plant.set(METER, 1008)
    await plant.advance(6)
    plant.show()
    assert float(plant.value("sensor.kreis_1_verbrauch_aktuell")) == pytest.approx(20)


async def test_tageswechsel_waehrend_der_bewaesserung(plant):
    """Der Verbrauch landet am richtigen Tag."""
    plant.freezer.move_to("2026-06-30 23:55:00+02:00")
    plant.options["kreise"]["kreis_1"]["dauer"] = 10
    await plant.setup()
    plant.consume(METER, 0.1, PUMP)
    await plant.press("kreis_1_starten")
    await plant.advance(610)
    assert float(plant.value("sensor.kreis_1_verbrauch_letzter")) == pytest.approx(
        60, abs=0.5
    )
    today = float(plant.value("sensor.kreis_1_verbrauch_heute"))
    assert today == pytest.approx(30, abs=1.5)
    assert float(plant.value("sensor.kreis_1_verbrauch_monat")) == today
    assert float(plant.value("sensor.kreis_1_verbrauch_jahr")) == pytest.approx(
        60, abs=0.5
    )


async def test_verbrauch_uebersteht_neustart(plant):
    """Summen bleiben nach dem Entladen und Laden erhalten."""
    entry = await plant.setup()
    plant.consume(METER, 0.1, PUMP)
    await plant.press("kreis_1_starten")
    await plant.advance(100)
    await plant.press("kreis_1_stoppen")
    await plant.advance(3)
    before = plant.value("sensor.kreis_1_verbrauch_gesamt")
    assert float(before) > 9
    await plant.unload()
    await plant.hass.config_entries.async_setup(entry.entry_id)
    await plant.advance(3)
    assert plant.value("sensor.kreis_1_verbrauch_gesamt") == before


async def test_kein_durchfluss(plant):
    """Erst nach Anlaufzeit plus Wartezeit wird abgeschaltet."""
    plant.options["kreise"]["kreis_1"] |= {
        "kein_durchfluss_zeit": 60,
        "anlaufzeit": 30,
    }
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(85)
    assert plant.is_on(PUMP)
    await plant.advance(10)
    assert not plant.is_on(PUMP)
    assert (
        "kein Durchfluss"
        in plant.attr("binary_sensor.kreis_1_stoerung", "stoerungen")[0]["meldung"]
    )


async def test_durchfluss_zu_hoch_und_zu_niedrig(plant):
    """Grenzwerte gelten nach der Anlaufzeit und der Toleranzzeit."""
    for number in (1, 2):
        plant.options["kreise"][f"kreis_{number}"] |= {
            "messverfahren": "durchfluss",
            "durchfluss_min": 5,
            "durchfluss_max": 20,
            "anlaufzeit": 10,
            "durchfluss_toleranz": 5,
        }
        plant.set(f"sensor.zaehler_{number}", 0, "L/min")
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    plant.set(METER, 40)
    await plant.advance(5)
    assert plant.is_on(PUMP)
    await plant.advance(12)
    assert not plant.is_on(PUMP)
    assert "ungewöhnlich hoch" in plant.value("sensor.kreis_1_sperrgrund")

    await plant.press("kreis_2_starten")
    await plant.advance(3)
    plant.set("sensor.zaehler_2", 2)
    await plant.advance(20)
    assert "ungewöhnlich niedrig" in plant.value("sensor.kreis_2_sperrgrund")


async def test_maximale_wassermenge(plant):
    """Beim Überschreiten der Menge endet der Vorgang mit Störung."""
    plant.options["kreise"]["kreis_1"]["max_menge"] = 50
    await plant.setup()
    plant.consume(METER, 1, PUMP)
    await plant.press("kreis_1_starten")
    await plant.advance(60)
    assert not plant.is_on(PUMP)
    assert "Maximale Wassermenge" in plant.value("sensor.kreis_1_sperrgrund")


async def test_verbrauchssensor_faellt_aus(plant):
    """Nur eine Störung, wenn eine Sicherheitsgrenze davon abhängt."""
    plant.options["kreise"]["kreis_1"]["max_menge"] = 500
    await plant.setup()
    for number in (1, 2):
        await plant.press(f"kreis_{number}_starten")
        await plant.advance(5)
        plant.set(f"sensor.zaehler_{number}", "unavailable")
        await plant.advance(45)
        if number == 1:
            assert not plant.is_on(PUMP)
            assert "Verbrauchssensor" in plant.value("sensor.kreis_1_sperrgrund")
    assert plant.is_on("input_boolean.pumpe_2")


async def test_fasswerte(plant):
    """Prozent, freie Kapazität und Summen beider Fässer."""
    plant.set("sensor.fass_1", 1.425, "m³")
    plant.set("sensor.fass_2", 50, "%")
    await plant.setup()
    assert float(plant.value("sensor.fass_1_inhalt")) == pytest.approx(1425)
    assert float(plant.value("sensor.fass_1_fuellstand")) == pytest.approx(75)
    assert plant.attr("sensor.fass_1_fuellstand", "menge") == "1.425 l"
    assert float(plant.value("sensor.fass_1_frei")) == pytest.approx(475)
    assert float(plant.value("sensor.fass_2_inhalt")) == pytest.approx(150)
    assert float(plant.value("sensor.wasserinhalt_gesamt")) == pytest.approx(1575)
    assert float(plant.value("sensor.kapazitaet_gesamt")) == 2200
    assert float(plant.value("sensor.fuellstand_gesamt")) == pytest.approx(71.6, abs=0.1)
    plant.set("sensor.fass_1", 0.25)
    await plant.settle()
    assert plant.value("binary_sensor.fass_1_fuellstand_niedrig") == "on"


def with_level_sensors(plant, **extra):
    """Großes Fass mit drei Füllstandssensoren."""
    plant.options["faesser"]["fass_1"] |= {
        "sensor_oben": "binary_sensor.oben",
        "sensor_oben_liter": 1800,
        "sensor_mitte": "binary_sensor.mitte",
        "sensor_mitte_liter": 950,
        "sensor_unten": "binary_sensor.unten",
        "sensor_unten_liter": 150,
        "sensor_unten_invertiert": True,
        "plausibilitaet": True,
        "plausibilitaet_toleranz": 50,
        **extra,
    }
    plant.set("binary_sensor.oben", "off")
    plant.set("binary_sensor.mitte", "on")
    plant.set("binary_sensor.unten", "off")  # umgekehrt: Wasser vorhanden


async def test_fuellstandssensoren_und_plausibilitaet(plant):
    """Ein andauernder Widerspruch wird einmal gemeldet."""
    with_level_sensors(plant)
    await plant.setup()
    assert plant.value("binary_sensor.fass_1_sensor_unten") == "on"
    assert plant.value("binary_sensor.fass_1_sensor_oben") == "off"
    assert plant.value("binary_sensor.fass_1_unplausibel") == "off"
    plant.set("binary_sensor.oben", "on")
    plant.set("binary_sensor.unten", "on")
    await plant.advance(30, 5)
    assert plant.value("binary_sensor.fass_1_unplausibel") == "off"
    await plant.advance(60, 5)
    assert plant.value("binary_sensor.fass_1_unplausibel") == "on"
    assert plant.titles.count("Füllstand unplausibel: Großes Fass") == 1
    issues = plant.attr("binary_sensor.fass_1_unplausibel", "widersprueche")
    assert any("Oberer Füllstandssensor meldet Wasser, Unterer" in i for i in issues)


async def test_automatische_korrektur(plant):
    """Die Sensoren begrenzen den Inhalt, legen ihn aber nicht fest."""
    with_level_sensors(plant, autokorrektur=True)
    plant.set("sensor.fass_1", 700)
    await plant.setup()
    # Mitte (950 l) meldet Wasser, also mindestens 950 l.
    assert float(plant.value("sensor.fass_1_inhalt")) == 950
    assert plant.attr("sensor.fass_1_inhalt", "korrigiert") is True
    assert plant.attr("sensor.fass_1_inhalt", "gemessen") == 700
    plant.set("sensor.fass_1", 1400)
    await plant.settle()
    assert float(plant.value("sensor.fass_1_inhalt")) == 1400
    assert plant.attr("sensor.fass_1_inhalt", "korrigiert") is False
