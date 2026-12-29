"""Diagnosedaten zum Herunterladen."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .const import CONF_ANNOUNCE_TARGETS, CONF_NOTIFY_TARGETS, SECTION_NOTIFICATIONS
from .manager import GartenbewaesserungConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: GartenbewaesserungConfigEntry
) -> dict[str, Any]:
    """Einstellungen und aktuelle Bewertung, ohne Benachrichtigungsziele."""
    manager = entry.runtime_data
    options = dict(entry.options)
    options[SECTION_NOTIFICATIONS] = {
        key: value
        for key, value in options.get(SECTION_NOTIFICATIONS, {}).items()
        if key not in (CONF_NOTIFY_TARGETS, CONF_ANNOUNCE_TARGETS)
    }
    return {
        "optionen": options,
        "zentral": [check.as_dict() for check in manager.central_checks.values()],
        "warteschlange": manager.waiting,
        "leitungswasser": manager.config.tap_water,
        "kreise": {
            circuit_id: {
                "verwendet": circuit.config.used,
                "status": circuit.state,
                "naechste_laufzeit": circuit.next_plan,
                "kriterien": [check.as_dict() for check in circuit.checks.values()],
                "stoerungen": [fault.text for fault in circuit.data.faults],
                "ausschalten_offen": sorted(circuit.pending_off),
                "letzter_vorgang": circuit.data.last_run,
            }
            for circuit_id, circuit in manager.circuits.items()
        },
        "umpumpen": {
            key: {
                "status": transfer.state,
                "stoerungen": [fault.text for fault in transfer.data.faults],
                "ausschalten_offen": sorted(transfer.pending_off),
                "letzter_vorgang": transfer.data.last_run,
                "letzte_auslassung": transfer.data.last_skip,
            }
            for key, transfer in manager.transfers.items()
        },
        "tageszaehler": manager.store.meters,
        "faesser": {
            tank_id: {
                "inhalt": tank.content,
                "gemessen": tank.status.measured,
                "voll": tank.data.full,
                "regen_heute": tank.rain_today,
                "sensoren": tank.status.levels,
                "widersprueche": tank.status.issues,
            }
            for tank_id, tank in manager.tanks.tanks.items()
        },
    }
