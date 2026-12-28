"""Benachrichtigungen über Home Assistant."""

from __future__ import annotations

from datetime import time
from typing import TYPE_CHECKING

from homeassistant.components import persistent_notification
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .const import DOMAIN, LOGGER, NotifyEvent

if TYPE_CHECKING:
    from .manager import IrrigationManager

PREFIX_ENTITY = "entity:"
PREFIX_SERVICE = "service:"


def available_targets(hass: HomeAssistant) -> list[tuple[str, str]]:
    """Auswählbare Ziele als Paare aus Wert und Beschriftung."""
    services = sorted(
        name
        for name in hass.services.async_services_for_domain("notify")
        if name != "send_message"
    )
    targets = [(f"{PREFIX_SERVICE}notify.{name}", f"notify.{name}") for name in services]
    targets += sorted(
        (f"{PREFIX_ENTITY}{state.entity_id}", f"{state.name} (Entität)")
        for state in hass.states.async_all("notify")
    )
    return targets


def _within(now: time, start: time, end: time) -> bool:
    """Ob eine Uhrzeit im Zeitfenster liegt, auch über Mitternacht hinweg."""
    if start <= end:
        return start <= now < end
    return now >= start or now < end


class Notifier:
    """Versendet die aktivierten Meldungen."""

    def __init__(self, hass: HomeAssistant, manager: IrrigationManager) -> None:
        """Versand anlegen."""
        self._hass = hass
        self._manager = manager

    def send(self, events: tuple[NotifyEvent, ...], title: str, lines: list[str]) -> None:
        """Meldung je Weg einmal versenden, wenn eines der Ereignisse gewählt ist."""
        config = self._manager.config.notifications
        message = "\n".join(lines) or title
        jobs: list[tuple[str, dict[str, str]]] = []
        if config.enabled and not config.events.isdisjoint(events):
            data = {"title": title, "message": message}
            jobs += [(target, data) for target in config.targets]
        if not config.announce_events.isdisjoint(events) and _within(
            dt_util.now().time(), config.announce_from, config.announce_to
        ):
            # Vorgelesen wird nur der Titel.
            jobs += [(target, {"message": title}) for target in config.announce_targets]
        if not config.local_events.isdisjoint(events):
            # Gleiche Meldungen ersetzen sich, statt sich zu stapeln.
            persistent_notification.async_create(
                self._hass, message, title, f"{DOMAIN}_{events[0]}"
            )

        @callback
        def _send(hass: HomeAssistant) -> None:
            for target, data in jobs:
                hass.async_create_task(
                    self._async_send(target, data), f"gartenbewaesserung notify {target}"
                )

        if jobs:
            # Während des Starts sind die Benachrichtigungsdienste noch nicht geladen.
            async_at_started(self._hass, _send)

    async def _async_send(self, target: str, content: dict[str, str]) -> None:
        data = dict(content)
        if target.startswith(PREFIX_ENTITY):
            service = "send_message"
            data[ATTR_ENTITY_ID] = target.removeprefix(PREFIX_ENTITY)
        else:
            service = target.removeprefix(PREFIX_SERVICE).removeprefix("notify.")
        try:
            await self._hass.services.async_call("notify", service, data, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            LOGGER.warning("Benachrichtigung an %s fehlgeschlagen: %s", target, err)
        except Exception:
            LOGGER.exception("Benachrichtigung an %s fehlgeschlagen", target)
