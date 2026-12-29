"""Simulierte Anlage: Schalter, Sensoren und eine steuerbare Uhr."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from copy import deepcopy
from datetime import timedelta
import logging
import time
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed_exact

from custom_components.gartenbewaesserung.const import CONFIG_VERSION, DOMAIN

# Die verstellte Uhr erzeugt sonst Meldungen über angeblich langsame Aufgaben.
logging.getLogger("asyncio").setLevel(logging.ERROR)

START_TIMES = ("05:00:00", "05:15:00", "05:30:00")
NAMES = ("Rasen", "Beeren", "Pflanzbeete")
DURATIONS = (30, 15, 20)


def base_options() -> dict[str, Any]:
    """Vollständige Konfiguration mit drei Kreisen und zwei Fässern."""
    circuits = {}
    for index in range(3):
        number = index + 1
        circuits[f"kreis_{number}"] = {
            "name": NAMES[index],
            "betriebsart": "automatik",
            "pumpe": f"input_boolean.pumpe_{number}",
            "ventil_1": f"input_boolean.ventil_{number}a",
            "ventil_2": f"input_boolean.ventil_{number}b",
            "dauer": DURATIONS[index],
            "startzeiten": [{"zeit": START_TIMES[index]}],
            "messverfahren": "zaehler",
            "verbrauchssensor": f"sensor.zaehler_{number}",
            "zaehler_nachlauf": 0,
            "max_laufzeit": 60,
        }
    return {
        "allgemein": {"name": "Gartenbewässerung"},
        "wetter": {
            "temperatur_pruefen": True,
            "temperatur_entitaet": "sensor.temperatur",
            "temperatur_min": 20,
            "regen_heute_pruefen": True,
            "regen_heute_entitaet": "sensor.regen_heute",
            "regen_heute_max": 3,
            "regen_morgen_pruefen": True,
            "regen_morgen_entitaet": "sensor.regen_morgen",
            "regen_morgen_max": 5,
            "regen_24h_pruefen": False,
        },
        "faesser": {
            "fass_1": {
                "name": "Großes Fass",
                "kapazitaet": 1900,
                "inhalt_entitaet": "sensor.fass_1",
                "warnschwelle": 300,
            },
            "fass_2": {
                "name": "Kleines Fass",
                "kapazitaet": 300,
                "inhalt_entitaet": "sensor.fass_2",
                "warnschwelle": 60,
            },
        },
        "kreise": circuits,
        "benachrichtigungen": {
            "aktiv": True,
            "ziele": ["service:notify.handy"],
            "ereignisse": [
                "gestartet",
                "abgeschlossen",
                "wetter",
                "wochentag",
                "ausgelassen",
                "wassermangel",
                "kein_durchfluss",
                "hoher_verbrauch",
                "schaltfehler",
                "abgebrochen",
                "unplausibel",
            ],
        },
    }


class Plant:
    """Simulierte Anlage."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        """Alle Geräte mit Ausgangswerten anlegen."""
        self.hass = hass
        self.freezer = freezer
        self.log: list[tuple[float, str, str]] = []
        self.messages: list[dict[str, Any]] = []
        self.ignore_on: set[str] = set()
        self.ignore_off: set[str] = set()
        self.crash_off: set[str] = set()
        self.on_tick: Callable[[], None] | None = None
        self.entry: MockConfigEntry | None = None
        self.options = base_options()
        for index in (1, 2, 3):
            self.set(f"input_boolean.pumpe_{index}", "off")
            self.set(f"input_boolean.ventil_{index}a", "off")
            self.set(f"input_boolean.ventil_{index}b", "off")
            self.set(f"sensor.zaehler_{index}", 1000, "L")
        self.set("sensor.temperatur", 28, "°C")
        self.set("sensor.regen_heute", 0, "mm")
        self.set("sensor.regen_morgen", 0, "mm")
        self.set("sensor.fass_1", 1500, "L")
        self.set("sensor.fass_2", 200, "L")
        hass.services.async_register("input_boolean", "turn_on", self._turn_on)
        hass.services.async_register("input_boolean", "turn_off", self._turn_off)
        hass.services.async_register("notify", "handy", self._notify)

    def set(self, entity_id: str, value: Any, unit: str | None = None) -> None:
        """Zustand setzen, Einheit beibehalten."""
        old = self.hass.states.get(entity_id)
        attributes = dict(old.attributes) if old else {}
        if unit:
            attributes["unit_of_measurement"] = unit
        self.hass.states.async_set(entity_id, str(value), attributes)

    def _switch(self, call: ServiceCall, state: str, ignored: set[str]) -> None:
        entities = call.data["entity_id"]
        for entity in [entities] if isinstance(entities, str) else entities:
            self.log.append((time.monotonic(), entity, state))
            current = self.hass.states.get(entity)
            if entity in ignored or current is None or current.state == "unavailable":
                continue
            self.set(entity, state)

    async def _turn_on(self, call: ServiceCall) -> None:
        self._switch(call, "on", self.ignore_on)

    async def _turn_off(self, call: ServiceCall) -> None:
        if call.data["entity_id"] in self.crash_off:
            raise RuntimeError("Gerät antwortet nicht")
        self._switch(call, "off", self.ignore_off)

    async def _notify(self, call: ServiceCall) -> None:
        self.messages.append(dict(call.data))

    @property
    def titles(self) -> list[str]:
        """Titel aller Benachrichtigungen."""
        return [message["title"] for message in self.messages]

    async def settle(self) -> None:
        """Alle bereiten Aufgaben ausführen, ohne die Uhr zu bewegen."""
        await self.hass.async_block_till_done()
        for _ in range(30):
            await asyncio.sleep(0)

    async def advance(self, seconds: float, step: float = 1) -> None:
        """Uhr schrittweise vorstellen."""
        remaining = seconds
        while remaining > 0:
            tick = min(step, remaining)
            remaining -= tick
            self.freezer.tick(timedelta(seconds=tick))
            if self.on_tick:
                self.on_tick()
            async_fire_time_changed_exact(self.hass, dt_util.utcnow())
            await self.settle()

    def show(self) -> None:
        """Anzeige sofort auffrischen, Mengen folgen sonst nur alle 30 Sekunden."""
        self.entry.runtime_data.async_refresh()

    async def setup(self, recover: bool = True) -> MockConfigEntry:
        """Integration laden und die Startprüfung abwarten."""
        self.entry = MockConfigEntry(
            domain=DOMAIN,
            title="Gartenbewässerung",
            options=deepcopy(self.options),
            version=CONFIG_VERSION,
        )
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.settle()
        if recover:
            await self.advance(2)
        self.log.clear()
        return self.entry

    async def unload(self) -> None:
        """Integration entladen, während die Uhr weiterläuft."""
        assert self.entry is not None
        task = self.hass.async_create_background_task(
            self.hass.config_entries.async_unload(self.entry.entry_id), "unload"
        )
        for _ in range(60):
            if task.done():
                break
            await self.advance(1)
        assert task.done() and task.result()

    async def press(self, name: str) -> None:
        """Schaltfläche drücken."""
        await self.hass.services.async_call(
            "button",
            "press",
            {"entity_id": f"button.gartenbewaesserung_{name}"},
            blocking=True,
        )
        await self.settle()

    def value(self, entity: str) -> str:
        """Zustand einer Entität der Integration."""
        platform, _, name = entity.partition(".")
        state = self.hass.states.get(f"{platform}.gartenbewaesserung_{name}")
        assert state is not None, entity
        return state.state

    def attr(self, entity: str, name: str) -> Any:
        """Attribut einer Entität der Integration."""
        platform, _, object_id = entity.partition(".")
        state = self.hass.states.get(f"{platform}.gartenbewaesserung_{object_id}")
        assert state is not None, entity
        return state.attributes[name]

    def data_trigger(self, transfer: str) -> str:
        """Auslöser des laufenden Umpumpens."""
        assert self.entry is not None
        return self.entry.runtime_data.transfers[transfer].trigger

    def is_on(self, entity_id: str) -> bool:
        """Zustand eines simulierten Schalters."""
        state = self.hass.states.get(entity_id)
        return state is not None and state.state == "on"

    def consume(self, meter: str, liters_per_second: float, pump: str) -> None:
        """Zähler mitlaufen lassen, solange die Pumpe läuft."""

        def tick() -> None:
            if self.is_on(pump):
                current = float(self.hass.states.get(meter).state)  # type: ignore[union-attr]
                self.set(meter, round(current + liters_per_second, 4))

        self.on_tick = tick


@pytest.fixture
async def plant(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    """Anlage am Montag, 15.06.2026, 04:00 Uhr in Berlin."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    hass.config.language = "de"
    freezer.move_to("2026-06-15 04:00:00+02:00")
    simulated = Plant(hass, freezer)
    yield simulated
    simulated.on_tick = None
    if simulated.entry and simulated.entry.state.name == "LOADED":
        await simulated.unload()
