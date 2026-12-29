"""Einstellungen aus dem Zahnrad-Menü als Entitäten und als Übersicht.

Grundlage sind die Formulare selbst. Ein neues Feld dort bekommt dadurch von allein eine
Entität und einen Platz im Dashboard. Geräte, Namen und Bilder werden nur angezeigt.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass
import time
from typing import TYPE_CHECKING, Any

from homeassistant.const import (
    PERCENTAGE,
    Platform,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import section
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import selector as sel
from homeassistant.helpers.translation import async_get_translations
import voluptuous as vol

from . import const as c
from .config_flow import (
    adjust_schema,
    circuit_schema,
    extra_tank_schema,
    extra_transfer_schema,
    general_schema,
    notification_schema,
    rain_schema,
    refresh_schema,
    tank_schema,
    transfer_schema,
    validate_circuit,
    validate_tank,
    validate_transfer,
    weather_schema,
)
from .models import used_circuits, used_tanks
from .texts import duration, number

if TYPE_CHECKING:
    from .manager import IrrigationManager

CENTRAL = "zentral"
CENTRAL_STEPS = (
    "allgemein",
    "wetter",
    "wasserautomatik",
    "regen",
    "zaehler",
    "benachrichtigungen",
)

UNITS = {
    "l": UnitOfVolume.LITERS,
    "l/min": UnitOfVolumeFlowRate.LITERS_PER_MINUTE,
    "min": UnitOfTime.MINUTES,
    "s": UnitOfTime.SECONDS,
    "h": UnitOfTime.HOURS,
    "°C": UnitOfTemperature.CELSIUS,
    "%": PERCENTAGE,
}

# Einstellungen, für die es schon eine eigene Entität gibt.
OWN_ENTITIES: dict[str, str] = {
    c.CONF_ENABLED: "switch",
    c.CONF_TEMP_CHECK: "switch",
    c.CONF_RAIN_TODAY_CHECK: "switch",
    c.CONF_RAIN_TOMORROW_CHECK: "switch",
    c.CONF_RAIN_PAST_CHECK: "switch",
    c.CONF_TEMP_ADJUST: "switch",
    c.CONF_TEMP_NORMAL: "number",
    c.CONF_TEMP_STEP: "number",
    c.CONF_SUN_ADJUST: "switch",
    c.CONF_SUN_NORMAL: "number",
    c.CONF_SUN_STEP: "number",
    c.CONF_WARN_LEVEL: "number",
    c.CONF_MODE: "select",
    c.CONF_DURATION: "number",
    c.CONF_MIN_DURATION: "number",
    c.CONF_SOAK: "switch",
    c.CONF_SOAK_PAUSE: "number",
    c.CONF_AUTO_START: "switch",
}
# Diese Grenzwerte haben nur zentral eine eigene Entität, nicht je Kreis.
OWN_CENTRAL: dict[str, str] = {
    c.CONF_TEMP_MIN: "number",
    c.CONF_RAIN_TODAY_MAX: "number",
    c.CONF_RAIN_TOMORROW_MAX: "number",
    c.CONF_RAIN_PAST_MAX: "number",
}
# Nur im Zahnrad-Menü: Name, Aufbau der Anlage und Anschluss der Sensoren.
FORM_ONLY = {
    c.CONF_NAME,
    c.CONF_DASHBOARD,
    c.CONF_USED_CIRCUITS,
    c.CONF_TANK_USED,
    c.CONF_START_LEVEL,
    c.CONF_PICTURE_UPLOAD,
    c.CONF_METER_TYPE,
    c.CONF_FROM,
    c.CONF_TO,
    *(c.conf_level_invert(key) for keys in c.TANK_LEVEL_SENSORS.values() for key in keys),
}
# Davon werden diese auch im Dashboard nicht genannt.
SILENT = {
    c.CONF_NAME,
    c.CONF_DASHBOARD,
    c.CONF_USED_CIRCUITS,
    c.CONF_TANK_USED,
    c.CONF_START_LEVEL,
    c.CONF_PICTURE_UPLOAD,
}
# Namen, die ohne ihr Formular nicht eindeutig wären.
ENTITY_KEYS = {
    (c.SECTION_TANKS, c.CONF_CAPACITY): "kapazitaet_setzen",
    (c.SECTION_NOTIFICATIONS, c.CONF_NOTIFY_ENABLED): "push_nachrichten",
    (c.SECTION_REFRESH, c.CONF_REFRESH_TIME): "auffrischen_uhrzeit",
}


def _metered(data: Mapping[str, Any]) -> bool:
    return bool(data.get(c.CONF_METER_ENTITY))


def _has_sensors(data: Mapping[str, Any]) -> bool:
    return any(data.get(c.conf_level_entity(key)) for key in c.LEVEL_SENSOR_LABELS)


# Einstellungen, die nur zusammen mit einer anderen etwas bewirken.
RELEVANT: dict[str, Callable[[Mapping[str, Any]], bool]] = {
    c.CONF_LITERS_PER_PULSE: lambda d: d.get(c.CONF_METER_TYPE) == c.MeterType.PULSE,
    c.CONF_METER_SETTLE: _metered,
    c.CONF_STARTUP_TIME: _metered,
    c.CONF_SENSOR_TIMEOUT: _metered,
    c.CONF_FLOW_TOLERANCE: lambda d: any(
        d.get(key) is not None for key in (c.CONF_FLOW_MIN, c.CONF_FLOW_MAX)
    ),
    c.CONF_PLAUSIBILITY: _has_sensors,
    c.CONF_PLAUSIBILITY_TOLERANCE: _has_sensors,
    c.CONF_CORRECTION: _has_sensors,
    c.CONF_FULL_DELAY: lambda d: any(
        d.get(c.conf_level_entity(key)) for key in ("oben", "voll")
    ),
    **{
        c.conf_level_point(key): (
            lambda d, name=key: bool(d.get(c.conf_level_entity(name)))
        )
        for key in c.LEVEL_SENSOR_LABELS
    },
}


@dataclass(frozen=True, slots=True)
class Field:
    """Ein Feld eines Formulars."""

    key: str
    section: str | None
    selector: Any
    default: Any
    optional: bool

    @property
    def platform(self) -> Platform | None:
        """Passende Art von Entität, None für Felder, die nur angezeigt werden."""
        if self.key in FORM_ONLY:
            return None
        if self.key == c.CONF_START_TIMES:
            return Platform.TEXT
        kinds = {
            sel.NumberSelector: Platform.NUMBER,
            sel.BooleanSelector: Platform.SWITCH,
            sel.TimeSelector: Platform.TIME,
        }
        if isinstance(self.selector, sel.SelectSelector):
            return None if self.selector.config.get("multiple") else Platform.SELECT
        return kinds.get(type(self.selector))


def form_fields(schema: vol.Schema, name: str | None = None) -> Iterator[Field]:
    """Alle Felder eines Formulars, auch aus den aufklappbaren Bereichen."""
    for marker, value in schema.schema.items():
        key = str(marker.schema)
        if isinstance(value, section):
            yield from form_fields(value.schema, key)
            continue
        default = marker.default() if marker.default is not vol.UNDEFINED else None
        yield Field(key, name, value, default, isinstance(marker, vol.Optional))


@dataclass(frozen=True, slots=True)
class Form:
    """Ein Bereich des Zahnrad-Menüs."""

    step: str
    # Gerät, zu dem die Entitäten gehören.
    scope: str
    path: tuple[str, ...]
    schema: vol.Schema

    @property
    def kind(self) -> str:
        """Abschnitt der Optionen."""
        return self.path[0]

    def own_entity(self, key: str) -> str | None:
        """Plattform einer schon vorhandenen Entität für dieses Feld."""
        if self.scope == CENTRAL and key in OWN_CENTRAL:
            return OWN_CENTRAL[key]
        return OWN_ENTITIES.get(key)


def forms(hass: HomeAssistant, options: Mapping[str, Any]) -> list[Form]:
    """Alle Bereiche, die zu dieser Anlage gehören."""
    tanks = used_tanks(options)
    result = [
        Form("allgemein", CENTRAL, (c.SECTION_GENERAL,), general_schema(options)),
        Form("wetter", CENTRAL, (c.SECTION_WEATHER,), weather_schema()),
        Form("wasserautomatik", CENTRAL, (c.SECTION_ADJUST,), adjust_schema()),
        Form("regen", CENTRAL, (c.SECTION_RAIN,), rain_schema(tanks)),
        Form("zaehler", CENTRAL, (c.SECTION_REFRESH,), refresh_schema()),
        Form(
            "benachrichtigungen",
            CENTRAL,
            (c.SECTION_NOTIFICATIONS,),
            notification_schema(hass),
        ),
    ]
    for tank_id in tanks:
        extra = tank_id == c.EXTRA_TANK
        schema = extra_tank_schema(False) if extra else tank_schema(tank_id)
        result.append(Form(tank_id, tank_id, (c.SECTION_TANKS, tank_id), schema))
    for circuit_id in used_circuits(options):
        path = (c.SECTION_CIRCUITS, circuit_id)
        schema = circuit_schema(circuit_id, options)
        result.append(Form(circuit_id, circuit_id, path, schema))
    for transfer_id in c.TRANSFER_IDS:
        extra = transfer_id == c.EXTRA_TRANSFER
        if extra and c.EXTRA_TANK not in tanks:
            continue
        schema = (
            extra_transfer_schema(options)
            if extra
            else transfer_schema(transfer_id, options)
        )
        path = (c.SECTION_TRANSFERS, transfer_id)
        result.append(Form(transfer_id, transfer_id, path, schema))
    return result


def section_data(options: Mapping[str, Any], path: tuple[str, ...]) -> Mapping[str, Any]:
    """Gespeicherte Werte eines Bereichs."""
    data: Any = options
    for key in path:
        data = data.get(key, {})
    return data


def is_relevant(field: Field, data: Mapping[str, Any]) -> bool:
    """Ob das Feld eingerichtet ist und bei dieser Anlage etwas bewirkt."""
    if field.optional and field.default is None and data.get(field.key) is None:
        return False
    check = RELEVANT.get(field.key)
    return check is None or check(data)


def _check(hass: HomeAssistant, form: Form, options: Mapping[str, Any]) -> dict[str, str]:
    """Dieselbe Prüfung wie im Formular."""
    data = section_data(options, form.path)
    if form.kind == c.SECTION_CIRCUITS:
        return validate_circuit(hass, form.step, data)
    if form.kind == c.SECTION_TANKS:
        return validate_tank(form.step, data)
    if form.kind == c.SECTION_TRANSFERS:
        return validate_transfer(hass, form.step, data)
    return {}


@dataclass(frozen=True, slots=True)
class Setting:
    """Eine Einstellung mit Entität."""

    form: Form
    field: Field

    @property
    def entity_key(self) -> str:
        """Schlüssel der Entität innerhalb ihres Geräts."""
        return entity_key(self.form.kind, self.field.key)

    def value(self, manager: IrrigationManager) -> Any:
        """Gespeicherter Wert oder die Vorgabe des Formulars."""
        value = section_data(manager.entry.options, self.form.path).get(self.field.key)
        return self.field.default if value is None else value

    def save(self, manager: IrrigationManager, value: Any) -> None:
        """Wert übernehmen. Neue Widersprüche werden wie im Formular abgelehnt."""
        options = deepcopy(dict(manager.entry.options))
        before = _check(manager.hass, self.form, options)
        target: Any = options
        for key in self.form.path:
            target = target.setdefault(key, {})
        target[self.field.key] = value
        after = _check(manager.hass, self.form, options)
        if after and after != before:
            raise ServiceValidationError(
                translation_domain=c.DOMAIN, translation_key=next(iter(after.values()))
            )
        manager.async_set_option((*self.form.path, self.field.key), value)


def entity_key(kind: str, key: str) -> str:
    """Schlüssel der Entität zu einem Formularfeld."""
    return ENTITY_KEYS.get((kind, key), key)


def settings(manager: IrrigationManager, platform: Platform) -> list[Setting]:
    """Einstellungen einer Plattform, für die es noch keine eigene Entität gibt."""
    options = manager.entry.options
    usable = {item.key for item in manager.usable_transfers}
    found = []
    for form in forms(manager.hass, options):
        if form.kind == c.SECTION_RAIN:
            # Schalter und Dachfläche gehören zum jeweiligen Fass.
            continue
        if form.kind == c.SECTION_TRANSFERS and form.step not in usable:
            continue
        data = section_data(options, form.path)
        found += [
            Setting(form, field)
            for field in form_fields(form.schema)
            if field.platform is platform
            and form.own_entity(field.key) is None
            and is_relevant(field, data)
        ]
    return found


def _row(
    label: str, name: str, entity: str | None = None, value: str | None = None
) -> dict[str, str | None]:
    return {"bezeichnung": label, "name": name, "entitaet": entity, "wert": value}


class SettingsSummary:
    """Texte für die Einstellungsseite: Kurzinfo je Bereich und gewählte Geräte."""

    def __init__(self, hass: HomeAssistant, manager: IrrigationManager) -> None:
        """Übersicht anlegen."""
        self._hass = hass
        self._manager = manager
        self._texts: dict[str, str] = {}
        # Gemerkte Gerätelisten. Laufende Vorgänge aktualisieren jede Sekunde, dafür
        # sollen nicht jedes Mal alle Formulare neu entstehen.
        self._devices: dict[str, list[dict[str, str | None]]] = {}
        self._source: Any = None
        self._expires = 0.0

    async def async_load(self) -> None:
        """Beschriftungen der Formulare laden."""
        prefix = f"component.{c.DOMAIN}."
        for category in ("options", "selector"):
            texts = await async_get_translations(self._hass, "de", category, {c.DOMAIN})
            self._texts |= {key.removeprefix(prefix): text for key, text in texts.items()}

    def brief(self, step: str) -> str:
        """Kurzinfo für die Kachel eines Bereichs."""
        manager = self._manager
        config = manager.config
        if step in config.tanks:
            text = f"{number(config.tanks[step].capacity)} Liter"
            if step in manager.rain_tanks and config.rain.enabled[step]:
                text += f" · Dachfläche {number(config.rain.area[step])} m²"
            return text
        if step in config.circuits:
            circuit = config.circuits[step]
            times = ", ".join(f"{item:%H:%M}" for item in circuit.start_times)
            return " · ".join(filter(None, (duration(circuit.duration * 60), times)))
        if step in config.transfers:
            return f"Längstens {duration(config.transfers[step].duration * 60)}"
        return {
            "allgemein": self._general,
            "wetter": self._weather,
            "wasserautomatik": self._adjust,
            "regen": self._rain,
            "zaehler": self._refresh,
            "benachrichtigungen": self._notifications,
        }[step]()

    def _general(self) -> str:
        config = self._manager.config.general
        return f"Warteschlange {'an' if config.queue else 'aus'}"

    def _weather(self) -> str:
        weather = self._manager.config.weather
        checks = (
            (weather.temperature, "Temperatur"),
            (weather.rain_today, "Regen heute"),
            (weather.rain_tomorrow, "Regen morgen"),
            (weather.rain_past, "Regen 24 h"),
        )
        active = [name for check, name in checks if check.enabled]
        return ", ".join(active) or "Keine Prüfung aktiv"

    def _adjust(self) -> str:
        adjust = self._manager.config.adjust
        factors = ((adjust.temperature, "Temperatur"), (adjust.sun, "Sonnenstunden"))
        return ", ".join(name for item, name in factors if item.enabled) or "Aus"

    def _rain(self) -> str:
        config = self._manager.config
        if not config.rain.gauge:
            return "Kein Regenmesser ausgewählt"
        active = [
            f"{tank.name} {number(config.rain.area[tank_id])} m²"
            for tank_id, tank in config.tanks.items()
            if config.rain.enabled[tank_id]
        ]
        return ", ".join(active) or "Aus"

    def _refresh(self) -> str:
        refresh = self._manager.config.refresh
        return f"Täglich um {refresh.time:%H:%M} Uhr" if refresh.enabled else "Aus"

    def _notifications(self) -> str:
        config = self._manager.config.notifications
        ways = (
            (config.enabled and config.targets, "Push"),
            (config.announce_targets and config.announce_events, "Durchsage"),
            (config.local_events, "In Home Assistant"),
        )
        return ", ".join(name for active, name in ways if active) or "Aus"

    def devices(self, step: str) -> list[dict[str, str | None]]:
        """Alles, was sich nur im Zahnrad-Menü ändern lässt.

        Zeilen mit Entität ergänzt das Dashboard selbst um den aktuellen Wert.
        """
        options = self._manager.entry.options
        now = time.monotonic()
        if self._source is not options or now >= self._expires:
            self._devices = {
                form.step: self._list(form, options)
                for form in forms(self._hass, options)
            }
            # Namen von Geräten können sich auch ohne neue Einstellungen ändern.
            self._source, self._expires = options, now + 60
        rows = self._devices.get(step, [])
        return self._adjust_rows(rows) if step == "wasserautomatik" else rows

    def _adjust_rows(
        self, rows: list[dict[str, str | None]]
    ) -> list[dict[str, str | None]]:
        """Dazu die Temperatur aus „Wetter“ und die heute gültigen Sonnenstunden."""
        config = self._manager.config.adjust
        result = list(rows)
        label = "Höchsttemperatur heute"
        if entity := config.temperature.entity:
            row = _row(label, self._entity_name(entity), entity)
        else:
            row = _row(label, "Im Bereich „Wetter“ auswählen", value="–")
        result.insert(0, row)
        if config.sun.entity:
            at = f"{config.sun_time:%H:%M} Uhr"
            hours = self._manager.sun.hours()
            value = "–" if hours is None else f"{number(hours)} h"
            if not self._manager.sun.fixed:
                text = f"Aktueller Wert, ab {at} fest"
            elif hours is None:
                text = f"Kein Wert um {at}, heute keine Anpassung"
            else:
                text = f"Stand {at}, gilt bis Mitternacht"
            result.append(_row("Verwendete Sonnenstunden", text, value=value))
        return result

    def _list(
        self, form: Form, options: Mapping[str, Any]
    ) -> list[dict[str, str | None]]:
        data = section_data(options, form.path)
        rows = []
        for field in form_fields(form.schema):
            if field.platform is not None or field.key in SILENT:
                continue
            value = data.get(field.key)
            if value in (None, "", [], False, c.MeterType.NONE):
                continue
            where = f"sections.{field.section}." if field.section else ""
            label = self._texts.get(
                f"options.step.{form.step}.{where}data.{field.key}", field.key
            ).removesuffix(" (optional)")
            values = value if isinstance(value, list) else [value]
            items = [str(item) for item in values]
            if isinstance(field.selector, sel.EntitySelector):
                rows += [_row(label, self._entity_name(item), item) for item in items]
            elif value is True:
                rows.append(_row(label, "Ja"))
            else:
                names = ", ".join(self._name(field, item) for item in items)
                rows.append(_row(label, names))
        return rows

    def _entity_name(self, entity_id: str) -> str:
        state = self._hass.states.get(entity_id)
        return state.name if state else entity_id

    def _name(self, field: Field, item: str) -> str:
        if isinstance(field.selector, sel.SelectSelector):
            config = field.selector.config
            if key := config.get("translation_key"):
                return self._texts.get(f"selector.{key}.options.{item}", item)
            labels = {
                option["value"]: option["label"]
                for option in config["options"]
                if isinstance(option, dict)
            }
            return labels.get(item, item)
        return item
