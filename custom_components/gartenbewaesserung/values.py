"""Einlesen von Zahlenwerten aus Entitäten."""

from __future__ import annotations

import math

from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    PERCENTAGE,
    UnitOfLength,
    UnitOfPrecipitationDepth,
    UnitOfTemperature,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.util.unit_conversion import (
    DistanceConverter,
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
