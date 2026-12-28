"""Laufzeit planen: Wasserautomatik nach Wetter und Pausen zwischen den Etappen."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil

from homeassistant.core import HomeAssistant

from .const import STAGE_MIN_REST, STAGE_SECONDS
from .models import AdjustConfig, CircuitConfig, FactorConfig
from .sun import SunHours
from .texts import duration, number
from .values import read_temperature

# Angepasste Laufzeiten auf volle zehn Sekunden runden.
ROUND_TO = 10


@dataclass(frozen=True, slots=True)
class Plan:
    """Geplante Laufzeit eines Vorgangs in Sekunden."""

    # Reine Gießzeit, ohne Pausen.
    water: float
    # Pause zwischen zwei Etappen, 0 heißt durchgehend.
    soak: float = 0.0
    percent: float = 0.0
    notes: tuple[str, ...] = ()

    @property
    def total(self) -> float:
        """Gießzeit und alle Pausen."""
        return self.water + pauses_after(self.water, STAGE_SECONDS) * self.soak

    @property
    def text(self) -> str:
        """Laufzeit mit Pausen."""
        if self.total == self.water:
            return duration(self.water)
        return f"{duration(self.water)}, mit Pausen {duration(self.total)}"


def pauses_after(left: float, stage_left: float) -> int:
    """Wie viele Pausen noch folgen, wenn so viel Gießzeit übrig ist."""
    return max(0, ceil((left - stage_left - STAGE_MIN_REST) / STAGE_SECONDS))


def plan_run(
    hass: HomeAssistant,
    config: CircuitConfig,
    adjust: AdjustConfig | None,
    sun: SunHours,
    soak: bool,
) -> Plan:
    """Laufzeit bestimmen. Ohne „adjust“ gilt die eingestellte Dauer."""
    base = config.duration * 60
    limit = config.max_runtime * 60
    water, percent = base, 0.0
    notes: list[str] = []
    if adjust is not None and adjust.active:
        at = f" ({adjust.sun_time:%H:%M} Uhr)" if sun.fixed else ""
        temperature = read_temperature(hass, adjust.temperature.entity)
        sources = (
            (adjust.temperature, temperature, "Temperatur", "{} °C"),
            (adjust.sun, sun.hours(), f"Sonnenstunden{at}", f"{{}} h Sonne{at}"),
        )
        for factor, value, name, label in sources:
            if not factor.enabled:
                continue
            if value is None:
                notes.append(f"{name}: kein Wert, nicht angepasst")
                continue
            change = _change(factor, value)
            percent += change
            notes.append(f"{label.format(number(value))}: {_signed(change)}")
        if percent:
            water = round(base * (1 + percent / 100) / ROUND_TO) * ROUND_TO
        # Eine kürzer eingestellte Dauer soll durch die Mindestzeit nicht wachsen.
        shortest = min(config.min_duration * 60, base)
        if water < shortest:
            water = shortest
            notes.append("Mindestzeit erreicht")
    if water > limit:
        water = limit
        notes.append("durch die Sicherheitslaufzeit begrenzt")
    return Plan(water, config.soak_pause if soak else 0.0, percent, tuple(notes))


def _change(factor: FactorConfig, value: float) -> float:
    return (value - factor.normal) * factor.step


def _signed(value: float) -> str:
    """Prozent mit Vorzeichen."""
    text = number(abs(value), 0)
    if text == "0":
        return "±0 %"
    return f"{'+' if value > 0 else '−'}{text} %"
