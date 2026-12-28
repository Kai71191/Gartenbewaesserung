"""Wasserweg: welche Pumpe gerade läuft und welche Ventile offen sind.

Maßgeblich ist immer der gemeldete Zustand der Geräte, nicht der Schaltbefehl. Deshalb
erscheinen auch Geräte, die jemand von Hand oder eine andere Automation eingeschaltet hat.
"""

from __future__ import annotations

from collections.abc import Iterable
import re
from typing import TYPE_CHECKING

from .const import TANK_NONE
from .models import TransferConfig
from .switching import switch_state

if TYPE_CHECKING:
    from .manager import IrrigationManager
    from .runner import PumpController

ALL_OFF = "Alles aus"
LOOSE = "Ohne laufenden Vorgang an"
TAP_WATER = "Leitungswasser"
REFRESH = "Zähler werden aufgefrischt"


class Waterway:
    """Fasst die Schaltzustände aller eingerichteten Geräte zusammen."""

    def __init__(self, manager: IrrigationManager) -> None:
        """Anzeige anlegen."""
        self._manager = manager

    @property
    def devices(self) -> set[str]:
        """Alle Pumpen und Ventile, die in der Integration eingetragen sind."""
        config = self._manager.config
        found = set(config.refresh.valves)
        for controller in (*self._manager.used_circuits, *self._manager.usable_transfers):
            found.update(controller.config.switches)
        for controller in self._manager.controllers:
            # Auch ein abgewählter Kreis kann noch ein Gerät ausschalten müssen.
            found.update(controller.pending_off)
        for tank in config.tanks.values():
            found.update(tank.full_switch_off)
        return found

    def summary(self) -> tuple[str, str]:
        """Kurzer Zustand und fertiger Text für die Karte."""
        blocks: list[tuple[str, list[str]]] = []
        shown: set[str] = set()
        for controller in self._manager.controllers:
            switches = controller.devices
            # Nach dem Ausschalten wartet ein Vorgang nur noch auf den Zähler.
            moving = not controller.is_stopping or any(map(self._is_on, switches))
            if controller.is_active and moving:
                blocks.append((self._route(controller), self._lines(switches)))
                shown.update(switches)
        rest = {item for item in self.devices - shown if self._is_on(item)}
        busy = rest & self._manager.refresh.busy
        for title, items in ((REFRESH, busy), (LOOSE, rest - busy)):
            if items:
                blocks.append((title, self._lines(sorted(items, key=self._name))))
        if not blocks:
            return ALL_OFF, f"**Wasserweg:** {self._idle_text()}"
        state = ", ".join(title for title, _ in blocks)
        text = "\n\n".join(
            "<br>".join([f"**{_escape(title)}**", *lines]) for title, lines in blocks
        )
        return state, text

    def _route(self, controller: PumpController) -> str:
        config = controller.config
        if controller.uses_tap_water:
            return f"{TAP_WATER} → {config.name}"
        tanks = self._manager.config.tanks
        if isinstance(config, TransferConfig):
            return f"{tanks[config.source].name} → {tanks[config.target].name}"
        if config.tank == TANK_NONE or config.tank not in tanks:
            return config.name
        return f"{tanks[config.tank].name} → {config.name}"

    def _idle_text(self) -> str:
        if not self.devices:
            return "Noch keine Pumpe und kein Ventil eingerichtet."
        needed = self.devices
        prefix = ""
        if self._manager.config.tap_water:
            needed -= {item.config.pump for item in self._manager.controllers}
            prefix = f"{TAP_WATER} ist an, die Pumpen sind gesperrt.<br>"
        silent = [item for item in needed if self._state(item) is None]
        if not silent:
            return f"{prefix}Keine Pumpe läuft, alle Ventile sind zu."
        names = ", ".join(sorted(_escape(self._name(item)) for item in silent))
        return f"{prefix}Kein Gerät meldet „an“.<br>⚠️ Ohne Rückmeldung: {names}"

    def _lines(self, entities: Iterable[str]) -> list[str]:
        pumps = {item.config.pump for item in self._manager.controllers}
        valves = {v for item in self._manager.controllers for v in item.config.valves}
        valves |= set(self._manager.config.refresh.valves)
        lines = []
        for entity_id in entities:
            state = self._state(entity_id)
            if state is None:
                symbol, text = "⚠️", "keine Rückmeldung"
            elif entity_id in pumps:
                symbol, text = ("🟢", "läuft") if state else ("⚪", "aus")
            elif entity_id in valves:
                symbol, text = ("🟢", "offen") if state else ("⚪", "zu")
            else:
                symbol, text = ("🟢", "an") if state else ("⚪", "aus")
            lines.append(f"{symbol} {_escape(self._name(entity_id))}: {text}")
        return lines

    def _state(self, entity_id: str) -> bool | None:
        return switch_state(self._manager.hass.states.get(entity_id))

    def _is_on(self, entity_id: str) -> bool:
        return self._state(entity_id) is True

    def _name(self, entity_id: str) -> str:
        state = self._manager.hass.states.get(entity_id)
        return state.name if state else entity_id


def _escape(text: str) -> str:
    """Zeichen in Gerätenamen nicht als Formatierung lesen."""
    return re.sub(r"([\\`*_<>\[\]])", r"\\\1", text)
