"""Conservative conversions of isolated Typst layout fences around Markdown."""
from __future__ import annotations

import re
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path

from material_renderer.filesystem import atomic_write_text
from material_renderer.frontmatter import split_frontmatter


@dataclass(frozen=True)
class Replacement:
    start: int
    end: int
    label: str
    markdown: str


_LENGTH = r"\d+(?:\.\d+)?(?:mm|cm|pt)"
_WIDTH = rf"(?:{_LENGTH}|\d+(?:\.\d+)?fr)"
_GRID = re.compile(rf"#grid\(columns: \(({_WIDTH}), *({_WIDTH})\), gutter: ({_LENGTH})(, align: horizon)?, \[")
_COLUMNS = re.compile(rf"#columns\(2, gutter: ({_LENGTH})\)\[")
_CENTER = re.compile(rf"#align\(center, block\(width: ({_LENGTH})\)\[")
_MERK = re.compile(r'#merk\("([^"\\\n]+)"\)\[')
_FENCE = re.compile(r"^( *)(`{3,}|~{3,})([^\r\n]*)(?=\r?$)", re.M)


def _tokens(text):
    parts = split_frontmatter(text)
    start = len(text) - len(parts.body) if parts else 0
    masked = re.sub(r"<!--[\s\S]*?(?:-->|\Z)", lambda match: re.sub(r"[^\r\n]", " ", match[0]), text[start:])
    masked = text[:start] + masked
    fences = _FENCE.finditer(masked, start)
    for opening in fences:
        closing = next((item for item in fences if item[2].startswith(opening[2]) and not item[3].strip()), None)
        if closing is None:
            return
        if opening[3].strip() != "{=typst}" or opening[1] != closing[1]:
            continue
        lines = text[opening.end():closing.start()].strip().splitlines()
        if len(lines) == 1 or (len(lines) == 2 and lines[0] == "])" and _GRID.fullmatch(lines[1].strip())):
            for line in lines:
                yield opening.start(), closing.end(), opening[1], line.strip()
        else:
            yield opening.start(), closing.end(), opening[1], None


def _div(body, options, indent):
    size = max((len(marker) + 1 for marker in re.findall(r"^ *(:{3,})", body, re.M)), default=3)
    fence = ":" * size
    return textwrap.indent(f"{fence} {{.{options}}}\n\n{body}\n\n{fence}", indent)


def replacements(text: str) -> list[Replacement]:
    if "{=typst}" not in text:
        return []
    tokens = list(_tokens(text))
    changes = []
    index = 0
    while index < len(tokens):
        start, end, indent, command = tokens[index]
        index += 1
        if command == "#pagebreak()":
            changes.append(Replacement(start, end, "Seitenumbruch", indent + "[Seitenumbruch]"))
            continue
        if not command:
            continue
        grid = _GRID.fullmatch(command)
        columns = _COLUMNS.fullmatch(command)
        center = _CENTER.fullmatch(command)
        merk = _MERK.fullmatch(command)
        if not (grid or columns or center or merk):
            continue
        expected = ["])" if grid or center else "]"]
        if grid or columns:
            expected.insert(0, "], [" if grid else "#colbreak()")
        following = tokens[index:index + len(expected)]
        if [(token[2], token[3]) for token in following] != [(indent, item) for item in expected]:
            continue
        cells = []
        for boundary, stop, _, _ in following:
            cells.append(textwrap.dedent(text[end:boundary].strip("\r\n")).rstrip())
            end = stop
        if not all(cells):
            continue
        if grid or columns:
            options = (f'aufgabenraster breiten="{grid[1]},{grid[2]}" spaltenabstand="{grid[3]}"'
                       if grid else f'aufgabenraster spalten="2" spaltenabstand="{columns[1]}"')
            if grid and grid[4]:
                options += ' ausrichtung="mitte"'
            body = "\n\n".join("- " + textwrap.indent(cell, "  ")[2:] for cell in cells)
        else:
            options = f'asset-center breite="{center[1]}"' if center else f'merke titel="{merk[1]}"'
            body = cells[0]
        changes.append(Replacement(start, end, options, _div(body, options, indent)))
        index += len(expected)
    shared = {(first[0], first[1]) for first, second in zip(tokens, tokens[1:]) if first[0] == second[0]}
    for start, end in shared:
        if any(change.start == start for change in changes) != any(change.end == end for change in changes):
            return []
    return changes


def convert(text: str, changes: list[Replacement]) -> str:
    result = []
    cursor = 0
    newline = "\r\n" if "\r\n" in text else "\n"
    for change in changes:
        result.append(text[cursor:change.start] if cursor <= change.start else newline * 2)
        result.append(change.markdown.replace("\r\n", "\n").replace("\n", newline))
        cursor = change.end
    return "".join(result) + text[cursor:]


def migrate(source: Path, original: str, candidate: str, render, build_dir: Path) -> list[int]:
    from material_renderer.layout import compare_pdf_layout

    build_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build_dir, prefix=".shortcuts-") as temporary:
        reference = Path(temporary) / "reference.pdf"
        proposed = Path(temporary) / "candidate.pdf"
        render(original, reference)
        render(candidate, proposed)
        report = compare_pdf_layout(reference, proposed)
    before, after = report["page_count"]
    differences = [page["page"] for page in report["pages"] if not (
        page["text_equal"] and page["raster_equal"] and page["size_pt"][0] == page["size_pt"][1])]
    differences.extend(range(min(before, after) + 1, max(before, after) + 1))
    if differences:
        return differences

    def unchanged():
        if source.read_bytes() != original.encode("utf-8"):
            raise ValueError("Quelle während des Vergleichs geändert; nicht überschrieben.")

    atomic_write_text(source, candidate, before_replace=unchanged)
    return []
