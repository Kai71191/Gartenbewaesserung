"""Datum und Uhrzeit der letzten Bewässerung."""

from __future__ import annotations


def _text(plant) -> str:
    return plant.attr("sensor.kreis_1_letzter_start", "anzeige")


async def test_letzte_bewaesserung(plant):
    """Vor dem ersten Lauf, währenddessen, nach Abbruch und nach planmäßigem Ende."""
    plant.freezer.move_to("2026-06-15 19:05:00+02:00")
    plant.options["kreise"]["kreis_1"]["dauer"] = 2
    await plant.setup()
    assert _text(plant) == "Noch keine"
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    assert _text(plant) == "Mo 15.06.2026, 19:05 Uhr · läuft"
    await plant.press("kreis_1_stoppen")
    await plant.advance(10)
    assert _text(plant).startswith("Mo 15.06.2026, 19:05 Uhr · ")
    assert _text(plant).endswith(" · abgebrochen")
    plant.freezer.move_to("2026-06-16 20:00:00+02:00")
    await plant.press("kreis_1_starten")
    await plant.advance(150)
    assert _text(plant) == "Di 16.06.2026, 20:00 Uhr · 2 Minuten"


async def test_status_waehrend_der_zaehler_nachlaeuft(plant):
    """Ist alles aus, steht im Status, worauf noch gewartet wird."""
    plant.options["kreise"]["kreis_1"]["zaehler_nachlauf"] = 30
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    await plant.press("kreis_1_stoppen")
    await plant.advance(5)
    assert not plant.is_on("input_boolean.pumpe_1")
    assert plant.value("sensor.kreis_1_status") == "zaehlerstand_abwarten"
    await plant.advance(30)
    assert plant.value("sensor.kreis_1_status") == "abgebrochen"
