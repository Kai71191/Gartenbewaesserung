"""Schalten von Pumpen und Ventilen mit Rückmeldung."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import Enum

from homeassistant.const import (
    ATTR_ASSUMED_STATE,
    ATTR_ENTITY_ID,
    SERVICE_CLOSE_VALVE,
    SERVICE_OPEN_VALVE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.event import async_track_state_change_event

from .const import LOGGER

SWITCH_DOMAINS = ("switch", "input_boolean")
VALVE_DOMAINS = ("switch", "valve", "input_boolean")


class Outcome(Enum):
    """Ergebnis eines Schaltbefehls."""

    OK = "ok"
    UNREACHABLE = "unreachable"
    NOT_CONFIRMED = "not_confirmed"


@dataclass(frozen=True, slots=True)
class SwitchResult:
    """Ergebnis für eine Entität."""

    entity_id: str
    outcome: Outcome

    @property
    def ok(self) -> bool:
        """Ob der gewünschte Zustand bestätigt ist."""
        return self.outcome is Outcome.OK


def switch_state(state: State | None) -> bool | None:
    """Schaltzustand: an, aus oder None, wenn er nicht bekannt ist."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    if state.domain == "valve":
        return state.state in ("open", "opening")
    return state.state == STATE_ON


def is_reachable(hass: HomeAssistant, entity_id: str) -> bool:
    """Ob die Entität erreichbar ist.

    „unknown“ gilt als erreichbar, wenn das Gerät nur angenommene Zustände kennt.
    """
    state = hass.states.get(entity_id)
    if state is None or state.state == STATE_UNAVAILABLE:
        return False
    return state.state != STATE_UNKNOWN or bool(state.attributes.get(ATTR_ASSUMED_STATE))


async def async_wait_for_state(
    hass: HomeAssistant, entity_id: str, target: bool, timeout: float
) -> bool:
    """Auf einen Schaltzustand warten."""
    reached: asyncio.Future[None] = hass.loop.create_future()

    @callback
    def _changed(event: Event[EventStateChangedData]) -> None:
        if switch_state(event.data["new_state"]) is target and not reached.done():
            reached.set_result(None)

    unsub = async_track_state_change_event(hass, entity_id, _changed)
    try:
        if switch_state(hass.states.get(entity_id)) is target:
            return True
        await asyncio.wait({reached}, timeout=timeout)
        return switch_state(hass.states.get(entity_id)) is target
    finally:
        unsub()
        reached.cancel()


async def async_switch(
    hass: HomeAssistant, entity_id: str, turn_on: bool, timeout: float
) -> SwitchResult:
    """Schalten und die Rückmeldung abwarten.

    Der Befehl wird auch gesendet, wenn das Gerät als nicht erreichbar gilt: Beim
    Ausschalten zählt jeder Versuch.
    """
    domain = entity_id.partition(".")[0]
    if domain == "valve":
        service = SERVICE_OPEN_VALVE if turn_on else SERVICE_CLOSE_VALVE
    else:
        service = SERVICE_TURN_ON if turn_on else SERVICE_TURN_OFF

    try:
        async with asyncio.timeout(timeout):
            await hass.services.async_call(
                domain, service, {ATTR_ENTITY_ID: entity_id}, blocking=True
            )
    except TimeoutError:
        LOGGER.warning("%s: keine Antwort auf %s", entity_id, service)
    except Exception as err:
        # Fremde Integrationen können alles auslösen, der Ablauf muss weitergehen.
        LOGGER.warning("%s: %s fehlgeschlagen: %r", entity_id, service, err)
        if not is_reachable(hass, entity_id):
            return SwitchResult(entity_id, Outcome.UNREACHABLE)
        if switch_state(hass.states.get(entity_id)) is not turn_on:
            return SwitchResult(entity_id, Outcome.NOT_CONFIRMED)

    if not is_reachable(hass, entity_id):
        # Kurze Aussetzer überbrücken, aber nicht als Erfolg werten.
        if await async_wait_for_state(hass, entity_id, turn_on, timeout):
            return SwitchResult(entity_id, Outcome.OK)
        return SwitchResult(entity_id, Outcome.UNREACHABLE)

    state = hass.states.get(entity_id)
    if state and state.attributes.get(ATTR_ASSUMED_STATE):
        # Das Gerät meldet nichts zurück, eine Prüfung ist nicht möglich.
        return SwitchResult(entity_id, Outcome.OK)

    if await async_wait_for_state(hass, entity_id, turn_on, timeout):
        return SwitchResult(entity_id, Outcome.OK)
    if not is_reachable(hass, entity_id):
        return SwitchResult(entity_id, Outcome.UNREACHABLE)
    return SwitchResult(entity_id, Outcome.NOT_CONFIRMED)
