"""Eigenes Dashboard in der Seitenleiste.

Das Dashboard ist nur eine Anzeige. Geht hier etwas schief, etwa nach einer Änderung
in Home Assistant, steht es im Protokoll und die Steuerung läuft trotzdem.
"""

from __future__ import annotations

from pathlib import Path

from homeassistant.core import HomeAssistant, callback

from .const import DASHBOARD_URL, LOGGER

FILE = str(Path(__file__).with_name("dashboard.yaml"))
ICON = "mdi:sprinkler-variant"


@callback
def async_update_dashboard(hass: HomeAssistant, title: str | None) -> None:
    """Dashboard mit diesem Titel anzeigen, ohne Titel entfernen."""
    try:
        _update(hass, title)
    except Exception:
        LOGGER.warning(
            "Dashboard konnte nicht angelegt werden, die Steuerung läuft normal",
            exc_info=True,
        )


def _update(hass: HomeAssistant, title: str | None) -> None:
    # Erst hier laden: Ein Fehler darin darf die Integration nicht aufhalten.
    from homeassistant.components import frontend  # noqa: PLC0415
    from homeassistant.components.lovelace.const import (  # noqa: PLC0415
        LOVELACE_DATA,
        MODE_YAML,
    )
    from homeassistant.components.lovelace.dashboard import (  # noqa: PLC0415
        LovelaceYAML,
    )

    if (lovelace := hass.data.get(LOVELACE_DATA)) is None:
        return
    current = lovelace.dashboards.get(DASHBOARD_URL)
    own = getattr(current, "path", None) == FILE
    if title is None:
        if own:
            frontend.async_remove_panel(hass, DASHBOARD_URL, warn_if_unknown=False)
            del lovelace.dashboards[DASHBOARD_URL]
        return
    if not own and (current or frontend.async_panel_exists(hass, DASHBOARD_URL)):
        LOGGER.warning(
            "Die Adresse /%s ist schon belegt, das eigene Dashboard entfällt",
            DASHBOARD_URL,
        )
        return
    lovelace.dashboards[DASHBOARD_URL] = LovelaceYAML(
        hass,
        DASHBOARD_URL,
        {
            "mode": MODE_YAML,
            "filename": FILE,
            "title": title,
            "icon": ICON,
            "show_in_sidebar": True,
            "require_admin": False,
        },
    )
    frontend.async_register_built_in_panel(
        hass,
        "lovelace",
        sidebar_title=title,
        sidebar_icon=ICON,
        frontend_url_path=DASHBOARD_URL,
        config={"mode": MODE_YAML},
        update=own,
    )
