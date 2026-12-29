"""Einstellungen aus dem Zahnrad-Menü als Entitäten im Dashboard."""

from __future__ import annotations

from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.template import Template
from homeassistant.util.yaml import load_yaml_dict
import pytest

from custom_components.gartenbewaesserung.settings import (
    FORM_ONLY,
    entity_key,
    form_fields,
    forms,
)

PREFIX = "gartenbewaesserung_"
PUMP = "input_boolean.pumpe_1"


async def _call(plant, entity: str, service: str, **data) -> None:
    domain, name = entity.split(".")
    await plant.hass.services.async_call(
        domain, service, {"entity_id": f"{domain}.{PREFIX}{name}", **data}, blocking=True
    )


def _pages() -> dict[str, dict]:
    views = load_yaml_dict("dashboard/gartenbewaesserung.yaml")["views"]
    return {view["path"].removeprefix("einstellungen-"): view for view in views}


async def test_jedes_formularfeld_ist_im_dashboard(plant):
    """Fehlt ein neues Feld auf den Seiten, fällt das hier auf."""
    plant.options["faesser"]["fass_3"] = {"name": "Dachrinne"}
    await plant.setup()
    pages = _pages()
    for form in forms(plant.hass, plant.entry.options):
        text = str(pages[form.step])
        for field in form_fields(form.schema):
            if field.platform is None:
                assert field.key in FORM_ONLY or "geraete" in text
                continue
            key = entity_key(form.kind, field.key)
            if form.step == "regen":
                scope, _, name = key.partition("_regen")
                key = f"{scope}_regen" if name == "" and "_regen" in key else key
            assert key in text, (form.step, field.key)


async def test_zentrale_einstellungen(plant):
    """Schalter, Zahl und Uhrzeit landen in den Optionen und wirken sofort."""
    await plant.setup()
    await _call(plant, "switch.warteschlange", "turn_off")
    await _call(plant, "number.verlaengerung", "set_value", value=8)
    await _call(plant, "time.sonne_uhrzeit", "set_value", time="06:30:00")
    options = plant.entry.options
    assert options["allgemein"]["warteschlange"] is False
    assert options["allgemein"]["verlaengerung"] == 8
    assert options["wasserautomatik"]["sonne_uhrzeit"] == "06:30:00"
    config = plant.entry.runtime_data.config
    assert not config.general.queue
    assert config.general.extend_minutes == 8
    assert plant.value("time.sonne_uhrzeit") == "06:30:00"
    assert plant.value("sensor.einstellungen") == "Warteschlange aus"


async def test_startzeiten_als_text(plant):
    """Mehrere Zeiten, durch Komma getrennt, verschieben sofort den nächsten Start."""
    await plant.setup()
    assert plant.value("text.kreis_1_startzeiten") == "05:00"
    await _call(plant, "text.kreis_1_startzeiten", "set_value", value="19.30 Uhr; 4:45")
    assert plant.value("text.kreis_1_startzeiten") == "04:45, 19:30"
    assert plant.value("sensor.kreis_1_naechster_start") == "2026-06-15T02:45:00+00:00"
    with pytest.raises(ServiceValidationError) as error:
        await _call(plant, "text.kreis_1_startzeiten", "set_value", value="25:00")
    assert error.value.translation_key == "start_times_format"
    assert plant.value("text.kreis_1_startzeiten") == "04:45, 19:30"
    await _call(plant, "text.kreis_1_startzeiten", "set_value", value="")
    assert plant.value("sensor.kreis_1_naechster_start") == "unknown"


async def test_auswahl_mit_fassnamen(plant):
    """Fässer stehen mit ihrem Namen zur Wahl, gespeichert wird die Kennung."""
    await plant.setup()
    options = plant.attr("select.kreis_1_entnahme", "options")
    assert options == ["Keinem Fass", "Großes Fass", "Kleines Fass"]
    await _call(plant, "select.kreis_1_entnahme", "select_option", option="Kleines Fass")
    assert plant.entry.options["kreise"]["kreis_1"]["entnahme"] == "fass_2"
    assert plant.value("select.kreis_1_entnahme") == "Kleines Fass"


async def test_widerspruch_wird_abgelehnt(plant):
    """Es gelten dieselben Regeln wie im Formular."""
    await plant.setup()
    with pytest.raises(ServiceValidationError) as error:
        await _call(plant, "number.kreis_1_max_laufzeit", "set_value", value=5)
    assert error.value.translation_key == "duration_too_long"
    assert plant.entry.options["kreise"]["kreis_1"].get("max_laufzeit", 60) != 5


async def test_aendern_stoppt_keine_bewaesserung(plant):
    """Anders als im Zahnrad-Menü läuft alles weiter."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(10)
    await _call(plant, "number.kreis_1_prioritaet", "set_value", value=3)
    await _call(plant, "number.fass_1_kapazitaet_setzen", "set_value", value=2500)
    await plant.advance(5)
    assert plant.is_on(PUMP)
    assert float(plant.value("sensor.fass_1_kapazitaet")) == 2500


async def test_nur_eingerichtetes_hat_eine_entitaet(plant):
    """Leere Grenzen und Werte ohne Wirkung tauchen nicht auf."""
    circuit = plant.options["kreise"]["kreis_1"]
    circuit |= {"durchfluss_max": 20}
    circuit.pop("durchfluss_min", None)
    other = plant.options["kreise"]["kreis_2"]
    other.pop("messverfahren", None)
    other.pop("verbrauchssensor", None)
    await plant.setup()
    get = plant.hass.states.get
    assert get(f"number.{PREFIX}kreis_1_durchfluss_max").state == "20"
    assert get(f"number.{PREFIX}kreis_1_durchfluss_min") is None
    assert get(f"number.{PREFIX}kreis_1_durchfluss_toleranz") is not None
    assert get(f"number.{PREFIX}kreis_2_durchfluss_toleranz") is None
    assert get(f"number.{PREFIX}kreis_2_zaehler_nachlauf") is None


async def test_uebersicht_nennt_geraete(plant):
    """Geräte stehen mit Beschriftung und Namen da, der Regen mit der Fläche."""
    plant.hass.states.async_set(PUMP, "off", {"friendly_name": "Pumpe Garten"})
    plant.set("sensor.regenmesser", 0, "mm")
    for key in ("fass_1", "fass_2"):
        plant.options["faesser"][key].pop("inhalt_entitaet", None)
    plant.options["regen"] = {
        "regenmesser": "sensor.regenmesser",
        "fass_2_regen": True,
        "fass_2_dachflaeche": 40,
    }
    await plant.setup()
    devices = plant.attr("sensor.kreis_1_einstellungen", "geraete")
    pump = next(row for row in devices if row["bezeichnung"] == "Pumpe")
    assert (pump["name"], pump["entitaet"]) == ("Pumpe Garten", PUMP)
    assert plant.attr("sensor.einstellungen", "regen") == "Kleines Fass 40 m²"
    gauge = plant.attr("sensor.einstellungen", "geraete_regen")
    assert [row["entitaet"] for row in gauge] == ["sensor.regenmesser"]
    assert plant.value("sensor.fass_2_einstellungen") == "300 Liter · Dachfläche 40 m²"
    assert plant.value("sensor.kreis_1_einstellungen") == "30 Minuten · 05:00"


async def test_seite_zeigt_aktuelle_werte(plant):
    """Neben dem Sensor steht sein Wert, dazu die heute gültigen Sonnenstunden."""
    plant.set("sensor.sonne", 5.5, "h")
    plant.options["wasserautomatik"] = {
        "sonne_anpassen": True,
        "sonne_entitaet": "sensor.sonne",
    }
    await plant.setup()
    page = _pages()["wasserautomatik"]
    cards = page["sections"][0]["cards"]
    card = next(card for card in cards if card.get("title") == "Geräte und Sensoren")

    def shown() -> str:
        return Template(card["content"], plant.hass).async_render(parse_result=False)

    assert "<b>5,5 h</b>" in shown()
    assert "Aktueller Wert, ab 07:00 Uhr fest" in shown()
    plant.freezer.move_to("2026-06-15 06:59:58+02:00")
    await plant.advance(4)
    plant.set("sensor.sonne", 0.8)
    await plant.settle()
    assert "<b>0,8 h</b>" in shown()
    assert "<b>5,5 h</b>" in shown()
    assert "Stand 07:00 Uhr" in shown()
    assert "Höchsttemperatur heute" in shown()
    plant.set("sensor.temperatur", 27.5)
    await plant.settle()
    assert "<b>27,5 °C</b>" in shown()
    plant.hass.states.async_remove("sensor.sonne")
    await plant.settle()
    assert "<b>nicht gefunden</b>" in shown()


async def test_sonnenstunden_ohne_morgenwert(plant):
    """Erst mittags eingerichtet: Heute wird nicht angepasst, und das steht da."""
    plant.freezer.move_to("2026-06-15 12:00:00+02:00")
    plant.set("sensor.sonne", 0.8, "h")
    plant.options["wasserautomatik"] = {"sonne_entitaet": "sensor.sonne"}
    await plant.setup()
    rows = plant.attr("sensor.einstellungen", "geraete_wasserautomatik")
    assert rows[-1]["name"] == "Kein Wert um 07:00 Uhr, heute keine Anpassung"


async def test_auffrischen_folgt_der_neuen_uhrzeit(plant):
    """Der Termin gilt ohne Neuladen."""
    valve = "input_boolean.ventil_1a"
    plant.options["zaehler"] = {
        "auffrischen": True,
        "uhrzeit": "03:00:00",
        "ventile": [valve],
        "oeffnungszeit": 5,
    }
    await plant.setup()
    await _call(plant, "time.auffrischen_uhrzeit", "set_value", time="04:00:00")
    plant.freezer.move_to("2026-06-16 02:59:58+02:00")
    await plant.advance(5)
    assert not plant.log
    plant.freezer.move_to("2026-06-16 03:59:58+02:00")
    await plant.advance(12)
    assert [state for _, entity, state in plant.log if entity == valve] == ["on", "off"]
