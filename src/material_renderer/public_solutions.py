"""Lösungen aus dem Quelltext entfernen, bevor etwas öffentlich gerendert oder weitergegeben wird.

Eine Stelle für Lesefassung, HTML-Folien, QMD-Download und Excalidraw-Schülerdeck. Gearbeitet wird
auf dem Quelltext, damit Kürzel und Layout der übrigen Zeilen unverändert bleiben. Lässt sich
etwas nicht sicher entfernen, gibt es einen ValueError statt einer Veröffentlichung.
"""

from __future__ import annotations

import re

_HIDDEN = {"loesung", "lösung", "solution", "mini-auswertung", "content-hidden"}
_FENCE = re.compile(r"^\s*(?:>\s*)*(`{3,}|~{3,})(.*)$")
_DIV = re.compile(r"^\s*:{3,}\s*(.*?)\s*:*\s*$")
_OPEN = re.compile(r"^\[(?:Lösung|Loesung|Erwartungshorizont)(?::[^\]]*)?\]$", re.I)
_CLOSE = re.compile(r"^\[/(?:Lösung|Loesung|Erwartungshorizont)\]$", re.I)
_ROT = re.compile(r"\[Rot(?=\s)", re.I)
_SPAN = re.compile(r"\]\{([^{}\n]*)\}")
_DRAWING = re.compile(r"\[(?:Zeichnung|Modell|Skizze)\b[^\]\n]*\]")
# Inhalt, in dem Klammern nicht zählen: Inline-Code, Formeln und maskierte Zeichen.
_OPAQUE = re.compile(r"(`+)(?:(?!\1).)+?\1|\$\$.+?\$\$|(?<!\\)\$(?!\s)(?:\\.|[^$\\\n])+?\$|\\.", re.S)
_LEFTOVER = re.compile(
    r"\[/?(?:lösung|loesung|erwartungshorizont)\b|\[rot\s|\.(?:loesung|lösung|solution|content-hidden|mini-auswertung)\b"
    r"|\\(?:begin\{)?loesung|#loesung|class\s*=\s*[\"'][^\"']*\b(?:loesung|lösung|solution)\b", re.I)
_INCLUDED = re.compile(r"\{\{<\s*include\b|\.markdown-einbinden\b")


def _hidden(attributes: str) -> bool:
    if not attributes.startswith("{"):
        return attributes.lower() in _HIDDEN
    classes = {name.lower() for name in re.findall(r"(?<![\w-])\.([\w-]+)", attributes)}
    # Sichtbarkeit nach Profil oder Kopfangabe lässt sich hier nicht auswerten.
    conditional = "content-visible" in classes and re.search(r"\b(?:when|unless)-(?:profile|meta)\b", attributes)
    return bool(classes & _HIDDEN or conditional)


def _blocks(text: str) -> list[tuple[bool, str]]:
    """Lösungsblöcke verwerfen. Rückgabe: (ist_code, Abschnitt)."""
    parts: list[tuple[bool, list[str]]] = [(False, [])]
    fence, raw = None, False
    divs, markers = 0, 0      # offene Ebenen innerhalb eines verworfenen Blocks

    def keep(code: bool, line: str) -> None:
        if divs or markers:
            return
        if parts[-1][0] != code:
            parts.append((code, []))
        parts[-1][1].append(line)

    for line in text.splitlines(keepends=True):
        found = _FENCE.match(line.rstrip("\r\n"))
        if fence:
            if raw and not (divs or markers) and re.search(r"loesung|lösung|solution", line, re.I):
                raise ValueError("Lösung in einem Rohblock. Bitte als [Lösung: …] schreiben.")
            keep(True, line)
            if found and found[1].startswith(fence) and not found[2].strip():
                fence = None
            continue
        if found:
            fence, raw = found[1], found[2].strip().startswith("{=")
            keep(True, line)
            continue
        stripped = line.strip()
        if markers:
            markers += bool(_OPEN.match(stripped)) - bool(_CLOSE.match(stripped))
            continue
        div = _DIV.match(line.rstrip("\r\n"))
        if divs:
            if div:
                divs += 1 if div[1] else -1
            continue
        if div and div[1] and _hidden(div[1]):
            divs = 1
            continue
        if _OPEN.match(stripped):
            markers = 1
            continue
        keep(False, line)
    if divs or markers:
        raise ValueError("Ein Lösungsblock ist nicht geschlossen.")
    return [(code, "".join(lines)) for code, lines in parts]


def _mask(text: str) -> str:
    """Gleich lange Fassung, in der Code und Formeln keine Klammern mehr enthalten."""
    return _OPAQUE.sub(lambda m: "x" * len(m[0]), text)


def _partner(masked: str, position: int, step: int) -> int:
    """Gegenstück zur Klammer an `position`, vorwärts (1) oder rückwärts (-1), im selben Absatz."""
    depth = 0
    while 0 <= position < len(masked):
        depth += {"[": 1, "]": -1}.get(masked[position], 0)
        if depth == 0:
            return position
        if masked[position] == "\n" and re.match(r"[ \t]*\r?\n", masked[position + 1:]):
            break
        position += step
    raise ValueError("Lösungsmarkierung mit nicht geschlossener Klammer.")


def _inline(text: str) -> str:
    while found := _ROT.search(masked := _mask(text)):
        end = _partner(masked, found.start(), 1)
        text = text[:found.start()] + text[end + 1:]
    position = 0
    while found := _SPAN.search(masked := _mask(text), position):
        if not _hidden("{" + found[1] + "}"):
            position = found.end()
            continue
        start = _partner(masked, found.start(), -1)
        text = text[:start] + text[found.end():]
        position = start

    def drawing(match):
        arguments = [part for part in match[0][1:-1].split("|")
                     if not re.match(r"\s*(?:loesung|lösung)(?:en)?\s*(?:[=:].*)?$", part, re.I)]
        return "[" + "|".join(arguments).rstrip() + "]"

    return _DRAWING.sub(drawing, text)


def strip_solutions(text: str) -> str:
    result = []
    for code, part in _blocks(text):
        if not code:
            part = _inline(part)
            visible = _OPAQUE.sub(lambda m: "" if m[0].startswith("`") else m[0], part)
            if _LEFTOVER.search(visible):
                raise ValueError("Eine Lösungsmarkierung lässt sich nicht sicher entfernen. "
                                 "Bitte Marker in eine eigene Zeile setzen.")
            if _INCLUDED.search(visible):
                raise ValueError("Eingebundene Dateien lassen sich nicht auf Lösungen prüfen.")
        result.append(part)
    return "".join(result)


def has_solutions(text: str) -> bool:
    try:
        return strip_solutions(text) != text
    except ValueError:
        return True
