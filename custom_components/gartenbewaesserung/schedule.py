"""Berechnung der Startzeiten."""

from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, datetime, time, timedelta, tzinfo


def next_start(
    now: datetime,
    times: Collection[time],
    weekdays: Collection[int],
    tz: tzinfo,
) -> datetime | None:
    """Nächsten Termin nach „now“ in UTC berechnen.

    Der Umweg über UTC löst die Zeitumstellung auf: Eine im Frühjahr nicht
    vorhandene Uhrzeit (02:30) wird zu 03:30 Uhr, eine im Herbst doppelte Uhrzeit
    gilt nur beim ersten Mal.
    """
    if not times or not weekdays:
        return None
    today = now.astimezone(tz).date()
    # Bis Tag 8, falls der einzige Termin heute schon vorbei ist.
    for offset in range(9):
        day = today + timedelta(days=offset)
        if day.weekday() not in weekdays:
            continue
        candidates = (
            datetime.combine(day, start, tzinfo=tz).astimezone(UTC) for start in times
        )
        upcoming = [candidate for candidate in candidates if candidate > now]
        if upcoming:
            return min(upcoming)
    return None
