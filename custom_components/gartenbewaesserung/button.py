"""Schaltflächen."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .circuit import CircuitController
from .const import Trigger
from .entity import CentralEntity, RunEntity
from .manager import GartenbewaesserungConfigEntry, IrrigationManager
from .runner import PumpController

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class RunButtonDescription(ButtonEntityDescription):
    """Schaltfläche eines Kreises."""

    press: Callable[[IrrigationManager, Any], Awaitable[None]]


@dataclass(frozen=True, kw_only=True)
class CentralButtonDescription(ButtonEntityDescription):
    """Zentrale Schaltfläche."""

    press: Callable[[IrrigationManager], Awaitable[None]]


async def _start(manager: IrrigationManager, circuit: CircuitController) -> None:
    manager.async_request_start(circuit.key, Trigger.MANUAL)


async def _stop(manager: IrrigationManager, circuit: CircuitController) -> None:
    manager.async_request_stop(circuit.key)


async def _extend(manager: IrrigationManager, circuit: CircuitController) -> None:
    circuit.async_extend(manager.config.general.extend_minutes)


async def _acknowledge(_: IrrigationManager, controller: PumpController) -> None:
    await controller.async_acknowledge()


async def _stop_all(manager: IrrigationManager) -> None:
    manager.async_stop_all()


async def _acknowledge_all(manager: IrrigationManager) -> None:
    errors: list[str] = []
    for controller in manager.controllers:
        try:
            await controller.async_acknowledge()
        except HomeAssistantError as err:
            errors.append(str(err))
    if errors:
        raise HomeAssistantError(" ".join(errors))


ACKNOWLEDGE = RunButtonDescription(key="quittieren", press=_acknowledge)
CIRCUIT_BUTTONS = (
    RunButtonDescription(key="starten", press=_start),
    RunButtonDescription(key="stoppen", press=_stop),
    RunButtonDescription(key="verlaengern", press=_extend),
    ACKNOWLEDGE,
)
CENTRAL_BUTTONS = (
    CentralButtonDescription(key="alle_stoppen", press=_stop_all),
    CentralButtonDescription(key="alle_quittieren", press=_acknowledge_all),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GartenbewaesserungConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Schaltflächen anlegen."""
    manager = entry.runtime_data
    async_add_entities(
        [
            *(CentralButton(manager, item) for item in CENTRAL_BUTTONS),
            *(
                RunButton(manager, circuit, item)
                for circuit in manager.circuits.values()
                for item in CIRCUIT_BUTTONS
            ),
            *(
                RunButton(manager, transfer, ACKNOWLEDGE)
                for transfer in manager.usable_transfers
            ),
        ]
    )


class RunButton(RunEntity[Any], ButtonEntity):
    """Schaltfläche eines Kreises."""

    entity_description: RunButtonDescription

    def __init__(
        self,
        manager: IrrigationManager,
        controller: PumpController,
        description: RunButtonDescription,
    ) -> None:
        """Schaltfläche anlegen."""
        super().__init__(manager, "button", controller, description)

    async def async_press(self) -> None:
        """Aktion ausführen."""
        await self.entity_description.press(self.manager, self.controller)


class CentralButton(CentralEntity, ButtonEntity):
    """Zentrale Schaltfläche."""

    entity_description: CentralButtonDescription

    def __init__(
        self, manager: IrrigationManager, description: CentralButtonDescription
    ) -> None:
        """Schaltfläche anlegen."""
        super().__init__(manager, "button", description)

    async def async_press(self) -> None:
        """Aktion ausführen."""
        await self.entity_description.press(self.manager)
