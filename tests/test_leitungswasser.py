"""Bewässern mit Leitungsdruck: nur Ventile, alle Pumpen gesperrt."""

from __future__ import annotations

from homeassistant.exceptions import ServiceValidationError
import pytest

from .test_umpumpen import (  # noqa: F401
    EVE,
    FULL,
    IBC,
    METER_IBC,
    PUMP_IBC,
    PUMP_TERRACE,
    TO_IBC,
    TO_TERRACE,
    VALVE_IBC,
    VALVE_TERRACE,
    garden,
    level,
    switch,
)


@pytest.fixture
def tap(garden):  # noqa: F811
    """Anlage mit einem Kreis aus dem IBC, Ventile und Zähler wie beim Umpumpen."""
    circuit = garden.options["kreise"]["kreis_1"]
    circuit.pop("ventil_3", None)
    circuit.update(
        {
            "name": "Beeren",
            "pumpe": PUMP_IBC,
            "ventil_1": EVE,
            "ventil_2": VALVE_IBC,
            "entnahme": IBC,
            "messverfahren": "tageszaehler",
            "verbrauchssensor": METER_IBC,
            "zaehler_nachlauf": 0,
            "dauer": 2,
        }
    )
    garden.options["benachrichtigungen"]["ereignisse"] = [
        "gestartet",
        "umpumpen",
        "schaltfehler",
    ]
    return garden


async def _tap(plant, on: bool = True) -> None:
    await plant.hass.services.async_call(
        "switch",
        "turn_on" if on else "turn_off",
        {"entity_id": "switch.gartenbewaesserung_leitungswasser"},
        blocking=True,
    )
    await plant.settle()


def _on(plant) -> set[str]:
    """Alle eingeschalteten Geräte aus dem Protokoll."""
    return {entity for _, entity, state in plant.log if state == "on"}


async def test_bewaesserung_nur_mit_ventilen(tap):
    """Die Pumpe bleibt aus, gemessen wird trotzdem, das Fass bleibt voll."""
    await tap.setup()
    await _tap(tap)
    before = level(tap, IBC)
    await tap.press("kreis_1_starten")
    await tap.advance(3)
    assert _on(tap) == {EVE, VALVE_IBC}
    assert tap.value("sensor.kreis_1_status") == "bewaesserung_laeuft"
    assert tap.value("sensor.wasserweg") == "Leitungswasser → Beeren"
    assert "Mit Leitungswasser" in tap.messages[-1]["message"]
    tap.set(METER_IBC, 12)
    await tap.advance(120)
    assert not tap.is_on(EVE) and not tap.is_on(VALVE_IBC)
    assert float(tap.value("sensor.kreis_1_verbrauch_letzter")) == 12
    assert tap.value("sensor.kreis_1_letztes_ergebnis") == "abgeschlossen"
    assert tap.value("binary_sensor.kreis_1_stoerung") == "off"
    assert level(tap, IBC) == before
    assert PUMP_IBC not in {entity for _, entity, _ in tap.log}


async def test_zeitplan_laeuft_mit_leitungswasser(tap):
    """Der automatische Start um 05:00 Uhr nutzt ebenfalls nur die Ventile."""
    await tap.setup()
    await _tap(tap)
    tap.freezer.move_to("2026-06-16 04:59:58+02:00")
    await tap.advance(8)
    assert {EVE, VALVE_IBC} <= _on(tap)
    assert PUMP_IBC not in _on(tap)


async def test_umpumpen_ist_gesperrt(tap):
    """Weder von Hand noch bei vollem Fass läuft eine Pumpe an."""
    await tap.setup()
    await _tap(tap)
    for transfer in (TO_IBC, TO_TERRACE):
        with pytest.raises(ServiceValidationError, match="Leitungswasser"):
            await switch(tap, transfer, True)
        assert (
            tap.attr(f"switch.{transfer}_aktiv", "anzeige") == "Gesperrt: Leitungswasser"
        )
    tap.messages.clear()
    tap.set(FULL, "on")
    await tap.advance(20)
    assert not _on(tap)
    assert not [title for title in tap.titles if "ausgelassen" in title]
    # Ohne Leitungswasser geht es wieder.
    tap.set(FULL, "off")
    await _tap(tap, False)
    await switch(tap, TO_IBC, True)
    await tap.advance(3)
    assert tap.is_on(PUMP_TERRACE)


@pytest.mark.parametrize("start_with_tap", [False, True])
async def test_umschalten_beendet_alles(tap, start_with_tap):
    """Der laufende Vorgang endet geordnet, danach gilt die neue Wasserquelle."""
    await tap.setup()
    await _tap(tap, start_with_tap)
    await tap.press("kreis_1_starten")
    await tap.advance(5)
    assert tap.is_on(PUMP_IBC) is not start_with_tap
    tap.log.clear()
    await _tap(tap, not start_with_tap)
    await tap.advance(4)
    assert not _on(tap)
    order = [entity for _, entity, _ in tap.log]
    if not start_with_tap:
        assert order[0] == PUMP_IBC
    assert {EVE, VALVE_IBC} <= set(order)
    for entity in (PUMP_IBC, EVE, VALVE_IBC):
        assert not tap.is_on(entity)
    assert tap.value("binary_sensor.kreis_1_stoerung") == "off"
    await tap.press("kreis_1_starten")
    await tap.advance(5)
    assert tap.is_on(PUMP_IBC) is start_with_tap


async def test_umschalten_beendet_umpumpen(tap):
    """Auch ein laufendes Umpumpen endet beim Umschalten."""
    await tap.setup()
    await switch(tap, TO_TERRACE, True)
    await tap.advance(4)
    assert tap.is_on(PUMP_IBC)
    await _tap(tap)
    await tap.advance(4)
    for entity in (PUMP_IBC, EVE, VALVE_IBC):
        assert not tap.is_on(entity)


async def test_fremd_eingeschaltete_pumpe_geht_wieder_aus(tap):
    """Von Hand oder durch eine andere Automation: Die Pumpe wird sofort gestoppt."""
    await tap.setup()
    tap.set(PUMP_IBC, "on")
    await _tap(tap)
    await tap.advance(1)
    assert not tap.is_on(PUMP_IBC)
    await tap.press("kreis_1_starten")
    await tap.advance(4)
    tap.set(PUMP_IBC, "on")
    await tap.advance(1)
    assert not tap.is_on(PUMP_IBC)
    assert tap.is_on(EVE)
    # Mit Fasswasser mischt sich die Integration nicht ein.
    await _tap(tap, False)
    await tap.advance(4)
    tap.set(PUMP_TERRACE, "on")
    await tap.advance(20)
    assert tap.is_on(PUMP_TERRACE)


async def test_pumpe_laesst_sich_nicht_ausschalten(tap):
    """Der Fehlschlag wird einmal gemeldet, versucht wird es weiter."""
    await tap.setup()
    await _tap(tap)
    tap.messages.clear()
    tap.ignore_off.add(PUMP_IBC)
    tap.set(PUMP_IBC, "on")
    await tap.advance(90)
    assert tap.titles.count("Pumpe läuft trotz Leitungswasser") == 1
    tap.ignore_off.clear()
    await tap.advance(30)
    assert not tap.is_on(PUMP_IBC)


async def test_abgezogene_pumpe_stoert_nicht(tap):
    """Auch nach einem Neustart läuft die Bewässerung ohne erreichbare Pumpe."""
    tap.options["betrieb"] = {"leitungswasser": True}
    tap.set(PUMP_IBC, "unavailable")
    await tap.setup()
    await tap.advance(120)
    assert tap.value("switch.leitungswasser") == "on"
    assert tap.value("binary_sensor.kreis_1_stoerung") == "off"
    assert "alle Ventile sind zu" in tap.attr("sensor.wasserweg", "anzeige")
    await tap.press("kreis_1_starten")
    await tap.advance(5)
    assert tap.is_on(EVE)
    tap.set(PUMP_IBC, "on")
    await tap.advance(2)
    assert not tap.is_on(PUMP_IBC)
    assert tap.is_on(EVE)


async def test_ventil_klemmt_bei_leitungswasser(tap):
    """Schließt ein Ventil nicht, gibt es eine Störung und weitere Versuche."""
    await tap.setup()
    await _tap(tap)
    await tap.press("kreis_1_starten")
    await tap.advance(5)
    tap.ignore_off.add(EVE)
    await tap.press("kreis_1_stoppen")
    await tap.advance(60)
    assert tap.value("binary_sensor.kreis_1_stoerung") == "on"
    assert not tap.is_on(VALVE_IBC)
    tap.ignore_off.clear()
    await tap.advance(60)
    assert not tap.is_on(EVE)


async def test_ohne_ventil_kein_start(tap):
    """Ohne Ventil ließe sich Leitungswasser nicht absperren."""
    for key in ("ventil_1", "ventil_2"):
        del tap.options["kreise"]["kreis_1"][key]
    await tap.setup()
    await _tap(tap)
    with pytest.raises(ServiceValidationError, match="mindestens ein Ventil"):
        await tap.press("kreis_1_starten")


async def test_kein_auffrischen_mit_leitungsdruck(tap):
    """Nachts bleiben die Ventile zu, sonst flösse Wasser."""
    tap.freezer.move_to("2026-06-15 02:59:00+02:00")
    tap.options["zaehler"] = {
        "auffrischen": True,
        "uhrzeit": "03:00:00",
        "ventile": [VALVE_IBC, VALVE_TERRACE],
        "oeffnungszeit": 5,
    }
    await tap.setup()
    await _tap(tap)
    tap.log.clear()
    await tap.advance(70)
    assert not tap.log
