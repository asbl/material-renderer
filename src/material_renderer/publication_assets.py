"""Öffentliche Fassungen: neutrale PDFs mit gleichem Layout, HTML, Quelle und Deck ohne private Inhalte."""
from __future__ import annotations

import json
import os
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
import tempfile

from material_renderer import template_roots
from material_renderer.metadata import read_metadata, template_value
from material_renderer.template_updates import review_before_build

_LABEL = re.compile(r'(?m)^(#let (?:design-name|kopf-attribution)\s*=\s*).+$')
_FONT = re.compile(r'(?m)^(#let (?:[\w-]+-)?(?:title|heading)-font\s*=\s*)\("[^\n]+$')


# Only template calls are private. Pandoc inserts the body and its images afterwards.
_IMAGE = re.compile(r'(?<![\w.-])(?<!set )(?<!let )image(?=\s*\()')
PUBLIC_ART = "#let publication-art(..args) = hide(image(..args))\n"


def asset_rules():
    path = template_roots.private_root() / "publication-assets.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def neutral_template(text, rules=None):
    rules = rules or {}
    text = _IMAGE.sub('publication-art', text)
    text = _LABEL.sub(r'\1""', text)
    if not rules.get("keep_heading_font"):
        text = _FONT.sub(r'\1("Material Outfit", "Noto Sans", "Liberation Sans")', text)
    text = re.sub(r'(?m)^(#let slide-heading-ink = ).*$', r'\1rgb("#172033")', text)
    for name in rules.get("hide_functions", []):
        text = text.replace(f"#let {name}(", f"#let {name}(..args) = none\n#let private-{name}(")
    for label in rules.get("remove", []):
        text = text.replace(label, "")
    for old, new in rules.get("replace", {}).items():
        text = text.replace(old, new)
    return text


def needs_neutral(root, text):
    meta = read_metadata(text)
    name = Path(template_value(text) or '').name
    support = Path(root) / 'src/support'
    return bool(meta.get('public-variant') or
                template_roots.private_dirname() in Path(str(meta.get('template-release', ''))).parts or
                (name and (template_roots.private_templates(support) / name).is_file()))


def public_pdf(root, source, original=None):
    """Render a separate managed PDF. Never substitute the print copy after a failure."""
    from material_renderer.builds import BuildService
    root, source = Path(root).resolve(), Path(source).resolve()
    rel = source.relative_to(root)
    text = source.read_text(encoding='utf-8')
    if not needs_neutral(root, text):
        if original is None:
            raise ValueError(f'Kein Original für {rel}')
        return Path(original)
    review_before_build(root, source, interactive=False)
    dest = root / 'build/neutral' / rel.with_suffix('.pdf')
    dest.parent.mkdir(parents=True, exist_ok=True)
    service = BuildService(root, subprocess.run)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / dest.name
        service.build_document(source, snapshot={'text': text}, comparison_pdf=staged, public=True)
        if source.read_text(encoding='utf-8') != text:
            raise ValueError(f'Quelle während des Exports geändert: {rel}')
        os.replace(staged, dest)
    return dest


# Personenbezogene Kopfangaben, die eine öffentliche Lesefassung nicht mitnehmen darf.
PRIVATE_HTML_METADATA = frozenset({"author", "authors", "autor", "autorin", "email", "institute", "affiliation"})
# Eine öffentliche Lesefassung lädt nichts nach und enthält keinen aktiven Inhalt
# (Datenschutz der Schüler). Eine CSP der Auslieferung ist im Repo nicht belegt —
# diese Prüfung ist die Garantie. Geprüft wird das geparste HTML statt des Rohtextes:
# Text in <code>/<pre> und eingebettete data:-URIs (außer data:text/html) werden so
# nicht für externe Aufrufe gehalten, und href-basierte Aufrufe (Stylesheet,
# Basis-URL, SVG-Bilder, Meta-Refresh) werden ebenfalls erkannt.
_EXTERNAL_START = re.compile(r'(?:https?:)?//', re.IGNORECASE)
_ACTIVE_URL = re.compile(r'^\s*(?:javascript|vbscript):|^\s*data:text/html', re.IGNORECASE)
_CSS_EXTERNAL = re.compile(r'url\(\s*["\']?\s*(?:https?:)?//|@import\s+(?:url\(\s*)?["\']?\s*(?:https?:)?//',
                           re.IGNORECASE)
_REFRESH_EXTERNAL = re.compile(r'url\s*=\s*["\']?\s*(?:https?:)?//', re.IGNORECASE)
# Attribute, deren Wert beim Laden der Seite automatisch abgerufen wird.
_LOADING_ATTRS = frozenset({'src', 'poster', 'data', 'action', 'background', 'xlink:href'})
# URL-tragende Attribute, in denen außerdem aktive Schemata (javascript:, data:text/html)
# verboten sind — auch in anklickbaren Links.
_URL_ATTRS = _LOADING_ATTRS | {'href', 'formaction'}
# Anklickbare Links sind keine automatischen Aufrufe und bleiben erlaubt.
_CLICKABLE_HREF_TAGS = frozenset({'a', 'area'})


def _external_start(value):
    return bool(_EXTERNAL_START.match(value.strip().lstrip('\'"').lstrip()))


def _verschachtelt(finding, kontext):
    """Findings aus rekursiv geprüftem HTML (srcdoc) mit Kontext versehen."""
    if finding.startswith('aktiv '):
        return 'aktiv ' + kontext + ' (' + finding[6:] + ')'
    return kontext + ' (' + finding + ')'


class _ExternalScan(HTMLParser):
    """Findet die erste Stelle mit externem oder aktivem Inhalt.

    Findings für aktive Inhalte beginnen mit 'aktiv ', damit public_html
    zwischen den beiden Fehlermeldungen unterscheiden kann."""

    def __init__(self, tiefe=0):
        super().__init__(convert_charrefs=True)
        self.finding = None
        self._in_style = False
        self._style_chunks = []
        self._tiefe = tiefe

    def handle_starttag(self, tag, attrs):
        self._scan(tag, attrs)
        if tag == 'style':
            self._in_style = True

    def handle_endtag(self, tag):
        if tag == 'style' and self._in_style:
            self._in_style = False
            self._scan_css(''.join(self._style_chunks), '<style>')
            self._style_chunks = []

    def handle_data(self, data):
        if self._in_style:
            self._style_chunks.append(data)

    def finish(self):
        if self._in_style:   # nicht geschlossenes <style> am Dokumentende
            self._scan_css(''.join(self._style_chunks), '<style>')

    def _scan(self, tag, attrs):
        if self.finding:
            return
        if set((dict(attrs).get("class") or "").split()) & {"notes", "speaker-notes", "private",
                                                            "loesung", "lösung", "solution"}:
            self.finding = "privat " + tag
            return
        if tag == 'script':
            self.finding = 'aktiv <script>'
            return
        attr_map = dict(attrs)
        for name, value in attrs:
            if value is None or self.finding:
                continue
            if name.startswith('on') and len(name) > 2:
                self.finding = f'aktiv <{tag} {name}>'
            elif name in _URL_ATTRS and _ACTIVE_URL.match(value):
                self.finding = f'aktiv <{tag} {name}>'
            elif name == 'srcdoc':
                self._scan_srcdoc(tag, value)
            elif name == 'href':
                if tag not in _CLICKABLE_HREF_TAGS and _external_start(value):
                    self.finding = f'<{tag} href>'
            elif name in _LOADING_ATTRS:
                if _external_start(value):
                    self.finding = f'<{tag} {name}>'
            elif name == 'srcset':
                for candidate in value.split(','):
                    url = candidate.strip().split(None, 1)[0] if candidate.strip() else ''
                    if url and _external_start(url):
                        self.finding = f'<{tag} srcset>'
                        break
            elif name == 'style':
                self._scan_css(value, f'<{tag} style>')
            elif (tag == 'meta' and name == 'content'
                  and (attr_map.get('http-equiv') or '').strip().lower() == 'refresh'):
                if _REFRESH_EXTERNAL.search(value):
                    self.finding = '<meta refresh>'

    def _scan_css(self, text, where):
        if not self.finding and _CSS_EXTERNAL.search(text):
            self.finding = where

    def _scan_srcdoc(self, tag, value):
        """srcdoc ist selbst HTML — rekursiv prüfen, tiefenbegrenzt."""
        if self._tiefe >= 3:
            self.finding = 'aktiv <iframe srcdoc (zu tief verschachtelt)>'
            return
        sub = _ExternalScan(tiefe=self._tiefe + 1)
        sub.feed(value)
        sub.close()
        sub.finish()
        if sub.finding:
            self.finding = _verschachtelt(sub.finding, f'<{tag} srcdoc>')


def external_resource(html):
    """Erste Stelle mit externem oder aktivem Inhalt, oder None.

    Findings für aktive Inhalte beginnen mit 'aktiv '."""
    scanner = _ExternalScan()
    scanner.feed(html)
    scanner.close()
    scanner.finish()
    return scanner.finding


class PublicationError(ValueError):
    def __init__(self, category, message):
        super().__init__(message)
        self.category = category


def checked_html(html, rel):
    html = re.sub(r"<!--.*?(?:-->|\Z)", "", html, flags=re.S)
    finding = external_resource(html)
    if finding:
        if finding.startswith("privat "):
            raise PublicationError("private", f"HTML-Fassung enthält private Blöcke: {rel}")
        if finding.startswith("aktiv "):
            raise PublicationError("active", f"HTML-Fassung enthält aktive Inhalte ({finding[6:]}): {rel}")
        raise PublicationError("external", f"HTML-Fassung lädt externe Inhalte nach ({finding}): {rel}")
    return html


def public_html(root, source):
    """Öffentliche HTML-Lesefassung unter build/neutral/<pfad>.html rendern.

    Dieselbe Pipeline wie die HTML-Ausgabe neben dem PDF (render_html), aber ohne
    private Vorlage, ohne Autorangaben, ohne PDF-Link, ohne Nachladen aus dem Netz
    und ohne aktive Inhalte (Script, Event-Handler, javascript:-URLs).
    Bei einem Fehler bleibt eine vorhandene Fassung unverändert.
    """
    from material_renderer.builds import BuildService
    from material_renderer.pandoc_latex import render_html, resolve_pandoc
    root, source = Path(root).resolve(), Path(source).resolve()
    rel = source.relative_to(root)
    text = source.read_text(encoding='utf-8')
    service = BuildService(root, subprocess.run)
    inputs = resolve_pandoc(root, source, service.render_text(source, text), public=True)
    if inputs is None:
        raise ValueError(f'Keine HTML-Fassung möglich (Format nicht unterstützt): {rel}')
    from material_renderer.public_solutions import strip_solutions
    inputs.text = strip_solutions(inputs.text)
    inputs.html = dict(inputs.html or {})  # None → {} : render_html ruft options.get auf
    inputs.metadata = {k: v for k, v in inputs.metadata.items() if k.lower() not in PRIVATE_HTML_METADATA}
    dest = root / 'build/neutral' / rel.with_suffix('.html')
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / dest.name
        # Vor dem Einbetten prüfen, solange die ursprünglichen URLs noch sichtbar sind.
        for embed in (False, True):
            result = render_html(inputs, source, staged, dest, None, service.run_process,
                                 service.render_environment(text), 300, embed=embed)
            if result.returncode or not staged.is_file() or not staged.stat().st_size:
                raise ValueError(f'HTML-Fassung fehlgeschlagen: {rel}\n{(result.stdout or "")[-2000:]}')
            html = checked_html(staged.read_text(encoding="utf-8"), rel)
        if source.read_text(encoding='utf-8') != text:
            raise ValueError(f'Quelle während des Exports geändert: {rel}')
        staged.write_text(html, encoding="utf-8")
        os.replace(staged, dest)
    return dest


_PRIVATE_MARKER = re.compile(r"(?:\.|:::\s*|class=[\"'])(?:notes|private|speaker-notes)\b")


def has_private_blocks(text):
    return bool(_PRIVATE_MARKER.search(text))


def public_body(body):
    """Erhalte unverändertes Markdown ohne private Blöcke, sonst denselben Filter wie im HTML anwenden."""
    if not has_private_blocks(body):
        return body
    result = subprocess.run(
        [os.environ.get("PANDOC", "pandoc"), "-f", "markdown+tex_math_single_backslash",
         "-t", "markdown", "--wrap=none", "--lua-filter", str(Path(__file__).with_name("public_content.lua"))],
        input=body, text=True, capture_output=True, timeout=60, check=False)
    if result.returncode or has_private_blocks(result.stdout):
        raise ValueError("Private Blöcke konnten nicht sicher entfernt werden.")
    return result.stdout


def public_qmd(source: Path) -> str:
    """Nur nach Freigabe: Lesetext ohne interne Kopfzeilen und HTML-Kommentare."""
    import yaml
    from material_renderer.metadata import split_frontmatter
    from material_renderer.public_solutions import strip_solutions

    text = source.read_text(encoding="utf-8")
    parts = split_frontmatter(text)
    if parts:
        metadata = yaml.safe_load(parts.header) or {}
        public = {key: metadata[key] for key in ("title", "subtitle", "lang", "lizenz")
                  if isinstance(metadata.get(key), str)}
        text = public_body(strip_solutions(parts.body))
        if public:
            text = "---\n" + yaml.safe_dump(public, allow_unicode=True) + "---\n" + text
    elif text.lstrip("\ufeff").startswith("---"):
        raise ValueError(f"Unvollständiger QMD-Kopf: {source.name}")
    else:
        text = public_body(strip_solutions(text))
    return re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.S)


# Rot ist im Unterrichtsmaterial die Lösungsfarbe (Deck-Generator und Excalidraw-Palette).
_SOLUTION_INK = {"#c62828", "#e03131"}


def public_deck(root, source):
    """Schülerdeck unter build/excalideck/ aus der bereinigten Quelle erzeugen.

    Das Lehrkraftdeck bleibt unberührt. Handschriftliche Anmerkungen darin werden nicht übernommen,
    weil sich nicht erkennen lässt, ob sie Lösungen sind."""
    from excalideck.generator import generate_deck
    root, source = Path(root).resolve(), Path(source).resolve()
    dest = root / "build/excalideck" / source.relative_to(root).with_suffix(".excalidraw")
    return generate_deck(source, output_path=dest, force=True, public=True)


def check_linked_deck(source: Path, deck: Path) -> None:
    """Ein handgepflegtes Deck lässt sich nicht bereinigen: nur ohne erkennbare Lösungen freigeben."""
    from material_renderer.public_solutions import has_solutions

    if has_solutions(source.read_text(encoding="utf-8")):
        raise ValueError(f"{source.name}: Die Quelle enthält Lösungen, das verknüpfte Deck lässt sich nicht "
                         "bereinigen. Ohne `deck:` wird ein Schülerdeck erzeugt.")
    elements = json.loads(deck.read_text(encoding="utf-8")).get("elements", [])
    if any(not e.get("isDeleted") and str(e.get("strokeColor", "")).lower() in _SOLUTION_INK for e in elements):
        raise ValueError(f"{source.name}: Das verknüpfte Deck enthält rote Einträge (Lösungsfarbe). "
                         "Bitte entfernen oder andere Farbe wählen.")


def publication_signature(builds, source: Path) -> str:
    import hashlib
    text = source.read_text(encoding="utf-8")
    digest = hashlib.sha256(builds.render_signature(source, text).encode())
    digest.update(text.encode())
    for name in ("publication_assets.py", "public_solutions.py", "folien_html.py", "html_raw_typst.lua", "public_content.lua"):
        path = Path(__file__).with_name(name)
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()
