"""Alle Formulare einer vollständig eingerichteten Anlage für die Erzeuger.

Braucht eine Umgebung mit installiertem Home Assistant.
"""

from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from custom_components.gartenbewaesserung import const as c  # noqa: E402
from custom_components.gartenbewaesserung.settings import Form, forms  # noqa: E402

_HASS = SimpleNamespace(
    services=SimpleNamespace(async_services_for_domain=lambda _domain: {}),
    states=SimpleNamespace(async_all=lambda _domain: [], get=lambda _entity: None),
)
_OPTIONS = {
    c.SECTION_GENERAL: {c.CONF_USED_CIRCUITS: list(c.CIRCUIT_IDS)},
    c.SECTION_TANKS: {tank_id: {} for tank_id in c.TANK_IDS},
}


def all_forms() -> dict[str, Form]:
    """Jeder Bereich des Zahnrad-Menüs mit seinem Formular."""
    return {form.step: form for form in forms(_HASS, _OPTIONS)}
