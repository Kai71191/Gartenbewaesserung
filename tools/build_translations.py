"""Erzeugt translations/de.json und translations/en.json.

Einrichtung und Optionen zeigen dieselben Formulare, die drei Kreise und die Fässer
dieselben Felder. Custom Integrations können Texte nicht gemeinsam nutzen, deshalb
erzeugt dieses Skript die Kopien. Die Oberfläche soll immer deutsch sein, auch wenn
Home Assistant auf Englisch läuft. Darum hat en.json denselben Inhalt.

Aufruf in einer Umgebung mit Home Assistant: python tools/build_translations.py
"""

from __future__ import annotations

import json
from pathlib import Path

from anlage import all_forms

from custom_components.gartenbewaesserung.settings import (
    entity_key,
    form_fields,
)

TARGET = (
    Path(__file__).parent.parent
    / "custom_components"
    / "gartenbewaesserung"
    / "translations"
)


def fields(items: dict[str, tuple[str, str] | str]) -> dict[str, dict[str, str]]:
    """Beschriftungen und Hilfetexte trennen."""
    data: dict[str, str] = {}
    hints: dict[str, str] = {}
    for key, value in items.items():
        if isinstance(value, tuple):
            data[key], hints[key] = value
        else:
            data[key] = value
    return {"data": data, "data_description": hints} if hints else {"data": data}


GENERAL = {
    "title": "Allgemeine Einstellungen",
    "description": "Grundeinstellungen für alle Bewässerungskreise.",
    **fields(
        {
            "name": "Name",
            "verwendete_kreise": (
                "Verwendete Kreise",
                "Nur diese Kreise laufen und erscheinen im Dashboard. Angaben "
                "abgewählter Kreise bleiben gespeichert.",
            ),
            "freigabe": (
                "Globale Bewässerungsfreigabe",
                "Hauptschalter. Ohne Freigabe startet nichts, auch nicht von Hand.",
            ),
            "warteschlange": (
                "Warteschlange",
                "Überschneiden sich Startzeiten, laufen die Kreise nacheinander. "
                "Ohne Warteschlange fällt der spätere Start aus.",
            ),
            "max_wartezeit": (
                "Maximale Wartezeit",
                "Ältere Startanforderungen in der Warteschlange verfallen.",
            ),
            "parallelbetrieb": (
                "Gleichzeitiger Betrieb",
                "Nur für hydraulisch unabhängige Kreise. Kreise mit gemeinsamem "
                "Verbrauchssensor, gemeinsamer Pumpe oder gemeinsamem Ventil laufen "
                "trotzdem nacheinander.",
            ),
            "einschaltverzoegerung": (
                "Verzögerung beim Einschalten",
                "Zeit zwischen Öffnen der Ventile und Einschalten der Pumpe.",
            ),
            "ausschaltverzoegerung": (
                "Verzögerung beim Ausschalten",
                "Zeit zwischen Ausschalten der Pumpe und Schließen der Ventile.",
            ),
            "schaltbestaetigung": (
                "Zeitlimit für die Schaltbestätigung",
                "So lange darf ein Gerät brauchen, um den neuen Zustand zu melden. "
                "Danach gilt der Schaltbefehl als fehlgeschlagen.",
            ),
            "verlaengerung": (
                "Verlängerung",
                "Minuten pro Druck auf „Laufzeit verlängern“.",
            ),
            "dashboard": (
                "Dashboard in der Seitenleiste",
                "Legt ein fertiges Dashboard an und hält es bei Updates aktuell.",
            ),
        }
    ),
}

NUMERIC = "Sensor oder Zahlen-Helfer mit dem Wert als Zustand."
WEATHER = {
    "title": "Wetter",
    "description": (
        "Alle aktivierten Prüfungen müssen erfüllt sein. Fehlt der Wert einer "
        "aktivierten Prüfung, startet nichts automatisch."
    ),
    **fields(
        {
            "temperatur_pruefen": "Temperatur prüfen",
            "temperatur_entitaet": ("Prognostizierte Tageshöchsttemperatur", NUMERIC),
            "temperatur_min": (
                "Mindesttemperatur",
                "Bewässert wird nur, wenn die Prognose darüber liegt.",
            ),
            "regen_heute_pruefen": "Niederschlag heute prüfen",
            "regen_heute_entitaet": ("Niederschlagsprognose heute", NUMERIC),
            "regen_heute_max": (
                "Niederschlagsgrenze heute",
                "Bewässert wird nur, wenn die Prognose darunter liegt.",
            ),
            "regen_morgen_pruefen": "Niederschlag morgen prüfen",
            "regen_morgen_entitaet": ("Niederschlagsprognose morgen", NUMERIC),
            "regen_morgen_max": "Niederschlagsgrenze morgen",
            "regen_24h_pruefen": "Niederschlag der letzten 24 Stunden prüfen",
            "regen_24h_entitaet": (
                "Gemessener Niederschlag der letzten 24 Stunden",
                NUMERIC,
            ),
            "regen_24h_max": "Niederschlagsgrenze der letzten 24 Stunden",
        }
    ),
}

ADJUST = {
    "title": "Wasserautomatik",
    "description": (
        "Verlängert oder verkürzt die eingestellte Dauer bei geplanten Starts. Beide "
        "Änderungen werden zusammengezählt. Kürzer als die Mindestzeit und länger als "
        "die Sicherheitslaufzeit des Kreises wird es nie. Fehlt ein Messwert, ändert er "
        "nichts."
    ),
    **fields(
        {
            "temperatur_anpassen": (
                "An die Temperatur anpassen",
                "Nutzt die Höchsttemperatur aus dem Bereich „Wetter“.",
            ),
            "temperatur_normal": (
                "Temperatur für die normale Dauer",
                "Darüber gibt es mehr Wasser, darunter weniger.",
            ),
            "temperatur_schritt": (
                "Änderung je Grad",
                "Bei 20 °C und 5 % läuft es an einem Tag mit 30 °C um 50 % länger.",
            ),
            "sonne_anpassen": "An die Sonnenstunden anpassen",
            "sonne_entitaet": (
                "Sonnenstunden",
                "Vorhersage für heute. Der Wert darf im Laufe des Tages sinken.",
            ),
            "sonne_uhrzeit": (
                "Wert festhalten um",
                "Was der Sensor dann zeigt, gilt bis Mitternacht. Bei einem Start davor "
                "zählt der aktuelle Wert.",
            ),
            "sonne_normal": (
                "Sonnenstunden für die normale Dauer",
                "Bei mehr Sonne gibt es mehr Wasser, bei weniger Sonne weniger.",
            ),
            "sonne_schritt": "Änderung je Sonnenstunde",
        }
    ),
}


def _roof(tank_id: str) -> dict:
    """Zulauf eines Fasses."""
    return {
        "name": f"{{{tank_id}}}",
        **fields(
            {
                f"{tank_id}_regen": "Regen einrechnen",
                f"{tank_id}_dachflaeche": (
                    "Dachfläche",
                    "Nur der Teil, der in dieses Fass läuft, von oben gemessen. Kommt "
                    "weniger Wasser an als berechnet, trage eine kleinere Fläche ein.",
                ),
            }
        ),
    }


RAIN = {
    "title": "Tanks füllen durch Regen",
    "description": (
        "Erhöht den berechneten Füllstand, sobald der Regenmesser steigt. 1 mm auf 1 m² "
        "Dach ist 1 Liter. Was über die Kapazität geht, zählt als übergelaufen."
    ),
    **fields(
        {
            "regenmesser": (
                "Regenmesser",
                "Ein Sensor, der die mm des Tages zählt und einmal am Tag auf null "
                "springt. Wann das ist, spielt keine Rolle.",
            )
        }
    ),
    "sections": {key: _roof(key) for key in ("fass_1", "fass_2", "fass_3")},
}

LEVELS = {
    "oben": "Oberer Sensor",
    "mitte": "Mittlerer Sensor",
    "unten": "Unterer Sensor",
    "voll": "Vollsensor",
}


def tank(title: str, sensors: tuple[str, ...]) -> dict:
    """Formular eines Fasses."""
    items: dict[str, tuple[str, str] | str] = {}
    for key in sensors:
        label = LEVELS[key]
        items[f"sensor_{key}"] = label
        items[f"sensor_{key}_liter"] = f"{label}: Schaltpunkt"
        items[f"sensor_{key}_invertiert"] = (
            f"{label}: Meldung umkehren",
            "Aktivieren, wenn der Sensor „an“ meldet, sobald kein Wasser ansteht.",
        )
    return {
        "title": title,
        "description": (
            "Die Fässer dienen nur der Anzeige. Sie sperren und stoppen keine "
            "Bewässerung."
        ),
        **fields(
            {
                "name": "Name",
                "kapazitaet": "Kapazität",
                "startinhalt": (
                    "Aktueller Inhalt",
                    "Startwert in Litern. Danach rechnet die Integration selbst weiter.",
                ),
                "inhalt_entitaet": (
                    "Füllstandsmesser (optional)",
                    "Nur für einen Sensor, der den Inhalt wirklich misst, in Litern, m³ "
                    "oder Prozent. Leer lassen, damit die Integration selbst rechnet.",
                ),
                "warnschwelle": (
                    "Füllstandswarnung",
                    "Darunter meldet die Integration „Füllstand niedrig“.",
                ),
            }
        ),
        "sections": {
            "voll": {
                "name": "Wenn das Fass voll ist",
                "description": (
                    "Voll ist das Fass, wenn der oberste Füllstandssensor Wasser meldet."
                ),
                **fields(
                    {
                        "voll_verzoegerung": (
                            "Wartezeit",
                            "So lange muss der Sensor Wasser melden.",
                        ),
                        "voll_ausschalten": (
                            "Zusätzlich ausschalten",
                            "Pumpen und Ventile, die dieses Fass füllen. Sie werden in "
                            "dieser Reihenfolge ausgeschaltet. Was eine laufende "
                            "Bewässerung gerade braucht, bleibt an.",
                        ),
                    }
                ),
            },
            "sensoren": {
                "name": "Füllstandssensoren (optional)",
                "description": (
                    "Schaltpunkt ist die Wassermenge, ab der der Sensor Wasser meldet."
                ),
                **fields(items),
            },
            "pruefung": {
                "name": "Plausibilitätsprüfung und Korrektur",
                **fields(
                    {
                        "plausibilitaet": (
                            "Plausibilität prüfen",
                            "Meldet Widersprüche der Sensoren untereinander und zum "
                            "gemessenen Inhalt.",
                        ),
                        "plausibilitaet_toleranz": (
                            "Toleranz",
                            "Erlaubte Abweichung zwischen Inhalt und Schaltpunkt.",
                        ),
                        "korrektur": (
                            "Korrektur durch die Füllstandssensoren",
                            "Mindestens: Meldet ein Sensor Wasser, ist der Inhalt nie "
                            "kleiner als sein Schaltpunkt. Mindestens und höchstens: "
                            "Meldet er kein Wasser, ist der Inhalt auch nie größer.",
                        ),
                    }
                ),
            },
        },
    }


METERING = {
    "name": "Verbrauchsmessung",
    "description": (
        "Zählt dein Sensor nur die Menge des Tages und beginnt um Mitternacht wieder "
        "bei null, wähle „Tageszähler“. Die Liter pro Vorgang rechnet die Integration "
        "daraus selbst."
    ),
    **fields(
        {
            "messverfahren": "Messverfahren",
            "verbrauchssensor": "Verbrauchssensor",
            "liter_pro_impuls": ("Liter pro Impuls", "Nur für Impulszähler."),
            "zaehler_nachlauf": (
                "Nachlauf der Messung",
                "Wartezeit nach dem Schließen der Ventile, bis der letzte Zählerstand "
                "übernommen wird. Bei Zählern, die spät melden, etwa 30 Sekunden.",
            ),
        }
    ),
}


SUPERVISION: dict[str, tuple[str, str] | str] = {
    "kein_durchfluss_zeit": (
        "Störung ohne Durchfluss nach",
        "Muss länger sein als der Abstand zwischen zwei Meldungen des Zählers.",
    ),
    "anlaufzeit": (
        "Anlaufzeit",
        "So lange wird der Durchfluss nach dem Pumpenstart nicht geprüft.",
    ),
    "sensorausfall_zeit": (
        "Toleranzzeit bei Ausfall",
        "So lange dürfen Pumpe, Ventile oder Sensoren während des Betriebs nicht "
        "erreichbar sein.",
    ),
    "stoerung_autoreset": (
        "Störung automatisch zurücksetzen nach",
        "Leer lassen, damit Störungen bis zur Quittierung bestehen bleiben.",
    ),
}


def circuit(number: int) -> dict:
    """Formular eines Kreises."""
    return {
        "title": f"Bewässerungskreis {number}",
        "description": (
            "Nicht benötigte Ventile bleiben leer. Wird der Kreis nicht gebraucht, "
            "Betriebsart „Aus“ wählen."
        ),
        **fields(
            {
                "name": "Name",
                "bild_hochladen": (
                    "Bild für das Dashboard",
                    "Erscheint als schmaler Banner über dem Kreis. Nach der Auswahl "
                    "legst du Ausschnitt und Zoom fest. Geht mit JPG, PNG und GIF.",
                ),
                "betriebsart": (
                    "Betriebsart",
                    "Automatik: Zeitplan und Start von Hand. Manuell: nur Start von "
                    "Hand. Aus: kein Start.",
                ),
                "pumpe": "Pumpe",
                "ventil_1": "Ventil 1",
                "ventil_2": "Ventil 2",
                "ventil_3": "Ventil 3",
                "entnahme": (
                    "Wasser stammt aus",
                    "Nur für die Füllstandsanzeige: Der Verbrauch wird von diesem Fass "
                    "abgezogen. Die Bewässerung hängt nicht davon ab.",
                ),
            }
        ),
        "sections": {
            "zeitplan": {
                "name": "Zeitplan",
                **fields(
                    {
                        "dauer": "Bewässerungsdauer",
                        "mindestdauer": (
                            "Mindestzeit",
                            "Kürzer wird die Wasserautomatik nie. Ist die "
                            "Bewässerungsdauer selbst kürzer, gilt sie.",
                        ),
                        "etappen": (
                            "In Etappen gießen",
                            "Nach jeder Minute steht die Pumpe, damit das Wasser "
                            "einsickert. Die Ventile bleiben offen, die Pausen kommen "
                            "zur Dauer dazu. Mit Leitungswasser läuft es ohne Pausen.",
                        ),
                        "etappen_pause": "Pause zwischen den Etappen",
                        "startzeiten": "Startzeiten",
                        "wochentage": (
                            "Bewässerungstage",
                            "An nicht gewählten Tagen startet nichts automatisch.",
                        ),
                        "prioritaet": (
                            "Priorität",
                            "Höhere Werte kommen in der Warteschlange zuerst dran.",
                        ),
                    }
                ),
            },
            "messung": METERING,
            "sicherheit": {
                "name": "Sicherheitsgrenzen",
                "description": "Leere Felder werden nicht überwacht.",
                **fields(
                    {
                        "max_laufzeit": (
                            "Maximale Sicherheitslaufzeit",
                            "Gilt immer, auch bei Start von Hand und Verlängerung.",
                        ),
                        "max_menge": "Maximale Wassermenge pro Vorgang",
                        "durchfluss_min": "Minimaler Durchfluss",
                        "durchfluss_max": "Maximaler Durchfluss",
                        "durchfluss_toleranz": (
                            "Toleranzzeit für den Durchfluss",
                            "So lange darf der Durchfluss außerhalb der Grenzen liegen.",
                        ),
                        **SUPERVISION,
                    }
                ),
            },
            "eigenes_wetter": {
                "name": "Eigene Wettergrenzwerte",
                "description": "Leere Felder übernehmen den zentralen Grenzwert.",
                **fields(
                    {
                        "eigene_grenzwerte": "Eigene Grenzwerte verwenden",
                        "temperatur_min": "Mindesttemperatur",
                        "regen_heute_max": "Niederschlagsgrenze heute",
                        "regen_morgen_modus": "Niederschlag morgen prüfen",
                        "regen_morgen_max": "Niederschlagsgrenze morgen",
                        "regen_24h_max": "Niederschlagsgrenze der letzten 24 Stunden",
                    }
                ),
            },
        },
    }


def transfer(number: int) -> dict:
    """Formular für das Umpumpen."""
    return {
        "title": f"Umpumpen {number}",
        "description": (
            "Pumpt Wasser von einem Fass ins andere und hört auf, wenn das Zielfass "
            "voll ist. Ohne Pumpe bleibt die Funktion ungenutzt. Braucht eine "
            "Bewässerung dieselben Geräte, hat sie Vorrang."
        ),
        **fields(
            {
                "name": "Name",
                "von": "Von",
                "nach": "Nach",
                "pumpe": "Pumpe",
                "ventil_1": "Ventil 1",
                "ventil_2": "Ventil 2",
                "ventil_3": "Ventil 3",
                "dauer": ("Längste Dauer", "Danach endet das Umpumpen in jedem Fall."),
                "autostart": (
                    "Automatisch starten",
                    "Beginnt von selbst, sobald das Ausgangsfass voll ist.",
                ),
            }
        ),
        "sections": {
            "messung": METERING,
            "sicherheit": {
                "name": "Sicherheitsgrenzen",
                "description": "Leere Felder werden nicht überwacht.",
                **fields(SUPERVISION),
            },
        },
    }


EXTRA_TANK = {
    "title": "Weiterer Wasserbehälter",
    "description": (
        "Ein Fass ohne Sensoren mit eigener Pumpe. Es dient nur der Anzeige und sperrt "
        "keine Bewässerung."
    ),
    **fields(
        {
            "verwendet": (
                "Verwenden",
                "Ausgeschaltet verschwinden das Fass und seine Pumpe aus dem Dashboard. "
                "Die Angaben bleiben gespeichert.",
            ),
            "name": "Name",
            "kapazitaet": "Kapazität",
            "startinhalt": (
                "Aktueller Inhalt",
                "Geschätzt in Litern. Danach rechnet die Integration selbst weiter.",
            ),
            "warnschwelle": (
                "Füllstandswarnung",
                "Bei 0 gibt es keine Warnung.",
            ),
        }
    ),
}

EXTRA_TRANSFER = {
    "title": "Pumpe des weiteren Wasserbehälters",
    "description": (
        "Pumpt nur in eine Richtung und hört auf, wenn das Zielfass voll ist. Schaltet "
        "der Schwimmerschalter der Pumpe vorher ab, bleibt der Schalter bis zum Ende "
        "der längsten Dauer an."
    ),
    **fields(
        {
            "name": "Name",
            "pumpe": "Pumpe",
            "nach": "Pumpt in",
            "dauer": ("Längste Dauer", "Danach endet das Umpumpen in jedem Fall."),
            "foerdermenge": (
                "Fördermenge (optional)",
                "Damit schätzt die Integration die umgepumpten Liter und passt beide "
                "Füllstände an. Zählt höchstens, was laut Rechnung im Fass ist.",
            ),
        }
    ),
}

REFRESH = {
    "title": "Tageszähler auffrischen",
    "description": (
        "Manche Ventile melden den zurückgesetzten Tageszähler erst beim nächsten "
        "Schalten. Die Integration öffnet sie deshalb nachts kurz, ohne eine Pumpe "
        "einzuschalten."
    ),
    **fields(
        {
            "auffrischen": "Jede Nacht auffrischen",
            "uhrzeit": "Uhrzeit",
            "ventile": (
                "Ventile",
                "Offene und gerade benutzte Ventile werden ausgelassen.",
            ),
            "oeffnungszeit": "Öffnungszeit",
        }
    ),
}

NOTIFICATIONS = {
    "title": "Benachrichtigungen",
    "description": "Drei Wege, die sich einzeln einstellen lassen.",
    **fields(
        {
            "aktiv": "Push-Nachrichten senden",
            "ziele": (
                "Empfänger",
                "Benachrichtigungsdienste und -entitäten aus Home Assistant.",
            ),
            "ereignisse": "Push-Nachricht bei",
        }
    ),
    "sections": {
        "durchsage": {
            "name": "Durchsage",
            "description": "Lautsprecher, zum Beispiel Alexa. Vorgelesen wird ein Satz.",
            **fields(
                {
                    "durchsage_ziele": "Lautsprecher",
                    "durchsage_von": "Frühestens",
                    "durchsage_bis": "Spätestens",
                    "durchsage_ereignisse": "Durchsage bei",
                }
            ),
        },
        "in_ha": {
            "name": "Meldung in Home Assistant",
            "description": "Erscheint unter der Glocke in der Seitenleiste.",
            **fields({"ha_ereignisse": "Meldung bei"}),
        },
    },
}

STEPS = {
    "allgemein": GENERAL,
    "wetter": WEATHER,
    "wasserautomatik": ADJUST,
    "fass_1": tank("Wasserbehälter 1", ("oben", "mitte", "unten")),
    "fass_2": tank("Wasserbehälter 2", ("voll",)),
    "regen": RAIN,
    "fass_3": EXTRA_TANK,
    "umpumpen_3": EXTRA_TRANSFER,
    "kreis_1": circuit(1),
    "kreis_2": circuit(2),
    "kreis_3": circuit(3),
    "umpumpen_1": transfer(1),
    "umpumpen_2": transfer(2),
    "zaehler": REFRESH,
    "benachrichtigungen": NOTIFICATIONS,
}

ERRORS = {
    "invalid_picture": "Diese Datei ließ sich nicht als Bild lesen. Nimm JPG oder PNG.",
    "no_circuit": "Wähle mindestens einen Kreis aus.",
    "rain_unit": (
        "Dieser Sensor misst keine Regenmenge. Gebraucht werden mm, nicht mm/h."
    ),
    "roof_area_missing": "Trage für jedes eingeschaltete Fass die Dachfläche ein.",
    "rain_measured_tank": (
        "Ein eingeschaltetes Fass hat einen Füllstandsmesser. Dort steckt der Regen "
        "schon im gemessenen Wert."
    ),
    "entity_required": "Für diese Einstellung wird eine Entität benötigt.",
    "temperature_missing": ("Wähle zuerst im Bereich „Wetter“ die Höchsttemperatur aus."),
    "sun_unit": (
        "Dieser Sensor misst keine Zeitdauer. Gebraucht werden Sonnenstunden, zum "
        "Beispiel in h, min oder s."
    ),
    "warn_too_high": "Die Füllstandswarnung liegt über der Kapazität des Fasses.",
    "point_too_high": "Ein Schaltpunkt liegt über der Kapazität des Fasses.",
    "point_order": (
        "Die Schaltpunkte passen nicht zur Reihenfolge der Sensoren: oben muss "
        "größer als Mitte, Mitte größer als unten sein."
    ),
    "same_tank": "Ausgangsfass und Zielfass müssen verschieden sein.",
    "transfer_pump_required": "Bitte eine Pumpe auswählen oder die Ventile leeren.",
    "valves_required": "Bitte mindestens ein Ventil auswählen.",
    "invalid_time": "Eine Startzeit ist ungültig.",
    "pump_required": (
        "Bitte eine Pumpe auswählen oder die Betriebsart auf „Aus“ stellen."
    ),
    "duplicate_entity": "Pumpe und Ventile müssen verschiedene Entitäten sein.",
    "duration_too_long": (
        "Die Bewässerungsdauer ist länger als die maximale Sicherheitslaufzeit."
    ),
    "meter_incomplete": (
        "Für die Verbrauchsmessung bitte Messverfahren und Verbrauchssensor angeben "
        "oder beides leer lassen."
    ),
    "meter_unit": (
        "Die Maßeinheit des Verbrauchssensors passt nicht zum Messverfahren. Zähler: "
        "zum Beispiel l oder m³, Durchfluss: zum Beispiel l/min oder m³/h."
    ),
    "limit_without_meter": (
        "Wassermenge und Durchfluss lassen sich nur mit einem Verbrauchssensor "
        "überwachen."
    ),
    "flow_limits": "Der minimale Durchfluss muss kleiner als der maximale sein.",
    "target_required": "Bitte mindestens einen Empfänger auswählen.",
}

DAYS = {
    "mo": "Montag",
    "di": "Dienstag",
    "mi": "Mittwoch",
    "do": "Donnerstag",
    "fr": "Freitag",
    "sa": "Samstag",
    "so": "Sonntag",
}

SELECTORS = {
    "wochentage": {"options": DAYS},
    "betriebsart": {
        "options": {"aus": "Aus", "automatik": "Automatik", "manuell": "Manuell"}
    },
    "messverfahren": {
        "options": {
            "keine": "Keine Messung",
            "zaehler": "Wasserzähler, fortlaufend (l oder m³)",
            "tageszaehler": "Tageszähler, beginnt täglich bei null",
            "durchfluss": "Durchflusssensor (l/min)",
            "impulse": "Impulszähler",
        }
    },
    "korrektur": {
        "options": {
            "aus": "Keine Korrektur",
            "mindest": "Mindestens",
            "beide": "Mindestens und höchstens",
        }
    },
    "regen_morgen_modus": {
        "options": {
            "global": "Wie zentral eingestellt",
            "an": "Immer prüfen",
            "aus": "Nicht prüfen",
        }
    },
    "ereignisse": {
        "options": {
            "gestartet": "Bewässerung gestartet",
            "abgeschlossen": "Bewässerung abgeschlossen",
            "wetter": "Wegen des Wetters ausgelassen",
            "wochentag": "Wegen des Wochentags ausgelassen",
            "ausgelassen": "Aus anderem Grund ausgelassen",
            "wassermangel": "Füllstand eines Fasses niedrig",
            "fass_voll": "Fass voll",
            "umpumpen": "Umpumpen gestartet, beendet oder ausgelassen",
            "kein_durchfluss": "Kein Durchfluss",
            "hoher_verbrauch": "Ungewöhnlich hoher Wasserverbrauch",
            "schaltfehler": "Schaltfehler",
            "abgebrochen": "Bewässerung oder Umpumpen abgebrochen",
            "unplausibel": "Füllstandssensor unplausibel",
        }
    },
    "startzeiten": {"fields": {"zeit": {"name": "Uhrzeit"}}},
}

CHECK_STATES = {"on": "Erfüllt", "off": "Nicht erfüllt"}
RELEASE_STATES = {"on": "Freigegeben", "off": "Gesperrt"}


def names(items: dict[str, str]) -> dict[str, dict[str, str]]:
    """Reine Namen von Entitäten."""
    return {key: {"name": name} for key, name in items.items()}


RESULTS = {
    "abgeschlossen": "Abgeschlossen",
    "abgebrochen": "Abgebrochen",
    "stoerung": "Störung",
}

ENTITIES = {
    "binary_sensor": {
        **{
            key: {"name": name, "state": CHECK_STATES}
            for key, name in {
                "temperatur_erfuellt": "Temperaturkriterium",
                "niederschlag_heute_erfuellt": "Niederschlagskriterium heute",
                "niederschlag_morgen_erfuellt": "Niederschlagskriterium morgen",
                "niederschlag_24h_erfuellt": "Niederschlagskriterium letzte 24 h",
            }.items()
        },
        "wetterfreigabe": {"name": "Wetterfreigabe", "state": RELEASE_STATES},
        "gesamtfreigabe": {
            "name": "Gesamtfreigabe Automatik",
            "state": RELEASE_STATES,
        },
        "freigabe": {"name": "Automatikfreigabe", "state": RELEASE_STATES},
        **{
            key: {"name": name, "state": {"on": "Wasser", "off": "Kein Wasser"}}
            for key, name in {
                "sensor_oben": "Oberer Füllstandssensor",
                "sensor_mitte": "Mittlerer Füllstandssensor",
                "sensor_unten": "Unterer Füllstandssensor",
                "sensor_voll": "Vollsensor",
            }.items()
        },
        **names(
            {
                "sammelstoerung": "Sammelstörung",
                "laeuft": "Bewässerung",
                "stoerung": "Störung",
                "fuellstand_niedrig": "Füllstand niedrig",
                "unplausibel": "Plausibilitätsstörung",
            }
        ),
    },
    "image": names({"bild": "Bild"}),
    "button": names(
        {
            "starten": "Bewässerung starten",
            "stoppen": "Bewässerung stoppen",
            "verlaengern": "Laufzeit verlängern",
            "quittieren": "Störung quittieren",
            "alle_stoppen": "Alle Kreise stoppen",
            "alle_quittieren": "Alle Störungen quittieren",
        }
    ),
    "number": names(
        {
            "temperatur_min": "Mindesttemperatur",
            "regen_heute_max": "Niederschlagsgrenze heute",
            "regen_morgen_max": "Niederschlagsgrenze morgen",
            "regen_24h_max": "Niederschlagsgrenze letzte 24 h",
            "dauer": "Bewässerungsdauer",
            "dauer_umpumpen": "Längste Dauer",
            "mindestdauer": "Mindestzeit",
            "etappen_pause": "Pause zwischen den Etappen",
            "temperatur_normal": "Normale Dauer bei Temperatur",
            "temperatur_schritt": "Änderung je Grad",
            "sonne_normal": "Normale Dauer bei Sonnenstunden",
            "sonne_schritt": "Änderung je Sonnenstunde",
            "inhalt": "Inhalt setzen",
            "warnschwelle": "Füllstandswarnung",
            "dachflaeche": "Dachfläche",
        }
    ),
    "select": {
        "betriebsart": {
            "name": "Betriebsart",
            "state": SELECTORS["betriebsart"]["options"],
        }
    },
    "sensor": {
        "status": {
            "name": "Status",
            "state": {
                "aus": "Aus",
                "wartend": "Wartend",
                "gesperrt": "Gesperrt",
                "freigabepruefung": "Freigabeprüfung",
                "ventile_oeffnen": "Ventile öffnen",
                "pumpe_starten": "Pumpe starten",
                "bewaesserung_laeuft": "Bewässerung läuft",
                "sickerpause": "Pause, Wasser sickert ein",
                "pumpe_stoppen": "Pumpe stoppen",
                "ventile_schliessen": "Ventile schließen",
                "zaehlerstand_abwarten": "Aus, wartet auf Zählerstand",
                **RESULTS,
            },
        },
        "status_umpumpen": {
            "name": "Status",
            "state": {
                "aus": "Aus",
                "wartend": "Wartend",
                "gesperrt": "Gesperrt",
                "freigabepruefung": "Prüfung",
                "ventile_oeffnen": "Ventile öffnen",
                "pumpe_starten": "Pumpe starten",
                "bewaesserung_laeuft": "Pumpt",
                "sickerpause": "Pause",
                "pumpe_stoppen": "Pumpe stoppen",
                "ventile_schliessen": "Ventile schließen",
                "zaehlerstand_abwarten": "Aus, wartet auf Zählerstand",
                **RESULTS,
            },
        },
        "letztes_ergebnis": {"name": "Letztes Ergebnis", "state": RESULTS},
        **names(
            {
                "sperrgrund": "Sperrgrund",
                "laufender_kreis": "Laufender Kreis",
                "wasserweg": "Wasserweg",
                "verwendete_kreise": "Verwendete Kreise",
                "wartende_kreise": "Wartende Kreise",
                "temperaturprognose": "Temperaturprognose",
                "niederschlag_heute": "Niederschlag heute",
                "niederschlag_morgen": "Niederschlag morgen",
                "niederschlag_24h": "Niederschlag letzte 24 h",
                "naechster_start": "Nächster Start",
                "naechste_dauer": "Dauer nächste Bewässerung",
                "verbrauch_aktuell": "Verbrauch aktueller Vorgang",
                "verbrauch_letzter": "Verbrauch letzter Vorgang",
                "verbrauch_heute": "Verbrauch heute",
                "verbrauch_monat": "Verbrauch Monat",
                "verbrauch_jahr": "Verbrauch Jahr",
                "verbrauch_gesamt": "Verbrauch gesamt",
                "wasserinhalt_gesamt": "Wasserinhalt gesamt",
                "kapazitaet_gesamt": "Kapazität gesamt",
                "fuellstand_gesamt": "Füllstand gesamt",
                "menge_aktuell": "Menge aktueller Vorgang",
                "menge_letzter": "Menge letzter Vorgang",
                "menge_heute": "Menge heute",
                "menge_monat": "Menge Monat",
                "menge_jahr": "Menge Jahr",
                "menge_gesamt": "Menge gesamt",
                "restzeit": "Restzeit",
                "fortschritt": "Fortschritt",
                "ende": "Voraussichtliches Ende",
                "letzter_start": "Letzter Start",
                "letzter_abschluss": "Letzter Abschluss",
                "letzte_dauer": "Dauer letzter Vorgang",
                "durchfluss": "Durchfluss",
                "durchfluss_mittel": "Mittlerer Durchfluss",
                "inhalt": "Inhalt",
                "regen_heute": "Heute aus Regen",
                "fuellstand": "Füllstand",
                "frei": "Freie Kapazität",
                "kapazitaet": "Kapazität",
                "einstellungen": "Einstellungen",
            }
        ),
    },
    "switch": names(
        {
            "freigabe": "Bewässerungsfreigabe",
            "leitungswasser": "Leitungswasser",
            "aktiv": "Umpumpen",
            "autostart": "Automatisch starten",
            "regen": "Regen einrechnen",
            "etappen": "In Etappen gießen",
            "temperatur_anpassen": "An Temperatur anpassen",
            "sonne_anpassen": "An Sonnenstunden anpassen",
            "temperatur_pruefen": "Temperatur prüfen",
            "regen_heute_pruefen": "Niederschlag heute prüfen",
            "regen_morgen_pruefen": "Niederschlag morgen prüfen",
            "regen_24h_pruefen": "Niederschlag letzte 24 h prüfen",
            **{f"wochentag_{key}": name for key, name in DAYS.items()},
        }
    ),
}


def label(step: str, key: str, section: str | None) -> str:
    """Beschriftung eines Formularfeldes."""
    texts = STEPS[step]["sections"][section] if section else STEPS[step]
    return texts["data"][key]


def add_settings() -> None:
    """Einstellungen heißen als Entität genauso wie im Formular."""
    for step, form in all_forms().items():
        for field in form_fields(form.schema):
            if field.platform is None or form.own_entity(field.key):
                continue
            key = entity_key(form.kind, field.key)
            text: dict = {"name": label(step, field.key, field.section)}
            selector = getattr(field.selector, "config", {}).get("translation_key")
            if field.platform == "select" and selector:
                text["state"] = SELECTORS[selector]["options"]
            ENTITIES.setdefault(str(field.platform), {}).setdefault(key, text)


add_settings()
ENTITIES["switch"]["push_nachrichten"] = {"name": "Push-Nachrichten senden"}
ENTITIES["time"]["auffrischen_uhrzeit"] = {"name": "Uhrzeit zum Auffrischen"}

# Entitäten lehnen Widersprüche mit denselben Texten ab wie die Formulare.
EXCEPTIONS = {
    **ERRORS,
    "start_times_format": (
        "Bitte Uhrzeiten wie 05:15 eingeben, mehrere durch Komma getrennt."
    ),
}

RESULT = {
    "title": "Gartenbewässerung",
    "config": {
        "step": STEPS,
        "error": ERRORS,
        "abort": {
            "single_instance_allowed": "Die Gartenbewässerung ist bereits eingerichtet."
        },
    },
    "options": {
        "step": {
            "init": {
                "title": "Gartenbewässerung konfigurieren",
                "description": (
                    "Jeder Bereich wird einzeln gespeichert. Beim Speichern wird eine "
                    "laufende Bewässerung kontrolliert beendet. Weitere Kreise schaltest "
                    "du in den allgemeinen Einstellungen zu."
                ),
            },
            **STEPS,
        },
        "error": ERRORS,
    },
    "selector": SELECTORS,
    "entity": ENTITIES,
    "exceptions": {key: {"message": text} for key, text in EXCEPTIONS.items()},
}

if __name__ == "__main__":
    text = json.dumps(RESULT, ensure_ascii=False, indent=2) + "\n"
    for language in ("de", "en"):
        (TARGET / f"{language}.json").write_text(text, encoding="utf-8")
