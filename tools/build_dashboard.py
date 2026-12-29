"""Erzeugt das eingebaute Dashboard und die Vorlage zum Anpassen.

Die Karten der drei Kreise unterscheiden sich nur in der Nummer. Das Skript hält sie
gleich. Die Einstellungsseiten entstehen aus den Formularen des Zahnrad-Menüs.
Aufruf nach build_translations.py: python tools/build_dashboard.py
"""

from __future__ import annotations

import json

from anlage import ROOT, all_forms
import yaml

from custom_components.gartenbewaesserung.settings import (
    CENTRAL,
    RELEVANT,
    Field,
    Form,
    entity_key,
    form_fields,
)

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


PRESENT = {"state_not": ["unavailable", "unknown"]}
FORMS = all_forms()
TEXTS = json.loads(
    (ROOT / "custom_components" / P / "translations" / "de.json").read_text("utf-8")
)["options"]["step"]
TANK_SENSORS = {
    "fass_1": {"oben": "Oben", "mitte": "Mitte", "unten": "Unten"},
    "fass_2": {"voll": "Voll"},
    "fass_3": {},
}
# Neben einem Eingabefeld ist auf dem Handy wenig Platz.
SHORT_NAMES = {
    "einschaltverzoegerung": "Pumpe an nach",
    "ausschaltverzoegerung": "Ventile zu nach",
    "schaltbestaetigung": "Rückmeldung bis",
    "regen_heute_max": "Grenze heute",
    "regen_morgen_max": "Grenze morgen",
    "regen_24h_pruefen": "Letzte 24 h prüfen",
    "regen_24h_max": "Grenze letzte 24 h",
    "temperatur_normal": "Normale Dauer bei",
    "sonne_normal": "Normale Dauer bei",
    "sensor_oben_liter": "Oberer Sensor bei",
    "sensor_mitte_liter": "Mittlerer Sensor",
    "sensor_unten_liter": "Unterer Sensor bei",
    "sensor_voll_liter": "Vollsensor bei",
    "foerdermenge": "Fördermenge",
    "max_laufzeit": "Höchstlaufzeit",
    "max_menge": "Höchstmenge",
    "durchfluss_min": "Durchfluss min.",
    "durchfluss_max": "Durchfluss max.",
    "durchfluss_toleranz": "Toleranzzeit",
    "kein_durchfluss_zeit": "Kein Fluss nach",
    "stoerung_autoreset": "Selbst quittieren",
    "etappen_pause": "Etappenpause",
}
SHORT_TITLES = {"sensoren": "Schaltpunkte der Sensoren"}
AUTOMATIC = (
    ("wetter", "Wetter", "mdi:weather-partly-rainy"),
    ("wasserautomatik", "Wasserautomatik", "mdi:water-percent"),
    ("regen", "Tanks füllen durch Regen", "mdi:weather-pouring"),
)
SYSTEM = (
    ("allgemein", "Allgemein", "mdi:tune"),
    ("zaehler", "Tageszähler auffrischen", "mdi:counter"),
    ("benachrichtigungen", "Benachrichtigungen", "mdi:bell-outline"),
)


def if_present(entity: str, name: str | None = None) -> dict:
    """Zeile, die es nur gibt, wenn die Entität eingerichtet ist."""
    row = {"entity": entity} | ({"name": name} if name else {})
    return {
        "type": "conditional",
        "conditions": [{"entity": entity} | PRESENT],
        "row": row,
    }


def visible_if_any_present(entities: list[str]) -> list[dict]:
    """Karte nur zeigen, wenn wenigstens eine ihrer Entitäten eingerichtet ist."""
    return [
        {
            "condition": "or",
            "conditions": [
                {"condition": "state", "entity": entity} | PRESENT for entity in entities
            ],
        }
    ]


def summary(scope: str) -> str:
    """Sensor mit der Kurzinfo zu den Einstellungen."""
    middle = "" if scope == CENTRAL else f"{scope}_"
    return f"sensor.{P}_{middle}einstellungen"


def setting_row(form: Form, field: Field) -> dict | None:
    """Zeile für ein Formularfeld, None für Geräte und Namen."""
    platform = form.own_entity(field.key) or field.platform
    if platform is None:
        return None
    middle = "" if form.scope == CENTRAL else f"{form.scope}_"
    entity = f"{platform}.{P}_{middle}{entity_key(form.kind, field.key)}"
    texts = TEXTS[form.step]
    if field.section:
        texts = texts["sections"][field.section]
    name = SHORT_NAMES.get(field.key) or texts["data"][field.key]
    if (field.optional and field.default is None) or field.key in RELEVANT:
        return if_present(entity, name)
    return {"entity": entity, "name": name}


def setting_cards(form: Form) -> list[dict]:
    """Je Bereich des Formulars eine Karte mit allen einstellbaren Werten."""
    groups: dict[str | None, list[dict]] = {}
    for field in form_fields(form.schema):
        if row := setting_row(form, field):
            groups.setdefault(field.section, []).append(row)
    cards = []
    for name, rows in groups.items():
        card: dict = {"type": "entities"}
        if name:
            title = TEXTS[form.step]["sections"][name]["name"]
            card["title"] = SHORT_TITLES.get(name, title)
        card["entities"] = rows
        if all(row.get("type") == "conditional" for row in rows):
            card["visibility"] = visible_if_any_present(
                [row["row"]["entity"] for row in rows]
            )
        cards.append(card)
        if name == "zeitplan":
            cards += weekday_cards(f"{P}_{form.scope}")
    return cards


def rain_rows(tank_id: str) -> list[dict]:
    """Regen vom Dach. Nur mit ausgewähltem Regenmesser vorhanden."""
    e = f"{P}_{tank_id}"
    return [
        if_present(f"switch.{e}_regen", "Regen einrechnen"),
        if_present(f"number.{e}_dachflaeche", "Dachfläche"),
        if_present(f"sensor.{e}_regen_heute", "Heute aus Regen"),
    ]


def value_rows(scope: str) -> list[dict]:
    """Aktuelle Werte eines Fasses oder Umpumpvorgangs."""
    e = f"{P}_{scope}"
    if scope in TANK_SENSORS:
        return [
            {"entity": f"sensor.{e}_inhalt", "name": "Inhalt"},
            {"entity": f"sensor.{e}_frei", "name": "Frei"},
            # Nur bei eigener Berechnung vorhanden.
            if_present(f"number.{e}_inhalt", "Inhalt richtigstellen"),
            *(
                if_present(f"binary_sensor.{e}_sensor_{key}", name)
                for key, name in TANK_SENSORS[scope].items()
            ),
            *rain_rows(scope),
        ]
    if scope.startswith("umpumpen"):
        return [
            {"entity": f"switch.{e}_aktiv", "name": "Umpumpen"},
            if_present(f"sensor.{e}_menge_letzter", "Menge letzter Vorgang"),
            if_present(f"sensor.{e}_menge_heute", "Menge heute"),
        ]
    return []


def device_heading(entity: str, fallback: str) -> dict:
    """Name des Geräts als Überschrift."""
    return {
        "type": "markdown",
        "text_only": True,
        "content": f"## {{{{ device_name('{entity}') or '{fallback}' }}}}",
    }


def rain_cards() -> list[dict]:
    """Seite „Tanks füllen durch Regen“, eine Karte je Fass."""
    cards = []
    for tank_id in TANK_SENSORS:
        switch = f"switch.{P}_{tank_id}_regen"
        visible = visible_if_any_present([switch])
        cards += [
            {
                "type": "markdown",
                "text_only": True,
                "content": f"{{{{ device_name('{switch}') or '{tank_id}' }}}}",
                "visibility": visible,
            },
            {
                "type": "entities",
                "entities": rain_rows(tank_id),
                "visibility": visible,
            },
        ]
    return cards


def devices_content(entity: str, attribute: str) -> str:
    """Tabelle der zugeordneten Geräte mit ihren aktuellen Werten."""
    return f"""{{% set rows = state_attr('{entity}', '{attribute}') or [] %}}
{{% if rows %}}
<table width="100%">
<tr><th align="left" colspan="2">Zuordnung und aktueller Wert</th></tr>
{{%- for row in rows %}}
{{%- set id = row.entitaet %}}
{{%- if not id %}}{{% set value = row.wert %}}
{{%- elif states[id] is none %}}{{% set value = 'nicht gefunden' %}}
{{%- elif is_number(states(id)) %}}
{{%- set value = states(id, rounded=true, with_unit=true) | replace('.', ',') %}}
{{%- else %}}{{% set value = state_translated(id) %}}
{{%- endif %}}
<tr><td{{{{ '' if value else ' colspan="2"' }}}}>{{{{ row.bezeichnung | e }}}}<br>
<small>{{{{ row.name | e }}}}</small></td>
{{%- if value %}}<td align="right"><b>{{{{ value | e }}}}</b></td>{{% endif %}}</tr>
{{%- endfor %}}
</table>
{{% else %}}
Noch nichts zugeordnet.
{{% endif %}}"""


def settings_page(form: Form, title: str) -> dict:
    """Unterseite mit allen Einstellungen eines Bereichs."""
    entity = summary(form.scope)
    central_page = form.scope == CENTRAL
    # Zentrale Seiten nennen ihren Namen schon in der Kopfzeile.
    cards = [] if central_page else [device_heading(entity, title)]
    if rows := value_rows(form.scope):
        cards.append({"type": "entities", "entities": rows})
    cards += rain_cards() if form.step == "regen" else setting_cards(form)
    attribute = f"geraete_{form.step}" if central_page else "geraete"
    if form.step != "allgemein":
        cards.append(
            {
                "type": "markdown",
                "title": (
                    "Empfänger und Ereignisse"
                    if form.step == "benachrichtigungen"
                    else "Geräte und Sensoren"
                ),
                "content": devices_content(entity, attribute),
            }
        )
    to_integration = {
        "action": "navigate",
        "navigation_path": f"/config/integrations/integration/{P}",
    }
    cards.append(
        tile(
            summary(CENTRAL),
            "Einstellungen der Integration",
            icon="mdi:cog-outline",
            hide_state=True,
            tap_action=to_integration,
            icon_tap_action=to_integration,
            grid_options={"columns": "full"},
        )
    )
    return {
        "title": title,
        "path": f"einstellungen-{form.step}",
        "subview": True,
        "type": "sections",
        "max_columns": 2,
        "sections": [{"type": "grid", "cards": cards}],
    }


def page_tile(step: str, name: str | dict, icon: str, color: str) -> dict:
    """Kachel, die zu einer Unterseite führt und den Stand kurz zusammenfasst."""
    form = FORMS[step]
    entity = summary(form.scope)
    to_page = {"action": "navigate", "navigation_path": f"einstellungen-{step}"}
    extra: dict = {}
    if form.scope != CENTRAL:
        extra["visibility"] = visible_if_any_present([entity])
    return tile(
        entity,
        name,
        icon=icon,
        color=color,
        state_content=step if form.scope == CENTRAL else "state",
        tap_action=to_page,
        icon_tap_action=to_page,
        grid_options={"columns": "full"},
        **extra,
    )


def settings_view() -> dict:
    """Einstieg in alle Einstellungen.

    Drei etwa gleich hohe Spalten, damit auf großen Bildschirmen keine Lücken bleiben.
    """

    def heading(text: str, icon: str) -> dict:
        return {"type": "heading", "heading": text, "icon": icon}

    def devices(prefix: str, icon: str, color: str) -> list[dict]:
        steps = [step for step in FORMS if step.startswith(prefix)]
        return [page_tile(step, {"type": "device"}, icon, color) for step in steps]

    def pages(items: tuple[tuple[str, str, str], ...], color: str) -> list[dict]:
        return [page_tile(step, name, icon, color) for step, name, icon in items]

    usage = [
        tile(
            central("sensor", f"verbrauch_{key}"),
            name,
            icon=icon,
            color="cyan",
            grid_options={"columns": 6},
        )
        for key, name, icon in (
            ("heute", "Heute", "mdi:calendar-today"),
            ("monat", "Dieser Monat", "mdi:calendar-month"),
            ("jahr", "Dieses Jahr", "mdi:calendar-blank-multiple"),
            ("gesamt", "Gesamt", "mdi:sigma"),
        )
    ]
    columns = (
        [
            heading("Kreise", "mdi:sprinkler-variant"),
            *devices("kreis_", "mdi:sprinkler-variant", "green"),
            heading("Wasserverbrauch", "mdi:water"),
            *usage,
        ],
        [
            heading("Fässer", "mdi:barrel"),
            *devices("fass_", "mdi:barrel", "blue"),
            heading("Umpumpen", "mdi:pump"),
            *devices("umpumpen_", "mdi:pump", "teal"),
        ],
        [
            heading("Automatik", "mdi:weather-partly-rainy"),
            *pages(AUTOMATIC, "amber"),
            heading("System", "mdi:cog-outline"),
            *pages(SYSTEM, "blue-grey"),
        ],
    )
    return {
        "title": "Einstellungen",
        "path": "einstellungen",
        "icon": "mdi:cog-outline",
        "type": "sections",
        "max_columns": 3,
        "sections": [{"type": "grid", "cards": cards} for cards in columns],
    }


def settings_pages() -> list[dict]:
    """Alle Unterseiten."""
    titles = {step: name for step, name, _icon in (*AUTOMATIC, *SYSTEM)}
    kinds = {"kreis": "Kreis", "fass": "Fass", "umpumpen": "Umpumpen"}
    pages = []
    for step, form in FORMS.items():
        kind, _, number = step.partition("_")
        title = titles.get(step) or f"{kinds[kind]} {number}"
        pages.append(settings_page(form, title))
    return pages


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
            *settings_pages(),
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
