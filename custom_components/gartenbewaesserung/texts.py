"""Deutsche Formatierung von Zahlen und Zeiten für Meldungen."""

from __future__ import annotations

from datetime import datetime

from homeassistant.util import dt as dt_util

from .const import WEEKDAY_NAMES


def number(value: float, digits: int = 1) -> str:
    """Zahl mit deutschem Dezimal- und Tausendertrennzeichen, ohne Null am Ende."""
    text = f"{value:,.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text == "-0":
        text = "0"
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def liters(value: float | None, digits: int = 1) -> str:
    """Wassermenge als Text."""
    return "unbekannt" if value is None else f"{number(value, digits)} Liter"


def duration(seconds: float) -> str:
    """Laufzeit in Minuten, unter einer Minute in Sekunden."""
    total = round(seconds)
    if total < 60:
        return f"{total} Sekunden"
    minutes, rest = divmod(total, 60)
    text = f"{minutes} Minute" if minutes == 1 else f"{minutes} Minuten"
    return f"{text} {rest} Sekunden" if rest else text


def clock(seconds: float) -> str:
    """Restzeit als mm:ss beziehungsweise h:mm:ss."""
    minutes, secs = divmod(max(0, round(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def date_time(value: datetime) -> str:
    """Zeitpunkt mit Datum, zum Beispiel „So 27.12.2026, 05:15 Uhr“."""
    local = dt_util.as_local(value)
    return f"{WEEKDAY_NAMES[local.weekday()][:2]} {local:%d.%m.%Y, %H:%M} Uhr"


def moment(value: datetime | None) -> str:
    """Zeitpunkt als „Mittwoch, 06:00 Uhr“, ab einer Woche mit Datum."""
    if value is None:
        return "nicht geplant"
    local = dt_util.as_local(value)
    day = WEEKDAY_NAMES[local.weekday()]
    if (local.date() - dt_util.now().date()).days >= 7:
        day = f"{day}, {local:%d.%m.%Y}"
    return f"{day}, {local:%H:%M} Uhr"
