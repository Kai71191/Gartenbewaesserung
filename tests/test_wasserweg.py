"""Anzeige der laufenden Pumpe und der offenen Ventile."""

from __future__ import annotations

import pytest

from .test_umpumpen import (  # noqa: F401
    EVE,
    GUTTER,
    PUMP_IBC,
    TO_TERRACE,
    VALVE_IBC,
    VALVE_TERRACE,
    garden,
)

IDLE = "**Wasserweg:** Keine Pumpe läuft, alle Ventile sind zu."


@pytest.fixture
def view(garden):  # noqa: F811
    """Anlage mit sprechenden Gerätenamen und einem Kreis aus dem IBC."""
    names = {
        PUMP_IBC: "Pumpe IBC",
        VALVE_IBC: "Auslaufsperre",
        EVE: "Eve_Aqua",
        GUTTER: "Pumpe Dachrinne",
    }
    for entity, name in names.items():
        garden.hass.states.async_set(entity, "off", {"friendly_name": name})
    garden.options["kreise"]["kreis_1"].update(
        {"pumpe": PUMP_IBC, "ventil_1": EVE, "ventil_2": VALVE_IBC, "entnahme": "fass_1"}
    )
    garden.options["kreise"]["kreis_1"].pop("ventil_3", None)
    return garden


def _show(plant):
    return plant.value("sensor.wasserweg"), plant.attr("sensor.wasserweg", "anzeige")


async def test_wasserweg_der_bewaesserung(view):
    """Erst öffnen die Ventile, dann läuft die Pumpe, danach ist alles aus."""
    await view.setup()
    name = view.options["kreise"]["kreis_1"]["name"]
    assert _show(view) == ("Alles aus", IDLE)
    await view.press("kreis_1_starten")
    assert _show(view) == (
        f"IBC → {name}",
        f"**IBC → {name}**<br>⚪ Pumpe IBC: aus<br>🟢 Eve\\_Aqua: offen"
        "<br>🟢 Auslaufsperre: offen",
    )
    await view.advance(3)
    assert "🟢 Pumpe IBC: läuft" in _show(view)[1]
    await view.press("kreis_1_stoppen")
    await view.advance(3)
    assert _show(view) == ("Alles aus", IDLE)


async def test_wasserweg_beim_umpumpen(view):
    """Beim Umpumpen stehen Ausgangs- und Zielfass dabei."""
    await view.setup()
    await view.hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": f"switch.gartenbewaesserung_{TO_TERRACE}_aktiv"},
        blocking=True,
    )
    await view.advance(3)
    state, text = _show(view)
    assert state == "IBC → Fass Terrasse"
    assert "🟢 Pumpe IBC: läuft" in text


async def test_wasserweg_zeigt_fremd_geschaltete_geraete(view):
    """Auch von Hand oder anderswo eingeschaltete Geräte sind zu sehen."""
    await view.setup()
    view.set(GUTTER, "on")
    view.set(VALVE_TERRACE, "on")
    await view.settle()
    state, text = _show(view)
    assert state == "Ohne laufenden Vorgang an"
    assert "🟢 Pumpe Dachrinne: an" in text
    assert text.count("offen") == 1
    # Zusammen mit einer Bewässerung stehen sie getrennt darunter.
    await view.press("kreis_1_starten")
    await view.advance(3)
    assert _show(view)[0].endswith(", Ohne laufenden Vorgang an")
    assert "Pumpe IBC" not in _show(view)[1].split("\n\n")[1]


async def test_wasserweg_ohne_rueckmeldung(view):
    """Ein nicht erreichbares Gerät gilt nicht als geschlossen."""
    await view.setup()
    view.set(VALVE_IBC, "unavailable")
    await view.settle()
    assert "alle Ventile sind zu" not in _show(view)[1]
    assert "Ohne Rückmeldung: Auslaufsperre" in _show(view)[1]
