"""Gartenbewässerung für Home Assistant."""

from __future__ import annotations

from copy import deepcopy

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_CONTENT_ENTITY,
    CONF_CORRECTION,
    CONF_NOTIFY_EVENTS,
    CONF_START_ENTITY,
    CONF_WEEKDAYS,
    CONFIG_VERSION,
    DOMAIN,
    MANUFACTURER,
    PLATFORMS,
    SECTION_CIRCUITS,
    SECTION_GENERAL,
    SECTION_NOTIFICATIONS,
    SECTION_TANKS,
    WEEKDAYS,
    Correction,
    NotifyEvent,
    StopReason,
)
from .dashboard import async_update_dashboard
from .manager import GartenbewaesserungConfigEntry, IrrigationManager
from .models import IrrigationConfig
from .pictures import remove_unused
from .resources import async_register_field
from .storage import IrrigationStore

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Bildfeld für die Einstellungen der Kreise bereitstellen."""
    await async_register_field(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: GartenbewaesserungConfigEntry
) -> bool:
    """Integration einrichten."""
    manager = IrrigationManager(hass, entry)
    entry.runtime_data = manager
    # Kreise und Fässer verweisen auf dieses Gerät, deshalb zuerst anlegen.
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        manufacturer=MANUFACTURER,
        model="Zentrale Steuerung",
        name=manager.config.general.name,
        entry_type=dr.DeviceEntryType.SERVICE,
    )
    manager.device_id = device.id
    pictures = [item.picture for item in manager.config.circuits.values()]
    await hass.async_add_executor_job(remove_unused, hass, filter(None, pictures))
    await manager.async_setup()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Abgewählte Füllstandssensoren und Entitäten früherer Versionen entfernen.
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.unique_id not in manager.unique_ids:
            registry.async_remove(item.entity_id)
    # Geräte abgewählter Kreise bleiben sonst leer zurück.
    devices = dr.async_get(hass)
    for item in dr.async_entries_for_config_entry(devices, entry.entry_id):
        if item.id != device.id and not er.async_entries_for_device(
            registry, item.id, include_disabled_entities=True
        ):
            devices.async_update_device(item.id, remove_config_entry_id=entry.entry_id)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    general = manager.config.general
    async_update_dashboard(hass, general.name if general.dashboard else None)
    return True


async def async_migrate_entry(
    hass: HomeAssistant, entry: GartenbewaesserungConfigEntry
) -> bool:
    """Einstellungen früherer Versionen übernehmen."""
    if entry.version > CONFIG_VERSION:
        return False
    options = deepcopy(dict(entry.options))
    if entry.version == 1:
        for tank in options.get(SECTION_TANKS, {}).values():
            # Ein Zahlen-Helfer misst nichts. Sein Wert wird Startwert der eigenen
            # Berechnung, danach wird er nicht mehr gebraucht.
            content = tank.get(CONF_CONTENT_ENTITY) or ""
            helper = content.startswith("input_number.")
            if helper:
                tank[CONF_START_ENTITY] = tank.pop(CONF_CONTENT_ENTITY)
            if tank.pop("autokorrektur", False):
                tank[CONF_CORRECTION] = Correction.BOTH.value
            else:
                mode = Correction.OFF if content and not helper else Correction.MIN
                tank[CONF_CORRECTION] = mode.value
        # Wer bisher alles gemeldet bekam, bekommt auch die neuen Ereignisse.
        notify = options.get(SECTION_NOTIFICATIONS, {})
        new = {NotifyEvent.TANK_FULL, NotifyEvent.TRANSFER}
        if set(NotifyEvent) - new <= set(notify.get(CONF_NOTIFY_EVENTS, [])):
            notify[CONF_NOTIFY_EVENTS] = [event.value for event in NotifyEvent]
    if entry.version < 3:
        # Die gemeinsamen Wochentage galten zusätzlich zu denen der Kreise.
        shared = options.get(SECTION_GENERAL, {}).pop(CONF_WEEKDAYS, WEEKDAYS)
        for circuit in options.get(SECTION_CIRCUITS, {}).values():
            own = circuit.get(CONF_WEEKDAYS, WEEKDAYS)
            circuit[CONF_WEEKDAYS] = [d for d in WEEKDAYS if d in own and d in shared]
        hass.config_entries.async_update_entry(
            entry, options=options, version=CONFIG_VERSION
        )
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: GartenbewaesserungConfigEntry
) -> bool:
    """Integration entladen, laufende Vorgänge vorher kontrolliert beenden."""
    await entry.runtime_data.async_shutdown(StopReason.UNLOAD)
    # Beim Neuladen bleibt das Dashboard stehen, sonst verschwände die offene Seite.
    if entry.disabled_by:
        async_update_dashboard(hass, None)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(
    hass: HomeAssistant, entry: GartenbewaesserungConfigEntry
) -> None:
    """Dashboard und gespeicherte Betriebsdaten löschen."""
    async_update_dashboard(hass, None)
    await hass.async_add_executor_job(remove_unused, hass, ())
    await IrrigationStore(hass, entry.entry_id).async_remove()


async def _async_options_updated(
    hass: HomeAssistant, entry: GartenbewaesserungConfigEntry
) -> None:
    """Nach Änderungen im Options-Flow neu laden.

    Von Entitäten geänderte Werte hat der Manager schon übernommen.
    """
    if entry.runtime_data.config != IrrigationConfig.from_options(entry.options):
        hass.config_entries.async_schedule_reload(entry.entry_id)
