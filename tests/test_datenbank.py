"""Schreibaufwand: Jede Änderung einer Entität ist eine Zeile in der Datenbank."""

from __future__ import annotations

from collections import Counter

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, callback
import pytest

from custom_components.gartenbewaesserung.const import DOMAIN

PUMP = "input_boolean.pumpe_1"
METER = "sensor.zaehler_1"


@pytest.fixture
def written(hass):
    """Geschriebene Zeilen je Entität der Integration."""
    rows: Counter[str] = Counter()

    @callback
    def count(event: Event) -> None:
        entity_id = event.data["entity_id"]
        if DOMAIN in entity_id:
            rows[entity_id.replace(f"{DOMAIN}_", "")] += 1

    hass.bus.async_listen(EVENT_STATE_CHANGED, count)
    return rows


async def test_ruhe_schreibt_nichts(plant, written):
    """Ohne laufenden Vorgang ändert sich eine Stunde lang nichts."""
    plant.freezer.move_to("2026-06-15 12:00:00+02:00")
    await plant.setup()
    await plant.advance(120, 5)
    written.clear()
    await plant.advance(3600, 15)
    assert not written


async def test_kurzer_vorgang(plant, written):
    """Restzeit alle 10 Sekunden, Mengen alle 30 Sekunden."""
    plant.options["kreise"]["kreis_1"]["dauer"] = 5
    await plant.setup()
    plant.consume(METER, 0.1, PUMP)
    written.clear()
    await plant.press("kreis_1_starten")
    await plant.advance(320)
    assert 28 <= written["sensor.kreis_1_restzeit"] <= 36
    assert 9 <= written["sensor.kreis_1_verbrauch_gesamt"] <= 14
    assert float(plant.value("sensor.kreis_1_verbrauch_letzter")) == pytest.approx(
        30, abs=0.5
    )


async def test_langer_vorgang(plant, written):
    """Lange Vorgänge schreiben jede Minute, erst die letzten zehn Minuten öfter."""
    plant.options["kreise"]["kreis_1"] |= {"dauer": 60, "max_laufzeit": 90}
    await plant.setup()
    plant.consume(METER, 0.1, PUMP)
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    written.clear()
    await plant.advance(45 * 60, 1)
    assert plant.is_on(PUMP)
    assert max(written.values()) <= 47
