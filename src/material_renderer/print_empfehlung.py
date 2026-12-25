"""Materialabhängige Druckempfehlung: einseitig / an der langen / an der kurzen Seite.

Die Entscheidung wird an drei Stellen genutzt:

* beim Bauen: als PDF-Viewer-Preference ``/Duplex`` (Druckdialoge übernehmen das
  als Voreinstellung, sofern sie die Einstellung des PDFs beachten),
* in der Material-UI: als Hinweis am Druckknopf und als Teil des
  ``material:print-started``-Ereignisses,
* in Plugin-Druckwegen: als CUPS-Option ``sides`` für den Direktdruck.

Der Kern trifft damit keine Druck*ausführung*, sondern nur die materialbezogene
Empfehlung; tatsächlich gedruckt wird weiterhin vom Browserdialog oder einem
Plugin-Handler (siehe ``static/print-handlers.js``).
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

import pymupdf

from material_renderer.metadata import pdf_options, read_metadata_fast

EINSEITIG = "one-sided"
LANGE_SEITE = "long-edge"
KURZE_SEITE = "short-edge"
MODI = (EINSEITIG, LANGE_SEITE, KURZE_SEITE)

LABELS = {
    EINSEITIG: "Einseitig",
    LANGE_SEITE: "An der langen Seite",
    KURZE_SEITE: "An der kurzen Seite",
}

# ISO 32000-1, ViewerPreferences/Duplex
PDF_DUPLEX = {
    EINSEITIG: "/None",
    LANGE_SEITE: "/DuplexFlipLongEdge",
    KURZE_SEITE: "/FlipShortEdge",
}

# CUPS/IPP ``sides``
CUPS_SIDES = {
    EINSEITIG: "one-sided",
    LANGE_SEITE: "two-sided-long-edge",
    KURZE_SEITE: "two-sided-short-edge",
}

# Frontmatter-Schreibweisen, die eine Empfehlung explizit überschreiben.
_ALIASES = {
    "einseitig": EINSEITIG, "one-sided": EINSEITIG, "single-sided": EINSEITIG,
    "simplex": EINSEITIG, "none": EINSEITIG, "false": EINSEITIG, "no": EINSEITIG,
    "lang": LANGE_SEITE, "lange seite": LANGE_SEITE, "long": LANGE_SEITE,
    "long-edge": LANGE_SEITE, "two-sided-long-edge": LANGE_SEITE,
    "duplexfliplongedge": LANGE_SEITE,
    "kurz": KURZE_SEITE, "kurze seite": KURZE_SEITE, "short": KURZE_SEITE,
    "short-edge": KURZE_SEITE, "two-sided-short-edge": KURZE_SEITE,
    "flipshortedge": KURZE_SEITE,
}

_FOLIEN_MERKMALE = ("folie", "folien", "slide", "slides", "präsentation", "praesentation", "deck")


def _alias(value: object) -> str | None:
    if isinstance(value, bool):
        # ``duplex: true`` bedeutet nur „zweiseitig erlaubt“, die Bindung
        # richtet sich dann weiterhin nach dem Seitenformat.
        return EINSEITIG if value is False else None
    if not isinstance(value, (str, int, float)):
        return None
    return _ALIASES.get(str(value).strip().casefold().replace("_", "-"))


def _vorgabe(metadata: Mapping) -> str | None:
    """Explizite Frontmatter-Vorgabe, z. B. ``print: kurz`` oder ``duplex: false``."""
    for key in ("print", "druck", "duplex"):
        if key not in metadata:
            continue
        value = metadata[key]
        if isinstance(value, Mapping):
            value = value.get("modus") or value.get("mode") or value.get("sides") or value.get("side")
        modus = _alias(value)
        if modus:
            return modus
    return None


def _ist_folie(metadata: Mapping) -> bool:
    """Folien/decks werden einseitig gedruckt (Durchscheinen auf Transparentpapier)."""
    text = " ".join(str(metadata.get(key) or "") for key in ("kind", "template", "type", "format"))
    optionen = pdf_options(metadata)
    text += " " + " ".join(str(value) for value in optionen.values() if isinstance(value, (str, Mapping)))
    text += " " + str(optionen.get("template") or "")
    text = text.casefold()
    return any(merkmal in text for merkmal in _FOLIEN_MERKMALE)


def _seitenformat(pdf_path: Path) -> tuple[str, int]:
    """Richtung der Seiten: ``hoch``, ``quer``, ``quadratisch`` oder ``gemischt``."""
    with pymupdf.open(pdf_path) as document:
        seiten = document.page_count
        richtungen = set()
        for nummer in range(seiten):
            rect = document.load_page(nummer).rect
            if rect.width > rect.height * 1.02:
                richtungen.add("quer")
            elif rect.height > rect.width * 1.02:
                richtungen.add("hoch")
            else:
                richtungen.add("quadratisch")
    if len(richtungen) > 1:
        return "gemischt", seiten
    return (richtungen.pop() if richtungen else "unbekannt"), seiten


def empfehlung(pdf_path: Path | str, *, source_path: Path | str | None = None,
               metadata: Mapping | None = None) -> dict:
    """Empfiehlt eine Druckbindung für das Material hinter ``pdf_path``.

    ``source_path`` (QMD) liefert Frontmatter; ``metadata`` kann stattdessen
    direkt übergeben werden (z. B. aus dem Dokumentindex).
    """
    pdf_path = Path(pdf_path)
    if metadata is None and source_path is not None:
        source = Path(source_path)
        if source.is_file() and source.suffix.lower() in {".qmd", ".md"}:
            try:
                metadata = read_metadata_fast(source.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                metadata = {}
    metadata = metadata or {}
    ausrichtung, seiten = _seitenformat(pdf_path)

    quelle: str
    grund: str
    if (vorgabe := _vorgabe(metadata)) is not None:
        modus, quelle, grund = vorgabe, "vorgabe", "im Material ausdrücklich vorgegeben"
    elif _ist_folie(metadata):
        modus, quelle, grund = EINSEITIG, "materialart", "Folien werden einseitig gedruckt"
    elif seiten <= 1:
        modus, quelle, grund = EINSEITIG, "seitenzahl", "nur eine Seite – Duplex ist wirkungslos"
    elif ausrichtung == "gemischt":
        modus, quelle, grund = EINSEITIG, "seitenformat", "gemischte Seitenformate – einseitig ist am sichersten"
    elif ausrichtung == "quer":
        modus, quelle, grund = KURZE_SEITE, "seitenformat", "Querformat – Umblättern an der kurzen Seite"
    elif ausrichtung == "quadratisch":
        modus, quelle, grund = LANGE_SEITE, "seitenformat", "quadratische Seiten – lange Seite ist unkritisch"
    else:
        modus, quelle, grund = LANGE_SEITE, "seitenformat", "Hochformat – Umblättern an der langen Seite"

    return {
        "modus": modus,
        "label": LABELS[modus],
        "grund": grund,
        "quelle": quelle,
        "ausrichtung": ausrichtung,
        "seiten": seiten,
        "pdfDuplex": PDF_DUPLEX[modus],
        "cupsSides": CUPS_SIDES[modus],
    }


def set_pdf_duplex(pdf_path: Path | str, modus: str) -> bool:
    """Setzt die Viewer-Preference ``/Duplex`` im PDF (best effort).

    Vorhandene Viewer-Preferences bleiben erhalten; bereits gesetztes ``/Duplex``
    wird ersetzt. Gibt ``False`` zurück, wenn das PDF nicht beschreibbar ist.
    """
    if modus not in PDF_DUPLEX:
        raise ValueError(f"Unbekannter Druckmodus: {modus}")
    pfad = Path(pdf_path)
    try:
        with pymupdf.open(pfad) as document:
            katalog = document.pdf_catalog()
            art, aktuell = document.xref_get_key(katalog, "ViewerPreferences")
            wert = PDF_DUPLEX[modus]
            if art == "dict" and aktuell.strip().startswith("<<"):
                inhalt = aktuell.strip()[2:-2].strip()
                if re.search(r"/Duplex\b", inhalt):
                    inhalt = re.sub(r"/Duplex\s*/[^\s/<>\[\]]+", f"/Duplex {wert}", inhalt)
                else:
                    inhalt = f"{inhalt} /Duplex {wert}".strip()
                neu = f"<< {inhalt} >>"
            else:
                neu = f"<< /Duplex {wert} >>"
            document.xref_set_key(katalog, "ViewerPreferences", neu)
            if os.environ.get("SOURCE_DATE_EPOCH") is not None:
                document.save(
                    pfad, incremental=True, no_new_id=True,
                    encryption=pymupdf.PDF_ENCRYPT_KEEP,
                )
            else:
                document.saveIncr()
        return True
    except (OSError, RuntimeError, ValueError, pymupdf.FileDataError):
        return False


def apply_empfehlung(pdf_path: Path | str, *, source_path: Path | str | None = None,
                     metadata: Mapping | None = None) -> dict:
    """Empfehlung ermitteln und als PDF-Viewer-Preference schreiben."""
    empfehlungsergebnis = empfehlung(pdf_path, source_path=source_path, metadata=metadata)
    empfehlungsergebnis["viewerPreferencesGesetzt"] = set_pdf_duplex(pdf_path, empfehlungsergebnis["modus"])
    return empfehlungsergebnis
