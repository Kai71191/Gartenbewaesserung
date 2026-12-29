"""Erfassung von Wasserverbrauch und Durchfluss eines Vorgangs."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable

from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    UnitOfVolume,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.util.unit_conversion import (
    VolumeConverter,
    VolumeFlowRateConverter,
)

from .const import (
    COUNTER_FLOW_MIN_SPAN,
    COUNTER_FLOW_WINDOW,
    NO_FLOW_THRESHOLD,
    STAGE_SECONDS,
    MeterType,
)
from .models import RunConfig
from .values import state_number

# Fällt ein Zähler unter diesen Anteil des letzten Standes, gilt er als
# zurückgesetzt. Kleinere Rückgänge sind Messrauschen.
RESET_RATIO = 0.9

# Mehr fördert keine Gartenpumpe, in Litern pro Minute.
MAX_PLAUSIBLE_FLOW = 100

# Hier wird ein Durchfluss über die Zeit aufsummiert statt ein Zähler gelesen.
RATE_TYPES = (MeterType.FLOW, MeterType.ESTIMATE)


def meter_unit_valid(meter_type: MeterType, unit: str | None) -> bool:
    """Ob die Maßeinheit zum Messverfahren passt. Ohne Einheit gilt Liter."""
    if unit is None or meter_type in (MeterType.PULSE, MeterType.NONE):
        return True
    if meter_type is MeterType.FLOW:
        return unit in VolumeFlowRateConverter.VALID_UNITS
    return unit in VolumeConverter.VALID_UNITS


class ConsumptionMeter:
    """Verbrauchsmessung für genau einen Vorgang.

    Alle Zeitangaben sind monotone Sekunden.
    """

    def __init__(self, hass: HomeAssistant, config: RunConfig) -> None:
        """Messung vorbereiten."""
        self._hass = hass
        self._config = config
        # Mehr als der Rest im Fass kann eine Pumpe nicht fördern. Nur für Schätzungen.
        self.limit: Callable[[], float | None] | None = None
        self.liters = 0.0
        self.incomplete = False
        self.available = False
        self._last_reading: float | None = None
        self._before_reset: float | None = None
        self._outdated = False
        self._started = 0.0
        self._rate: float | None = None
        self._rate_time = 0.0
        self._frozen = False
        self._last_flow = 0.0
        self._window: deque[tuple[float, float]] = deque()
        # Pausen zwischen Etappen: Für die Überwachung des Durchflusses steht die Zeit
        # dann still, sonst sähe jede Pause wie fehlendes Wasser aus.
        self._idle = 0.0
        self._paused_at: float | None = None
        self._resumed: float | None = None

    @property
    def active(self) -> bool:
        """Ob ein Verbrauchssensor eingerichtet ist."""
        return self._config.meter_type is not MeterType.NONE

    def start(self, now: float, outdated: bool = False) -> None:
        """Startwert unmittelbar vor dem Einschalten der Pumpe erfassen.

        „outdated“ heißt: Der Tageszähler zeigt noch den Stand eines früheren Tages.
        Das Gerät meldet dann als Nächstes den heutigen Verbrauch ab null, deshalb
        zählt der erste neue Wert vollständig. Ist diese Menge in der kurzen Zeit nicht
        möglich, hat das Gerät noch nicht zurückgesetzt und nur der Zuwachs zählt.
        """
        self._started = now
        self._rate_time = now
        self._last_flow = now
        self._outdated = outdated and self._config.meter_type is MeterType.DAILY
        self._read(now)
        # Ohne Startwert fehlt der Verbrauch bis zum ersten Messwert.
        self.incomplete = self.active and not self.available

    def mark_running(self, now: float) -> None:
        """Beginn der Durchflussüberwachung nach der Anlaufzeit festlegen."""
        self._last_flow = now + self._config.startup_time
        if self._config.meter_type is MeterType.ESTIMATE:
            self._rate = self._config.pump_rate
            self._rate_time = now

    def pause(self, now: float) -> None:
        """Die Pumpe steht zwischen zwei Etappen."""
        self.update(now)
        self._paused_at = now

    def resume(self, now: float) -> None:
        """Die Pumpe läuft wieder.

        Der Sensor meldet den Durchfluss verzögert. Dafür gibt es je Etappe höchstens
        eine halbe Etappe Nachsicht, damit fehlendes Wasser trotzdem auffällt.
        """
        if self._paused_at is None:
            return
        self._idle += now - self._paused_at
        self._paused_at = None
        self._rate_time = now
        self._resumed = self._clock(now)
        self._last_flow += self._resume_grace

    @property
    def _resume_grace(self) -> float:
        return min(self._config.startup_time, STAGE_SECONDS / 2)

    def _clock(self, now: float) -> float:
        """Zeit ohne die Pausen."""
        return (now if self._paused_at is None else self._paused_at) - self._idle

    def freeze_flow(self, now: float) -> None:
        """Integration beenden, sobald die Pumpe aus ist.

        Ein Durchflusssensor meldet die Null oft verspätet.
        """
        if self._config.meter_type in RATE_TYPES:
            self.update(now)
            self._frozen = True

    def update(self, now: float) -> float:
        """Messwert übernehmen und den Zuwachs in Litern liefern."""
        if not self.active or self._frozen:
            return 0.0
        before = self.liters
        clock = self._clock(now)
        if self._config.meter_type in RATE_TYPES:
            self._integrate(now)
        self._read(now)
        delta = self.liters - before
        if self._config.meter_type not in RATE_TYPES:
            if delta > 0:
                self._last_flow = max(self._last_flow, clock)
            self._window.append((clock, self.liters))
            while clock - self._window[0][0] > COUNTER_FLOW_WINDOW:
                self._window.popleft()
        return delta

    def flow(self, now: float) -> float | None:
        """Aktueller Durchfluss in l/min."""
        if self._config.meter_type in RATE_TYPES:
            return None if self._frozen else self._rate
        return self._window_flow(self._clock(now), 0.0)

    def supervised_flow(self, now: float, started: float) -> float | None:
        """Durchfluss für die Grenzwertprüfung, ohne die Anlaufzeit."""
        clock = self._clock(now)
        earliest = started + self._config.startup_time
        if clock < earliest:
            return None
        if self._config.meter_type is MeterType.FLOW:
            resumed = self._resumed
            if resumed is not None and clock < resumed + self._resume_grace:
                return None
            return self._rate
        return self._window_flow(clock, earliest)

    def seconds_without_flow(self, now: float) -> float:
        """Sekunden seit dem letzten erkannten Durchfluss nach der Anlaufzeit."""
        return max(0.0, self._clock(now) - self._last_flow)

    def _window_flow(self, now: float, earliest: float) -> float | None:
        points = [point for point in self._window if point[0] >= earliest]
        if not points or now - points[0][0] < COUNTER_FLOW_MIN_SPAN:
            return None
        return (points[-1][1] - points[0][1]) / (now - points[0][0]) * 60

    def _integrate(self, now: float) -> None:
        """Letzten Durchfluss bis jetzt aufsummieren."""
        elapsed = now - self._rate_time
        self._rate_time = now
        if elapsed <= 0 or self._paused_at is not None:
            return
        if self._rate is None:
            # Lücken nicht schätzen, sondern als unvollständig kennzeichnen.
            self.incomplete = True
            return
        added = self._rate * elapsed / 60
        left = self.limit() if self.limit else None
        self.liters += added if left is None else min(added, max(0.0, left))
        if self._rate > NO_FLOW_THRESHOLD:
            self._last_flow = max(self._last_flow, self._clock(now))

    def _read(self, now: float) -> None:
        if self._config.meter_type is MeterType.ESTIMATE:
            self.available = True
            self._rate = self._rate or 0.0
            return
        state = self._hass.states.get(self._config.meter_entity or "")
        value = self._convert(state)
        self.available = value is not None
        if self._config.meter_type is MeterType.FLOW:
            self._rate = None if value is None else max(0.0, value)
            return
        if value is None:
            return
        last = self._last_reading
        self._last_reading = value
        if last is None or value == last:
            return
        if self._outdated:
            self._outdated = False
            possible = MAX_PLAUSIBLE_FLOW * max(1.0, now - self._started) / 60
            was_reset = value < last or value <= possible
            self.liters += value if was_reset else value - last
            return
        if self._config.meter_type is MeterType.DAILY:
            # Ein Tageszähler wird nur durch Zurücksetzen kleiner.
            self.liters += value - last if value > last else value
            return
        if value >= last:
            if self._before_reset is not None:
                if value >= self._before_reset:
                    # Kurzer Aussetzer statt Reset: am alten Stand weiterzählen.
                    last = max(last, self._before_reset)
                self._before_reset = None
            self.liters += value - last
        elif value < last * RESET_RATIO:
            self._before_reset = last
            self.liters += max(0.0, value)
        else:
            self._last_reading = last

    def _convert(self, state: State | None) -> float | None:
        value = state_number(state)
        if value is None or state is None:
            return None
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        kind = self._config.meter_type
        if kind is MeterType.PULSE:
            return value * self._config.liters_per_pulse
        if not meter_unit_valid(kind, unit):
            return None
        if kind is MeterType.FLOW:
            if unit is None:
                return value
            return VolumeFlowRateConverter.convert(
                value, unit, UnitOfVolumeFlowRate.LITERS_PER_MINUTE
            )
        if unit is None:
            return value
        return VolumeConverter.convert(value, unit, UnitOfVolume.LITERS)
