"""Gemeinsame Prüfung von ``SOURCE_DATE_EPOCH`` für Bundle, Worker und PDF."""

from __future__ import annotations

import os

MAX_EPOCH = 253_402_300_799  # 9999-12-31T23:59:59Z, spätere Zeitpunkte lehnt Typst ab


def validated_epoch(value: str | None) -> str | None:
    """Normalisierter UNIX-Zeitstempel oder ``None``, wenn keiner gesetzt ist."""
    if value is None:
        return None
    if not value or not value.isascii() or not value.isdigit() or len(value) > 20:
        raise ValueError("SOURCE_DATE_EPOCH muss ein nichtnegativer UNIX-Zeitstempel sein.")
    if int(value) > MAX_EPOCH:
        raise ValueError("SOURCE_DATE_EPOCH ist außerhalb des unterstützten Bereichs.")
    return str(int(value))


def source_date_epoch() -> int | None:
    value = validated_epoch(os.environ.get("SOURCE_DATE_EPOCH"))
    return None if value is None else int(value)
