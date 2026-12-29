"""Dauerhaft gespeicherte Betriebsdaten."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, FAULT_TEXTS, LOGGER, STORAGE_VERSION, FaultCode


def _parse(value: str | None) -> datetime | None:
    return dt_util.parse_datetime(value) if value else None


@dataclass(slots=True)
class Totals:
    """Verbrauch in Litern je Zeitraum."""

    day: float = 0.0
    month: float = 0.0
    year: float = 0.0
    total: float = 0.0
    period: str = ""

    def roll(self, today: date) -> None:
        """Abgelaufene Zeiträume zurücksetzen."""
        period = today.isoformat()
        if period == self.period:
            return
        if self.period[:4] != period[:4]:
            self.year = 0.0
        if self.period[:7] != period[:7]:
            self.month = 0.0
        self.day = 0.0
        self.period = period

    def add(self, liters: float, today: date) -> None:
        """Verbrauch hinzufügen."""
        self.roll(today)
        self.day += liters
        self.month += liters
        self.year += liters
        self.total += liters


@dataclass(slots=True)
class Fault:
    """Gespeicherte Störung."""

    code: FaultCode
    detail: str
    time: datetime

    @property
    def text(self) -> str:
        """Meldung für die Anzeige."""
        text = FAULT_TEXTS[self.code]
        return f"{text}: {self.detail}" if self.detail else text


@dataclass(slots=True)
class LastRun:
    """Letzter Bewässerungsvorgang."""

    trigger: str
    start: datetime
    end: datetime
    runtime: float
    liters: float | None
    result: str
    reason: str
    incomplete: bool = False

    @property
    def flow(self) -> float | None:
        """Durchschnittlicher Durchfluss in l/min."""
        if self.liters is None or self.runtime <= 0:
            return None
        return self.liters / self.runtime * 60


@dataclass(slots=True)
class ActiveRun:
    """Zwischenstand eines laufenden Vorgangs für den Fall eines Ausfalls."""

    trigger: str
    start: datetime
    saved: datetime
    runtime: float
    liters: float | None


@dataclass(slots=True)
class CircuitData:
    """Betriebsdaten eines Kreises."""

    totals: Totals = field(default_factory=Totals)
    faults: list[Fault] = field(default_factory=list)
    last_run: LastRun | None = None
    last_completed: datetime | None = None
    active_run: ActiveRun | None = None
    last_skip: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CircuitData:
        """Aus gespeicherten Daten erzeugen."""
        result = cls(totals=Totals(**data.get("totals", {})))
        for item in data.get("faults", []):
            result.faults.append(
                Fault(
                    FaultCode(item["code"]),
                    item["detail"],
                    _parse(item["time"]) or dt_util.utcnow(),
                )
            )
        if run := data.get("last_run"):
            result.last_run = LastRun(
                **{**run, "start": _parse(run["start"]), "end": _parse(run["end"])}
            )
        if run := data.get("active_run"):
            result.active_run = ActiveRun(
                **{**run, "start": _parse(run["start"]), "saved": _parse(run["saved"])}
            )
        result.last_completed = _parse(data.get("last_completed"))
        result.last_skip = data.get("last_skip")
        return result


@dataclass(slots=True)
class TankData:
    """Berechneter Füllstand und letzte Vollmeldung eines Fasses."""

    level: float | None = None
    full: bool | None = None
    # Aus Regen dazugekommene Liter an diesem Tag.
    rain: float = 0.0
    rain_day: str = ""


@dataclass(slots=True)
class MeterReading:
    """Letzter Stand eines Tageszählers und der Tag, seit dem er gilt."""

    value: float
    day: str


@dataclass(slots=True)
class SunReading:
    """Für einen Tag festgehaltene Sonnenstunden."""

    entity: str
    day: str
    time: str
    hours: float


@dataclass(slots=True)
class RainReading:
    """Letzter Stand des Regenmessers in mm."""

    entity: str
    value: float
    # Stand vor dem letzten Rücksetzen und dessen Zeitpunkt.
    before: float | None = None
    reset: float = 0.0


class IrrigationStore:
    """Speicher über die Storage-API von Home Assistant."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Speicher anlegen."""
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}"
        )
        self.circuits: dict[str, CircuitData] = {}
        self.transfers: dict[str, CircuitData] = {}
        self.tanks: dict[str, TankData] = {}
        self.meters: dict[str, MeterReading] = {}
        # Ventile, die das Auffrischen geöffnet und noch nicht geschlossen hat.
        self.open_valves: list[str] = []
        self.sun: SunReading | None = None
        self.rain: RainReading | None = None

    async def async_load(
        self, circuit_ids: list[str], transfer_ids: list[str], tank_ids: list[str]
    ) -> None:
        """Daten laden. Unlesbare Einträge beginnen leer statt zu blockieren."""
        stored = await self._store.async_load() or {}
        self.circuits = _load_runs(stored.get("circuits", {}), circuit_ids)
        self.transfers = _load_runs(stored.get("transfers", {}), transfer_ids)
        tanks = stored.get("tanks", {})
        self.tanks = {key: TankData(**tanks.get(key, {})) for key in tank_ids}
        self.meters = {
            key: MeterReading(**item) for key, item in stored.get("meters", {}).items()
        }
        self.open_valves = list(stored.get("open_valves", []))
        sun = stored.get("sun")
        self.sun = SunReading(**sun) if sun else None
        rain = stored.get("rain")
        self.rain = RainReading(**rain) if rain else None

    async def async_save(self) -> None:
        """Sofort speichern."""
        await self._store.async_save(self._data())

    def async_schedule_save(self) -> None:
        """Gebündelt speichern."""
        self._store.async_delay_save(self._data, 10)

    async def async_remove(self) -> None:
        """Daten löschen."""
        await self._store.async_remove()

    def _data(self) -> dict[str, Any]:
        groups = {
            "circuits": self.circuits,
            "transfers": self.transfers,
            "tanks": self.tanks,
            "meters": self.meters,
        }
        return {
            name: {key: _serialize(asdict(item)) for key, item in group.items()}
            for name, group in groups.items()
        } | {
            "open_valves": self.open_valves,
            "sun": asdict(self.sun) if self.sun else None,
            "rain": asdict(self.rain) if self.rain else None,
        }


def _load_runs(stored: dict[str, Any], keys: list[str]) -> dict[str, CircuitData]:
    result: dict[str, CircuitData] = {}
    for key in keys:
        try:
            result[key] = CircuitData.from_dict(stored.get(key, {}))
        except KeyError, TypeError, ValueError:
            LOGGER.exception("Betriebsdaten von %s sind unlesbar", key)
            result[key] = CircuitData()
    return result


def _serialize(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _serialize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    return value
