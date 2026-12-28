"""In Etappen gießen: Nur die Pumpe macht Pause, die Ventile bleiben offen."""

from __future__ import annotations

import pytest

PUMP = "input_boolean.pumpe_1"
VALVES = ("input_boolean.ventil_1a", "input_boolean.ventil_1b")
METER = "sensor.zaehler_1"


@pytest.fixture
def stages(plant):
    """Kreis 1 mit drei Minuten in Etappen, dazwischen 30 Sekunden Pause."""
    plant.options["kreise"]["kreis_1"].update({"dauer": 3, "etappen": True})
    return plant


def _pump(plant) -> list[tuple[float, str]]:
    """Schaltvorgänge der Pumpe, Zeiten ab dem ersten Einschalten."""
    entries = [(t, state) for t, entity, state in plant.log if entity == PUMP]
    return [(round(t - entries[0][0]), state) for t, state in entries]


async def test_pausen_kommen_zur_dauer_dazu(stages):
    """Drei Minuten Wasser, zwei Pausen, die Ventile schalten nur einmal."""
    await stages.setup()
    stages.consume(METER, 0.1, PUMP)
    await stages.press("kreis_1_starten")
    await stages.advance(2)
    assert float(stages.value("sensor.kreis_1_restzeit")) == pytest.approx(4, abs=0.1)
    end = stages.value("sensor.kreis_1_ende")
    await stages.advance(70)
    assert not stages.is_on(PUMP)
    assert all(stages.is_on(valve) for valve in VALVES)
    assert stages.value("sensor.kreis_1_status") == "sickerpause"
    assert stages.value("binary_sensor.kreis_1_laeuft") == "on"
    assert float(stages.value("sensor.kreis_1_durchfluss")) == 0
    await stages.advance(200)
    assert _pump(stages) == [
        (0, "on"),
        (60, "off"),
        (90, "on"),
        (150, "off"),
        (180, "on"),
        (240, "off"),
    ]
    for valve in VALVES:
        assert [s for _, entity, s in stages.log if entity == valve] == ["on", "off"]
    assert end == "2026-06-15T02:04:03+00:00"
    assert stages.value("sensor.kreis_1_letztes_ergebnis") == "abgeschlossen"
    # Gezählt wird nur die Zeit, in der die Pumpe läuft.
    assert float(stages.value("sensor.kreis_1_letzte_dauer")) == pytest.approx(3, abs=0.1)
    assert float(stages.value("sensor.kreis_1_verbrauch_letzter")) == pytest.approx(
        18, abs=0.3
    )
    assert "3 Minuten, mit Pausen 4 Minuten" in stages.messages[0]["message"]


@pytest.mark.parametrize(
    ("minutes", "pause", "expected"),
    [
        (1, 30, [(0, "on"), (60, "off")]),
        (1.5, 10, [(0, "on"), (60, "off"), (70, "on"), (100, "off")]),
    ],
)
async def test_kurze_und_krumme_dauer(stages, minutes, pause, expected):
    """Am Ende gibt es keine Pause, die letzte Etappe darf kürzer sein."""
    stages.options["kreise"]["kreis_1"].update({"dauer": minutes, "etappen_pause": pause})
    await stages.setup()
    await stages.press("kreis_1_starten")
    await stages.advance(120)
    assert _pump(stages) == expected


async def test_stopp_in_der_pause(stages):
    """Ein Stopp schließt sofort die Ventile, die Pumpe bleibt aus."""
    await stages.setup()
    await stages.press("kreis_1_starten")
    await stages.advance(70)
    assert stages.value("sensor.kreis_1_status") == "sickerpause"
    await stages.press("kreis_1_stoppen")
    await stages.advance(3)
    assert not any(stages.is_on(entity) for entity in (PUMP, *VALVES))
    assert stages.value("sensor.kreis_1_letztes_ergebnis") == "abgebrochen"
    await stages.advance(120)
    assert not stages.is_on(PUMP)


async def test_ventil_schliesst_in_der_pause(stages):
    """Gegen ein geschlossenes Ventil läuft die Pumpe nicht wieder an."""
    await stages.setup()
    await stages.press("kreis_1_starten")
    await stages.advance(70)
    stages.set(VALVES[0], "off")
    await stages.advance(60)
    assert _pump(stages).count((90, "on")) == 0
    assert stages.value("binary_sensor.kreis_1_stoerung") == "on"
    assert not any(stages.is_on(entity) for entity in (PUMP, *VALVES))


async def test_pumpe_geht_zur_pause_nicht_aus(stages):
    """Das ist eine Störung, gemeldet wird sie nur einmal."""
    await stages.setup()
    await stages.press("kreis_1_starten")
    await stages.advance(30)
    stages.ignore_off.add(PUMP)
    await stages.advance(110)
    assert stages.value("binary_sensor.kreis_1_stoerung") == "on"
    assert len(stages.entry.runtime_data.circuits["kreis_1"].data.faults) == 1
    stages.ignore_off.clear()
    await stages.advance(40)
    assert not any(stages.is_on(entity) for entity in (PUMP, *VALVES))


async def test_verlaengern_in_der_pause(stages):
    """Zusätzliche Minuten bekommen ebenfalls Pausen."""
    stages.options["allgemein"]["verlaengerung"] = 2
    await stages.setup()
    await stages.press("kreis_1_starten")
    await stages.advance(70)
    await stages.press("kreis_1_verlaengern")
    await stages.advance(400)
    assert _pump(stages)[-1] == (5 * 60 + 4 * 30, "off")


@pytest.mark.parametrize("kind", ["zaehler", "durchfluss"])
async def test_fehlendes_wasser_faellt_trotz_pausen_auf(stages, kind):
    """Die Wartezeit läuft über die Etappen weiter, die Pausen zählen nicht mit."""
    if kind == "durchfluss":
        stages.set(METER, 0, "L/min")
    stages.options["kreise"]["kreis_1"].update(
        {"dauer": 10, "messverfahren": kind, "kein_durchfluss_zeit": 60}
    )
    await stages.setup()
    await stages.press("kreis_1_starten")
    await stages.advance(120)
    assert stages.value("binary_sensor.kreis_1_stoerung") == "off"
    await stages.advance(200)
    assert stages.value("binary_sensor.kreis_1_stoerung") == "on"
    assert not stages.is_on(PUMP)


async def test_pausen_sind_kein_fehlender_durchfluss(stages):
    """Lange Pausen lösen bei fließendem Wasser keine Störung aus."""
    stages.options["kreise"]["kreis_1"].update(
        {
            "dauer": 6,
            "etappen_pause": 200,
            "kein_durchfluss_zeit": 40,
            "durchfluss_min": 4,
            "durchfluss_max": 8,
        }
    )
    await stages.setup()
    stages.consume(METER, 0.1, PUMP)
    await stages.press("kreis_1_starten")
    await stages.advance(6 * 60 + 5 * 200 + 10)
    assert stages.value("sensor.kreis_1_letztes_ergebnis") == "abgeschlossen"
    assert float(stages.value("sensor.kreis_1_verbrauch_letzter")) == pytest.approx(
        36, abs=0.6
    )


async def test_sicherheitslaufzeit_zaehlt_nur_die_pumpe(stages):
    """Pausen machen aus einer erlaubten Dauer keine Überschreitung."""
    stages.options["kreise"]["kreis_1"].update({"max_laufzeit": 3, "etappen_pause": 120})
    await stages.setup()
    await stages.press("kreis_1_starten")
    await stages.advance(3 * 60 + 2 * 120 + 10)
    assert stages.value("sensor.kreis_1_letztes_ergebnis") == "abgeschlossen"


async def test_leitungswasser_ohne_pausen(stages):
    """Ohne Pumpe läuft das Wasser durch, die Ventile bleiben offen."""
    stages.options["betrieb"] = {"leitungswasser": True}
    await stages.setup()
    await stages.press("kreis_1_starten")
    await stages.advance(100)
    assert stages.value("sensor.kreis_1_status") == "bewaesserung_laeuft"
    await stages.advance(85)
    assert stages.value("sensor.kreis_1_letztes_ergebnis") == "abgeschlossen"


async def test_schalter_und_pause_ueber_entitaeten(plant):
    """Beides lässt sich ohne Neuladen ändern und gilt ab dem nächsten Start."""
    plant.options["kreise"]["kreis_1"]["dauer"] = 2
    await plant.setup()
    assert plant.value("switch.kreis_1_etappen") == "off"
    assert float(plant.value("number.kreis_1_etappen_pause")) == 30
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    call = plant.hass.services.async_call
    await call(
        "switch",
        "turn_on",
        {"entity_id": "switch.gartenbewaesserung_kreis_1_etappen"},
        blocking=True,
    )
    await call(
        "number",
        "set_value",
        {"entity_id": "number.gartenbewaesserung_kreis_1_etappen_pause", "value": 10},
        blocking=True,
    )
    await plant.advance(125)
    assert _pump(plant) == [(0, "on"), (120, "off")]
    plant.log.clear()
    await plant.press("kreis_1_starten")
    await plant.advance(140)
    assert _pump(plant) == [(0, "on"), (60, "off"), (70, "on"), (130, "off")]
