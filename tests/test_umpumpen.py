"""Umpumpen, eigene Füllstände und Tageszähler."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.gartenbewaesserung import config_flow as flow
from custom_components.gartenbewaesserung.const import DOMAIN, NotifyEvent

IBC, TERRACE = "fass_1", "fass_2"
PUMP_TERRACE = "input_boolean.pumpe_regenfass"
VALVE_TERRACE = "input_boolean.ventil_nach_ibc"
METER_TERRACE = "sensor.tag_nach_ibc"
PUMP_IBC = "input_boolean.pumpe_ibc"
VALVE_IBC = "input_boolean.ventil_ibc"
EVE = "input_boolean.eve_aqua"
METER_IBC = "sensor.tag_ibc"
GUTTER = "input_boolean.pumpe_dachrinne"
FULL = "binary_sensor.fass_voll"
IBC_TOP, IBC_MID, IBC_LOW = (f"binary_sensor.ibc_{k}" for k in ("oben", "mitte", "unten"))
TO_IBC = "umpumpen_1"
TO_TERRACE = "umpumpen_2"


@pytest.fixture
def garden(plant):
    """Die Anlage aus den Automationen."""
    for entity in (PUMP_TERRACE, VALVE_TERRACE, PUMP_IBC, VALVE_IBC, EVE, GUTTER):
        plant.set(entity, "off")
    for entity in (FULL, IBC_TOP, IBC_MID):
        plant.set(entity, "off")
    plant.set(IBC_LOW, "on")
    plant.set(METER_TERRACE, 0, "L")
    plant.set(METER_IBC, 0, "L")
    plant.options["faesser"] = {
        IBC: {
            "name": "IBC",
            "kapazitaet": 1900,
            "startinhalt": 1000,
            "warnschwelle": 300,
            "sensor_oben": IBC_TOP,
            "sensor_oben_liter": 1900,
            "sensor_mitte": IBC_MID,
            "sensor_mitte_liter": 1250,
            "sensor_unten": IBC_LOW,
            "sensor_unten_liter": 480,
            "korrektur": "mindest",
            "voll_verzoegerung": 0,
        },
        TERRACE: {
            "name": "Fass Terrasse",
            "kapazitaet": 300,
            "startinhalt": 200,
            "warnschwelle": 50,
            "sensor_voll": FULL,
            "sensor_voll_liter": 300,
            "korrektur": "mindest",
            "voll_verzoegerung": 5,
            "voll_ausschalten": [GUTTER, PUMP_IBC, EVE, VALVE_IBC],
        },
    }
    plant.options["umpumpen"] = {
        TO_IBC: {
            "name": "Fass → IBC",
            "von": TERRACE,
            "nach": IBC,
            "pumpe": PUMP_TERRACE,
            "ventil_1": VALVE_TERRACE,
            "messverfahren": "tageszaehler",
            "verbrauchssensor": METER_TERRACE,
            "zaehler_nachlauf": 0,
            "dauer": 10,
            "autostart": True,
        },
        TO_TERRACE: {
            "name": "IBC → Fass",
            "von": IBC,
            "nach": TERRACE,
            "pumpe": PUMP_IBC,
            "ventil_1": VALVE_IBC,
            "ventil_2": EVE,
            "messverfahren": "tageszaehler",
            "verbrauchssensor": METER_IBC,
            "zaehler_nachlauf": 30,
            "dauer": 60,
        },
    }
    plant.options["benachrichtigungen"] |= {
        "ereignisse": ["fass_voll", "umpumpen", "schaltfehler", "abgebrochen"],
        "durchsage_ziele": ["service:notify.alexa"],
        "durchsage_ereignisse": ["fass_voll"],
        "durchsage_von": "09:00:00",
        "durchsage_bis": "19:00:00",
        "ha_ereignisse": ["wassermangel"],
    }
    plant.spoken = []

    async def alexa(call):
        plant.spoken.append(dict(call.data))

    plant.hass.services.async_register("notify", "alexa", alexa)
    return plant


async def switch(plant, transfer: str, on: bool, name: str = "aktiv") -> None:
    """Schalter eines Umpumpvorgangs betätigen."""
    await plant.hass.services.async_call(
        "switch",
        "turn_on" if on else "turn_off",
        {"entity_id": f"switch.gartenbewaesserung_{transfer}_{name}"},
        blocking=True,
    )
    await plant.settle()


def level(plant, tank: str) -> float:
    """Berechneter Inhalt."""
    return float(plant.value(f"sensor.{tank}_inhalt"))


async def test_fass_nach_ibc_von_hand(garden):
    """Ventil vor Pumpe, nach zehn Minuten Schluss, Mengen auf beiden Seiten gebucht."""
    await garden.setup()
    assert (level(garden, IBC), level(garden, TERRACE)) == (1000, 200)
    garden.consume(METER_TERRACE, 0.1, PUMP_TERRACE)
    await switch(garden, TO_IBC, True)
    assert [entry[1] for entry in garden.log] == [VALVE_TERRACE]
    await garden.advance(2)
    assert garden.is_on(PUMP_TERRACE)
    assert garden.value(f"switch.{TO_IBC}_aktiv") == "on"
    await garden.advance(300)
    assert garden.attr(f"switch.{TO_IBC}_aktiv", "anzeige") == "Noch 04:59 · 30 Liter"
    await garden.advance(310)
    off = [entity for _, entity, state in garden.log if state == "off"]
    assert off == [PUMP_TERRACE, VALVE_TERRACE]
    assert garden.value(f"switch.{TO_IBC}_aktiv") == "off"
    assert level(garden, TERRACE) == pytest.approx(140, abs=0.5)
    assert level(garden, IBC) == pytest.approx(1060, abs=0.5)
    assert float(garden.value(f"sensor.{TO_IBC}_menge_letzter")) == pytest.approx(
        60, abs=0.5
    )
    # Umpumpen ist kein Verbrauch.
    assert float(garden.value("sensor.verbrauch_heute")) == 0
    assert garden.titles == [
        "Umpumpen Fass → IBC gestartet",
        "Umpumpen Fass → IBC abgeschlossen",
    ]


async def test_ibc_nach_fass_bis_voll(garden):
    """Die Vollmeldung beendet das Umpumpen, das andere Umpumpen startet nicht."""
    await garden.setup()
    garden.consume(METER_IBC, 0.25, PUMP_IBC)
    await switch(garden, TO_TERRACE, True)
    await garden.advance(3)
    assert all(garden.is_on(e) for e in (PUMP_IBC, VALVE_IBC, EVE))
    await garden.advance(200)
    garden.set(FULL, "on")
    await garden.advance(4)
    assert garden.is_on(PUMP_IBC)
    garden.log.clear()
    await garden.advance(3)
    # Die Pumpe der Dachrinne geht zusätzlich aus, die Reihenfolge bleibt erhalten.
    log = [entry for entry in garden.log if entry[1] != GUTTER]
    assert log[0][1:] == (PUMP_IBC, "off")
    assert {entry[1] for entry in log[1:]} == {VALVE_IBC, EVE}
    assert log[1][0] - log[0][0] == pytest.approx(1, abs=0.01)
    # Während des Nachlaufs meldet der Zähler noch fünf Liter.
    garden.on_tick = None
    garden.set(METER_IBC, 57)
    await garden.advance(40)
    assert level(garden, TERRACE) == 300
    assert level(garden, IBC) == pytest.approx(943, abs=0.1)
    grund = garden.attr(f"sensor.{TO_TERRACE}_letztes_ergebnis", "grund")
    assert grund == "Zielfass ist voll"
    assert garden.value(f"sensor.{TO_TERRACE}_letztes_ergebnis") == "abgeschlossen"
    assert not garden.is_on(PUMP_TERRACE)


async def test_ibc_nach_fass_von_hand_beenden(garden):
    """Ausschalten ist ein normales Ende und keine Störung."""
    await garden.setup()
    await switch(garden, TO_TERRACE, True)
    await garden.advance(10)
    await switch(garden, TO_TERRACE, False)
    assert garden.value(f"switch.{TO_TERRACE}_aktiv") == "off"
    with pytest.raises(ServiceValidationError, match="noch beendet"):
        await switch(garden, TO_TERRACE, True)
    await garden.advance(35)
    assert garden.value(f"sensor.{TO_TERRACE}_letztes_ergebnis") == "abgeschlossen"
    assert garden.value("binary_sensor.sammelstoerung") == "off"


async def test_volles_fass(garden):
    """Nach 5 s: Füllstand 300, Zulauf aus, Meldung, Durchsage, Umpumpen startet."""
    garden.freezer.move_to("2026-06-15 10:00:00+02:00")
    await garden.setup()
    garden.set(GUTTER, "on")
    garden.set(FULL, "on")
    await garden.advance(3)
    assert level(garden, TERRACE) == 200
    assert garden.is_on(GUTTER)
    await garden.advance(3)
    assert level(garden, TERRACE) == 300
    assert not garden.is_on(GUTTER)
    assert "Fass Terrasse ist voll" in garden.titles
    assert garden.spoken == [{"message": "Fass Terrasse ist voll"}]
    await garden.advance(3)
    assert garden.is_on(PUMP_TERRACE)
    assert garden.data_trigger(TO_IBC) == "automatik"


async def test_spritzer_loest_nichts_aus(garden):
    """Meldet der Sensor kürzer als die Wartezeit, passiert nichts."""
    await garden.setup()
    garden.set(FULL, "on")
    await garden.advance(4)
    garden.set(FULL, "off")
    await garden.advance(30)
    assert level(garden, TERRACE) == 200
    assert not garden.messages
    assert not garden.is_on(PUMP_TERRACE)


async def test_durchsage_nur_tagsueber(garden):
    """Um 04:00 Uhr bleibt Alexa still, die Push-Nachricht kommt trotzdem."""
    await garden.setup()
    garden.set(FULL, "on")
    await garden.advance(7)
    assert "Fass Terrasse ist voll" in garden.titles
    assert not garden.spoken


async def test_automatischer_start_abschaltbar(garden):
    """Ohne Automatik nur Meldung und Ausschalten."""
    await garden.setup()
    await switch(garden, TO_IBC, False, "autostart")
    garden.set(FULL, "on")
    await garden.advance(10)
    assert not garden.is_on(PUMP_TERRACE)
    assert garden.entry.options["umpumpen"][TO_IBC]["autostart"] is False


async def test_ibc_voll_stoppt_zulauf(garden):
    """„IBC voll“ beendet das Umpumpen sofort und verhindert einen neuen Start."""
    await garden.setup()
    await switch(garden, TO_IBC, True)
    await garden.advance(10)
    garden.set(IBC_TOP, "on")
    await garden.advance(1)
    assert not garden.is_on(PUMP_TERRACE)
    await garden.advance(5)
    assert level(garden, IBC) == 1900
    with pytest.raises(ServiceValidationError, match="IBC ist voll"):
        await switch(garden, TO_IBC, True)


async def test_ohne_vollmeldung_kein_umpumpen(garden):
    """Fällt der Vollsensor aus, könnte das Fass überlaufen."""
    await garden.setup()
    await switch(garden, TO_TERRACE, True)
    await garden.advance(10)
    garden.set(FULL, "unavailable")
    await garden.advance(20)
    assert garden.is_on(PUMP_IBC)
    await garden.advance(20)
    assert not garden.is_on(PUMP_IBC)
    await garden.advance(40)
    with pytest.raises(ServiceValidationError, match="Vollmeldung fehlt"):
        await switch(garden, TO_TERRACE, True)


async def test_sensoren_als_mindestfuellstand(garden):
    """1900, 1250 und 480 Liter sind Untergrenzen, nach oben wird nicht begrenzt."""
    garden.options["faesser"][IBC]["startinhalt"] = 100
    await garden.setup()
    assert level(garden, IBC) == 480
    garden.set(IBC_MID, "on")
    await garden.settle()
    assert level(garden, IBC) == 1250
    garden.set(IBC_MID, "off")
    await garden.settle()
    assert level(garden, IBC) == 1250
    await garden.hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": f"number.gartenbewaesserung_{IBC}_inhalt", "value": 700},
        blocking=True,
    )
    assert level(garden, IBC) == 700


async def test_sensoren_als_ober_und_untergrenze(garden):
    """Mit „mindestens und höchstens“ sinkt der Stand auf den trockenen Sensor."""
    garden.options["faesser"][IBC]["korrektur"] = "beide"
    await garden.setup()
    garden.set(IBC_LOW, "off")
    await garden.settle()
    assert level(garden, IBC) == 480


async def test_bewaesserung_wird_vom_fass_abgezogen(garden):
    """Nur Anzeige: Der Verbrauch senkt den Füllstand, sperrt aber nie."""
    garden.options["kreise"]["kreis_1"] |= {"entnahme": TERRACE, "dauer": 5}
    await garden.setup()
    garden.consume("sensor.zaehler_1", 0.8, "input_boolean.pumpe_1")
    await garden.press("kreis_1_starten")
    await garden.advance(310)
    assert level(garden, TERRACE) == 0
    assert garden.value("sensor.kreis_1_letztes_ergebnis") == "abgeschlossen"


async def test_niedriger_stand_als_meldung_in_ha(garden, monkeypatch):
    """„Fass leer“ erscheint in Home Assistant und nennt den Weg zum Auffüllen."""
    created = []
    monkeypatch.setattr(
        "custom_components.gartenbewaesserung.notifications"
        ".persistent_notification.async_create",
        lambda _hass, message, title, _id: created.append((title, message)),
    )
    await garden.setup()
    garden.entry.runtime_data.async_set_level(TERRACE, 45)
    assert created == [
        (
            "Füllstand niedrig: Fass Terrasse",
            "Noch 45 Liter im Fass.\nAuffüllen: Umpumpen „IBC → Fass“ einschalten.",
        )
    ]


async def test_bewaesserung_hat_vorrang(garden):
    """Braucht ein Kreis die Pumpe, endet das Umpumpen, dann startet der Kreis."""
    garden.options["kreise"]["kreis_1"] |= {"pumpe": PUMP_IBC, "ventil_1": VALVE_IBC}
    garden.options["allgemein"]["warteschlange"] = False
    await garden.setup()
    await switch(garden, TO_TERRACE, True)
    await garden.advance(10)
    garden.log.clear()
    await garden.press("kreis_1_starten")
    assert garden.value("sensor.kreis_1_status") == "wartend"
    await garden.advance(45)
    assert garden.value("sensor.kreis_1_status") == "bewaesserung_laeuft"
    pump = [state for _, entity, state in garden.log if entity == PUMP_IBC]
    assert pump == ["off", "on"]
    grund = garden.attr(f"sensor.{TO_TERRACE}_letztes_ergebnis", "grund")
    assert grund == "Bewässerung hat Vorrang"
    with pytest.raises(ServiceValidationError, match="Rasen hat Vorrang"):
        await switch(garden, TO_TERRACE, True)
    # Auch ein volles Fass schaltet die Pumpe der Bewässerung nicht aus.
    garden.set(FULL, "on")
    await garden.advance(10)
    assert garden.is_on(PUMP_IBC)
    assert garden.is_on(VALVE_IBC)


async def test_umpumpen_neben_fremder_bewaesserung(garden):
    """Ohne gemeinsame Geräte stören sich beide nicht."""
    await garden.setup()
    await garden.press("kreis_1_starten")
    await switch(garden, TO_IBC, True)
    await garden.advance(5)
    assert garden.is_on("input_boolean.pumpe_1")
    assert garden.is_on(PUMP_TERRACE)
    await garden.press("alle_stoppen")
    await garden.advance(5)
    assert not garden.is_on(PUMP_TERRACE)


async def test_nur_ein_umpumpen(garden):
    """Beide Richtungen gleichzeitig ergeben keinen Sinn."""
    await garden.setup()
    await switch(garden, TO_IBC, True)
    with pytest.raises(ServiceValidationError, match="läuft noch"):
        await switch(garden, TO_TERRACE, True)


@pytest.mark.parametrize("first", [8, 25])
async def test_tageszaehler_mit_stand_von_gestern(garden, first):
    """Zeigt der Zähler noch 20 Liter von gestern, zählt der erste neue Wert ganz."""
    garden.freezer.move_to("2026-06-15 20:00:00+02:00")
    await garden.setup()
    garden.set(METER_TERRACE, 20)
    await garden.settle()
    garden.freezer.move_to("2026-06-16 08:00:00+02:00")
    await switch(garden, TO_IBC, True)
    await garden.advance(30)
    garden.set(METER_TERRACE, first)
    await garden.advance(5)
    garden.set(METER_TERRACE, first + 4)
    await garden.advance(6)
    garden.show()
    amount = float(garden.value(f"sensor.{TO_IBC}_menge_aktuell"))
    assert amount == first + 4


async def test_tageszaehler_noch_nicht_zurueckgesetzt(garden):
    """Zählt das Gerät am neuen Tag einfach weiter, zählt nur der Zuwachs."""
    garden.freezer.move_to("2026-06-15 20:00:00+02:00")
    await garden.setup()
    garden.set(METER_TERRACE, 271)
    await garden.settle()
    garden.freezer.move_to("2026-06-16 00:30:00+02:00")
    await switch(garden, TO_IBC, True)
    await garden.advance(5)
    garden.set(METER_TERRACE, 272)
    await garden.advance(5)
    garden.set(METER_TERRACE, 274)
    await garden.advance(6)
    garden.show()
    assert float(garden.value(f"sensor.{TO_IBC}_menge_aktuell")) == 3


async def test_tageszaehler_am_selben_tag(garden):
    """Der zweite Vorgang des Tages zählt nur seine eigene Menge."""
    await garden.setup()
    garden.set(METER_TERRACE, 60)
    await garden.settle()
    await switch(garden, TO_IBC, True)
    await garden.advance(5)
    garden.set(METER_TERRACE, 75)
    await garden.advance(6)
    garden.show()
    assert float(garden.value(f"sensor.{TO_IBC}_menge_aktuell")) == 15


async def test_tageszaehler_ueber_mitternacht(garden):
    """Springt der Zähler während des Vorgangs auf null, geht nichts verloren."""
    garden.freezer.move_to("2026-06-15 23:58:00+02:00")
    await garden.setup()
    garden.set(METER_TERRACE, 50)
    await garden.settle()
    await switch(garden, TO_IBC, True)
    await garden.advance(10)
    garden.set(METER_TERRACE, 60)
    await garden.advance(120)
    garden.set(METER_TERRACE, 0)
    await garden.advance(2)
    garden.set(METER_TERRACE, 58)
    await garden.advance(6)
    garden.show()
    assert float(garden.value(f"sensor.{TO_IBC}_menge_aktuell")) == 68


async def test_zaehler_auffrischen(garden):
    """Um 03:00 Uhr öffnen freie Ventile kurz, ohne Pumpe, und schließen wieder."""
    garden.freezer.move_to("2026-06-15 02:59:00+02:00")
    garden.options["zaehler"] = {
        "auffrischen": True,
        "uhrzeit": "03:00:00",
        "ventile": [VALVE_IBC, VALVE_TERRACE, "input_boolean.ventil_1a"],
        "oeffnungszeit": 5,
    }
    await garden.setup()
    garden.set("input_boolean.ventil_1a", "on")
    await garden.advance(60)
    assert garden.is_on(VALVE_IBC)
    assert garden.is_on(VALVE_TERRACE)
    with pytest.raises(ServiceValidationError, match="aufgefrischt"):
        await switch(garden, TO_IBC, True)
    await garden.advance(7)
    assert not garden.is_on(VALVE_IBC)
    assert not garden.is_on(VALVE_TERRACE)
    # Ein schon offenes Ventil gehört zu etwas anderem und bleibt offen.
    assert garden.is_on("input_boolean.ventil_1a")
    assert not any("pumpe" in entity for _, entity, _ in garden.log)
    garden.log.clear()
    await garden.advance(24 * 3600, 60)
    assert (VALVE_IBC, "on") in {entry[1:] for entry in garden.log}


async def test_auffrischen_schliesst_auch_nach_neustart(garden, hass_storage):
    """Fällt Home Assistant bei offenem Ventil aus, wird es danach geschlossen."""
    garden.freezer.move_to("2026-06-15 02:59:58+02:00")
    garden.options["zaehler"] = {
        "auffrischen": True,
        "ventile": ["input_boolean.ventil_extra"],
        "oeffnungszeit": 5,
    }
    garden.set("input_boolean.ventil_extra", "off")
    entry = await garden.setup(recover=False)
    await garden.advance(4)
    assert garden.is_on("input_boolean.ventil_extra")
    key = f"{DOMAIN}.{entry.entry_id}"
    snapshot = {**hass_storage[key], "data": dict(hass_storage[key]["data"])}
    assert snapshot["data"]["open_valves"] == ["input_boolean.ventil_extra"]
    await garden.unload()
    assert not garden.is_on("input_boolean.ventil_extra")
    hass_storage[key] = snapshot
    garden.set("input_boolean.ventil_extra", "on")
    await garden.hass.config_entries.async_setup(entry.entry_id)
    await garden.advance(2)
    assert not garden.is_on("input_boolean.ventil_extra")


async def test_fuellstand_uebersteht_neustart(garden):
    """Der berechnete Stand bleibt, eine alte Vollmeldung startet nichts neu."""
    entry = await garden.setup()
    garden.entry.runtime_data.async_set_level(IBC, 777)
    garden.set(FULL, "on")
    await switch(garden, TO_IBC, False, "autostart")
    await garden.advance(8)
    await switch(garden, TO_IBC, True, "autostart")
    await garden.unload()
    garden.messages.clear()
    await garden.hass.config_entries.async_setup(entry.entry_id)
    await garden.advance(20)
    assert level(garden, IBC) == 777
    assert not garden.messages
    assert not garden.is_on(PUMP_TERRACE)


async def test_voll_waehrend_home_assistant_aus_war(garden):
    """Wurde das Fass in der Zwischenzeit voll, wird das nachgeholt."""
    entry = await garden.setup()
    await garden.unload()
    garden.set(FULL, "on")
    await garden.hass.config_entries.async_setup(entry.entry_id)
    await garden.advance(20)
    assert "Fass Terrasse ist voll" in garden.titles
    assert garden.is_on(PUMP_TERRACE)


async def test_neustart_schaltet_umpumpen_ab(garden):
    """Auch hier gilt: nach dem Laden erst Pumpe aus, dann Ventile."""
    entry = await garden.setup()
    await garden.unload()
    for entity in (PUMP_IBC, VALVE_IBC, EVE):
        garden.set(entity, "on")
    garden.log.clear()
    await garden.hass.config_entries.async_setup(entry.entry_id)
    await garden.advance(3)
    assert garden.log[0][1] == PUMP_IBC
    assert not any(garden.is_on(e) for e in (PUMP_IBC, VALVE_IBC, EVE))


async def test_ohne_pumpe_keine_entitaeten(plant):
    """Ungenutztes Umpumpen erzeugt weder Geräte noch Entitäten."""
    entry = await plant.setup()
    entities = er.async_entries_for_config_entry(er.async_get(plant.hass), entry.entry_id)
    assert not [item for item in entities if "umpumpen" in item.entity_id]


async def test_update_uebernimmt_helfer(plant):
    """Aus dem Zahlen-Helfer wird der Startwert, danach zählt nur die Integration."""
    plant.set("input_number.ibc_level", 1111, "L")
    plant.options["faesser"][IBC] |= {
        "inhalt_entitaet": "input_number.ibc_level",
        "autokorrektur": False,
    }
    plant.options["faesser"][TERRACE]["autokorrektur"] = True
    plant.entry = MockConfigEntry(
        domain=DOMAIN, title="Garten", options=plant.options, version=1
    )
    plant.entry.add_to_hass(plant.hass)
    assert await plant.hass.config_entries.async_setup(plant.entry.entry_id)
    await plant.advance(3)
    assert plant.entry.version == 3
    assert "inhalt_entitaet" not in plant.entry.options["faesser"][IBC]
    assert plant.entry.options["faesser"][IBC]["korrektur"] == "mindest"
    # Ein echter Sensor bleibt erhalten.
    kept = plant.entry.options["faesser"][TERRACE]
    assert (kept["inhalt_entitaet"], kept["korrektur"]) == ("sensor.fass_2", "beide")
    assert float(plant.value("sensor.fass_1_inhalt")) == 1111
    plant.set("input_number.ibc_level", 5)
    await plant.settle()
    assert float(plant.value("sensor.fass_1_inhalt")) == 1111


async def test_umpumpen_nachtraeglich_einrichten(plant):
    """Umpumpen lässt sich über das Zahnrad ergänzen und hat gleich Entitäten."""
    plant.set("switch.pumpe_regenfass", "off")
    plant.set("switch.ventil_nach_ibc", "off")
    entry = await plant.setup()
    options = plant.hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    assert result["menu_options"]["umpumpen_1"] == "Umpumpen: Fass 2 → Fass 1"
    result = await options.async_configure(
        result["flow_id"], {"next_step_id": "umpumpen_1"}
    )
    result = await options.async_configure(
        result["flow_id"],
        {
            "name": "Fass → IBC",
            "pumpe": "switch.pumpe_regenfass",
            "ventil_1": "switch.ventil_nach_ibc",
            "messung": {},
            "sicherheit": {},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await plant.advance(20)
    assert plant.value("switch.umpumpen_1_aktiv") == "off"


async def test_halbe_minuten(plant):
    """6 Minuten 30 Sekunden lassen sich im Formular und als Entität einstellen."""
    entry = await plant.setup()
    entity_id = "number.gartenbewaesserung_kreis_1_dauer"
    await plant.hass.services.async_call(
        "number", "set_value", {"entity_id": entity_id, "value": 6.5}, blocking=True
    )
    assert entry.options["kreise"]["kreis_1"]["dauer"] == 6.5
    assert float(plant.value("number.kreis_1_dauer")) == 6.5
    assert plant.hass.states.get(entity_id).attributes["step"] == 0.5


@pytest.mark.parametrize("chosen_all", [True, False])
async def test_neue_meldungen_beim_update(plant, chosen_all):
    """Wer alles gewählt hatte, bekommt die neuen Ereignisse, sonst niemand."""
    old = [e.value for e in NotifyEvent if e.value not in ("fass_voll", "umpumpen")]
    chosen = old if chosen_all else old[:3]
    plant.options["benachrichtigungen"] = {"ereignisse": chosen}
    plant.entry = MockConfigEntry(
        domain=DOMAIN, title="Garten", options=plant.options, version=1
    )
    plant.entry.add_to_hass(plant.hass)
    assert await plant.hass.config_entries.async_setup(plant.entry.entry_id)
    events = plant.entry.options["benachrichtigungen"]["ereignisse"]
    assert ("fass_voll" in events) is chosen_all


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"nach": TERRACE}, "same_tank"),
        ({"pumpe": None}, "transfer_pump_required"),
        ({"ventil_2": PUMP_TERRACE}, "duplicate_entity"),
        ({"verbrauchssensor": None}, "meter_incomplete"),
        ({}, None),
    ],
)
async def test_pruefung_umpumpen(garden, changes, error):
    """Widersprüchliche Angaben werden erkannt."""
    data = {**garden.options["umpumpen"][TO_IBC], **changes}
    data = {key: value for key, value in data.items() if value is not None}
    errors = flow.validate_transfer(garden.hass, TO_IBC, data)
    assert errors == ({"base": error} if error else {})


async def test_zweite_einrichtung_nicht_moeglich(garden):
    """Bleibt eine einzelne Anlage."""
    await garden.setup()
    result = await garden.hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
