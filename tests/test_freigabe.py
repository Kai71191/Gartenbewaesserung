"""Freigabelogik, Zeitplan, Warteschlange und die Fässer als reine Anzeige."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.gartenbewaesserung.const import DOMAIN
from custom_components.gartenbewaesserung.schedule import next_start

PUMP = "input_boolean.pumpe_1"
BERLIN = ZoneInfo("Europe/Berlin")
HOUR = 3600


async def run_until_after_start(plant):
    """Bis kurz nach 05:00 Uhr vorstellen."""
    await plant.advance(HOUR + 5, 30)
    await plant.advance(5)


@pytest.mark.parametrize(
    ("entity", "value", "reason"),
    [
        ("sensor.temperatur", 18, "Temperaturprognose zu niedrig"),
        ("sensor.regen_heute", 8, "Niederschlagsprognose für heute zu hoch"),
        ("sensor.regen_morgen", 12, "Niederschlagsprognose für morgen zu hoch"),
        ("sensor.temperatur", "unavailable", "Temperaturprognose: nicht verfügbar"),
        ("sensor.regen_morgen", "unknown", "für morgen: nicht verfügbar"),
    ],
)
async def test_wetter_verhindert_automatik(plant, entity, value, reason):
    """Kein automatischer Start, der Grund ist sichtbar und wird gemeldet."""
    await plant.setup()
    plant.set(entity, value)
    await plant.settle()
    assert plant.value("sensor.kreis_1_status") == "gesperrt"
    assert reason in plant.value("sensor.kreis_1_sperrgrund")
    assert plant.value("binary_sensor.wetterfreigabe") == "off"
    await run_until_after_start(plant)
    assert not plant.log
    assert "Bewässerung Rasen ausgelassen" in plant.titles
    assert reason in plant.messages[0]["message"]
    # Kein unkontrolliertes Nachholen, wenn sich das Wetter danach bessert.
    good = 28 if "temperatur" in entity else 0
    plant.set(entity, good)
    await plant.advance(120)
    assert not plant.is_on(PUMP)
    # Von Hand geht es trotz des Wetters.
    plant.set(entity, value)
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    assert plant.is_on(PUMP)


async def test_alle_sperrgruende_werden_angezeigt(plant):
    """Nicht nur der erste Grund, deaktivierte Prüfungen sind gekennzeichnet."""
    plant.options["allgemein"]["freigabe"] = False
    await plant.setup()
    plant.set("sensor.regen_morgen", 12)
    plant.set("sensor.temperatur", 15)
    await plant.settle()
    reasons = plant.attr("sensor.sperrgrund", "sperrgruende")
    assert len(reasons) == 3
    assert any("Bewässerungsfreigabe ist ausgeschaltet" in item for item in reasons)
    ignored = plant.attr("sensor.sperrgrund", "nicht_beruecksichtigt")
    assert ignored == ["Niederschlag der letzten 24 Stunden nicht berücksichtigt"]
    status = plant.attr("binary_sensor.niederschlag_24h_erfuellt", "bewertung")
    assert status == "Nicht berücksichtigt"
    assert plant.value("binary_sensor.gesamtfreigabe") == "off"


async def test_pruefung_morgen_abschaltbar(plant):
    """Eine deaktivierte Prüfung blockiert auch bei fehlendem Wert nicht."""
    await plant.setup()
    plant.set("sensor.regen_morgen", "unavailable")
    await plant.hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.gartenbewaesserung_regen_morgen_pruefen"},
        blocking=True,
    )
    await plant.settle()
    assert plant.value("binary_sensor.kreis_1_freigabe") == "on"
    await run_until_after_start(plant)
    assert plant.is_on(PUMP)


async def test_eigene_grenzwerte_eines_kreises(plant):
    """Ein Kreis überschreibt Grenzwerte, die anderen bleiben zentral."""
    plant.options["kreise"]["kreis_1"] |= {
        "eigene_grenzwerte": True,
        "temperatur_min": 10,
        "regen_morgen_modus": "aus",
    }
    await plant.setup()
    plant.set("sensor.temperatur", 15)
    plant.set("sensor.regen_morgen", 30)
    await plant.settle()
    assert plant.value("binary_sensor.kreis_1_freigabe") == "on"
    assert plant.value("binary_sensor.kreis_2_freigabe") == "off"


async def test_grenzwert_ist_nicht_erfuellt(plant):
    """„Über“ und „unter“ dem Grenzwert schließen den Grenzwert selbst aus."""
    await plant.setup()
    plant.set("sensor.temperatur", 20)
    plant.set("sensor.regen_heute", 3)
    await plant.settle()
    assert plant.value("binary_sensor.temperatur_erfuellt") == "off"
    assert plant.value("binary_sensor.niederschlag_heute_erfuellt") == "off"


async def test_wochentage_je_kreis(plant):
    """Jeder Kreis hat eigene Tage, der Termin rückt auf den nächsten passenden."""
    plant.options["kreise"]["kreis_1"]["wochentage"] = ["mi", "fr"]
    await plant.setup()
    assert plant.value("sensor.kreis_1_naechster_start") == "2026-06-17T03:00:00+00:00"
    assert plant.value("sensor.kreis_2_naechster_start") == "2026-06-15T03:15:00+00:00"
    await run_until_after_start(plant)
    assert not plant.log
    assert "Wochentag nicht freigegeben (Montag)" in plant.messages[0]["message"]
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    assert plant.is_on(PUMP)


async def test_wochentage_ueber_schalter(plant):
    """Ein Schalter ändert nur seinen Kreis und wirkt sofort auf den Termin."""
    await plant.setup()
    await plant.hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.gartenbewaesserung_kreis_1_wochentag_mo"},
        blocking=True,
    )
    assert plant.value("sensor.kreis_1_naechster_start") == "2026-06-16T03:00:00+00:00"
    assert plant.value("sensor.kreis_2_naechster_start") == "2026-06-15T03:15:00+00:00"
    assert plant.value("switch.kreis_2_wochentag_mo") == "on"
    assert plant.entry.options["kreise"]["kreis_1"]["wochentage"] == [
        "di",
        "mi",
        "do",
        "fr",
        "sa",
        "so",
    ]


async def test_gemeinsame_wochentage_werden_uebernommen(plant):
    """Beim Update bleibt je Kreis genau das übrig, was bisher zusammen galt."""
    plant.options["allgemein"]["wochentage"] = ["mi", "fr"]
    plant.options["kreise"]["kreis_1"]["wochentage"] = ["mo", "fr"]
    entry = MockConfigEntry(domain=DOMAIN, options=plant.options, version=2)
    entry.add_to_hass(plant.hass)
    plant.entry = entry
    assert await plant.hass.config_entries.async_setup(entry.entry_id)
    await plant.advance(3)
    assert entry.version == 3
    assert "wochentage" not in entry.options["allgemein"]
    circuits = entry.options["kreise"]
    assert circuits["kreis_1"]["wochentage"] == ["fr"]
    assert circuits["kreis_2"]["wochentage"] == ["mi", "fr"]
    assert plant.hass.states.get("switch.gartenbewaesserung_wochentag_mo") is None


async def test_mehrere_startzeiten(plant):
    """Jede Startzeit gilt, der nächste Termin wird richtig gewählt."""
    plant.options["kreise"]["kreis_1"]["startzeiten"] = [
        {"zeit": "19:30:00"},
        {"zeit": "05:30:00"},
    ]
    await plant.setup()
    assert plant.value("sensor.kreis_1_naechster_start") == "2026-06-15T03:30:00+00:00"
    await plant.advance(2 * HOUR, 60)
    assert plant.value("sensor.kreis_1_naechster_start") == "2026-06-15T17:30:00+00:00"


@pytest.mark.parametrize("content", [5, "unavailable", "unknown"])
async def test_faesser_sperren_keinen_start(plant, content):
    """Leeres oder unbekanntes Fass: Automatik und Start von Hand laufen trotzdem."""
    plant.set("sensor.fass_1", content)
    plant.set("sensor.fass_2", content)
    await plant.setup()
    assert plant.value("sensor.kreis_1_sperrgrund") == "Freigegeben"
    assert plant.value("binary_sensor.gesamtfreigabe") == "on"
    await run_until_after_start(plant)
    assert plant.is_on(PUMP)


async def test_faesser_beenden_keine_bewaesserung(plant):
    """Leert sich das Fass oder fällt der Sensor aus, läuft die Pumpe weiter."""
    plant.options["faesser"]["fass_1"] |= {
        "sensor_unten": "binary_sensor.unten",
        "sensor_unten_liter": 150,
        "plausibilitaet": True,
    }
    plant.set("binary_sensor.unten", "on")
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(10)
    plant.set("sensor.fass_1", 0)
    plant.set("binary_sensor.unten", "off")
    await plant.advance(120)
    assert plant.is_on(PUMP)
    plant.set("sensor.fass_1", "unavailable")
    plant.set("binary_sensor.unten", "unavailable")
    await plant.advance(120)
    assert plant.is_on(PUMP)
    assert plant.value("binary_sensor.kreis_1_stoerung") == "off"


async def test_niedriger_fuellstand_wird_einmal_gemeldet(plant):
    """Schwankungen um die Schwelle erzeugen keine Meldungsflut."""
    await plant.setup()
    for content in (310, 299, 301, 298, 302, 297):
        plant.set("sensor.fass_1", content)
        await plant.settle()
    assert plant.value("binary_sensor.fass_1_fuellstand_niedrig") == "on"
    assert plant.titles.count("Füllstand niedrig: Großes Fass") == 1
    plant.set("sensor.fass_1", 400)
    await plant.settle()
    plant.set("sensor.fass_1", 290)
    await plant.settle()
    assert plant.titles.count("Füllstand niedrig: Großes Fass") == 2


async def test_warteschlange(plant):
    """Überschneidungen laufen nacheinander, die Freigabe wird neu geprüft."""
    plant.options["kreise"]["kreis_1"]["max_laufzeit"] = 30
    await plant.setup()
    await plant.advance(HOUR + 16 * 60, 30)
    assert plant.value("sensor.laufender_kreis") == "Rasen"
    assert plant.attr("sensor.laufender_kreis", "wartend") == ["Beeren"]
    assert plant.value("sensor.kreis_2_status") == "wartend"
    await plant.advance(15 * 60, 5)
    assert plant.value("sensor.laufender_kreis") == "Beeren"
    assert plant.attr("sensor.laufender_kreis", "wartend") == ["Pflanzbeete"]
    assert not plant.is_on(PUMP)
    # Vor dem Start der Pflanzbeete verschlechtert sich die Prognose.
    plant.set("sensor.regen_heute", 9)
    await plant.advance(20 * 60, 5)
    assert plant.value("sensor.laufender_kreis") == "Keiner"
    assert not any(entity == "input_boolean.pumpe_3" for _, entity, _ in plant.log)
    assert "Bewässerung Pflanzbeete ausgelassen" in plant.titles


async def test_nie_zwei_pumpen_gleichzeitig(plant):
    """Standardmäßig läuft höchstens ein Kreis."""
    await plant.setup()
    for number in (1, 2, 3):
        await plant.press(f"kreis_{number}_starten")
    running = 0
    for _ in range(70 * 6):
        await plant.advance(10, 10)
        pumps = sum(plant.is_on(f"input_boolean.pumpe_{n}") for n in (1, 2, 3))
        running = max(running, pumps)
    assert running == 1
    done = [
        entity for _, entity, state in plant.log if "pumpe" in entity and state == "on"
    ]
    assert [entity[-1] for entity in done[:3]] == ["1", "2", "3"]


async def test_prioritaet(plant):
    """Höhere Priorität überholt in der Warteschlange."""
    plant.options["kreise"]["kreis_3"]["prioritaet"] = 5
    await plant.setup()
    for number in (1, 2, 3):
        await plant.press(f"kreis_{number}_starten")
    assert plant.attr("sensor.laufender_kreis", "wartend") == ["Pflanzbeete", "Beeren"]


async def test_maximale_wartezeit(plant):
    """Veraltete Anforderungen verfallen."""
    plant.options["allgemein"]["max_wartezeit"] = 5
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.press("kreis_2_starten")
    await plant.advance(6 * 60, 5)
    assert plant.value("sensor.wartende_kreise") == "0"
    assert "Bewässerung Beeren ausgelassen" in plant.titles


async def test_warteschlange_ausgeschaltet(plant):
    """Ohne Warteschlange fällt der überlappende Start aus."""
    plant.options["allgemein"]["warteschlange"] = False
    await plant.setup()
    await plant.press("kreis_1_starten")
    with pytest.raises(ServiceValidationError, match="Warteschlange"):
        await plant.press("kreis_2_starten")


async def test_parallelbetrieb_nur_mit_eigenem_zaehler(plant):
    """Gemeinsamer Zähler erzwingt auch im Parallelbetrieb die Reihenfolge."""
    plant.options["allgemein"]["parallelbetrieb"] = True
    plant.options["kreise"]["kreis_3"]["verbrauchssensor"] = "sensor.zaehler_1"
    await plant.setup()
    for number in (1, 2, 3):
        await plant.press(f"kreis_{number}_starten")
    await plant.advance(5)
    assert plant.is_on("input_boolean.pumpe_1")
    assert plant.is_on("input_boolean.pumpe_2")
    assert not plant.is_on("input_boolean.pumpe_3")
    assert plant.attr("sensor.laufender_kreis", "wartend") == ["Pflanzbeete"]


async def test_verpasster_termin_wird_nicht_nachgeholt(plant):
    """Springt die Uhr über den Termin, startet nichts."""
    await plant.setup()
    await plant.advance(3 * HOUR, 3 * HOUR)
    await plant.advance(60)
    assert not plant.log
    assert "Termin verpasst" in plant.messages[0]["message"]


async def test_pumpe_schon_eingeschaltet(plant):
    """Eine von außen eingeschaltete Pumpe sperrt den Start."""
    await plant.setup()
    plant.set(PUMP, "on")
    await plant.settle()
    with pytest.raises(ServiceValidationError, match="bereits"):
        await plant.press("kreis_1_starten")


async def test_pumpe_waehrend_der_wartezeit_eingeschaltet(plant):
    """Auch der wartende Kreis prüft die Pumpe unmittelbar vor dem Start."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.press("kreis_2_starten")
    plant.set("input_boolean.pumpe_2", "on")
    await plant.press("kreis_1_stoppen")
    await plant.advance(5)
    assert plant.value("sensor.laufender_kreis") == "Keiner"
    assert "Bewässerung Beeren ausgelassen" in plant.titles


def test_naechster_start_bei_zeitumstellung():
    """02:30 Uhr fehlt am 29.03.2026 und kommt am 25.10.2026 doppelt vor."""
    times, days = [time(2, 30)], range(7)
    before = datetime(2026, 3, 29, 0, 0, tzinfo=BERLIN).astimezone(UTC)
    planned = next_start(before, times, days, BERLIN)
    assert planned.astimezone(BERLIN).time() == time(3, 30)
    before = datetime(2026, 10, 25, 0, 0, tzinfo=BERLIN).astimezone(UTC)
    first = next_start(before, times, days, BERLIN)
    second = next_start(first, times, days, BERLIN)
    assert second - first == timedelta(hours=25)


def test_naechster_start_in_einer_woche():
    """Einziger Wochentag, Termin heute schon vorbei."""
    now = datetime(2026, 6, 15, 6, 0, tzinfo=BERLIN).astimezone(UTC)
    planned = next_start(now, [time(5, 0)], [0], BERLIN)
    assert planned.astimezone(BERLIN).date().isoformat() == "2026-06-22"
    assert next_start(now, [], [0], BERLIN) is None
    assert next_start(now, [time(5, 0)], [], BERLIN) is None
