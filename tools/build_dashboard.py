"""Erzeugt das eingebaute Dashboard und die Vorlage zum Anpassen.

Die Karten der drei Kreise unterscheiden sich nur in der Nummer. Das Skript hält sie
gleich. Aufruf: python tools/build_dashboard.py
"""

from __future__ import annotations

from itertools import combinations
from pathlib import Path

import yaml

ROOT = Path(__file__).parent.parent
P = "gartenbewaesserung"
BUILT_IN = ROOT / "custom_components" / P / "dashboard.yaml"
TEMPLATE = ROOT / "dashboard" / f"{P}.yaml"

BUILT_IN_HEADER = """\
# Eingebautes Dashboard. Änderungen gehen beim nächsten Update verloren.
# Zum Anpassen dashboard/gartenbewaesserung.yaml als eigenes Dashboard einfügen.
"""
HEADER = """\
# Dashboard „Gartenbewässerung“ zum Anpassen
#
# Die Integration legt dieses Dashboard schon selbst an. Diese Datei brauchst du nur,
# wenn du Karten ändern möchtest.
# Einfügen: Einstellungen > Dashboards > Dashboard hinzufügen > Neues Dashboard von
# Grund auf, öffnen, bearbeiten, Drei-Punkte-Menü > Raw-Konfigurationseditor.
#
# Die Entity-IDs gelten für jede Einrichtung, egal wie Kreise und Fässer heißen.
# Nur wenn du Entity-IDs selbst umbenannt hast, musst du sie hier anpassen.
"""


def central(platform: str, key: str) -> str:
    """Entity-ID der zentralen Steuerung."""
    return f"{platform}.{P}_{key}"


def visible_state(entity: str, state: str) -> list[dict]:
    """Karte nur bei einem bestimmten Zustand zeigen."""
    return [{"condition": "state", "entity": entity, "state": state}]


def visible_if_exists(entity: str) -> list[dict]:
    """Nur zeigen, wenn es die Entität mit den Zuständen Ein und Aus gibt."""
    return [
        {
            "condition": "or",
            "conditions": [
                {"condition": "state", "entity": entity, "state": state}
                for state in ("on", "off")
            ],
        }
    ]


def weekday_cards(e: str) -> list[dict]:
    """Bewässerungstage eines Kreises als schmale Reihe zum Antippen."""
    days = ("mo", "di", "mi", "do", "fr", "sa", "so")
    return [
        {
            "type": "grid",
            "title": "Bewässerungstage",
            "columns": 7,
            "square": False,
            "grid_options": {"columns": "full"},
            "cards": [
                {
                    "type": "tile",
                    "entity": f"switch.{e}_wochentag_{day}",
                    "name": day.capitalize(),
                    "icon": "mdi:water",
                    "color": "blue",
                    "vertical": True,
                    "hide_state": True,
                    "tap_action": {"action": "toggle"},
                    "icon_tap_action": {"action": "toggle"},
                }
                for day in days
            ],
        }
    ]


def visible_if_any_on(*entities: str) -> list[dict]:
    """Zeigen, sobald einer der Schalter an ist."""
    return [
        {
            "condition": "or",
            "conditions": [
                {"condition": "state", "entity": entity, "state": "on"}
                for entity in entities
            ],
        }
    ]


def tile(entity: str, name: str | dict | None = None, **extra) -> dict:
    """Kachel."""
    card: dict = {"type": "tile", "entity": entity}
    if name:
        card["name"] = name
    return card | extra


def criteria(entity: str) -> str:
    """Tabelle aller Kriterien aus den Attributen eines Sperrgrund-Sensors."""
    return (
        "{% set symbol = {'Erfüllt': '✅', 'Nicht erfüllt': '⛔', "
        "'Nicht berücksichtigt': '➖'} %}\n"
        "| | Kriterium | Bewertung |\n"
        "|:-:|:--|:--|\n"
        f"{{% for k in state_attr('{entity}', 'kriterien') or [] -%}}\n"
        "| {{ symbol[k.status] }} | {{ k.kriterium }} | {{ k.hinweis }} |\n"
        "{% endfor %}"
    )


def overview() -> dict:
    """Zentrale Übersicht."""
    fault = central("binary_sensor", "sammelstoerung")
    return {
        "type": "grid",
        "cards": [
            {"type": "markdown", "text_only": True, "content": "## Übersicht"},
            {
                "type": "markdown",
                "content": (
                    '<ha-alert alert-type="error">\n'
                    f"{{% for s in state_attr('{fault}', 'stoerungen') or [] %}}"
                    "{{ s }}<br>{% endfor %}</ha-alert>"
                ),
                "visibility": visible_state(fault, "on"),
            },
            tile(
                central("switch", "freigabe"),
                "Freigabe",
                color="green",
                features=[{"type": "toggle"}],
                features_position="inline",
                grid_options={"columns": "full"},
            ),
            tile(
                central("switch", "leitungswasser"),
                "Leitungswasser",
                color="orange",
                features=[{"type": "toggle"}],
                features_position="inline",
                grid_options={"columns": "full"},
            ),
            tile(central("binary_sensor", "wetterfreigabe"), "Wetter", color="green"),
            tile(central("binary_sensor", "gesamtfreigabe"), "Automatik", color="green"),
            tile(central("sensor", "laufender_kreis"), "Läuft gerade"),
            tile(central("sensor", "wartende_kreise"), "Warteschlange"),
            tile(central("sensor", "temperaturprognose"), "Höchsttemperatur"),
            tile(central("sensor", "niederschlag_heute"), "Regen heute"),
            tile(central("sensor", "niederschlag_morgen"), "Regen morgen"),
            tile(central("sensor", "verbrauch_heute"), "Verbrauch heute"),
            *tank_tiles(1),
            *tank_tiles(2),
            *tank_tiles(3),
            transfer_tile(1),
            transfer_tile(2),
            transfer_tile(3),
            {
                "type": "markdown",
                "content": (
                    f"{{{{ state_attr('{central('sensor', 'wasserweg')}', 'anzeige') }}}}"
                ),
            },
            {
                "type": "markdown",
                "title": "Freigabekriterien",
                "content": criteria(central("sensor", "sperrgrund")),
            },
            tile(
                central("button", "alle_stoppen"),
                "Alles stoppen",
                color="red",
                hide_state=True,
                tap_action={
                    "action": "perform-action",
                    "perform_action": "button.press",
                    "target": {"entity_id": central("button", "alle_stoppen")},
                },
            ),
            tile(
                central("button", "alle_quittieren"),
                "Quittieren",
                hide_state=True,
                tap_action={
                    "action": "perform-action",
                    "perform_action": "button.press",
                    "target": {"entity_id": central("button", "alle_quittieren")},
                },
            ),
        ],
    }


def button(circuit: str, key: str, name: str, icon: str) -> dict:
    """Schaltfläche eines Kreises."""
    entity = f"button.{P}_{circuit}_{key}"
    return {
        "type": "button",
        "entity": entity,
        "name": name,
        "icon": icon,
        "show_state": False,
        "icon_height": "28px",
        "tap_action": {
            "action": "perform-action",
            "perform_action": "button.press",
            "target": {"entity_id": entity},
        },
        "grid_options": {"columns": 4, "rows": 2},
    }


def circuit_section(number: int) -> dict:
    """Ein Bewässerungskreis."""
    circuit = f"kreis_{number}"
    e = f"{P}_{circuit}"
    running = f"binary_sensor.{e}_laeuft"
    fault = f"binary_sensor.{e}_stoerung"
    return {
        "type": "grid",
        # Abgewählte Kreise haben keine Entitäten.
        "visibility": visible_if_exists(running),
        "cards": [
            {
                "type": "markdown",
                "text_only": True,
                "content": (
                    f"## {{{{ device_name('sensor.{e}_status') or 'Kreis {number}' }}}}"
                ),
            },
            {
                # Ohne hochgeladenes Bild gibt es die Entität nicht.
                "type": "picture-entity",
                "entity": f"image.{e}_bild",
                "show_name": False,
                "show_state": False,
                "aspect_ratio": "4:1",
                "fit_mode": "cover",
                "tap_action": {"action": "none"},
                "grid_options": {"columns": "full"},
                "visibility": [
                    {
                        "condition": "state",
                        "entity": f"image.{e}_bild",
                        "state_not": ["unavailable", "unknown"],
                    }
                ],
            },
            tile(
                f"sensor.{e}_status",
                "Status",
                color="blue",
                state_content=["state", "last_changed"],
                grid_options={"columns": "full"},
            ),
            tile(
                f"select.{e}_betriebsart",
                "Betriebsart",
                features=[{"type": "select-options"}],
                grid_options={"columns": "full"},
            ),
            button(circuit, "starten", "Starten", "mdi:play"),
            button(circuit, "stoppen", "Stoppen", "mdi:stop"),
            button(circuit, "verlaengern", "Verlängern", "mdi:timer-plus-outline"),
            {
                "type": "gauge",
                "entity": f"sensor.{e}_fortschritt",
                "name": "Fortschritt",
                "min": 0,
                "max": 100,
                "visibility": visible_state(running, "on"),
            },
            {
                "type": "markdown",
                "content": (
                    f"**Restzeit {{{{ state_attr('sensor.{e}_restzeit', 'anzeige') }}}}"
                    "**\n\n"
                    f"Ende gegen {{{{ states('sensor.{e}_ende') | as_datetime(none) "
                    "| as_local | as_timestamp | timestamp_custom('%H:%M') "
                    f"if has_value('sensor.{e}_ende') else '–' }}}} Uhr"
                ),
                "visibility": visible_state(running, "on"),
            },
            tile(
                f"number.{e}_dauer",
                "Bewässerungsdauer",
                features=[{"type": "numeric-input", "style": "buttons"}],
                grid_options={"columns": "full"},
            ),
            *weekday_cards(e),
            tile(
                f"switch.{e}_etappen",
                "In Etappen gießen",
                color="blue",
                features=[{"type": "toggle"}],
                features_position="inline",
                grid_options={"columns": "full"},
            ),
            tile(
                f"number.{e}_etappen_pause",
                "Pause nach jeder Minute",
                features=[{"type": "numeric-input", "style": "buttons"}],
                grid_options={"columns": "full"},
                visibility=visible_state(f"switch.{e}_etappen", "on"),
            ),
            {
                "type": "markdown",
                "content": (
                    f"{{{{ state_attr('sensor.{e}_naechste_dauer', 'anzeige') }}}}"
                ),
                "visibility": visible_if_any_on(
                    f"switch.{e}_etappen",
                    central("switch", "temperatur_anpassen"),
                    central("switch", "sonne_anpassen"),
                ),
            },
            tile(f"sensor.{e}_naechster_start", "Nächster Start"),
            tile(f"binary_sensor.{e}_freigabe", "Automatik", color="green"),
            tile(f"sensor.{e}_verbrauch_aktuell", "Verbrauch jetzt"),
            tile(f"sensor.{e}_verbrauch_letzter", "Zuletzt"),
            tile(
                f"sensor.{e}_letzter_start",
                "Letzte Bewässerung",
                state_content="anzeige",
                grid_options={"columns": "full"},
            ),
            {
                "type": "markdown",
                "content": (
                    f"{{% set g = state_attr('sensor.{e}_sperrgrund', 'sperrgruende') "
                    "or [] %}\n"
                    "{% if g %}**Sperrgründe**\n"
                    "{% for s in g %}\n- {{ s }}{% endfor %}\n"
                    "{% else %}✅ Alle Kriterien erfüllt{% endif %}"
                ),
            },
            tile(
                f"button.{e}_quittieren",
                "Störung quittieren",
                color="red",
                hide_state=True,
                tap_action={
                    "action": "perform-action",
                    "perform_action": "button.press",
                    "target": {"entity_id": f"button.{e}_quittieren"},
                },
                visibility=visible_state(fault, "on"),
                grid_options={"columns": "full"},
            ),
        ],
    }


def tank_tiles(number: int) -> list[dict]:
    """Schmale Zeile mit Balken, bei niedrigem Füllstand rot statt blau."""
    e = f"{P}_fass_{number}"
    low = f"binary_sensor.{e}_fuellstand_niedrig"
    base = {
        "name": {"type": "device"},
        "state_content": ["state", "menge"],
        "features": [{"type": "bar-gauge"}],
        "features_position": "inline",
        "grid_options": {"columns": "full"},
    }
    return [
        tile(
            f"sensor.{e}_fuellstand",
            color="blue",
            # Das dritte Fass gibt es nur auf Wunsch.
            visibility=(
                visible_state(low, "off")
                if number == 3
                else [{"condition": "state", "entity": low, "state_not": "on"}]
            ),
            **base,
        ),
        tile(
            f"sensor.{e}_fuellstand",
            color="red",
            visibility=visible_state(low, "on"),
            **base,
        ),
    ]


def transfer_tile(number: int) -> dict:
    """Umpumpen mit Schalter, Restzeit und Menge in einer Zeile."""
    entity = f"switch.{P}_umpumpen_{number}_aktiv"
    return tile(
        entity,
        name={"type": "device"},
        color="blue",
        state_content=["anzeige"],
        features=[{"type": "toggle"}],
        features_position="inline",
        grid_options={"columns": "full"},
        # Ohne eingerichtete Pumpe gibt es den Schalter nicht.
        visibility=visible_if_exists(entity),
    )


def transfer_rows() -> list[dict]:
    """Einstellungen für das Umpumpen, nur wenn eingerichtet."""
    rows: list[dict] = []
    for number in (1, 2, 3):
        e = f"{P}_umpumpen_{number}"
        used = {"entity": f"switch.{e}_aktiv", "state": ["on", "off"]}
        for entity in (
            f"switch.{e}_autostart",
            f"number.{e}_dauer",
            f"sensor.{e}_menge_letzter",
            f"sensor.{e}_menge_heute",
        ):
            condition = [used]
            if entity.startswith("switch."):
                if number == 3:
                    # Das dritte Fass kann nicht melden, dass es voll ist.
                    continue
                # Nur bei einem Ausgangsfass mit Vollsensor vorhanden.
                condition = [{"entity": entity, "state": ["on", "off"]}]
            elif entity.startswith("sensor."):
                # Ohne Messung und ohne Fördermenge gibt es keine Menge.
                condition = [
                    used,
                    {"entity": entity, "state_not": ["unavailable", "unknown"]},
                ]
            rows.append(
                {
                    "type": "conditional",
                    "conditions": condition,
                    "row": {"entity": entity},
                }
            )
    return rows


def tank_details(number: int, sensors: dict[str, str]) -> list[dict]:
    """Alle Werte eines Fasses für die Einstellungsseite."""
    e = f"{P}_fass_{number}"
    rows: list[dict] = [
        {"entity": f"sensor.{e}_inhalt", "name": "Inhalt"},
        {"entity": f"sensor.{e}_frei", "name": "Frei"},
        {"entity": f"sensor.{e}_kapazitaet", "name": "Kapazität"},
        {"entity": f"number.{e}_warnschwelle", "name": "Warnung unter"},
        {
            # Nur bei eigener Berechnung vorhanden.
            "type": "conditional",
            "conditions": [
                {"entity": f"number.{e}_inhalt", "state_not": ["unavailable", "unknown"]}
            ],
            "row": {"entity": f"number.{e}_inhalt", "name": "Inhalt richtigstellen"},
        },
    ]
    # Nur mit ausgewähltem Regenmesser vorhanden.
    for entity, name in (
        (f"switch.{e}_regen", "Regen einrechnen"),
        (f"number.{e}_dachflaeche", "Dachfläche"),
        (f"sensor.{e}_regen_heute", "Heute aus Regen"),
    ):
        rows.append(
            {
                "type": "conditional",
                "conditions": [{"entity": f"switch.{e}_regen", "state": ["on", "off"]}],
                "row": {"entity": entity, "name": name},
            }
        )
    # Nur eingerichtete Sensoren zeigen.
    for key, name in sensors.items():
        entity = f"binary_sensor.{e}_sensor_{key}"
        rows.append(
            {
                "type": "conditional",
                "conditions": [{"entity": entity, "state": ["on", "off"]}],
                "row": {"entity": entity, "name": name},
            }
        )
    return [
        {
            "type": "markdown",
            "text_only": True,
            "content": f"{{{{ device_name('sensor.{e}_inhalt') or 'Fass {number}' }}}}",
        },
        {"type": "entities", "entities": rows},
    ]


def history_graphs() -> list[dict]:
    """Verbrauch pro Tag, je ein Diagramm für jede Auswahl verwendeter Kreise.

    Ein Diagramm kann einzelne Kreise nicht ausblenden. Sichtbar ist immer nur das, das
    genau zu den verwendeten Kreisen passt.
    """
    numbers = (1, 2, 3)
    cards = []
    for size in (3, 2, 1):
        for used in combinations(numbers, size):
            cards.append(
                {
                    "type": "statistics-graph",
                    "title": "Verbrauch pro Tag",
                    "days_to_show": 14,
                    "period": "day",
                    "stat_types": ["change"],
                    "chart_type": "bar",
                    "entities": [
                        f"sensor.{P}_kreis_{number}_verbrauch_gesamt" for number in used
                    ],
                    "grid_options": {"columns": "full"},
                    "visibility": visible_state(
                        central("sensor", "verwendete_kreise"),
                        ", ".join(str(number) for number in used),
                    ),
                }
            )
    return cards


def adjust_cards() -> list[dict]:
    """Wasserautomatik mit Mindestzeit je Kreis."""
    factors = (
        ("temperatur", "Temperatur", "Änderung je Grad"),
        ("sonne", "Sonnenstunden", "Änderung je Sonnenstunde"),
    )
    cards: list[dict] = [
        {
            "type": "heading",
            "heading": "Wasserautomatik",
            "icon": "mdi:water-percent",
        }
    ]
    for key, name, step in factors:
        cards.append(
            {
                "type": "entities",
                "entities": [
                    {
                        "entity": central("switch", f"{key}_anpassen"),
                        "name": f"Dauer an {name} anpassen",
                    },
                    {
                        "entity": central("number", f"{key}_normal"),
                        "name": "Normale Dauer bei",
                    },
                    {"entity": central("number", f"{key}_schritt"), "name": step},
                ],
            }
        )
    rows = []
    for number in (1, 2, 3):
        e = f"{P}_kreis_{number}"
        rows.append(
            {
                "type": "conditional",
                "conditions": [{"entity": f"switch.{e}_etappen", "state": ["on", "off"]}],
                "row": {"entity": f"number.{e}_mindestdauer"},
            }
        )
    cards.append({"type": "entities", "title": "Nie kürzer als", "entities": rows})
    return cards


def settings_view() -> dict:
    """Einstellungen und Verbrauch."""
    limits = (
        ("temperatur_pruefen", "temperatur_min", "Temperatur"),
        ("regen_heute_pruefen", "regen_heute_max", "Niederschlag heute"),
        ("regen_morgen_pruefen", "regen_morgen_max", "Niederschlag morgen"),
        ("regen_24h_pruefen", "regen_24h_max", "Niederschlag letzte 24 h"),
    )
    weather: list[dict] = [
        {"type": "heading", "heading": "Wettergrenzwerte", "icon": "mdi:weather-rainy"}
    ]
    for check, limit, name in limits:
        weather.append(
            {
                "type": "entities",
                "entities": [
                    {"entity": central("switch", check), "name": f"{name} prüfen"},
                    {"entity": central("number", limit), "name": "Grenzwert"},
                ],
            }
        )
    usage = {
        "type": "entities",
        "title": "Alle Kreise",
        "entities": [
            {"entity": central("sensor", f"verbrauch_{key}"), "name": name}
            for key, name in (
                ("heute", "Heute"),
                ("monat", "Dieser Monat"),
                ("jahr", "Dieses Jahr"),
                ("gesamt", "Gesamt"),
            )
        ],
    }
    extra = f"binary_sensor.{P}_fass_3_fuellstand_niedrig"
    tanks = [
        {"type": "heading", "heading": "Fässer", "icon": "mdi:barrel"},
        *tank_details(1, {"oben": "Oben", "mitte": "Mitte", "unten": "Unten"}),
        *tank_details(2, {"voll": "Voll"}),
        *(
            card | {"visibility": visible_if_exists(extra)}
            for card in tank_details(3, {})
        ),
        {"type": "entities", "title": "Umpumpen", "entities": transfer_rows()},
    ]
    return {
        "title": "Einstellungen",
        "path": "einstellungen",
        "icon": "mdi:cog-outline",
        "type": "sections",
        "max_columns": 3,
        "sections": [
            {"type": "grid", "cards": weather},
            {"type": "grid", "cards": adjust_cards()},
            {
                "type": "grid",
                "cards": [
                    {
                        "type": "heading",
                        "heading": "Wasserverbrauch",
                        "icon": "mdi:water",
                    },
                    usage,
                    *history_graphs(),
                ],
            },
            {"type": "grid", "cards": tanks},
        ],
    }


def dashboard() -> dict:
    """Gesamtes Dashboard."""
    return {
        "views": [
            {
                "title": "Bewässerung",
                "path": "bewaesserung",
                "icon": "mdi:sprinkler-variant",
                "type": "sections",
                "max_columns": 3,
                "sections": [
                    overview(),
                    *(circuit_section(number) for number in (1, 2, 3)),
                ],
            },
            settings_view(),
        ]
    }


class Dumper(yaml.SafeDumper):
    """Eingerückte Listen und lesbare mehrzeilige Texte."""

    def increase_indent(self, flow=False, indentless=False):
        """Listen einrücken."""
        return super().increase_indent(flow, False)

    def ignore_aliases(self, data):
        """Keine Anker."""
        return True


def _text(dumper: yaml.Dumper, value: str) -> yaml.Node:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


Dumper.add_representer(str, _text)

if __name__ == "__main__":
    body = yaml.dump(
        dashboard(), Dumper=Dumper, allow_unicode=True, sort_keys=False, width=100
    )
    BUILT_IN.write_text(BUILT_IN_HEADER + body, encoding="utf-8")
    TEMPLATE.write_text(HEADER + body, encoding="utf-8")
