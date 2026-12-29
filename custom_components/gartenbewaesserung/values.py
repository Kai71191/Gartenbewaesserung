"""Einlesen von Zahlenwerten aus Entitäten."""

from __future__ import annotations

import math

from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    PERCENTAGE,
    UnitOfLength,
    UnitOfPrecipitationDepth,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.util.unit_conversion import (
    DistanceConverter,
    DurationConverter,
    TemperatureConverter,
    VolumeConverter,
)


def state_number(state: State | None) -> float | None:
    """Endlicher Zahlenwert eines Zustands, sonst None."""
    if state is None:
        return None
    try:
        value = float(state.state)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def read_temperature(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Temperatur in °C."""
    state = hass.states.get(entity_id) if entity_id else None
    value = state_number(state)
    if value is None or state is None:
        return None
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit in TemperatureConverter.VALID_UNITS:
        return TemperatureConverter.convert(value, unit, UnitOfTemperature.CELSIUS)
    return value


def read_precipitation(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Niederschlag in mm."""
    state = hass.states.get(entity_id) if entity_id else None
    value = state_number(state)
    if value is None or state is None:
        return None
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit in (UnitOfPrecipitationDepth.INCHES, UnitOfPrecipitationDepth.CENTIMETERS):
        return DistanceConverter.convert(value, unit, UnitOfLength.MILLIMETERS)
    return value


def rain_unit_valid(unit: str | None) -> bool:
    """Ob die Maßeinheit eine Regenmenge ist, keine Stärke wie mm/h."""
    return unit is None or unit in (*UnitOfPrecipitationDepth, "L/m²", "l/m²")


def hours_unit_valid(unit: str | None) -> bool:
    """Ob die Maßeinheit eine Zeitdauer ist. Ohne Einheit gelten Stunden."""
    return unit is None or unit in DurationConverter.VALID_UNITS


def read_sun_hours(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Sonnenstunden eines Tages. Unmögliche Werte gelten als fehlend."""
    state = hass.states.get(entity_id) if entity_id else None
    value = state_number(state)
    if value is None or state is None:
        return None
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if not hours_unit_valid(unit):
        return None
    if unit is not None:
        value = DurationConverter.convert(value, unit, UnitOfTime.HOURS)
    return value if 0 <= value <= 24 else None


def read_content(
    hass: HomeAssistant, entity_id: str | None, capacity: float
) -> float | None:
    """Fassinhalt in Litern. Prozentwerte beziehen sich auf die Kapazität."""
    state = hass.states.get(entity_id) if entity_id else None
    value = state_number(state)
    if value is None or state is None:
        return None
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit == PERCENTAGE:
        value = capacity * value / 100
    elif unit in VolumeConverter.VALID_UNITS:
        value = VolumeConverter.convert(value, unit, UnitOfVolume.LITERS)
    return max(0.0, value)
