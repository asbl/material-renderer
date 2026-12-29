"""Quell-Syntax für Rechen- und Layoutbausteine, unabhängig von der Vorlagenfassung."""
from pathlib import Path
import os
import re

FILTER = Path(__file__).with_name("bausteine.lua")
MARKERS = re.compile(
    r":{3,}[^\n]*\b(?:schritttabelle|ziffernkarten|versionsmarke|antworttabelle)\b|\.baustein\b|^[ \t]*(?:- )?\[Zeichnung\s|\[[Aa]bstand\s+füllend|^[ \t]*`{3,}[^\n]*\.stellenrechnung\b|\\platz\b|\[[Aa]bstand\s+-|^(?:-[ \t]+|[ \t]+)\[Rechengitter\b",
    re.MULTILINE,
)


def catalog_dirs(support):
    """Private Katalogeinträge (MATERIAL_PRIVATE_DIR) gehen den eingebauten vor."""
    private = os.environ.get("MATERIAL_PRIVATE_DIR") or "_local"
    return [Path(support) / private / "templates/zeichnungen", Path(support) / "templates/zeichnungen"]


def configure(inputs):
    if MARKERS.search(inputs.text) and FILTER not in inputs.filters:
        inputs.filters.insert(0, FILTER)
