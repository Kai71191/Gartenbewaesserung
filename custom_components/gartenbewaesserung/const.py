"""Konstanten der Integration Gartenbewässerung."""

from __future__ import annotations

from enum import StrEnum
import logging
from typing import Final

from homeassistant.const import Platform

LOGGER: Final = logging.getLogger(__package__)

DOMAIN: Final = "gartenbewaesserung"
DEFAULT_NAME: Final = "Gartenbewässerung"
MANUFACTURER: Final = "Gartenbewässerung"

PLATFORMS: Final = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.IMAGE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
    Platform.TIME,
]

# --- Aufbau der Anlage ---
# Weitere Kreise oder Fässer: hier ergänzen, Flow-Schritt und Übersetzung
# anlegen. Ablaufsteuerung und Entitäten arbeiten nur mit diesen Listen.
CIRCUIT_IDS: Final = ("kreis_1", "kreis_2", "kreis_3")
TANK_IDS: Final = ("fass_1", "fass_2", "fass_3")
TRANSFER_IDS: Final = ("umpumpen_1", "umpumpen_2", "umpumpen_3")
# Das dritte Fass gibt es nur auf Wunsch. Es hat keine Sensoren und eine eigene Pumpe,
# die nur in eine Richtung fördert.
EXTRA_TANK: Final = "fass_3"
EXTRA_TRANSFER: Final = "umpumpen_3"
MAX_TRANSFER_MINUTES: Final = 240
# Von, nach und längste Dauer in Minuten.
TRANSFER_DEFAULTS: Final = {
    "umpumpen_1": ("fass_2", "fass_1", 10),
    "umpumpen_2": ("fass_1", "fass_2", 60),
    "umpumpen_3": ("fass_3", "fass_1", 60),
}

# Füllstandssensoren je Fass, von oben nach unten sortiert.
TANK_LEVEL_SENSORS: Final[dict[str, tuple[str, ...]]] = {
    "fass_1": ("oben", "mitte", "unten"),
    "fass_2": ("voll",),
    "fass_3": (),
}
LEVEL_SENSOR_LABELS: Final = {
    "oben": "Oberer Füllstandssensor",
    "mitte": "Mittlerer Füllstandssensor",
    "unten": "Unterer Füllstandssensor",
    "voll": "Vollsensor",
}

WEEKDAYS: Final = ("mo", "di", "mi", "do", "fr", "sa", "so")
WEEKDAY_NAMES: Final = (
    "Montag",
    "Dienstag",
    "Mittwoch",
    "Donnerstag",
    "Freitag",
    "Samstag",
    "Sonntag",
)

# --- Abschnitte der Optionen ---
SECTION_GENERAL: Final = "allgemein"
SECTION_WEATHER: Final = "wetter"
SECTION_TANKS: Final = "faesser"
SECTION_CIRCUITS: Final = "kreise"
SECTION_TRANSFERS: Final = "umpumpen"
SECTION_REFRESH: Final = "zaehler"
SECTION_ADJUST: Final = "wasserautomatik"
SECTION_RAIN: Final = "regen"
SECTION_NOTIFICATIONS: Final = "benachrichtigungen"

# --- Allgemein ---
CONF_NAME: Final = "name"
CONF_ENABLED: Final = "freigabe"
CONF_PARALLEL: Final = "parallelbetrieb"
CONF_QUEUE: Final = "warteschlange"
CONF_QUEUE_MAX_WAIT: Final = "max_wartezeit"
CONF_WEEKDAYS: Final = "wochentage"
CONF_ON_DELAY: Final = "einschaltverzoegerung"
CONF_OFF_DELAY: Final = "ausschaltverzoegerung"
CONF_CONFIRM_TIMEOUT: Final = "schaltbestaetigung"
CONF_EXTEND_MINUTES: Final = "verlaengerung"
CONF_DASHBOARD: Final = "dashboard"
CONF_USED_CIRCUITS: Final = "verwendete_kreise"

# Betriebszustände, die nur über Entitäten geschaltet werden, nicht im Formular.
SECTION_OPERATION: Final = "betrieb"
CONF_TAP_WATER: Final = "leitungswasser"

# Gespeichert wird nur der Dateiname, das andere Feld gibt es nur im Formular.
CONF_PICTURE: Final = "bild"
CONF_PICTURE_UPLOAD: Final = "bild_hochladen"

# Adresse des eigenen Dashboards. Home Assistant verlangt einen Bindestrich.
DASHBOARD_URL: Final = "garten-bewaesserung"

# --- Wetter ---
CONF_TEMP_CHECK: Final = "temperatur_pruefen"
CONF_TEMP_ENTITY: Final = "temperatur_entitaet"
CONF_TEMP_MIN: Final = "temperatur_min"
CONF_RAIN_TODAY_CHECK: Final = "regen_heute_pruefen"
CONF_RAIN_TODAY_ENTITY: Final = "regen_heute_entitaet"
CONF_RAIN_TODAY_MAX: Final = "regen_heute_max"
CONF_RAIN_TOMORROW_CHECK: Final = "regen_morgen_pruefen"
CONF_RAIN_TOMORROW_ENTITY: Final = "regen_morgen_entitaet"
CONF_RAIN_TOMORROW_MAX: Final = "regen_morgen_max"
CONF_RAIN_PAST_CHECK: Final = "regen_24h_pruefen"
CONF_RAIN_PAST_ENTITY: Final = "regen_24h_entitaet"
CONF_RAIN_PAST_MAX: Final = "regen_24h_max"

# --- Wasserautomatik ---
CONF_TEMP_ADJUST: Final = "temperatur_anpassen"
CONF_TEMP_NORMAL: Final = "temperatur_normal"
CONF_TEMP_STEP: Final = "temperatur_schritt"
CONF_SUN_ADJUST: Final = "sonne_anpassen"
CONF_SUN_ENTITY: Final = "sonne_entitaet"
CONF_SUN_TIME: Final = "sonne_uhrzeit"
CONF_SUN_NORMAL: Final = "sonne_normal"
CONF_SUN_STEP: Final = "sonne_schritt"

# --- Regen in die Fässer rechnen ---
CONF_RAIN_GAUGE: Final = "regenmesser"


def conf_rain_active(tank_id: str) -> str:
    """Ob Regen in dieses Fass läuft."""
    return f"{tank_id}_regen"


def conf_roof_area(tank_id: str) -> str:
    """Dachfläche, die in dieses Fass entwässert."""
    return f"{tank_id}_dachflaeche"


# --- Fässer ---
CONF_CAPACITY: Final = "kapazitaet"
CONF_TANK_USED: Final = "verwendet"
CONF_CONTENT_ENTITY: Final = "inhalt_entitaet"
CONF_WARN_LEVEL: Final = "warnschwelle"
CONF_PLAUSIBILITY: Final = "plausibilitaet"
CONF_PLAUSIBILITY_TOLERANCE: Final = "plausibilitaet_toleranz"
CONF_CORRECTION: Final = "korrektur"
CONF_START_LEVEL: Final = "startinhalt"
# Nur nach dem Update von Version 1.1: Helfer, dessen Wert einmal übernommen wird.
CONF_START_ENTITY: Final = "startwert_aus"
CONF_FULL_DELAY: Final = "voll_verzoegerung"
CONF_FULL_SWITCH_OFF: Final = "voll_ausschalten"


def conf_level_entity(key: str) -> str:
    """Optionsname der Entität eines Füllstandssensors."""
    return f"sensor_{key}"


def conf_level_point(key: str) -> str:
    """Optionsname des Schaltpunkts eines Füllstandssensors."""
    return f"sensor_{key}_liter"


def conf_level_invert(key: str) -> str:
    """Optionsname der Invertierung eines Füllstandssensors."""
    return f"sensor_{key}_invertiert"


# --- Umpumpen ---
CONF_FROM: Final = "von"
CONF_TO: Final = "nach"
CONF_AUTO_START: Final = "autostart"

# --- Tageszähler nachts auffrischen ---
CONF_REFRESH_ENABLED: Final = "auffrischen"
CONF_REFRESH_TIME: Final = "uhrzeit"
CONF_REFRESH_VALVES: Final = "ventile"
CONF_REFRESH_SECONDS: Final = "oeffnungszeit"

# --- Bewässerungskreise ---
CONF_MODE: Final = "betriebsart"
CONF_PUMP: Final = "pumpe"
CONF_VALVES: Final = ("ventil_1", "ventil_2", "ventil_3")
CONF_PRIORITY: Final = "prioritaet"
CONF_TANK: Final = "entnahme"
TANK_NONE: Final = "keins"
CONF_START_TIMES: Final = "startzeiten"
CONF_PUMP_RATE: Final = "foerdermenge"
CONF_DURATION: Final = "dauer"
CONF_MIN_DURATION: Final = "mindestdauer"
CONF_SOAK: Final = "etappen"
CONF_SOAK_PAUSE: Final = "etappen_pause"
CONF_METER_TYPE: Final = "messverfahren"
CONF_METER_ENTITY: Final = "verbrauchssensor"
CONF_LITERS_PER_PULSE: Final = "liter_pro_impuls"
CONF_METER_SETTLE: Final = "zaehler_nachlauf"
CONF_WEATHER_OVERRIDE: Final = "eigene_grenzwerte"
CONF_TOMORROW_MODE: Final = "regen_morgen_modus"
CONF_MAX_RUNTIME: Final = "max_laufzeit"
CONF_MAX_VOLUME: Final = "max_menge"
CONF_FLOW_MIN: Final = "durchfluss_min"
CONF_FLOW_MAX: Final = "durchfluss_max"
CONF_NO_FLOW_TIMEOUT: Final = "kein_durchfluss_zeit"
CONF_STARTUP_TIME: Final = "anlaufzeit"
CONF_FLOW_TOLERANCE: Final = "durchfluss_toleranz"
CONF_SENSOR_TIMEOUT: Final = "sensorausfall_zeit"
CONF_FAULT_AUTO_RESET: Final = "stoerung_autoreset"

# --- Benachrichtigungen ---
CONF_NOTIFY_ENABLED: Final = "aktiv"
CONF_NOTIFY_TARGETS: Final = "ziele"
CONF_NOTIFY_EVENTS: Final = "ereignisse"
CONF_ANNOUNCE_TARGETS: Final = "durchsage_ziele"
CONF_ANNOUNCE_EVENTS: Final = "durchsage_ereignisse"
CONF_ANNOUNCE_FROM: Final = "durchsage_von"
CONF_ANNOUNCE_TO: Final = "durchsage_bis"
CONF_LOCAL_EVENTS: Final = "ha_ereignisse"


class Mode(StrEnum):
    """Betriebsart eines Kreises."""

    OFF = "aus"
    AUTO = "automatik"
    MANUAL = "manuell"


class Trigger(StrEnum):
    """Auslöser einer Startanforderung."""

    AUTO = "automatik"
    MANUAL = "manuell"


class TomorrowMode(StrEnum):
    """Umgang eines Kreises mit der Regenprognose für morgen."""

    GLOBAL = "global"
    ON = "an"
    OFF = "aus"


class MeterType(StrEnum):
    """Messverfahren für den Wasserverbrauch."""

    NONE = "keine"
    COUNTER = "zaehler"
    DAILY = "tageszaehler"
    FLOW = "durchfluss"
    PULSE = "impulse"
    # Ohne Sensor: Laufzeit mal Fördermenge der Pumpe. Nicht im Formular wählbar.
    ESTIMATE = "schaetzung"


class Correction(StrEnum):
    """Wie die Füllstandssensoren den berechneten Inhalt korrigieren."""

    OFF = "aus"
    MIN = "mindest"
    BOTH = "beide"


class CircuitState(StrEnum):
    """Zustände der Ablaufsteuerung."""

    OFF = "aus"
    WAITING = "wartend"
    LOCKED = "gesperrt"
    CHECKING = "freigabepruefung"
    OPENING_VALVES = "ventile_oeffnen"
    STARTING_PUMP = "pumpe_starten"
    RUNNING = "bewaesserung_laeuft"
    SOAKING = "sickerpause"
    STOPPING_PUMP = "pumpe_stoppen"
    CLOSING_VALVES = "ventile_schliessen"
    READING_METER = "zaehlerstand_abwarten"
    COMPLETED = "abgeschlossen"
    ABORTED = "abgebrochen"
    FAULT = "stoerung"


class RunResult(StrEnum):
    """Ergebnis eines Bewässerungsvorgangs."""

    COMPLETED = "abgeschlossen"
    ABORTED = "abgebrochen"
    FAULT = "stoerung"


class StopReason(StrEnum):
    """Grund für das Ende eines Vorgangs."""

    COMPLETED = "completed"
    USER = "user"
    STOP_ALL = "stop_all"
    MODE_CHANGE = "mode_change"
    GLOBAL_OFF = "global_off"
    PUMP_EXTERNAL_OFF = "pump_external_off"
    TARGET_FULL = "target_full"
    TARGET_UNKNOWN = "target_unknown"
    IRRIGATION = "irrigation"
    WATER_SOURCE = "water_source"
    UNLOAD = "unload"
    SHUTDOWN = "shutdown"
    INTERRUPTED = "interrupted"
    FAULT = "fault"


STOP_REASON_TEXTS: Final = {
    StopReason.COMPLETED: "Planmäßig beendet",
    StopReason.USER: "Manuell gestoppt",
    StopReason.STOP_ALL: "Zentraler Stopp",
    StopReason.MODE_CHANGE: "Betriebsart gewechselt",
    StopReason.GLOBAL_OFF: "Globale Bewässerungsfreigabe entzogen",
    StopReason.PUMP_EXTERNAL_OFF: "Pumpe wurde außerhalb der Integration ausgeschaltet",
    StopReason.TARGET_FULL: "Zielfass ist voll",
    StopReason.TARGET_UNKNOWN: "Vollmeldung des Zielfasses nicht verfügbar",
    StopReason.IRRIGATION: "Bewässerung hat Vorrang",
    StopReason.WATER_SOURCE: "Zwischen Fass und Leitungswasser umgeschaltet",
    StopReason.UNLOAD: "Integration neu geladen oder deaktiviert",
    StopReason.SHUTDOWN: "Home Assistant wurde beendet",
    StopReason.INTERRUPTED: "Unterbrochen durch Neustart oder Ausfall",
    StopReason.FAULT: "Störung",
}


class FaultCode(StrEnum):
    """Gespeicherte Störungen eines Kreises."""

    NO_FLOW = "no_flow"
    FLOW_HIGH = "flow_high"
    FLOW_LOW = "flow_low"
    MAX_VOLUME = "max_volume"
    MAX_RUNTIME = "max_runtime"
    DEVICE_UNREACHABLE = "device_unreachable"
    SWITCH_ON_FAILED = "switch_on_failed"
    SWITCH_OFF_FAILED = "switch_off_failed"
    VALVE_CLOSED = "valve_closed"
    METER_UNAVAILABLE = "meter_unavailable"
    INTERNAL = "internal"


FAULT_TEXTS: Final = {
    FaultCode.NO_FLOW: "Pumpe läuft, aber kein Durchfluss",
    FaultCode.FLOW_HIGH: "Durchfluss ungewöhnlich hoch",
    FaultCode.FLOW_LOW: "Durchfluss ungewöhnlich niedrig",
    FaultCode.MAX_VOLUME: "Maximale Wassermenge überschritten",
    FaultCode.MAX_RUNTIME: "Maximale Laufzeit überschritten",
    FaultCode.DEVICE_UNREACHABLE: "Pumpe oder Ventil nicht erreichbar",
    FaultCode.SWITCH_ON_FAILED: "Einschalten wurde nicht bestätigt",
    FaultCode.SWITCH_OFF_FAILED: "Ausschalten wurde nicht bestätigt",
    FaultCode.VALVE_CLOSED: "Ventil hat während der Bewässerung geschlossen",
    FaultCode.METER_UNAVAILABLE: "Verbrauchssensor nicht verfügbar",
    FaultCode.INTERNAL: "Interner Fehler in der Ablaufsteuerung",
}


class CheckKey(StrEnum):
    """Freigabekriterien."""

    GLOBAL = "globale_freigabe"
    MODE = "betriebsart"
    WEEKDAY = "wochentag"
    TEMPERATURE = "temperatur"
    RAIN_TODAY = "niederschlag_heute"
    RAIN_TOMORROW = "niederschlag_morgen"
    RAIN_PAST = "niederschlag_24h"
    FAULT = "stoerung"
    DEVICES = "schaltgeraete"
    TRANSFER = "umpumpen"


CHECK_NAMES: Final = {
    CheckKey.GLOBAL: "Globale Freigabe",
    CheckKey.MODE: "Betriebsart",
    CheckKey.WEEKDAY: "Wochentag",
    CheckKey.TEMPERATURE: "Temperatur",
    CheckKey.RAIN_TODAY: "Niederschlag heute",
    CheckKey.RAIN_TOMORROW: "Niederschlag morgen",
    CheckKey.RAIN_PAST: "Niederschlag letzte 24 h",
    CheckKey.FAULT: "Keine Störung",
    CheckKey.DEVICES: "Pumpe und Ventile bereit",
    CheckKey.TRANSFER: "Umpumpen möglich",
}

# Nur diese Kriterien darf ein manueller Start übergehen.
MANUAL_BYPASS: Final = frozenset(
    {
        CheckKey.WEEKDAY,
        CheckKey.TEMPERATURE,
        CheckKey.RAIN_TODAY,
        CheckKey.RAIN_TOMORROW,
        CheckKey.RAIN_PAST,
    }
)
WEATHER_CHECKS: Final = frozenset(
    {
        CheckKey.TEMPERATURE,
        CheckKey.RAIN_TODAY,
        CheckKey.RAIN_TOMORROW,
        CheckKey.RAIN_PAST,
    }
)


class CheckStatus(StrEnum):
    """Bewertung eines Kriteriums."""

    OK = "Erfüllt"
    BLOCKED = "Nicht erfüllt"
    IGNORED = "Nicht berücksichtigt"


class NotifyEvent(StrEnum):
    """Einzeln aktivierbare Benachrichtigungen."""

    STARTED = "gestartet"
    COMPLETED = "abgeschlossen"
    SKIPPED_WEATHER = "wetter"
    SKIPPED_WEEKDAY = "wochentag"
    SKIPPED_OTHER = "ausgelassen"
    # Der Wert stammt aus Version 1.0 und steht in gespeicherten Einstellungen.
    LOW_LEVEL = "wassermangel"
    TANK_FULL = "fass_voll"
    TRANSFER = "umpumpen"
    NO_FLOW = "kein_durchfluss"
    HIGH_CONSUMPTION = "hoher_verbrauch"
    SWITCH_ERROR = "schaltfehler"
    ABORTED = "abgebrochen"
    IMPLAUSIBLE = "unplausibel"


# --- Interne Zeiten in Sekunden ---
TICK_INTERVAL: Final = 1.0
# Jede Änderung einer Entität ist eine Zeile in der Datenbank. Restzeiten und Mengen
# laufen deshalb in Schritten, bei langen Vorgängen in größeren.
LONG_RUN: Final = 600.0
UPDATE_INTERVAL: Final = 10.0
UPDATE_INTERVAL_AMOUNTS: Final = 30.0
UPDATE_INTERVAL_LONG: Final = 60.0
CHECKPOINT_INTERVAL: Final = 300.0
RESULT_DISPLAY_TIME: Final = 60
MAX_RUNTIME_GRACE: Final = 5.0
OFF_ATTEMPTS: Final = 2
OFF_RETRY_INTERVAL: Final = 30
# In Etappen gießen: Länge einer Etappe und kürzester Rest, für den sich noch eine
# eigene Etappe lohnt. Ein kürzerer Rest hängt an der letzten.
STAGE_SECONDS: Final = 60.0
STAGE_MIN_REST: Final = 10.0
# Wartezeit auf Geräte, die nach einem Neustart erst später verfügbar werden.
STARTUP_GRACE: Final = 120.0
RELOAD_GRACE: Final = 15.0
# Startet der Termin später als dieses Fenster, gilt er als ausgefallen.
MISSED_START_GRACE: Final = 120.0
# So lange darf der Sensor für die Sonnenstunden zur eingestellten Uhrzeit fehlen.
SUN_GRACE: Final = 7200.0
# Fällt der Regenmesser kurz auf null und kehrt zum alten Wert zurück, war das eine
# Störung und kein neuer Tag.
RAIN_GLITCH_TIME: Final = 900.0
# Mehr Regen auf einmal ist ein Messfehler (mm).
RAIN_MAX_STEP: Final = 100.0
# Bleibt das Fass nach dem Umpumpen voll, folgt der nächste Versuch nach dieser Pause.
FULL_RETRY_PAUSE: Final = 300.0
# Danach ist eher der Sensor verklemmt, und die Pumpe liefe trocken.
FULL_RETRY_LIMIT: Final = 6
PLAUSIBILITY_DELAY: Final = 60.0
# Mittelungsfenster für den aus einem Zähler abgeleiteten Durchfluss.
COUNTER_FLOW_WINDOW: Final = 120.0
COUNTER_FLOW_MIN_SPAN: Final = 60.0
NO_FLOW_THRESHOLD: Final = 0.05
STORAGE_VERSION: Final = 1
CONFIG_VERSION: Final = 3
