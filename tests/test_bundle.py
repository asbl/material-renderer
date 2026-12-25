from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import subprocess
import zipfile
from pathlib import Path

import pytest

from material_renderer.builds import BuildService
from material_renderer.bundle import (
    SCHEMA,
    SCHEMA_V2,
    BundleError,
    build_bundle,
    bundle_source,
    extract_bundle,
    read_manifest,
    sanitize_text,
    validate_profile,
)
from material_renderer.variants import division_tasks
from material_renderer.publication_assets import public_html

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _source(root: Path, *, engine="pdf", template="latex-template.tex", body="") -> Path:
    source = root / "unterricht" / "ab.qmd"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(
        f"---\ntitle: Test\nauthor: Privat\nformat:\n  {engine}:\n    template: {template}\n"
        + ("    pdf-engine: pdflatex\n" if engine == "pdf" else "")
        + "---\n# Aufgabe\n\nFormel $x^2$\n\n"
        + body
        + "\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n::: {.solution}\nGEHEIM\n:::\n",
        encoding="utf-8",
    )
    return source


def test_bundle_ist_portabel_und_rendert_pdf_und_html(tmp_path):
    root = tmp_path / "werkstatt"
    source = _source(root, body="![Bild](bild.png)")
    (source.parent / "bild.png").write_bytes(PNG)

    data = build_bundle(root, source)
    manifest = read_manifest(data)
    portable = bundle_source(data)
    assert "GEHEIM" not in portable
    assert "Privat" not in portable
    assert str(root) not in portable
    assert "/home/" not in portable
    assert manifest["files"]["unterricht/bild.png"] == hashlib.sha256(PNG).hexdigest()

    workspace = tmp_path / "worker"
    rendered_source, _ = extract_bundle(data, workspace, portable.replace("# Aufgabe", "# Geändert"))
    assert "# Geändert" in rendered_source.read_text(encoding="utf-8")
    result = BuildService(workspace, subprocess.run).build_document(rendered_source)
    assert result.returncode == 0
    assert result.pdf_path is not None and result.pdf_path.stat().st_size > 1000
    html_path = public_html(workspace, rendered_source)
    html = html_path.read_text(encoding="utf-8")
    assert "<math" in html
    assert "<table" in html
    assert "data:image" in html
    assert "GEHEIM" not in html


def test_typst_bundle_rendert_mit_derselben_engine(tmp_path):
    root = tmp_path / "werkstatt"
    source = _source(root, engine="typst", template="worksheet-mini.typst")
    data = build_bundle(root, source)
    workspace = tmp_path / "worker"
    rendered_source, _ = extract_bundle(data, workspace)
    result = BuildService(workspace, subprocess.run).build_document(rendered_source)
    assert result.returncode == 0
    assert result.pdf_path is not None and result.pdf_path.stat().st_size > 1000
    assert "<math" in public_html(workspace, rendered_source).read_text(encoding="utf-8")


def test_bearbeitung_kann_keine_filter_oder_templates_einschleusen(tmp_path):
    root = tmp_path / "werkstatt"
    source = _source(root)
    data = build_bundle(root, source)
    manifest = read_manifest(data)
    malicious = """---
title: Geändert
format:
  pdf:
    template: ../../geheim.tex
filters:
  - ../../geheim.lua
execute:
  echo: true
---
# Neu

```{python}
print('darf nicht laufen')
```
"""
    with pytest.raises(BundleError, match="Codezellen"):
        sanitize_text(malicious, manifest["profile"])
    safe = malicious.replace("```{python}\nprint('darf nicht laufen')\n```", "Text")
    cleaned = sanitize_text(safe, manifest["profile"])
    assert "geheim.lua" not in cleaned
    assert "../../geheim.tex" not in cleaned
    assert "execute:" not in cleaned
    assert "latex-template.tex" in cleaned


def test_externe_ressourcen_werden_abgelehnt(tmp_path):
    root = tmp_path / "werkstatt"
    source = _source(root)
    profile = read_manifest(build_bundle(root, source))["profile"]
    for url in ("https://example.invalid/x.png", "ftp://example.invalid/x.png", "file:///etc/passwd"):
        with pytest.raises(BundleError, match="externe Ressourcen"):
            sanitize_text(f"# Bild\n\n![]({url})\n", profile)
    embedded = sanitize_text("# Bild\n\n![](data:image/png;base64,iVBORw0KGgo=)\n", profile)
    assert "data:image/png;base64" in embedded


def test_private_vorlage_wird_nicht_kopiert_und_hat_fallback(tmp_path):
    root = tmp_path / "werkstatt"
    source = _source(root, engine="typst", template="private-geheim.typst")
    private = root / "src" / "support" / "_local" / "templates" / "private-geheim.typst"
    private.parent.mkdir(parents=True)
    private.write_text("#let secret = true\n", encoding="utf-8")
    data = build_bundle(root, source)
    manifest = read_manifest(data)
    assert manifest["profile"]["options"]["template"] == "worksheet-mini.typst"
    assert any("Standardvorlage" in warning for warning in manifest["profile"]["warnings"])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert all("geheim" not in name and "_local" not in name for name in archive.namelist())


def test_privates_include_wird_mit_warnung_durch_oeffentlichen_standard_ersetzt(tmp_path):
    root = tmp_path / "werkstatt"
    root.mkdir()
    source = root / "ab.qmd"
    source.write_text("""---
title: Förderblatt
format:
  pdf:
    template: latex-template.tex
    include-in-header: foerder-header.tex
---
# Aufgabe
""", encoding="utf-8")
    private = root / "src/support/_local/templates/foerder-header.tex"
    private.parent.mkdir(parents=True)
    private.write_text("% privat", encoding="utf-8")
    profile = read_manifest(build_bundle(root, source))["profile"]
    assert profile["includes"]["include-in-header"] == "exam-header.tex"
    assert any("Include ausgelassen" in warning for warning in profile["warnings"])


def test_aktive_layoutmetadaten_werden_als_warnung_sichtbar(tmp_path):
    root = tmp_path / "werkstatt"
    root.mkdir()
    source = root / "ab.qmd"
    source.write_text("""---
title: Versioniert
template-release: src/support/template-releases/latex-template/v8.json
template-context: src/support/template-releases/contexts/privat.json
format:
  pdf:
    template: latex-template.tex
    font-paths:
      - src/support/_local/fonts
---
# Aufgabe
""", encoding="utf-8")
    data = build_bundle(root, source)
    warnings = read_manifest(data)["profile"]["warnings"]
    assert any("template-release" in warning for warning in warnings)
    assert any("template-context" in warning for warning in warnings)
    assert any("font-paths" in warning for warning in warnings)
    _, manifest = extract_bundle(data, tmp_path / "worker",
                                 "---\ntemplate-context: andere.json\n---\n# Neu\n")
    assert any("template-context" in warning for warning in manifest["profile"]["warnings"])


def test_zip_traversal_und_veraenderte_hashes_werden_abgelehnt(tmp_path):
    root = tmp_path / "werkstatt"
    source = _source(root, body="![Bild](bild.png)")
    (source.parent / "bild.png").write_bytes(PNG)
    data = build_bundle(root, source)

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(entries["manifest.json"])
    manifest["files"]["../escape.png"] = hashlib.sha256(PNG).hexdigest()
    entries["manifest.json"] = json.dumps(manifest).encode()
    entries["../escape.png"] = PNG
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    with pytest.raises(BundleError, match="Unsicherer Pfad"):
        read_manifest(output.getvalue())

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    output = io.BytesIO()
    with pytest.warns(UserWarning, match="Duplicate name"):
        with zipfile.ZipFile(output, "w") as archive:
            for name, payload in entries.items():
                archive.writestr(name, payload)
            archive.writestr("manifest.json", entries["manifest.json"])
    with pytest.raises(BundleError, match="Doppelte Dateinamen"):
        read_manifest(output.getvalue())

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    entries["unterricht/bild.png"] = b"veraendert"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    with pytest.raises(BundleError, match="Prüfsumme"):
        extract_bundle(output.getvalue(), tmp_path / "worker")


def _teilbarkeit_source(root: Path, options="{version: 1, startwert: 10, anzahl: 2, bis: 60, stufe: 1}") -> Path:
    source = root / "unterricht" / "ab.qmd"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(
        "---\ntitle: Teilbarkeit\nteilbarkeit: " + options + "\n"
        "format:\n  typst:\n    template: worksheet-mini.typst\n---\n"
        "# Aufgabe\n\n::: {#tasks .teilbarkeit}\n:::\n",
        encoding="utf-8",
    )
    return source


def test_teilbarkeit_profile_is_v2_and_generates_tasks(tmp_path):
    root = tmp_path / "werkstatt"
    source = _teilbarkeit_source(root)
    data = build_bundle(root, source)
    manifest = read_manifest(data)
    assert manifest["schema"] == SCHEMA_V2
    assert manifest["renderer"] == 2
    assert manifest["profile"]["teilbarkeit"] == {
        "version": 1, "startwert": 10, "anzahl": 2, "bis": 60, "stufe": 1,
    }
    portable = bundle_source(data)
    assert "teilbarkeit:" in portable

    workspace = tmp_path / "worker"
    rendered, _ = extract_bundle(data, workspace, portable)
    html = public_html(workspace, rendered).read_text(encoding="utf-8")
    first = division_tasks(manifest["profile"]["teilbarkeit"])[0]
    assert f"Ist {first[0]} durch {first[1]} teilbar?" in html


def test_bundle_without_teilbarkeit_remains_v1(tmp_path):
    root = tmp_path / "werkstatt"
    source = _source(root, engine="typst", template="worksheet-mini.typst")
    manifest = read_manifest(build_bundle(root, source))
    assert manifest["schema"] == SCHEMA
    assert manifest["renderer"] == 1
    assert "teilbarkeit" not in manifest["profile"]


@pytest.mark.parametrize("options", [
    "{version: 1, startwert: 10, anzahl: 0, bis: 60, stufe: 1}",
    "{version: 1, startwert: 10, anzahl: 2, bis: 60, stufe: 1, execute: true}",
    "{version: 1, startwert: '10', anzahl: 2, bis: 60, stufe: 1}",
])
def test_invalid_teilbarkeit_options_are_rejected(tmp_path, options):
    source = _teilbarkeit_source(tmp_path / "werkstatt", options)
    with pytest.raises(BundleError, match="teilbarkeit"):
        build_bundle(tmp_path / "werkstatt", source)


def test_teilbarkeit_profile_cannot_be_downgraded_or_edited(tmp_path):
    root = tmp_path / "werkstatt"
    source = _teilbarkeit_source(root)
    data = build_bundle(root, source)
    manifest = read_manifest(data)
    with pytest.raises(BundleError, match="bundle/2"):
        validate_profile(manifest["profile"], schema=SCHEMA)

    portable = bundle_source(data)
    with pytest.raises(BundleError, match="übereinstimmen"):
        extract_bundle(data, tmp_path / "edited", portable.replace("startwert: 10", "startwert: 11", 1))

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    downgraded = json.loads(entries["manifest.json"])
    downgraded["schema"] = SCHEMA
    entries["manifest.json"] = json.dumps(downgraded).encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    with pytest.raises(BundleError, match="bundle/2"):
        read_manifest(output.getvalue())


def test_teilbarkeit_defaults_are_normalized(tmp_path):
    root = tmp_path / "werkstatt"
    source = _teilbarkeit_source(root, "{version: 1, startwert: 10}")
    manifest = read_manifest(build_bundle(root, source))
    assert manifest["profile"]["teilbarkeit"] == {
        "version": 1, "startwert": 10, "anzahl": 5, "bis": 60, "stufe": 1,
    }


@pytest.mark.parametrize("epoch", ["", " 5", "-1", "ungueltig", "253402300800"])
def test_invalid_source_date_epoch_is_a_bundle_error(tmp_path, monkeypatch, epoch):
    root = tmp_path / "werkstatt"
    source = _source(root, engine="typst", template="worksheet-mini.typst")
    monkeypatch.setenv("SOURCE_DATE_EPOCH", epoch)
    with pytest.raises(BundleError, match="SOURCE_DATE_EPOCH"):
        build_bundle(root, source)


def test_source_date_epoch_makes_bundle_reproducible(tmp_path, monkeypatch):
    root = tmp_path / "werkstatt"
    source = _source(root, body="![Bild](bild.png)")
    asset = source.parent / "bild.png"
    asset.write_bytes(PNG)
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "0")

    first = build_bundle(root, source)
    os.utime(source, (1, 1))
    os.utime(asset, (2, 2))
    second = build_bundle(root, source)

    assert first == second
    with zipfile.ZipFile(io.BytesIO(first)) as archive:
        assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in archive.infolist())
