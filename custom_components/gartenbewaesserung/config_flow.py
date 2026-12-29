"""Einrichtung und nachträgliche Konfiguration über die Oberfläche."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from copy import deepcopy
from itertools import pairwise
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector as sel
import voluptuous as vol

from . import const as c
from .metering import meter_unit_valid
from .models import (
    CircuitConfig,
    RunConfig,
    TankConfig,
    TransferConfig,
    used_circuits,
    used_tanks,
)
from .notifications import available_targets
from .pictures import (
    InvalidPictureError,
    PictureSelector,
    async_take_upload,
    preview,
)
from .switching import SWITCH_DOMAINS, VALVE_DOMAINS
from .values import hours_unit_valid, rain_unit_valid

VALUE_DOMAINS = ["sensor", "input_number", "number"]

# Vorbelegung der Startzeiten, Namen und Dauern. Alles ist änderbar.
CIRCUIT_DEFAULTS = {
    "kreis_1": ("Rasen", 30, "05:00:00"),
    "kreis_2": ("Beeren", 15, "05:15:00"),
    "kreis_3": ("Pflanzbeete", 20, "05:30:00"),
}
TANK_DEFAULTS = {
    "fass_1": ("Großes Fass", 1900, 300),
    "fass_2": ("Kleines Fass", 300, 60),
    # Dieses Fass wird mit Absicht leer gepumpt, eine Warnung wäre nur lästig.
    "fass_3": ("IBC Dachrinne", 1200, 0),
}
LEVEL_POINT_DEFAULTS = {"oben": 1900, "mitte": 1250, "unten": 480, "voll": 300}
TRANSFER_NAMES = {
    "umpumpen_1": "Fass 2 → Fass 1",
    "umpumpen_2": "Fass 1 → Fass 2",
    "umpumpen_3": "Dachrinne → IBC",
}
# Vorschlag für die Pumpe, wenn es diese Entität gibt.
EXTRA_PUMP = "switch.pumpe_dachrinne"


# --- Selektoren ---


def _number(
    minimum: float, maximum: float, step: float | str = 1, unit: str | None = None
) -> sel.NumberSelector:
    config = sel.NumberSelectorConfig(
        min=minimum, max=maximum, step=step, mode=sel.NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return sel.NumberSelector(config)


def _entity(
    domains: list[str] | tuple[str, ...], multiple: bool = False
) -> sel.EntitySelector:
    return sel.EntitySelector(
        sel.EntitySelectorConfig(domain=list(domains), multiple=multiple)
    )


def _choice(
    options: list[Any],
    key: str | None = None,
    multiple: bool = False,
    mode: sel.SelectSelectorMode = sel.SelectSelectorMode.DROPDOWN,
    custom_value: bool = False,
) -> sel.SelectSelector:
    config = sel.SelectSelectorConfig(
        options=options, multiple=multiple, mode=mode, custom_value=custom_value
    )
    if key:
        config["translation_key"] = key
    return sel.SelectSelector(config)


def _weekdays() -> sel.SelectSelector:
    return _choice(
        list(c.WEEKDAYS), "wochentage", multiple=True, mode=sel.SelectSelectorMode.LIST
    )


BOOLEAN = sel.BooleanSelector()
TEXT = sel.TextSelector()


# --- Formulare ---


def _circuit_name(circuit_id: str, options: Mapping[str, Any]) -> str:
    """Bezeichnung mit Nummer, zum Beispiel „Kreis 2: Beeren“."""
    saved = options.get(c.SECTION_CIRCUITS, {}).get(circuit_id, {})
    name = saved.get(c.CONF_NAME) or CIRCUIT_DEFAULTS[circuit_id][0]
    return f"Kreis {c.CIRCUIT_IDS.index(circuit_id) + 1}: {name}"


def validate_general(data: Mapping[str, Any]) -> dict[str, str]:
    """Mindestens ein Kreis muss verwendet werden."""
    if data[c.CONF_USED_CIRCUITS]:
        return {}
    return {c.CONF_USED_CIRCUITS: "no_circuit"}


def general_schema(options: Mapping[str, Any]) -> vol.Schema:
    """Schritt 1: Allgemeine Einstellungen."""
    circuits = [
        sel.SelectOptionDict(value=item, label=_circuit_name(item, options))
        for item in c.CIRCUIT_IDS
    ]
    return vol.Schema(
        {
            vol.Required(c.CONF_NAME, default=c.DEFAULT_NAME): TEXT,
            vol.Required(
                c.CONF_USED_CIRCUITS, default=list(used_circuits(options))
            ): _choice(circuits, multiple=True, mode=sel.SelectSelectorMode.LIST),
            vol.Required(c.CONF_ENABLED, default=True): BOOLEAN,
            vol.Required(c.CONF_QUEUE, default=True): BOOLEAN,
            vol.Required(c.CONF_QUEUE_MAX_WAIT, default=120): _number(1, 1440, 1, "min"),
            vol.Required(c.CONF_PARALLEL, default=False): BOOLEAN,
            vol.Required(c.CONF_ON_DELAY, default=1): _number(0, 60, 0.5, "s"),
            vol.Required(c.CONF_OFF_DELAY, default=1): _number(0, 60, 0.5, "s"),
            vol.Required(c.CONF_CONFIRM_TIMEOUT, default=10): _number(1, 60, 1, "s"),
            vol.Required(c.CONF_EXTEND_MINUTES, default=5): _number(1, 60, 1, "min"),
            vol.Required(c.CONF_DASHBOARD, default=True): BOOLEAN,
        }
    )


def weather_schema() -> vol.Schema:
    """Schritt 2: Wetter."""
    values = _entity(VALUE_DOMAINS)
    rain = _number(0.1, 200, 0.1, "mm")
    return vol.Schema(
        {
            vol.Required(c.CONF_TEMP_CHECK, default=True): BOOLEAN,
            vol.Optional(c.CONF_TEMP_ENTITY): values,
            vol.Required(c.CONF_TEMP_MIN, default=20): _number(-20, 50, 0.5, "°C"),
            vol.Required(c.CONF_RAIN_TODAY_CHECK, default=True): BOOLEAN,
            vol.Optional(c.CONF_RAIN_TODAY_ENTITY): values,
            vol.Required(c.CONF_RAIN_TODAY_MAX, default=3): rain,
            vol.Required(c.CONF_RAIN_TOMORROW_CHECK, default=True): BOOLEAN,
            vol.Optional(c.CONF_RAIN_TOMORROW_ENTITY): values,
            vol.Required(c.CONF_RAIN_TOMORROW_MAX, default=5): rain,
            vol.Required(c.CONF_RAIN_PAST_CHECK, default=False): BOOLEAN,
            vol.Optional(c.CONF_RAIN_PAST_ENTITY): values,
            vol.Required(c.CONF_RAIN_PAST_MAX, default=5): rain,
        }
    )


def adjust_schema() -> vol.Schema:
    """Wasserautomatik: Dauer nach Temperatur und Sonnenstunden."""
    return vol.Schema(
        {
            vol.Required(c.CONF_TEMP_ADJUST, default=False): BOOLEAN,
            vol.Required(c.CONF_TEMP_NORMAL, default=20): _number(0, 45, 0.5, "°C"),
            vol.Required(c.CONF_TEMP_STEP, default=5): _number(0, 50, 0.5, "%"),
            vol.Required(c.CONF_SUN_ADJUST, default=False): BOOLEAN,
            vol.Optional(c.CONF_SUN_ENTITY): _entity(VALUE_DOMAINS),
            vol.Required(c.CONF_SUN_TIME, default="07:00:00"): sel.TimeSelector(),
            vol.Required(c.CONF_SUN_NORMAL, default=8): _number(0, 24, 0.5, "h"),
            vol.Required(c.CONF_SUN_STEP, default=5): _number(0, 50, 0.5, "%"),
        }
    )


def rain_schema(tank_ids: Collection[str] = c.TANK_IDS) -> vol.Schema:
    """Regenmesser und Dachfläche je Fass."""
    fields: dict[Any, Any] = {
        vol.Optional(c.CONF_RAIN_GAUGE): _entity(VALUE_DOMAINS),
    }
    for tank_id in tank_ids:
        fields[vol.Required(tank_id)] = section(
            vol.Schema(
                {
                    vol.Required(c.conf_rain_active(tank_id), default=False): BOOLEAN,
                    vol.Required(c.conf_roof_area(tank_id), default=0): _number(
                        0, 2000, 0.5, "m²"
                    ),
                }
            ),
            {"collapsed": False},
        )
    return vol.Schema(fields)


def _metering_fields(settle: int = 3) -> dict[Any, Any]:
    """Felder der Verbrauchsmessung."""
    return {
        vol.Required(c.CONF_METER_TYPE, default=c.MeterType.NONE.value): _choice(
            [kind.value for kind in c.MeterType if kind is not c.MeterType.ESTIMATE],
            "messverfahren",
        ),
        vol.Optional(c.CONF_METER_ENTITY): _entity([*VALUE_DOMAINS, "counter"]),
        vol.Required(c.CONF_LITERS_PER_PULSE, default=1): _number(
            0.001, 1000, "any", "l"
        ),
        vol.Required(c.CONF_METER_SETTLE, default=settle): _number(0, 120, 1, "s"),
    }


def _supervision_fields() -> dict[Any, Any]:
    """Überwachung, die Kreise und Umpumpen gemeinsam haben."""
    return {
        vol.Optional(c.CONF_NO_FLOW_TIMEOUT): _number(5, 3600, 1, "s"),
        vol.Required(c.CONF_STARTUP_TIME, default=30): _number(0, 600, 1, "s"),
        vol.Required(c.CONF_SENSOR_TIMEOUT, default=30): _number(0, 600, 1, "s"),
        vol.Optional(c.CONF_FAULT_AUTO_RESET): _number(1, 10080, 1, "min"),
    }


def _tank_choice(options: Mapping[str, Any], none: bool = False) -> sel.SelectSelector:
    """Auswahl eines Fasses mit seinem Namen."""
    tanks = options.get(c.SECTION_TANKS, {})
    choices = [
        sel.SelectOptionDict(
            value=tank_id,
            label=tanks.get(tank_id, {}).get(c.CONF_NAME) or TANK_DEFAULTS[tank_id][0],
        )
        for tank_id in c.TANK_IDS
        if tank_id != c.EXTRA_TANK or tank_id in used_tanks(options)
    ]
    if none:
        choices.insert(0, sel.SelectOptionDict(value=c.TANK_NONE, label="Keinem Fass"))
    return _choice(choices)


def extra_tank_schema(added: bool = True) -> vol.Schema:
    """Drittes Fass ohne Sensoren."""
    name, capacity, warn = TANK_DEFAULTS[c.EXTRA_TANK]
    liters = _number(0, 100000, 1, "l")
    return vol.Schema(
        {
            vol.Required(c.CONF_TANK_USED, default=True): BOOLEAN,
            vol.Required(c.CONF_NAME, default=name): TEXT,
            vol.Required(c.CONF_CAPACITY, default=capacity): _number(1, 100000, 1, "l"),
            **({vol.Required(c.CONF_START_LEVEL, default=0): liters} if added else {}),
            vol.Required(c.CONF_WARN_LEVEL, default=warn): liters,
        }
    )


def tank_schema(tank_id: str, initial: bool = False) -> vol.Schema:
    """Schritt 3: Ein Wasserbehälter."""
    name, capacity, warn = TANK_DEFAULTS[tank_id]
    liters = _number(0, 100000, 1, "l")
    sensors: dict[Any, Any] = {}
    for key in c.TANK_LEVEL_SENSORS[tank_id]:
        sensors[vol.Optional(c.conf_level_entity(key))] = _entity(
            ["binary_sensor", "input_boolean"]
        )
        sensors[
            vol.Required(c.conf_level_point(key), default=LEVEL_POINT_DEFAULTS[key])
        ] = liters
        sensors[vol.Required(c.conf_level_invert(key), default=False)] = BOOLEAN
    return vol.Schema(
        {
            vol.Required(c.CONF_NAME, default=name): TEXT,
            vol.Required(c.CONF_CAPACITY, default=capacity): _number(1, 100000, 1, "l"),
            **({vol.Optional(c.CONF_START_LEVEL): liters} if initial else {}),
            vol.Required(c.CONF_WARN_LEVEL, default=warn): liters,
            vol.Optional(c.CONF_CONTENT_ENTITY): _entity(["sensor", "number"]),
            vol.Required("sensoren"): section(vol.Schema(sensors), {"collapsed": True}),
            vol.Required("voll"): section(
                vol.Schema(
                    {
                        vol.Required(c.CONF_FULL_DELAY, default=5): _number(
                            0, 600, 1, "s"
                        ),
                        vol.Optional(c.CONF_FULL_SWITCH_OFF): _entity(
                            VALVE_DOMAINS, multiple=True
                        ),
                    }
                ),
                {"collapsed": True},
            ),
            vol.Required("pruefung"): section(
                vol.Schema(
                    {
                        vol.Required(c.CONF_PLAUSIBILITY, default=True): BOOLEAN,
                        vol.Required(
                            c.CONF_PLAUSIBILITY_TOLERANCE, default=round(capacity / 20)
                        ): liters,
                        vol.Required(
                            c.CONF_CORRECTION, default=c.Correction.MIN.value
                        ): _choice([mode.value for mode in c.Correction], "korrektur"),
                    }
                ),
                {"collapsed": True},
            ),
        }
    )


def circuit_schema(
    circuit_id: str, options: Mapping[str, Any], initial: bool = False
) -> vol.Schema:
    """Schritt 4: Ein Bewässerungskreis."""
    name, minutes, start = CIRCUIT_DEFAULTS[circuit_id]
    rain = _number(0.1, 200, 0.1, "mm")
    flow = _number(0.1, 1000, 0.1, "l/min")
    picture: dict[vol.Marker, Any] = {}
    if not initial:
        # Bei der Ersteinrichtung ist das Bildfeld im Browser noch nicht geladen.
        picture[vol.Optional(c.CONF_PICTURE_UPLOAD)] = PictureSelector()
    return vol.Schema(
        {
            vol.Required(c.CONF_NAME, default=name): TEXT,
            **picture,
            vol.Required(c.CONF_MODE, default=c.Mode.MANUAL.value): _choice(
                [mode.value for mode in c.Mode], "betriebsart"
            ),
            vol.Optional(c.CONF_PUMP): _entity(SWITCH_DOMAINS),
            **{vol.Optional(key): _entity(VALVE_DOMAINS) for key in c.CONF_VALVES},
            vol.Required(c.CONF_TANK, default=c.TANK_NONE): _tank_choice(options, True),
            vol.Required("zeitplan"): section(
                vol.Schema(
                    {
                        vol.Required(c.CONF_DURATION, default=minutes): _number(
                            1, 480, 0.5, "min"
                        ),
                        vol.Required(c.CONF_MIN_DURATION, default=3): _number(
                            0.5, 480, 0.5, "min"
                        ),
                        vol.Required(c.CONF_SOAK, default=False): BOOLEAN,
                        vol.Required(c.CONF_SOAK_PAUSE, default=30): _number(
                            5, 600, 1, "s"
                        ),
                        vol.Optional(
                            c.CONF_START_TIMES, default=[{"zeit": start}]
                        ): sel.ObjectSelector(
                            sel.ObjectSelectorConfig(
                                fields={
                                    "zeit": sel.ObjectSelectorField(
                                        label="Uhrzeit",
                                        required=True,
                                        selector=sel.TimeSelector(),
                                    )
                                },
                                multiple=True,
                                label_field="zeit",
                                translation_key="startzeiten",
                            )
                        ),
                        vol.Required(
                            c.CONF_WEEKDAYS, default=list(c.WEEKDAYS)
                        ): _weekdays(),
                        vol.Required(c.CONF_PRIORITY, default=0): _number(0, 10),
                    }
                ),
                {"collapsed": False},
            ),
            vol.Required("messung"): section(
                vol.Schema(_metering_fields()), {"collapsed": True}
            ),
            vol.Required("sicherheit"): section(
                vol.Schema(
                    {
                        vol.Required(c.CONF_MAX_RUNTIME, default=60): _number(
                            1, 480, 1, "min"
                        ),
                        vol.Optional(c.CONF_MAX_VOLUME): _number(1, 100000, 1, "l"),
                        vol.Optional(c.CONF_FLOW_MIN): flow,
                        vol.Optional(c.CONF_FLOW_MAX): flow,
                        vol.Required(c.CONF_FLOW_TOLERANCE, default=15): _number(
                            0, 600, 1, "s"
                        ),
                        **_supervision_fields(),
                    }
                ),
                {"collapsed": True},
            ),
            vol.Required("eigenes_wetter"): section(
                vol.Schema(
                    {
                        vol.Required(c.CONF_WEATHER_OVERRIDE, default=False): BOOLEAN,
                        vol.Optional(c.CONF_TEMP_MIN): _number(-20, 50, 0.5, "°C"),
                        vol.Optional(c.CONF_RAIN_TODAY_MAX): rain,
                        vol.Required(
                            c.CONF_TOMORROW_MODE, default=c.TomorrowMode.GLOBAL.value
                        ): _choice(
                            [mode.value for mode in c.TomorrowMode], "regen_morgen_modus"
                        ),
                        vol.Optional(c.CONF_RAIN_TOMORROW_MAX): rain,
                        vol.Optional(c.CONF_RAIN_PAST_MAX): rain,
                    }
                ),
                {"collapsed": True},
            ),
        }
    )


def transfer_schema(transfer_id: str, options: Mapping[str, Any]) -> vol.Schema:
    """Schritt 5: Umpumpen zwischen den Fässern."""
    source, target, minutes = c.TRANSFER_DEFAULTS[transfer_id]
    return vol.Schema(
        {
            vol.Required(c.CONF_NAME, default=TRANSFER_NAMES[transfer_id]): TEXT,
            vol.Required(c.CONF_FROM, default=source): _tank_choice(options),
            vol.Required(c.CONF_TO, default=target): _tank_choice(options),
            vol.Optional(c.CONF_PUMP): _entity(SWITCH_DOMAINS),
            **{vol.Optional(key): _entity(VALVE_DOMAINS) for key in c.CONF_VALVES},
            vol.Required(c.CONF_DURATION, default=minutes): _number(
                1, c.MAX_TRANSFER_MINUTES, 1, "min"
            ),
            vol.Required(c.CONF_AUTO_START, default=False): BOOLEAN,
            vol.Required("messung"): section(
                vol.Schema(_metering_fields(30)), {"collapsed": True}
            ),
            vol.Required("sicherheit"): section(
                vol.Schema(_supervision_fields()), {"collapsed": True}
            ),
        }
    )


def extra_transfer_schema(options: Mapping[str, Any]) -> vol.Schema:
    """Pumpe des dritten Fasses: eine Richtung, keine Ventile, keine Sensoren."""
    _, target, minutes = c.TRANSFER_DEFAULTS[c.EXTRA_TRANSFER]
    return vol.Schema(
        {
            vol.Required(c.CONF_NAME, default=TRANSFER_NAMES[c.EXTRA_TRANSFER]): TEXT,
            vol.Optional(c.CONF_PUMP): _entity(SWITCH_DOMAINS),
            vol.Required(c.CONF_TO, default=target): _tank_choice(options),
            vol.Required(c.CONF_DURATION, default=minutes): _number(
                1, c.MAX_TRANSFER_MINUTES, 1, "min"
            ),
            vol.Optional(c.CONF_PUMP_RATE): _number(0.1, 1000, 0.1, "l/min"),
        }
    )


def refresh_schema() -> vol.Schema:
    """Schritt 6: Tageszähler auffrischen."""
    return vol.Schema(
        {
            vol.Required(c.CONF_REFRESH_ENABLED, default=False): BOOLEAN,
            vol.Required(c.CONF_REFRESH_TIME, default="03:00:00"): sel.TimeSelector(),
            vol.Optional(c.CONF_REFRESH_VALVES): _entity(VALVE_DOMAINS, multiple=True),
            vol.Required(c.CONF_REFRESH_SECONDS, default=5): _number(1, 60, 1, "s"),
        }
    )


def notification_schema(hass: HomeAssistant) -> vol.Schema:
    """Schritt 5: Benachrichtigungen."""
    targets = [
        sel.SelectOptionDict(value=value, label=label)
        for value, label in available_targets(hass)
    ]
    all_events = [event.value for event in c.NotifyEvent]

    def events() -> sel.SelectSelector:
        return _choice(
            all_events, "ereignisse", multiple=True, mode=sel.SelectSelectorMode.LIST
        )

    return vol.Schema(
        {
            vol.Required(c.CONF_NOTIFY_ENABLED, default=False): BOOLEAN,
            vol.Optional(c.CONF_NOTIFY_TARGETS, default=[]): _choice(
                targets, multiple=True, custom_value=True
            ),
            vol.Optional(c.CONF_NOTIFY_EVENTS, default=all_events): events(),
            vol.Required("durchsage"): section(
                vol.Schema(
                    {
                        vol.Optional(c.CONF_ANNOUNCE_TARGETS, default=[]): _choice(
                            targets, multiple=True, custom_value=True
                        ),
                        vol.Required(
                            c.CONF_ANNOUNCE_FROM, default="09:00:00"
                        ): sel.TimeSelector(),
                        vol.Required(
                            c.CONF_ANNOUNCE_TO, default="19:00:00"
                        ): sel.TimeSelector(),
                        vol.Optional(c.CONF_ANNOUNCE_EVENTS, default=[]): events(),
                    }
                ),
                {"collapsed": True},
            ),
            vol.Required("in_ha"): section(
                vol.Schema({vol.Optional(c.CONF_LOCAL_EVENTS, default=[]): events()}),
                {"collapsed": True},
            ),
        }
    )


# --- Prüfungen ---


def validate_weather(data: Mapping[str, Any]) -> dict[str, str]:
    """Aktivierte Prüfungen brauchen eine Entität."""
    pairs = (
        (c.CONF_TEMP_CHECK, c.CONF_TEMP_ENTITY),
        (c.CONF_RAIN_TODAY_CHECK, c.CONF_RAIN_TODAY_ENTITY),
        (c.CONF_RAIN_TOMORROW_CHECK, c.CONF_RAIN_TOMORROW_ENTITY),
        (c.CONF_RAIN_PAST_CHECK, c.CONF_RAIN_PAST_ENTITY),
    )
    return {
        entity: "entity_required"
        for check, entity in pairs
        if data.get(check) and not data.get(entity)
    }


def validate_adjust(
    hass: HomeAssistant, data: Mapping[str, Any], temperature: str | None
) -> dict[str, str]:
    """Jede eingeschaltete Anpassung braucht ihren Messwert."""
    errors: dict[str, str] = {}
    if data[c.CONF_TEMP_ADJUST] and not temperature:
        errors[c.CONF_TEMP_ADJUST] = "temperature_missing"
    entity_id = data.get(c.CONF_SUN_ENTITY)
    if data[c.CONF_SUN_ADJUST] and not entity_id:
        errors[c.CONF_SUN_ENTITY] = "entity_required"
    state = hass.states.get(entity_id) if entity_id else None
    if state and not hours_unit_valid(state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)):
        errors[c.CONF_SUN_ENTITY] = "sun_unit"
    return errors


def validate_rain(
    hass: HomeAssistant, data: Mapping[str, Any], tanks: Mapping[str, Any]
) -> dict[str, str]:
    """Ein eingeschaltetes Fass braucht Regenmesser und Dachfläche."""
    gauge = data.get(c.CONF_RAIN_GAUGE)
    active = [key for key in c.TANK_IDS if data.get(c.conf_rain_active(key))]
    if active and not gauge:
        return {c.CONF_RAIN_GAUGE: "entity_required"}
    state = hass.states.get(gauge) if gauge else None
    if state and not rain_unit_valid(state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)):
        return {c.CONF_RAIN_GAUGE: "rain_unit"}
    if any(not data[c.conf_roof_area(key)] for key in active):
        return {"base": "roof_area_missing"}
    if any(tanks.get(key, {}).get(c.CONF_CONTENT_ENTITY) for key in active):
        return {"base": "rain_measured_tank"}
    return {}


def validate_tank(tank_id: str, data: Mapping[str, Any]) -> dict[str, str]:
    """Mengen und Schaltpunkte prüfen."""
    config = TankConfig.from_dict(tank_id, data)
    if config.warn_level > config.capacity:
        return {"base": "warn_too_high"}
    points = [sensor.point for sensor in config.sensors]
    if any(point > config.capacity for point in points):
        return {"base": "point_too_high"}
    if any(upper <= lower for upper, lower in pairwise(points)):
        return {"base": "point_order"}
    return {}


def _validate_meter(
    hass: HomeAssistant, config: RunConfig, data: Mapping[str, Any]
) -> dict[str, str]:
    """Messverfahren, Sensor und davon abhängige Grenzen prüfen."""
    selected = data.get(c.CONF_METER_TYPE, c.MeterType.NONE)
    entity_id = data.get(c.CONF_METER_ENTITY)
    if (selected == c.MeterType.NONE) != (not entity_id):
        return {"base": "meter_incomplete"}
    if entity_id and (state := hass.states.get(entity_id)):
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if not meter_unit_valid(config.meter_type, unit):
            return {"base": "meter_unit"}
    limits = (
        config.max_volume,
        config.flow_min,
        config.flow_max,
        config.no_flow_timeout,
    )
    if not entity_id and any(limit is not None for limit in limits):
        return {"base": "limit_without_meter"}
    return {}


def validate_transfer(
    hass: HomeAssistant, transfer_id: str, data: Mapping[str, Any]
) -> dict[str, str]:
    """Widersprüchliche Angaben beim Umpumpen finden."""
    config = TransferConfig.from_dict(transfer_id, data)
    if config.source == config.target:
        return {"base": "same_tank"}
    if config.pump is None:
        # Ohne Pumpe bleibt das Umpumpen ungenutzt.
        return {"base": "transfer_pump_required"} if config.valves else {}
    if len(set(config.switches)) != len(config.switches):
        return {"base": "duplicate_entity"}
    return _validate_meter(hass, config, data)


def validate_circuit(
    hass: HomeAssistant, circuit_id: str, data: Mapping[str, Any]
) -> dict[str, str]:
    """Widersprüchliche Angaben eines Kreises finden."""
    try:
        config = CircuitConfig.from_dict(circuit_id, data, True)
    except KeyError, ValueError:
        return {"base": "invalid_time"}
    if config.mode is not c.Mode.OFF and not config.pump:
        return {"base": "pump_required"}
    if len(set(config.switches)) != len(config.switches):
        return {"base": "duplicate_entity"}
    if config.duration > config.max_runtime:
        return {"base": "duration_too_long"}
    if errors := _validate_meter(hass, config, data):
        return errors
    if (
        config.flow_min is not None
        and config.flow_max is not None
        and config.flow_min >= config.flow_max
    ):
        return {"base": "flow_limits"}
    return {}


# --- Gemeinsame Hilfen ---


def flatten(schema: vol.Schema, user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Aufklappbare Bereiche des Formulars in eine Ebene bringen."""
    sections = {
        str(key.schema)
        for key, value in schema.schema.items()
        if isinstance(value, section)
    }
    result: dict[str, Any] = {}
    for key, value in user_input.items():
        if key in sections:
            result.update(value)
        else:
            result[key] = value
    return result


def nest(schema: vol.Schema, data: Mapping[str, Any]) -> dict[str, Any]:
    """Gespeicherte Werte für die Vorbelegung auf die Bereiche verteilen."""
    result: dict[str, Any] = {}
    for key, value in schema.schema.items():
        name = str(key.schema)
        if isinstance(value, section):
            result[name] = nest(value.schema, data)
        elif name in data:
            result[name] = data[name]
    return result


def _default_options() -> dict[str, Any]:
    return {
        c.SECTION_GENERAL: {},
        c.SECTION_WEATHER: {},
        c.SECTION_TANKS: {},
        c.SECTION_CIRCUITS: {},
        c.SECTION_TRANSFERS: {},
        c.SECTION_REFRESH: {},
        c.SECTION_NOTIFICATIONS: {},
    }


class _StepsMixin:
    """Formularschritte, die Einrichtung und Optionen gemeinsam nutzen."""

    hass: HomeAssistant
    _options: dict[str, Any]
    _initial = False
    # In diesem Durchgang hochgeladene oder entfernte Bilder.
    _pictures: dict[str, str | None]

    async def _async_done(self, step_id: str) -> ConfigFlowResult:
        """Nach einem gültigen Schritt."""
        raise NotImplementedError

    def _last_step(self, step_id: str) -> bool | None:
        """Beschriftung der Schaltfläche: „Weiter“, „Absenden“ oder „OK“."""
        return True

    async def _async_form(
        self,
        step_id: str,
        path: tuple[str, ...],
        schema: vol.Schema,
        user_input: dict[str, Any] | None,
        validate: Any = None,
        extra: Mapping[str, Any] | None = None,
        placeholders: Mapping[str, str] | None = None,
    ) -> ConfigFlowResult:
        """Formular anzeigen, prüfen und den Abschnitt übernehmen."""
        errors: dict[str, str] = {}
        current: Any = self._options
        for key in path:
            current = current.get(key, {})
        if user_input is not None:
            data = flatten(schema, user_input)
            errors = validate(data) if validate else {}
            if not errors:
                target = self._options
                for key in path[:-1]:
                    target = target.setdefault(key, {})
                target[path[-1]] = data
                return await self._async_done(step_id)
            # Geleerte Felder nicht wieder mit dem alten Wert füllen.
            current = data
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(  # type: ignore[attr-defined]
                schema, nest(schema, {**current, **(extra or {})})
            ),
            errors=errors,
            description_placeholders=placeholders,
            last_step=self._last_step(step_id),
        )

    async def async_step_allgemein(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allgemeine Einstellungen."""
        return await self._async_form(
            "allgemein",
            (c.SECTION_GENERAL,),
            general_schema(self._options),
            user_input,
            validate_general,
        )

    async def async_step_wetter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wetterkriterien."""
        return await self._async_form(
            "wetter",
            (c.SECTION_WEATHER,),
            weather_schema(),
            user_input,
            validate_weather,
        )

    async def async_step_wasserautomatik(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Dauer nach Temperatur und Sonnenstunden."""
        temperature = self._options[c.SECTION_WEATHER].get(c.CONF_TEMP_ENTITY)
        return await self._async_form(
            "wasserautomatik",
            (c.SECTION_ADJUST,),
            adjust_schema(),
            user_input,
            lambda data: validate_adjust(self.hass, data, temperature),
        )

    async def async_step_regen(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Regen in die Fässer rechnen."""
        tanks = self._options.get(c.SECTION_TANKS, {})
        return await self._async_form(
            "regen",
            (c.SECTION_RAIN,),
            rain_schema(used_tanks(self._options)),
            user_input,
            lambda data: validate_rain(self.hass, data, tanks),
            placeholders={
                tank_id: tanks.get(tank_id, {}).get(c.CONF_NAME)
                or TANK_DEFAULTS[tank_id][0]
                for tank_id in c.TANK_IDS
            },
        )

    async def _async_tank(
        self, tank_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        return await self._async_form(
            tank_id,
            (c.SECTION_TANKS, tank_id),
            tank_schema(tank_id, initial=self._initial),
            user_input,
            lambda data: validate_tank(tank_id, data),
        )

    async def async_step_fass_1(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Großes Fass."""
        return await self._async_tank("fass_1", user_input)

    async def async_step_fass_2(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Kleines Fass."""
        return await self._async_tank("fass_2", user_input)

    async def async_step_fass_3(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Drittes Fass ohne Sensoren, auf Wunsch."""
        # Beim Absenden stehen die neuen Werte noch nicht in den Optionen.
        added = c.EXTRA_TANK not in used_tanks(self._options)
        extra = {c.CONF_TANK_USED: True} if added else None
        return await self._async_form(
            c.EXTRA_TANK,
            (c.SECTION_TANKS, c.EXTRA_TANK),
            extra_tank_schema(added),
            user_input,
            lambda data: validate_tank(c.EXTRA_TANK, data),
            extra,
        )

    async def _async_circuit(
        self, circuit_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and not self._initial:
            user_input, errors = await self._async_picture(circuit_id, user_input)
        shown = {}
        if name := self._picture_name(circuit_id):
            shown[c.CONF_PICTURE_UPLOAD] = await self.hass.async_add_executor_job(
                preview, self.hass, name
            )
        return await self._async_form(
            circuit_id,
            (c.SECTION_CIRCUITS, circuit_id),
            circuit_schema(circuit_id, self._options, self._initial),
            user_input,
            lambda data: errors | validate_circuit(self.hass, circuit_id, data),
            shown,
        )

    def _picture_name(self, circuit_id: str) -> str | None:
        """Bild aus diesem Durchgang, sonst das gespeicherte."""
        if circuit_id in self._pictures:
            return self._pictures[circuit_id]
        saved = self._options.get(c.SECTION_CIRCUITS, {}).get(circuit_id, {})
        return saved.get(c.CONF_PICTURE)

    async def _async_picture(
        self, circuit_id: str, user_input: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Neues Bild übernehmen, das angezeigte behalten oder ein geleertes entfernen."""
        data = dict(user_input)
        address = data.pop(c.CONF_PICTURE_UPLOAD, None)
        errors: dict[str, str] = {}
        if not address:
            self._pictures[circuit_id] = None
        elif not address.startswith("data:"):
            # Scheitert die Prüfung eines anderen Feldes, ist der Upload schon verbraucht.
            try:
                self._pictures[circuit_id] = await async_take_upload(
                    self.hass, circuit_id, address
                )
            except InvalidPictureError as err:
                c.LOGGER.warning("Bild nicht übernommen: %s", err)
                errors[c.CONF_PICTURE_UPLOAD] = "invalid_picture"
        if name := self._picture_name(circuit_id):
            data[c.CONF_PICTURE] = name
        return data, errors

    async def async_step_kreis_1(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Bewässerungskreis 1."""
        return await self._async_circuit("kreis_1", user_input)

    async def async_step_kreis_2(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Bewässerungskreis 2."""
        return await self._async_circuit("kreis_2", user_input)

    async def async_step_kreis_3(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Bewässerungskreis 3."""
        return await self._async_circuit("kreis_3", user_input)

    async def _async_transfer(
        self, transfer_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        return await self._async_form(
            transfer_id,
            (c.SECTION_TRANSFERS, transfer_id),
            transfer_schema(transfer_id, self._options),
            user_input,
            lambda data: validate_transfer(self.hass, transfer_id, data),
        )

    async def async_step_umpumpen_1(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Umpumpen vom zweiten ins erste Fass."""
        return await self._async_transfer("umpumpen_1", user_input)

    async def async_step_umpumpen_2(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Umpumpen vom ersten ins zweite Fass."""
        return await self._async_transfer("umpumpen_2", user_input)

    async def async_step_umpumpen_3(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pumpe des dritten Fasses."""
        saved = self._options.get(c.SECTION_TRANSFERS, {}).get(c.EXTRA_TRANSFER)
        suggest = saved is None and self.hass.states.get(EXTRA_PUMP) is not None
        return await self._async_form(
            c.EXTRA_TRANSFER,
            (c.SECTION_TRANSFERS, c.EXTRA_TRANSFER),
            extra_transfer_schema(self._options),
            user_input,
            lambda data: validate_transfer(self.hass, c.EXTRA_TRANSFER, data),
            {c.CONF_PUMP: EXTRA_PUMP} if suggest and user_input is None else None,
        )

    async def async_step_zaehler(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Tageszähler auffrischen."""

        def validate(data: Mapping[str, Any]) -> dict[str, str]:
            if data[c.CONF_REFRESH_ENABLED] and not data.get(c.CONF_REFRESH_VALVES):
                return {c.CONF_REFRESH_VALVES: "valves_required"}
            return {}

        return await self._async_form(
            "zaehler", (c.SECTION_REFRESH,), refresh_schema(), user_input, validate
        )

    async def async_step_benachrichtigungen(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Benachrichtigungen."""

        def validate(data: Mapping[str, Any]) -> dict[str, str]:
            if data[c.CONF_NOTIFY_ENABLED] and not data.get(c.CONF_NOTIFY_TARGETS):
                return {c.CONF_NOTIFY_TARGETS: "target_required"}
            return {}

        return await self._async_form(
            "benachrichtigungen",
            (c.SECTION_NOTIFICATIONS,),
            notification_schema(self.hass),
            user_input,
            validate,
        )


SETUP_ORDER = (
    "allgemein",
    "wetter",
    "fass_1",
    "fass_2",
    *c.CIRCUIT_IDS,
    "umpumpen_1",
    "umpumpen_2",
    "zaehler",
    "benachrichtigungen",
)


class GartenbewaesserungConfigFlow(_StepsMixin, ConfigFlow, domain=c.DOMAIN):
    """Ersteinrichtung in aufeinanderfolgenden Schritten."""

    VERSION = c.CONFIG_VERSION
    _initial = True

    def __init__(self) -> None:
        """Leere Optionen anlegen."""
        self._options = _default_options()
        self._pictures = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Einstieg."""
        return await self.async_step_allgemein()

    def _last_step(self, step_id: str) -> bool | None:
        return step_id == SETUP_ORDER[-1]

    async def _async_done(self, step_id: str) -> ConfigFlowResult:
        skipped = set(c.CIRCUIT_IDS) - set(used_circuits(self._options))
        for following in SETUP_ORDER[SETUP_ORDER.index(step_id) + 1 :]:
            if following not in skipped:
                return await getattr(self, f"async_step_{following}")()
        return self.async_create_entry(
            title=self._options[c.SECTION_GENERAL][c.CONF_NAME],
            data={},
            options=self._options,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> GartenbewaesserungOptions:
        """Options-Flow bereitstellen."""
        return GartenbewaesserungOptions()


class GartenbewaesserungOptions(_StepsMixin, OptionsFlow):
    """Nachträgliche Änderung einzelner Bereiche."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Auswahl des Bereichs."""
        self._options = deepcopy(dict(self.config_entry.options))
        self._pictures = {}
        options = self._options
        menu = {
            "allgemein": "Allgemeine Einstellungen",
            "wetter": "Wetter",
            "wasserautomatik": "Wasserautomatik",
        }
        tanks = used_tanks(options)
        for tank_id in tanks:
            name = options[c.SECTION_TANKS][tank_id][c.CONF_NAME]
            menu[tank_id] = f"Wasserbehälter: {name}"
        if c.EXTRA_TANK not in tanks:
            menu[c.EXTRA_TANK] = "Weiteren Wasserbehälter hinzufügen"
        menu["regen"] = "Tanks füllen durch Regen"
        for circuit_id in used_circuits(options):
            menu[circuit_id] = _circuit_name(circuit_id, options)
        transfers = options.get(c.SECTION_TRANSFERS, {})
        for transfer_id in c.TRANSFER_IDS:
            if transfer_id == c.EXTRA_TRANSFER and c.EXTRA_TANK not in tanks:
                continue
            saved = transfers.get(transfer_id, {})
            name = saved.get(c.CONF_NAME) or TRANSFER_NAMES[transfer_id]
            menu[transfer_id] = f"Umpumpen: {name}"
        menu["zaehler"] = "Tageszähler auffrischen"
        menu["benachrichtigungen"] = "Benachrichtigungen"
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def _async_done(self, step_id: str) -> ConfigFlowResult:
        if (
            step_id == c.EXTRA_TANK
            and c.EXTRA_TANK in used_tanks(self._options)
            and c.EXTRA_TRANSFER not in self._options.get(c.SECTION_TRANSFERS, {})
        ):
            # Beim Hinzufügen gleich nach der Pumpe fragen.
            return await self.async_step_umpumpen_3()
        # Nur den bearbeiteten Bereich übernehmen: Entitäten können andere Werte
        # geändert haben, während das Formular offen war.
        options = deepcopy(dict(self.config_entry.options))
        for parent in (c.SECTION_TANKS, c.SECTION_CIRCUITS, c.SECTION_TRANSFERS):
            saved = self._options.get(parent, {})
            if step_id in saved:
                options.setdefault(parent, {})[step_id] = saved[step_id]
                break
        else:
            options[step_id] = self._options[step_id]
        if step_id == c.EXTRA_TRANSFER and c.EXTRA_TANK not in used_tanks(options):
            tank = self._options[c.SECTION_TANKS][c.EXTRA_TANK]
            options[c.SECTION_TANKS][c.EXTRA_TANK] = tank
        if step_id == "allgemein":
            self.hass.config_entries.async_update_entry(
                self.config_entry, title=options[step_id][c.CONF_NAME]
            )
        return self.async_create_entry(data=options)
