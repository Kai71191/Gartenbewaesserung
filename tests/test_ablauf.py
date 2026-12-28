"""Schaltreihenfolge, Start und Stopp, Störungen und Neustart."""

from __future__ import annotations

import asyncio

from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import pytest

PUMP = "input_boolean.pumpe_1"
VALVES = {"input_boolean.ventil_1a", "input_boolean.ventil_1b"}


def assert_off_sequence(plant, pump=PUMP, valves=VALVES, delay=1.0):
    """Pumpe zuerst aus, Ventile genau eine Verzögerung später."""
    off = [entry for entry in plant.log if entry[2] == "off"]
    pump_time = next(t for t, entity, _ in off if entity == pump)
    valve_times = {t for t, entity, _ in off if entity in valves}
    assert {entity for _, entity, _ in off if entity in valves} == set(valves)
    assert min(valve_times) - pump_time == pytest.approx(delay, abs=0.01)


async def test_reihenfolge_einschalten_und_ausschalten(plant):
    """Ventile, eine Sekunde, Pumpe. Pumpe, eine Sekunde, Ventile."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    assert plant.value("sensor.kreis_1_status") == "ventile_oeffnen"
    assert {entity for _, entity, _ in plant.log} == VALVES
    await plant.advance(0.9, 0.3)
    assert not plant.is_on(PUMP)
    await plant.advance(0.2, 0.1)
    assert plant.is_on(PUMP)
    valve_time = plant.log[0][0]
    assert plant.log[2][0] - valve_time == pytest.approx(1.0, abs=0.11)

    plant.log.clear()
    await plant.press("kreis_1_stoppen")
    assert not plant.is_on(PUMP)
    assert plant.value("sensor.kreis_1_status") == "pumpe_stoppen"
    assert all(plant.is_on(valve) for valve in VALVES)
    await plant.advance(2, 0.5)
    assert_off_sequence(plant, delay=1.0)
    assert plant.value("sensor.kreis_1_status") == "abgebrochen"
    await plant.advance(61)
    assert plant.value("sensor.kreis_1_status") == "wartend"


async def test_automatischer_start_und_restzeit(plant):
    """Start um 05:00 Uhr, Restzeit und Fortschritt stimmen, Ende nach 30 Minuten."""
    await plant.setup()
    assert plant.value("sensor.kreis_1_naechster_start") == "2026-06-15T03:00:00+00:00"
    await plant.advance(3597, 60)
    assert plant.value("sensor.kreis_1_status") == "wartend"
    await plant.advance(5)
    assert plant.value("sensor.kreis_1_status") == "bewaesserung_laeuft"
    assert plant.value("sensor.kreis_1_naechster_start") == "2026-06-16T03:00:00+00:00"
    await plant.advance(600)
    assert float(plant.value("sensor.kreis_1_restzeit")) == pytest.approx(20, abs=0.2)
    assert float(plant.value("sensor.kreis_1_fortschritt")) == pytest.approx(33.3, abs=1)
    await plant.advance(1205)
    assert plant.value("sensor.kreis_1_letztes_ergebnis") == "abgeschlossen"
    assert float(plant.value("sensor.kreis_1_letzte_dauer")) == pytest.approx(30, abs=0.1)
    assert "Bewässerung Rasen abgeschlossen" in plant.titles


async def test_mehrfacher_start_erzeugt_einen_vorgang(plant):
    """Weitere Startanforderungen ändern nichts."""
    await plant.setup()
    await asyncio.gather(*(plant.press("kreis_1_starten") for _ in range(4)))
    await plant.advance(3)
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    assert len([entry for entry in plant.log if entry[1:] == (PUMP, "on")]) == 1
    assert plant.value("sensor.wartende_kreise") == "0"


async def test_stopp_waehrend_ventile_oeffnen(plant):
    """Ein Stopp vor dem Pumpenstart schaltet die Pumpe nicht mehr ein."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.press("kreis_1_stoppen")
    await plant.advance(5)
    assert (PUMP, "on") not in {entry[1:] for entry in plant.log}
    assert not any(plant.is_on(valve) for valve in VALVES)
    assert_off_sequence(plant)


async def test_betriebsart_aus_beendet_kontrolliert(plant):
    """Aus stoppt sofort und verhindert auch den Start von Hand."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(10)
    plant.log.clear()
    await plant.hass.services.async_call(
        "select",
        "select_option",
        {
            "entity_id": "select.gartenbewaesserung_kreis_1_betriebsart",
            "option": "aus",
        },
        blocking=True,
    )
    await plant.advance(3)
    assert_off_sequence(plant)
    await plant.advance(61)
    assert plant.value("sensor.kreis_1_status") == "aus"
    assert plant.value("sensor.kreis_1_naechster_start") == "unknown"
    with pytest.raises(ServiceValidationError, match="Betriebsart"):
        await plant.press("kreis_1_starten")


async def test_ventil_bestaetigt_nicht(plant):
    """Ohne bestätigtes Ventil startet die Pumpe nicht."""
    await plant.setup()
    plant.ignore_on.add("input_boolean.ventil_1b")
    await plant.press("kreis_1_starten")
    await plant.advance(15)
    assert (PUMP, "on") not in {entry[1:] for entry in plant.log}
    assert plant.value("sensor.kreis_1_status") == "stoerung"
    assert plant.value("binary_sensor.sammelstoerung") == "on"
    assert "Störung Rasen" in plant.titles
    with pytest.raises(ServiceValidationError, match="Störung"):
        await plant.press("kreis_1_starten")

    plant.ignore_on.clear()
    await plant.press("kreis_1_quittieren")
    assert plant.value("binary_sensor.kreis_1_stoerung") == "off"
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    assert plant.is_on(PUMP)


async def test_pumpe_schaltet_nicht_aus(plant):
    """Kein behaupteter Erfolg: Störung, Wiederholung, Quittieren erst danach."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    plant.ignore_off.add(PUMP)
    plant.messages.clear()
    await plant.press("kreis_1_stoppen")
    await plant.advance(25)
    assert plant.value("sensor.kreis_1_letztes_ergebnis") == "stoerung"
    assert "Schaltzustand unbekannt" in plant.messages[-1]["message"]
    assert not any("abgeschlossen" in title for title in plant.titles)
    # Der Kreis versucht es weiter. Quittieren geht erst nach bestätigtem Aus.
    circuit = plant.entry.runtime_data.circuits["kreis_1"]
    task = plant.hass.async_create_background_task(circuit.async_acknowledge(), "x")
    await plant.advance(8)
    with pytest.raises(HomeAssistantError, match="nicht quittiert"):
        await task
    plant.ignore_off.clear()
    await plant.advance(40)
    assert not plant.is_on(PUMP)
    await plant.press("kreis_1_quittieren")
    assert plant.value("binary_sensor.kreis_1_stoerung") == "off"


async def test_fremde_integration_loest_fehler_aus(plant):
    """Die Ventile schließen trotzdem, der Kreis bleibt bedienbar."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    plant.crash_off.add(PUMP)
    await plant.press("kreis_1_stoppen")
    await plant.advance(5)
    assert not any(plant.is_on(valve) for valve in VALVES)
    assert plant.value("binary_sensor.kreis_1_stoerung") == "on"
    plant.crash_off.clear()
    await plant.advance(35)
    assert not plant.is_on(PUMP)
    await plant.press("kreis_1_quittieren")
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    assert plant.is_on(PUMP)


async def test_interner_fehler_beim_beenden(plant, monkeypatch):
    """Ein Programmfehler lässt weder die Pumpe laufen noch den Kreis hängen."""
    await plant.setup()
    circuit = plant.entry.runtime_data.circuits["kreis_1"]

    async def broken(*_args):
        raise KeyError("Test")

    await plant.press("kreis_1_starten")
    await plant.advance(5)
    monkeypatch.setattr(circuit, "_async_switch_off_sequence", broken)
    await plant.press("kreis_1_stoppen")
    await plant.advance(3)
    assert not plant.is_on(PUMP)
    assert plant.value("binary_sensor.kreis_1_stoerung") == "on"
    await plant.advance(35)
    assert not any(plant.is_on(valve) for valve in VALVES)
    monkeypatch.undo()
    await plant.press("kreis_1_quittieren")
    assert plant.value("binary_sensor.kreis_1_stoerung") == "off"


async def test_pumpe_wird_waehrend_betrieb_unerreichbar(plant):
    """Kurze Aussetzer sind erlaubt, längere führen zur Störung."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    plant.set(PUMP, "unavailable")
    await plant.advance(10)
    plant.set(PUMP, "on")
    await plant.advance(40)
    assert plant.value("sensor.kreis_1_status") == "bewaesserung_laeuft"
    plant.set(PUMP, "unavailable")
    await plant.advance(60)
    assert plant.value("sensor.kreis_1_status") == "stoerung"
    # Kommt das Gerät eingeschaltet zurück, wird es sofort ausgeschaltet.
    plant.set(PUMP, "on")
    await plant.advance(2)
    assert not plant.is_on(PUMP)


async def test_pumpe_extern_ausgeschaltet(plant):
    """Schaltet das Gerät selbst ab, schließen die Ventile."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    plant.set(PUMP, "off")
    await plant.advance(3)
    assert not any(plant.is_on(valve) for valve in VALVES)
    assert plant.value("sensor.kreis_1_letztes_ergebnis") == "abgebrochen"
    assert "außerhalb" in plant.attr("sensor.kreis_1_letztes_ergebnis", "grund")


async def test_ventil_schliesst_waehrend_betrieb(plant):
    """Ein geschlossenes Ventil bei laufender Pumpe ist eine Störung."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    plant.set("input_boolean.ventil_1a", "off")
    await plant.settle()
    assert not plant.is_on(PUMP)
    await plant.advance(3)
    assert plant.value("sensor.kreis_1_status") == "stoerung"


async def test_verlaengern_bis_zur_sicherheitslaufzeit(plant):
    """Die Verlängerung endet an der maximalen Laufzeit."""
    plant.options["kreise"]["kreis_1"] |= {"dauer": 10, "max_laufzeit": 12}
    await plant.setup()
    with pytest.raises(ServiceValidationError, match="keine Bewässerung"):
        await plant.press("kreis_1_verlaengern")
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    await plant.press("kreis_1_verlaengern")
    with pytest.raises(ServiceValidationError, match="Sicherheitslaufzeit"):
        await plant.press("kreis_1_verlaengern")
    await plant.advance(700)
    assert plant.is_on(PUMP)
    await plant.advance(30)
    assert not plant.is_on(PUMP)
    assert float(plant.value("sensor.kreis_1_letzte_dauer")) == pytest.approx(12, abs=0.1)


async def test_neustart_schaltet_sicher_aus(plant, hass_storage):
    """Laufende Pumpe aus, warten, Ventile zu, Vorgang abgebrochen, kein Fortsetzen."""
    entry = await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(400)
    stored = hass_storage[f"gartenbewaesserung.{entry.entry_id}"]
    assert stored["data"]["circuits"]["kreis_1"]["active_run"] is not None

    # Harter Ausfall: Die gespeicherten Daten bleiben, die Geräte laufen weiter.
    snapshot = {**stored, "data": {**stored["data"]}}
    await plant.unload()
    hass_storage[f"gartenbewaesserung.{entry.entry_id}"] = snapshot
    for entity in (PUMP, *VALVES):
        plant.set(entity, "on")
    plant.log.clear()
    plant.messages.clear()
    await plant.hass.config_entries.async_setup(entry.entry_id)
    await plant.settle()
    assert not plant.is_on(PUMP)
    assert plant.value("sensor.kreis_1_status") == "gesperrt"
    await plant.advance(3, 0.5)
    assert_off_sequence(plant)
    assert plant.value("sensor.kreis_1_letztes_ergebnis") == "abgebrochen"
    assert "Neustart" in plant.attr("sensor.kreis_1_letztes_ergebnis", "grund")
    assert plant.titles == ["Bewässerung Rasen abgebrochen"]
    await plant.advance(120)
    assert not plant.is_on(PUMP)


async def test_neustart_mit_nicht_erreichbarer_pumpe(plant):
    """Nach der Wartezeit entsteht eine Störung statt einer Erfolgsmeldung."""
    plant.hass.set_state(CoreState.not_running)
    plant.set(PUMP, "unavailable")
    await plant.setup(recover=False)
    await plant.advance(300, 5)
    # Vor dem Ende des Starts läuft die Frist noch nicht.
    assert plant.value("binary_sensor.kreis_1_stoerung") == "off"
    plant.hass.set_state(CoreState.running)
    await plant.advance(200, 1)
    assert plant.value("binary_sensor.kreis_1_stoerung") == "on"
    assert "nicht erreichbar" in plant.value("sensor.kreis_1_sperrgrund")
    assert plant.value("binary_sensor.kreis_2_stoerung") == "off"


async def test_entladen_beendet_bewaesserung(plant):
    """Beim Entladen gilt dieselbe Ausschaltreihenfolge."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    plant.log.clear()
    await plant.unload()
    assert_off_sequence(plant)


async def test_beenden_von_home_assistant(plant):
    """Vor dem Herunterfahren werden Pumpe und Ventile ausgeschaltet."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    plant.log.clear()
    manager = plant.entry.runtime_data
    task = plant.hass.async_create_background_task(manager._async_hass_stopping(), "x")
    await plant.advance(3)
    assert task.done()
    assert_off_sequence(plant)
    assert "beendet" in plant.attr("sensor.kreis_1_letztes_ergebnis", "grund")


async def test_globale_freigabe_aus_stoppt_alles(plant):
    """Der Hauptschalter beendet laufende Kreise und sperrt manuelle Starts."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.press("kreis_2_starten")
    await plant.advance(5)
    assert plant.value("sensor.wartende_kreise") == "1"
    await plant.hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.gartenbewaesserung_freigabe"},
        blocking=True,
    )
    await plant.advance(5)
    assert not plant.is_on(PUMP)
    assert not plant.is_on("input_boolean.pumpe_2")
    assert plant.value("sensor.wartende_kreise") == "0"
    with pytest.raises(ServiceValidationError, match="Globale"):
        await plant.press("kreis_1_starten")


async def test_zentraler_stopp(plant):
    """Alle laufenden und wartenden Kreise enden."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.press("kreis_2_starten")
    await plant.advance(5)
    await plant.press("alle_stoppen")
    await plant.advance(5)
    assert plant.value("sensor.laufender_kreis") == "Keiner"
    assert plant.value("sensor.wartende_kreise") == "0"


async def test_dauer_aendern_beendet_nichts(plant):
    """Einstellungen über Entitäten wirken ohne Neuladen und bleiben gespeichert."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    await plant.hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.gartenbewaesserung_kreis_1_dauer", "value": 7},
        blocking=True,
    )
    await plant.advance(5)
    assert plant.is_on(PUMP)
    assert plant.entry.options["kreise"]["kreis_1"]["dauer"] == 7
    assert float(plant.value("number.kreis_1_dauer")) == 7


async def test_automatischer_reset_der_stoerung(plant):
    """Nur wenn ausdrücklich eingestellt."""
    plant.options["kreise"]["kreis_1"]["stoerung_autoreset"] = 5
    await plant.setup()
    plant.ignore_on.add("input_boolean.ventil_1a")
    await plant.press("kreis_1_starten")
    await plant.advance(20)
    assert plant.value("binary_sensor.kreis_1_stoerung") == "on"
    await plant.advance(330, 5)
    assert plant.value("binary_sensor.kreis_1_stoerung") == "off"


async def test_stoerung_uebersteht_neustart(plant):
    """Ohne Quittierung bleibt die Störung gespeichert."""
    entry = await plant.setup()
    plant.ignore_on.add("input_boolean.ventil_1a")
    await plant.press("kreis_1_starten")
    await plant.advance(20)
    await plant.unload()
    await plant.hass.config_entries.async_setup(entry.entry_id)
    await plant.advance(3)
    assert plant.value("binary_sensor.kreis_1_stoerung") == "on"
