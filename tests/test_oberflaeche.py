"""Einrichtung, Optionen, Entitäten, Geräte und Übersetzungen."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType, section
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
import pytest
import yaml

from custom_components.gartenbewaesserung import config_flow as flow
from custom_components.gartenbewaesserung.const import DOMAIN
from custom_components.gartenbewaesserung.diagnostics import (
    async_get_config_entry_diagnostics,
)

ROOT = Path(__file__).parent.parent
COMPONENT = ROOT / "custom_components" / DOMAIN


def circuit_input(number, **extra):
    """Eingaben für einen Kreis."""
    return {
        "name": f"Kreis {number}",
        "betriebsart": "automatik",
        "pumpe": f"input_boolean.pumpe_{number}",
        "ventil_1": f"input_boolean.ventil_{number}a",
        "zeitplan": {
            "dauer": 12,
            "startzeiten": [{"zeit": "05:30:00"}, {"zeit": "19:30:00"}],
            "wochentage": ["mo", "mi", "fr"],
            "prioritaet": 0,
        },
        "messung": {
            "messverfahren": "zaehler",
            "verbrauchssensor": f"sensor.zaehler_{number}",
        },
        "sicherheit": {"max_laufzeit": 45},
        "eigenes_wetter": {},
        **extra,
    }


WEATHER_INPUT = {
    "temperatur_entitaet": "sensor.temperatur",
    "regen_heute_entitaet": "sensor.regen_heute",
    "regen_morgen_entitaet": "sensor.regen_morgen",
}
TANK_INPUT = {
    "name": "Tonne",
    "kapazitaet": 1900,
    "inhalt_entitaet": "sensor.fass_1",
    "voll": {},
    "sensoren": {},
    "pruefung": {},
}
TRANSFER_INPUT = {"messung": {}, "sicherheit": {}}


async def test_vollstaendige_einrichtung(plant):
    """Alle Schritte bis zum fertigen Eintrag, danach funktioniert die Anlage."""
    hass = plant.hass
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    steps = [
        ("allgemein", {"name": "Mein Garten"}),
        ("wetter", WEATHER_INPUT),
        ("fass_1", TANK_INPUT),
        ("fass_2", {**TANK_INPUT, "kapazitaet": 300, "inhalt_entitaet": "sensor.fass_2"}),
        ("kreis_1", circuit_input(1)),
        ("kreis_2", circuit_input(2)),
        ("kreis_3", circuit_input(3)),
        ("umpumpen_1", TRANSFER_INPUT),
        ("umpumpen_2", TRANSFER_INPUT),
        ("zaehler", {}),
        ("benachrichtigungen", {"durchsage": {}, "in_ha": {}}),
    ]
    for step, data in steps:
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == step
        assert not result["errors"]
        result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Mein Garten"
    plant.entry = result["result"]
    await plant.advance(2)
    assert plant.value("sensor.kreis_2_naechster_start") == "2026-06-15T03:30:00+00:00"
    assert float(plant.value("number.kreis_1_dauer")) == 12

    second = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert second["type"] is FlowResultType.ABORT


async def test_wetter_ohne_entitaet_wird_abgelehnt(plant):
    """Aktivierte Prüfung ohne Entität ergibt einen Fehler am Feld."""
    hass = plant.hass
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Garten"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"temperatur_entitaet": "sensor.temperatur"}
    )
    assert result["errors"] == {
        "regen_heute_entitaet": "entity_required",
        "regen_morgen_entitaet": "entity_required",
    }


async def test_optionen_aendern(plant):
    """Ein Bereich wird geändert, der Rest bleibt, die Anlage lädt neu."""
    entry = await plant.setup()
    hass = plant.hass
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"]["kreis_1"] == "Kreis 1: Rasen"
    assert result["menu_options"]["fass_1"] == "Wasserbehälter: Großes Fass"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "kreis_1"}
    )
    assert result["step_id"] == "kreis_1"
    data = circuit_input(1, name="Hecke")
    result = await hass.config_entries.options.async_configure(result["flow_id"], data)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await plant.advance(3)
    assert entry.options["kreise"]["kreis_1"]["name"] == "Hecke"
    assert "ventil_2" not in entry.options["kreise"]["kreis_1"]
    assert entry.options["kreise"]["kreis_2"]["name"] == "Beeren"
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert "Hecke" in {device.name for device in devices}
    assert plant.value("sensor.kreis_1_status") == "wartend"


async def _general(plant, **changes):
    """Allgemeine Einstellungen über das Zahnrad speichern."""
    options = plant.hass.config_entries.options
    result = await options.async_init(plant.entry.entry_id)
    result = await options.async_configure(
        result["flow_id"], {"next_step_id": "allgemein"}
    )
    result = await options.async_configure(result["flow_id"], changes)
    if result["type"] is FlowResultType.CREATE_ENTRY:
        await plant.advance(3)
    return result


def _devices(plant):
    registry = dr.async_get(plant.hass)
    found = dr.async_entries_for_config_entry(registry, plant.entry.entry_id)
    return {device.name for device in found}


async def test_kreis_abwaehlen_und_wieder_zuschalten(plant):
    """Ein abgewählter Kreis verschwindet überall und startet nicht mehr."""
    entry = await plant.setup()
    hass = plant.hass
    await _general(plant, verwendete_kreise=["kreis_2", "kreis_3"])
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert not [e for e in entities if "_kreis_1_" in e.entity_id]
    assert "Rasen" not in _devices(plant)
    assert plant.value("sensor.verwendete_kreise") == "2, 3"
    assert {"Beeren", "Pflanzbeete", "Großes Fass"} <= _devices(plant)
    menu = (await hass.config_entries.options.async_init(entry.entry_id))["menu_options"]
    assert "kreis_1" not in menu
    assert menu["kreis_2"] == "Kreis 2: Beeren"
    # Die Startzeit des abgewählten Kreises um 05:00 Uhr verstreicht ohne Folgen.
    plant.log.clear()
    plant.freezer.move_to("2026-06-16 04:59:58+02:00")
    await plant.advance(30)
    assert not plant.log
    # Alle Angaben sind noch da.
    await _general(plant, verwendete_kreise=["kreis_1", "kreis_2"])
    assert entry.options["kreise"]["kreis_1"]["pumpe"] == "input_boolean.pumpe_1"
    assert plant.value("sensor.kreis_1_status") == "wartend"
    assert "Rasen" in _devices(plant)
    assert "Pflanzbeete" not in _devices(plant)


async def test_abwaehlen_beendet_laufende_bewaesserung(plant):
    """Läuft der Kreis gerade, gehen Pumpe und Ventile vorher aus."""
    await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(5)
    assert plant.hass.states.get("input_boolean.pumpe_1").state == "on"
    # Mit angehaltener Uhr käme das Neuladen nicht voran, deshalb in Einzelschritten.
    with patch.object(plant.hass.config_entries, "async_schedule_reload") as reload:
        await _general(plant, verwendete_kreise=["kreis_2"])
    reload.assert_called_once()
    await plant.unload()
    assert await plant.hass.config_entries.async_setup(plant.entry.entry_id)
    await plant.advance(2)
    assert "Rasen" not in _devices(plant)
    for entity in ("pumpe_1", "ventil_1a", "ventil_1b"):
        assert plant.hass.states.get(f"input_boolean.{entity}").state == "off"


async def test_mindestens_ein_kreis(plant):
    """Ohne Kreis wird die Auswahl abgelehnt."""
    await plant.setup()
    result = await _general(plant, verwendete_kreise=[])
    assert result["errors"] == {"verwendete_kreise": "no_circuit"}


async def test_kreis_ohne_pumpe_ist_nach_dem_update_ausgeblendet(plant):
    """Bestehende Einrichtungen zeigen nur Kreise mit Pumpe."""
    del plant.options["kreise"]["kreis_1"]["pumpe"]
    plant.options["kreise"]["kreis_1"]["betriebsart"] = "aus"
    await plant.setup()
    assert not {"Rasen"} & _devices(plant)
    assert "Beeren" in _devices(plant)
    result = await plant.hass.config_entries.options.async_init(plant.entry.entry_id)
    result = await plant.hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "allgemein"}
    )
    field = next(k for k in result["data_schema"].schema if k == "verwendete_kreise")
    assert field.default() == ["kreis_2", "kreis_3"]


async def test_einrichtung_ueberspringt_nicht_verwendete_kreise(plant):
    """Nach den Fässern folgt gleich der erste verwendete Kreis."""
    configure = plant.hass.config_entries.flow.async_configure
    result = await plant.hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    for data in (
        {"verwendete_kreise": ["kreis_2"]},
        WEATHER_INPUT,
        TANK_INPUT,
        {**TANK_INPUT, "kapazitaet": 300, "inhalt_entitaet": "sensor.fass_2"},
    ):
        result = await configure(result["flow_id"], data)
    assert result["step_id"] == "kreis_2"
    result = await configure(result["flow_id"], circuit_input(2))
    assert result["step_id"] == "umpumpen_1"
    for data in (TRANSFER_INPUT, TRANSFER_INPUT, {}, {"durchsage": {}, "in_ha": {}}):
        result = await configure(result["flow_id"], data)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    plant.entry = result["result"]
    await plant.advance(2)
    # Ein noch nie eingerichteter Kreis erscheint nach dem Zuschalten im Menü.
    await _general(plant, verwendete_kreise=["kreis_1", "kreis_2"])
    options = plant.hass.config_entries.options
    result = await options.async_init(plant.entry.entry_id)
    assert result["menu_options"]["kreis_1"] == "Kreis 1: Rasen"
    result = await options.async_configure(result["flow_id"], {"next_step_id": "kreis_1"})
    await options.async_configure(result["flow_id"], circuit_input(1))
    await plant.advance(3)
    assert plant.value("sensor.kreis_1_status") == "wartend"


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"pumpe": None}, "pump_required"),
        ({"ventil_2": "input_boolean.pumpe_1"}, "duplicate_entity"),
        ({"dauer": 50}, "duration_too_long"),
        ({"verbrauchssensor": None}, "meter_incomplete"),
        ({"messverfahren": "durchfluss"}, "meter_unit"),
        (
            {"messverfahren": "keine", "verbrauchssensor": None, "max_menge": 9},
            "limit_without_meter",
        ),
        ({"durchfluss_min": 9, "durchfluss_max": 5}, "flow_limits"),
        ({}, None),
    ],
)
async def test_pruefung_eines_kreises(plant, changes, error):
    """Widersprüchliche Angaben werden erkannt."""
    schema = flow.circuit_schema("kreis_1", plant.options)
    data = {**flow.flatten(schema, circuit_input(1)), **changes}
    data = {key: value for key, value in data.items() if value is not None}
    errors = flow.validate_circuit(plant.hass, "kreis_1", data)
    assert errors == ({"base": error} if error else {})


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"warnschwelle": 1901}, "warn_too_high"),
        ({"sensor_oben": "binary_sensor.a", "sensor_oben_liter": 2000}, "point_too_high"),
        (
            {
                "sensor_oben": "binary_sensor.a",
                "sensor_oben_liter": 500,
                "sensor_unten": "binary_sensor.b",
                "sensor_unten_liter": 600,
            },
            "point_order",
        ),
    ],
)
def test_pruefung_eines_fasses(changes, error):
    """Mengen und Schaltpunkte müssen zusammenpassen."""
    errors = flow.validate_tank("fass_1", {"kapazitaet": 1900, **changes})
    assert errors == {"base": error}


async def test_geraete_und_unique_ids(plant):
    """Zentrale, drei Kreise und zwei Fässer als eigene Geräte."""
    entry = await plant.setup()
    devices = dr.async_entries_for_config_entry(dr.async_get(plant.hass), entry.entry_id)
    assert {device.name for device in devices} == {
        "Gartenbewässerung",
        "Rasen",
        "Beeren",
        "Pflanzbeete",
        "Großes Fass",
        "Kleines Fass",
    }
    central = next(d for d in devices if d.name == "Gartenbewässerung")
    assert all(d.via_device_id == central.id for d in devices if d is not central)
    entities = er.async_entries_for_config_entry(er.async_get(plant.hass), entry.entry_id)
    assert len({entity.unique_id for entity in entities}) == len(entities) > 100
    assert all(entity.unique_id.startswith(entry.entry_id) for entity in entities)


async def test_jede_entitaet_hat_einen_deutschen_namen(plant):
    """Kein Übersetzungsschlüssel fehlt."""
    entry = await plant.setup()
    names = json.loads((COMPONENT / "translations" / "de.json").read_text())["entity"]
    entities = er.async_entries_for_config_entry(er.async_get(plant.hass), entry.entry_id)
    for entity in entities:
        assert entity.translation_key in names[entity.domain], entity.entity_id


def test_formulare_sind_vollstaendig_uebersetzt(plant):
    """Jedes Feld und jeder Bereich hat eine Beschriftung."""
    schemas = {
        "allgemein": flow.general_schema(plant.options),
        "wetter": flow.weather_schema(),
        "fass_1": flow.tank_schema("fass_1", initial=True),
        "fass_2": flow.tank_schema("fass_2", initial=True),
        "umpumpen_1": flow.transfer_schema("umpumpen_1", plant.options),
        "umpumpen_2": flow.transfer_schema("umpumpen_2", plant.options),
        "fass_3": flow.extra_tank_schema(),
        "umpumpen_3": flow.extra_transfer_schema(plant.options),
        "regen": flow.rain_schema(),
        "wasserautomatik": flow.adjust_schema(),
        "zaehler": flow.refresh_schema(),
        "kreis_1": flow.circuit_schema("kreis_1", plant.options),
        "kreis_2": flow.circuit_schema("kreis_2", plant.options),
        "kreis_3": flow.circuit_schema("kreis_3", plant.options),
        "benachrichtigungen": flow.notification_schema(plant.hass),
    }
    texts = json.loads((COMPONENT / "translations" / "de.json").read_text())
    for kind in ("config", "options"):
        for step, schema in schemas.items():
            step_texts = texts[kind]["step"][step]
            for key, value in schema.schema.items():
                name = str(key.schema)
                if not isinstance(value, section):
                    assert name in step_texts["data"], (kind, step, name)
                    continue
                labels = step_texts["sections"][name]["data"]
                fields = {str(field.schema) for field in value.schema.schema}
                assert fields == set(labels), (kind, step, name)


# Jede Einstellung, die nur mit Messung oder nur auf Wunsch eine Entität hat.
ALL_LIMITS = {
    "messverfahren": "impulse",
    "verbrauchssensor": "sensor.impulse",
    "kein_durchfluss_zeit": 60,
    "stoerung_autoreset": 30,
}


async def test_dashboard_verweist_nur_auf_vorhandene_entitaeten(plant):
    """Das Beispiel-Dashboard passt ohne Anpassung zu den Entity-IDs."""
    path = ROOT / "dashboard" / "gartenbewaesserung.yaml"
    text = path.read_text()
    assert yaml.safe_load(text)["views"]
    plant.options["faesser"]["fass_1"] |= {
        "sensor_oben": "binary_sensor.oben",
        "sensor_mitte": "binary_sensor.mitte",
        "sensor_unten": "binary_sensor.unten",
        "sensor_oben_liter": 1800,
        "sensor_mitte_liter": 950,
        "sensor_unten_liter": 150,
    }
    plant.options["faesser"]["fass_2"] |= {
        "sensor_voll": "binary_sensor.voll",
        "sensor_voll_liter": 290,
    }
    # Ohne Füllstandsmesser rechnet die Integration selbst.
    del plant.options["faesser"]["fass_1"]["inhalt_entitaet"]
    del plant.options["faesser"]["fass_2"]["inhalt_entitaet"]
    plant.options["regen"] = {"regenmesser": "sensor.regen_heute"}
    plant.options["faesser"]["fass_3"] = {
        "name": "IBC Dachrinne",
        "kapazitaet": 1200,
        "startinhalt": 0,
    }
    plant.options["umpumpen"] = {"umpumpen_3": {"pumpe": "input_boolean.pumpe_3"}}
    for number in (1, 2):
        plant.options.setdefault("umpumpen", {})[f"umpumpen_{number}"] = {
            "pumpe": f"input_boolean.pumpe_{number}",
            **ALL_LIMITS,
        }
    for circuit in plant.options["kreise"].values():
        circuit.update(ALL_LIMITS)
        circuit.update(
            {
                "max_menge": 500,
                "durchfluss_min": 1,
                "durchfluss_max": 50,
                "temperatur_min": 15,
                "regen_heute_max": 2,
                "regen_morgen_max": 2,
                "regen_24h_max": 2,
            }
        )
    plant.options["umpumpen"]["umpumpen_3"]["foerdermenge"] = 20
    await plant.setup()
    import re  # noqa: PLC0415

    found = set(re.findall(r"\b[a-z_]+\.gartenbewaesserung_\w+", text))
    missing = {entity for entity in found if plant.hass.states.get(entity) is None}
    # Bilder gibt es erst nach dem Hochladen, ihre Karten sind bis dahin ausgeblendet.
    missing = {entity for entity in missing if not entity.startswith("image.")}
    assert found and not missing


async def test_update_von_version_1_0(plant):
    """Alte Einstellungen stören nicht, weggefallene Entitäten verschwinden."""
    plant.options["verbund"] = {"verbunden": True, "mindestreserve": 200}
    plant.options["faesser"]["fass_1"] |= {"mindestreserve": 100, "hysterese": 10}
    plant.options["kreise"]["kreis_1"]["wasserquelle"] = "verbund"
    entry = await plant.setup()
    await plant.unload()
    registry = er.async_get(plant.hass)
    old = registry.async_get_or_create(
        "binary_sensor",
        DOMAIN,
        f"{entry.entry_id}_fass_1_wassermangel",
        config_entry=entry,
    )
    await plant.hass.config_entries.async_setup(entry.entry_id)
    await plant.advance(3)
    assert registry.async_get(old.entity_id) is None
    assert plant.value("sensor.kreis_1_status") == "wartend"

    hass = plant.hass
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "verbund" not in result["menu_options"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "kreis_1"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], circuit_input(1)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "wasserquelle" not in entry.options["kreise"]["kreis_1"]
    await plant.advance(3)


async def test_diagnose(plant):
    """Diagnosedaten enthalten keine Empfänger."""
    entry = await plant.setup()
    data = await async_get_config_entry_diagnostics(plant.hass, entry)
    assert "ziele" not in data["optionen"]["benachrichtigungen"]
    assert data["kreise"]["kreis_1"]["status"] == "wartend"


async def test_entfernen_loescht_betriebsdaten(plant, hass_storage):
    """Beim Löschen bleibt keine Datei zurück."""
    entry = await plant.setup()
    await plant.press("kreis_1_starten")
    await plant.advance(3)
    await plant.press("kreis_1_stoppen")
    await plant.advance(5)
    key = f"{DOMAIN}.{entry.entry_id}"
    assert key in hass_storage
    await plant.hass.config_entries.async_remove(entry.entry_id)
    assert key not in hass_storage
