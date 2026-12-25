# material-renderer

Eigenständige Rendering-Engine für QMD- und Markdown-Dokumente. Sie bündelt den
bisher in der Materialwerkstatt liegenden `BuildService`, die Pandoc-/Typst-/LaTeX-
Adapter, Lua-Filter, Vorlagen und öffentlichen Schrift- und Bildressourcen. Apps
sollen diese Engine einbinden, statt einen zweiten Markdown- oder PDF-Renderer zu
pflegen.

## Voraussetzungen

- Python 3.12 oder neuer
- `pandoc` und abhängig vom Dokument `typst` oder eine LaTeX-Distribution
- für TikZ-Assets zusätzlich `pdflatex` und `pdftocairo`

## Python-Nutzung

```python
from pathlib import Path
import subprocess
from material_renderer.builds import BuildService

root = Path("/pfad/zum/projekt").resolve()
source = root / "unterricht" / "ab_beispiel.qmd"
result = BuildService(root, subprocess.run).build_document(source)
print(result.pdf_path, result.html_path)
```

Die Quelle muss innerhalb von `root` liegen. Der Build schreibt wie bisher unter
`build/pdf/` und `build/artefakte/`; vorhandene Ausgaben werden erst nach erfolgreicher
Prüfung ersetzt. `MATERIAL_RENDERER_SUPPORT` kann auf einen eigenen `src/support`-
Bestand zeigen. Ohne diese Variable nutzt die Engine die paketierten öffentlichen
Ressourcen. Private `_local`-Inhalte werden nicht mitveröffentlicht.

Die Materialwerkstatt importiert dieselben Implementierungen über ihre bisherigen
`material_core`-Module. Diese Module sind nur noch Kompatibilitäts-Aliase; es gibt
keine zweite Python- oder Lua-Renderer-Kopie.

## Renderpakete

`material_renderer.bundle` transportiert eine bereinigte QMD-Datei, erlaubte Assets
und ein deklaratives Renderprofil:

```python
from material_renderer.bundle import build_bundle, bundle_source, extract_bundle

paket = build_bundle(root, source)
text = bundle_source(paket)                 # portable QMD für einen Editor
quelle, manifest = extract_bundle(paket, leerer_arbeitsordner, text)
```

Das ZIP-Schema heißt bei Bundles ohne `teilbarkeit` weiterhin `material-renderer.bundle/1`.
Bundles mit einem `teilbarkeit`-Profil werden als `material-renderer.bundle/2`
geschrieben; der Reader akzeptiert beide Versionen, lehnt `teilbarkeit` in Version 1
aber ausdrücklich ab. Alle Einträge werden auf Pfade, Duplikate, Symlinks, Größe und
SHA-256 geprüft. Das Profil erlaubt nur öffentliche Templates, eine feste
Filter-Allowlist und primitive Layout-Optionen. Beim Bearbeiten werden `format`,
`filters`, `execute`, `template-release` und andere aktive Metadaten aus dem Text
entfernt und durch das geprüfte Profil ersetzt.

`teilbarkeit` ist eine strikt validierte, deklarative Profilerweiterung. Die
vorhandene `division_tasks`-/`configure`-Implementierung bleibt der einzige
Aufgabengenerator; es gibt keine zweite Generatorlogik im Bundle-Adapter. Die
Optionen `version` und `startwert` sind erforderlich, `anzahl=5`, `bis=60` und
`stufe=1` werden normalisiert. Unbekannte oder ungültige Optionen werden abgelehnt.
Der Bearbeitungstext muss inhaltlich exakt mit dem normalisierten Profil
übereinstimmen; fehlende, veränderte oder ungültige Editorangaben werden nicht
still ersetzt.

Öffentliche Standardvorlagen ersetzen nicht freigegebene private Vorlagen; das wird
im Profil als Warnung sichtbar. Private Includes und Filter werden ebenfalls nicht
kopiert. Fehlende Bilder, externe Ressourcen, ausführbare Codezellen, rohe verschachtelte
Quellen und Abhängigkeiten außerhalb des Arbeitsbereichs führen zu einem ausdrücklichen
Fehler. So wird kein Layout stillschweigend beschädigt und kein `_local`-Bestand
veröffentlicht.

## Interner HTTP-Dienst

Installation und Start erfolgen in derselben Python-Umgebung:

```bash
python -m pip install -e '.[service]'
export MATERIAL_RENDERER_TOKEN='eine-lange-zufällige-signatur'
python -m material_renderer.service
```

Der Dienst lauscht standardmäßig auf `127.0.0.1:18108`. Ein externer Bind erfordert
explizit `MATERIAL_RENDERER_ALLOW_REMOTE=1` und sollte nur in einem abgeschotteten
internen Netz erfolgen. `MATERIAL_RENDERER_TOKEN_FILE` liest das Token aus einer
Secret-Datei. `MATERIAL_RENDERER_TIMEOUT` (1–300 s) und
`MATERIAL_RENDERER_CONCURRENCY` (1–8) begrenzen die Arbeit.

`GET /health` liefert nur Dienstname und Version. `POST /v1/render` verlangt
`Authorization: Bearer <token>` und ein JSON-Objekt:

```json
{
  "bundle": "<base64-ZIP>",
  "text": "<bearbeitete QMD>",
  "output": "html oder pdf"
}
```

Die Antwort enthält `content` (HTML-Text oder base64-PDF) und Profil-`warnings`.
Jeder Request erhält einen frischen Worker-Prozess und Wegwerf-Arbeitsbereich. Die
Worker-Umgebung wird neu aufgebaut statt vererbt; Token, `LD_LIBRARY_PATH` und andere
Elternvariablen werden nicht übergeben. Nur ausdrücklich freigegebene öffentliche
Renderer-Ressourcen und optional `MATERIAL_RENDERER_TEXMF_HOME` werden lesen zugelassen.
TeX-Schreib- und Cachepfade liegen im temporären Verzeichnis. Ein vorhandenes
`~/texmf` wird **nicht** automatisch übernommen: Benötigen die öffentlichen
Vorlagen lokale TeX-Pakete, muss deren Wurzel ausdrücklich über
`MATERIAL_RENDERER_TEXMF_HOME` freigegeben werden; andernfalls scheitert der
PDF-Build mit einer Fehlermeldung, statt stillschweigend auf private Pakete
zuzugreifen.

### Reproduzierbare Builds

`SOURCE_DATE_EPOCH` ist eine optionale, ausdrücklich weitergereichte
Reproduktionsvorgabe. Der Worker akzeptiert nur nichtnegative ASCII-UNIX-Zeitstempel
bis zum Ende des Jahres 9999 (`253_402_300_799`, spätere lehnt Typst ab), normalisiert führende Nullen und meldet ungültige
Werte als kontrollierten `ValueError`; `build_bundle` prüft gleich und meldet `BundleError`. Ohne die Variable bleibt der bisherige
Build-Pfad unverändert.

Mit gesetzter Variable verwendet Typst den festen Erstellungszeitpunkt. ZIP-Einträge
erhalten einen auf den ZIP-Bereich 1980–2107 begrenzten Zeitstempel und werden
unabhängig von Datei-mtimes geschrieben; dadurch ist auch Epoch 0 zulässig. Bei der
PDF-Nachbearbeitung für `/Duplex` bleibt die vorhandene Dokument-ID mit
`no_new_id=True` erhalten. Es werden weder PDF-IDs nachträglich ersetzt noch
`/StructTreeRoot`, `/MarkInfo` oder andere Barrierefreiheits-Tags deaktiviert.
Die Byte-Gleichheit wurde für denselben Renderer-, Programm- und
Abhängigkeitstand durch echte Offline-/Worker-/HTTP-Vergleiche nachgewiesen; aus
`SOURCE_DATE_EPOCH` allein folgt sie nicht.

Limits: 32 MiB komprimiertes ZIP, 64 MiB entpackter Inhalt, 500 Dateien, 512 KiB
Bearbeitungstext, 80 MiB Ausgabe, 48 MiB HTTP-Request und 300 s pro Render.

Classroom konfiguriert den Client mit `OM_RENDERER_URL`, `OM_RENDERER_TOKEN` oder
`OM_RENDERER_TOKEN_FILE` und optional `OM_RENDERER_TIMEOUT`. Plain HTTP ist ohne
`OM_RENDERER_ALLOW_PRIVATE=1` nur auf Loopback erlaubt. Classroom selbst importiert
diese Engine nicht und führt kein Pandoc, Typst, LaTeX, QMD oder Paketcode aus.

## Grenze zur Anwendung

Die Engine führt Dokument-Builds aus, aber keine Benutzeranmeldung, Job- oder
Release-Verwaltung oder Classroom-Zugriffsprüfung. Der HTTP-Dienst ist eine interne
Verarbeitungsgrenze, keine Sandbox für beliebige fremde Quelltexte. Öffentliche
Freigaben, Eigentümerprüfung und CSRF bleiben Aufgabe der aufrufenden Anwendung.

## Entwicklung

```bash
python -m pip install -e '.[test,service]'
pytest
# Falls die Vorlagen lokale TeX-Pakete benötigen:
MATERIAL_RENDERER_TEXMF_HOME=/pfad/zu/texmf pytest
```

Die Tests enthalten echte LaTeX- und Typst-Builds sowie HTML-/PDF-Aufrufe über den
isolierten Worker. In der T3-Umgebung ist `env -u LD_LIBRARY_PATH` nötig; Browsertests
verwenden `/usr/bin/chromium`.

## Repository und feste Pins

Der Quellcode liegt unter <https://github.com/asbl/material-renderer>. Anwendungen
sollen einen vollständigen Commit festpinnen, damit Renderer und aufrufende Apps
gemeinsam aktualisiert werden:

```
material-renderer @ https://github.com/asbl/material-renderer/archive/<commit>.tar.gz
```

Die Paketversion allein ist keine Veröffentlichungsfreigabe. Tags, Releases und der
Einsatz in einer produktiven Umgebung werden getrennt beschlossen.
