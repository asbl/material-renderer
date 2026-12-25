"""HTML-Foliensatz fuer Praesentations-QMDs — Folien online praesentierbar.

Die Render-Pipeline ist dieselbe wie bei public_html (neutrale Lesefassung:
keine Autorangaben, MathML-Mathe, eingebettete Ressourcen, Scanner gegen
externe und aktive Inhalte). Zusaetzlich wird die Lesefassung an den
Ueberschriften `#`/`##` in einzelne Folien geteilt — dieselbe Semantik wie
slide-pages.lua (Typst-PDF) und excalideck/outline.py (Deck-Generator) — und
mit einem schlanken Viewer versehen: Tastaturnavigation, Folienzaehler,
Deep-Link ueber #folie-N, Druckansicht zeigt alle Folien. Keine externen
Ressourcen, keine Abhaengigkeiten.

Die Navigation wird als separate lokale JavaScript-Datei ausgeliefert.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from material_renderer.publication_assets import public_html

VIEWER_CSS = """
html, body { margin: 0; padding: 0; max-width: none; }
body { background: #1d1d1d; color: #f5f5f5; font-family: "Noto Sans", sans-serif; }
body.bereit section.folie { display: none; }
section.folie { box-sizing: border-box; min-height: 100vh; padding: 5vmin 6vmin 14vmin; }
body.bereit section.folie.aktiv { display: block; }
section.folie h1, section.folie h2 { color: #ffd75e; line-height: 1.2; }
section.folie img { max-width: 100%; max-height: 70vh; }
section.folie table { border-collapse: collapse; }
section.folie th, section.folie td { border: 1px solid #666; padding: 0.3em 0.6em; }
nav.folien-navigation { position: fixed; bottom: 0; left: 0; right: 0; display: flex; gap: .4em; flex-wrap: wrap;
  align-items: center; justify-content: center; padding: 0.5em; background: rgba(0, 0, 0, 0.8); }
nav.folien-navigation button { font-size: 1.1em; padding: 0.25em 1.2em; cursor: pointer; }
nav.folien-navigation span { min-width: 5em; text-align: center; }
@media print {
  body { background: white; color: black; }
  body.bereit section.folie, body.bereit section.folie.aktiv { display: block; min-height: auto; page-break-after: always; }
  nav.folien-navigation { display: none; }
}
"""

VIEWER_JS = """
(function () {
  var folien = Array.prototype.slice.call(document.querySelectorAll('section.folie'));
  if (!folien.length) { return; }
  var zaehler = document.getElementById('folien-zaehler');
  document.body.classList.add('bereit');
  var index = 0;
  var touch;
  document.addEventListener('touchstart', function(e) {
    touch = e.touches.length === 1 ? e.touches[0] : null;
  }, {passive: true});
  document.addEventListener('touchend', function(e) {
    if (!touch || (window.visualViewport && visualViewport.scale > 1)) return;
    var dx = e.changedTouches[0].clientX - touch.clientX;
    var dy = e.changedTouches[0].clientY - touch.clientY;
    if (Math.abs(dx) > Math.max(60, Math.abs(dy) * 2)) zeige(index + (dx < 0 ? 1 : -1));
    touch = null;
  });
  var full = document.getElementById('folie-vollbild');
  full.hidden = !document.fullscreenEnabled;
  full.onclick = function() {
    if (document.fullscreenElement) document.exitFullscreen();
    else document.documentElement.requestFullscreen();
  };
  var zoom = 100;
  function scale(delta) {
    zoom = Math.min(200, Math.max(60, zoom + delta));
    document.body.style.fontSize = zoom + '%';
  }
  document.getElementById('folie-plus').onclick = function() { scale(10); };
  document.getElementById('folie-minus').onclick = function() { scale(-10); };
  function zeige(i) {
    window.scrollTo(0, 0);
    index = Math.max(0, Math.min(folien.length - 1, i));
    folien.forEach(function (f, j) { f.classList.toggle('aktiv', j === index); });
    if (zaehler) { zaehler.textContent = (index + 1) + ' / ' + folien.length; }
    if (window.history && history.replaceState) { history.replaceState(null, '', '#folie-' + (index + 1)); }
  }
  document.addEventListener('keydown', function (e) {
    if (e.ctrlKey || e.metaKey || e.altKey || (e.target.tagName === 'BUTTON' && e.key === ' ')) return;
    if (e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === ' ') { e.preventDefault(); zeige(index + 1); }
    else if (e.key === 'ArrowLeft' || e.key === 'PageUp') { e.preventDefault(); zeige(index - 1); }
    else if (e.key === 'Home') { e.preventDefault(); zeige(0); }
    else if (e.key === 'End') { e.preventDefault(); zeige(folien.length - 1); }
  });
  document.getElementById('folie-zurueck').addEventListener('click', function () { zeige(index - 1); });
  document.getElementById('folie-weiter').addEventListener('click', function () { zeige(index + 1); });
  var start = parseInt((location.hash || '').replace('#folie-', ''), 10);
  zeige(isNaN(start) ? 0 : start - 1);
})();
"""

VIEWER_FILE = "folien-" + hashlib.sha256(VIEWER_JS.encode()).hexdigest()[:16] + ".js"
VOID = set("area base br col embed hr img input link meta param source track wbr".split())

NAV_HTML = ('<nav class="folien-navigation">'
            '<button id="folie-zurueck" type="button">&#9664;</button>'
            '<span id="folien-zaehler"></span>'
            '<button id="folie-weiter" type="button">&#9654;</button>'
            '<button id="folie-minus" aria-label="Verkleinern">−</button>'
            '<button id="folie-plus" aria-label="Vergrößern">+</button>'
            '<button id="folie-vollbild">Vollbild</button></nav>')


class _FolienSplit(HTMLParser):
    """Teilt den Body an direkten h1/h2-Kindern in <section class="folie"> — die
    Foliengrenzen wie slide-pages.lua (Header level <= 2) und outline.py.

    Inhalt vor der ersten Ueberschrift wird als Cover-Folie ausgegeben; ein
    Dokument ganz ohne Ueberschriften bleibt eine einzelne Folie."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.ausgabe = []
        self.tiefe = 0            # offene Elemente innerhalb des Body (Direktkind = 0)
        self.im_body = False
        self.folie_offen = False
        self.nummer = 0
        self.puffer = []          # Body-Inhalt vor der ersten Folie (Cover-Kandidat)
        self.hat_inhalt = False

    def _emit(self, text):
        if self.im_body and not self.folie_offen:
            self.puffer.append(text)
        else:
            self.ausgabe.append(text)

    def _oeffne_folie(self, cover=False):
        self.nummer += 1
        klasse = "folie cover" if cover else "folie"
        self.ausgabe.append(f'<section class="{klasse}" id="folie-{self.nummer}">')
        self.folie_offen = True
        self.puffer = []
        self.hat_inhalt = False

    def _schliesse_folie(self):
        if self.folie_offen:
            self.ausgabe.append("</section>")
            self.folie_offen = False

    def _cover_abschliessen(self):
        """Gepufferten Vorspann als Cover-Folie ausgeben (Puffer vor dem Reset sichern)."""
        cover = self.puffer
        self._oeffne_folie(cover=True)
        self.ausgabe.extend(cover)
        self._schliesse_folie()

    def handle_decl(self, decl):
        self.ausgabe.append(f"<!{decl}>")

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.im_body = True
            self.ausgabe.append(self.get_starttag_text())
            return
        if tag in VOID:
            self.handle_startendtag(tag, attrs)
            return
        if self.im_body and self.tiefe == 0 and tag in ("h1", "h2"):
            if not self.folie_offen:
                if self.hat_inhalt:
                    self._cover_abschliessen()
                self.puffer = []
                self.hat_inhalt = False
            self._schliesse_folie()
            self._oeffne_folie()
            self.hat_inhalt = True
            self.ausgabe.append(self.get_starttag_text())
            self.tiefe += 1
            return
        if self.im_body:
            self.tiefe += 1
            if not self.folie_offen:
                self.hat_inhalt = True
        self._emit(self.get_starttag_text())

    def handle_startendtag(self, tag, attrs):
        if self.im_body and not self.folie_offen:
            self.hat_inhalt = True
        self._emit(self.get_starttag_text())

    def handle_endtag(self, tag):
        if tag == "body":
            if self.folie_offen:
                self._schliesse_folie()
            elif self.hat_inhalt:
                self._cover_abschliessen()
            self.ausgabe.append(NAV_HTML)
            self.ausgabe.append(f'<script src="{VIEWER_FILE}"></script>')
            self.ausgabe.append("</body>")
            self.im_body = False
            return
        if tag == "head":
            self.ausgabe.append(f"<style>{VIEWER_CSS}</style>")
        self._emit(f"</{tag}>")
        if self.im_body and self.tiefe > 0:
            self.tiefe -= 1

    def handle_data(self, data):
        if self.im_body and not self.folie_offen and data.strip():
            self.hat_inhalt = True
        self._emit(data)

    def handle_comment(self, data):
        pass  # Keine internen Kommentare veröffentlichen.

    def handle_entityref(self, name):
        self._emit(f"&{name};")

    def handle_charref(self, name):
        self._emit(f"&#{name};")

    def handle_pi(self, data):
        self._emit(f"<?{data}>")


def splitte_folien(html: str) -> str:
    """Foliensatz-HTML: Lesefassung in Folien geteilt, Viewer injiziert."""
    split = _FolienSplit()
    split.feed(html)
    split.close()
    return "".join(split.ausgabe)


def folien_html(root, source) -> Path:
    """HTML-Foliensatz unter build/folien/<pfad>.html rendern.

    Rendert ueber public_html (neutrale, gepruefte Lesefassung) und teilt das
    Ergebnis in Folien mit Viewer. Bei einem Fehler bleibt eine vorhandene
    Fassung unveraendert. Rueckgabe: Zielpfad.
    """
    root, source = Path(root).resolve(), Path(source).resolve()
    rel = source.relative_to(root)
    neutral = public_html(root, source)
    folien = splitte_folien(neutral.read_text(encoding="utf-8"))
    dest = root / "build/folien" / rel.with_suffix(".html")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / dest.name
        staged.write_text(folien, encoding="utf-8")
        script = staged.with_name(VIEWER_FILE)
        script.write_text(VIEWER_JS, encoding="utf-8")
        os.replace(script, dest.with_name(VIEWER_FILE))
        os.replace(staged, dest)
    return dest
