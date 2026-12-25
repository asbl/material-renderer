"""Private Arbeitsblattvarianten und reproduzierbare Teilbarkeitsaufgaben."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import tempfile

LEVELS = ("basis", "standard", "erweiterung")
FILTER = Path(__file__).with_name("variants.lua")
MARKERS = re.compile(r":{3,}[^\n]*(?:\bvariante\s*=|\b(?:musterantwort|teilbarkeit|variantenaufgabe)\b)")


def division_tasks(options):
    """Eine feste Sortierung hält die Zahlenfolge über Python-Versionen hinweg stabil."""
    if not isinstance(options, dict) or set(options) - {"version", "startwert", "anzahl", "bis", "stufe"}:
        raise ValueError("Teilbarkeit erwartet version, startwert und optional anzahl, bis, stufe.")
    seed, count, maximum, level = (options.get("startwert"), options.get("anzahl", 5),
                                    options.get("bis", 60), options.get("stufe", 1))
    if (any(type(n) is not int for n in (options.get("version"), seed, count, maximum, level))
            or options["version"] != 1 or not 1 <= count <= 50 or not 10 <= maximum <= 1000 or level not in (1, 2)):
        raise ValueError("Teilbarkeit braucht Version 1, ganzzahligen Startwert, 1–50 Aufgaben, bis 10–1000 und Stufe 1 oder 2.")
    pairs = [(n, d) for d in range(2, 6 if level == 1 else 13) for n in range(d + 1, maximum + 1)]
    if count > len(pairs):
        raise ValueError("Zahlenraum für diese Anzahl zu klein.")
    pairs.sort(key=lambda pair: hashlib.sha256(f"teilbarkeit:1:{seed}:{pair[0]}:{pair[1]}".encode()).digest())
    return [(n, d, *divmod(n, d)) for n, d in pairs[:count]]


def configure(inputs, level="standard", answers=False):
    if level not in LEVELS:
        raise ValueError("Unbekannte Arbeitsblattvariante.")
    if not MARKERS.search(inputs.text):
        return
    if FILTER not in inputs.filters:
        inputs.filters.insert(0, FILTER)
    meta = inputs.metadata
    meta["mw-lines"] = any(path.name == "exam.lua" for path in inputs.filters)
    meta["mw-level"] = level
    meta["mw-answers"] = answers
    meta.pop("mw-exercises", None)
    if "teilbarkeit" in meta:
        tasks = division_tasks(meta["teilbarkeit"])
        meta["mw-exercises"] = [dict(n=str(n), d=str(d), q=str(q), r=str(r)) for n, d, q, r in tasks]


def previews(builds, source, text, directory):
    if not MARKERS.search(text):
        raise ValueError("Keine Variantenblöcke gefunden. Bitte zuerst die QMD markieren.")
    directory.mkdir(parents=True, exist_ok=True)
    outputs = []
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        for level in LEVELS:
            for answers in (False, True):
                name = level + ("-loesung" if answers else "") + ".pdf"
                signature = builds.render_signature(source, text, variant=level, answers=answers)
                target = directory / signature / name
                staged = Path(tmp) / name
                builds.build_document(source, snapshot={"text": text}, comparison_pdf=staged,
                                      variant=level, answers=answers)
                outputs.append((staged, target))
        for staged, target in outputs:
            target.parent.mkdir(exist_ok=True)
            staged.replace(target)
    return [target for _, target in outputs]
