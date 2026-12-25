"""Pro Request isolierter Renderer-Prozess.

Der HTTP-Dienst startet dieses Modul mit ``python -I -m``.  Die Engine wird
erst nach der Vorbereitung des Support-Verzeichnisses importiert; dadurch
zeigen alle Template-/Filterpfade in den Wegwerf-Arbeitsbereich.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Mapping

from material_renderer.reproducible import validated_epoch


def prepare_support(target: Path) -> Path:
    """Kopiert ausschließlich öffentliche Laufzeitressourcen in ``target``."""
    package = Path(__file__).resolve().parent
    source = package / "support"
    target = Path(target).resolve()
    target.mkdir(parents=True, exist_ok=True)
    if any(target.iterdir()):
        raise RuntimeError("Support-Ziel ist nicht leer.")

    def copy_file(source_path: Path, destination: Path, *, allowed: Path | None = None) -> None:
        allowed = allowed or source
        if (source_path.is_symlink()
                or not source_path.resolve().is_relative_to(allowed.resolve())):
            raise RuntimeError("Unsichere Renderer-Ressource.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_path, destination)

    def copy_tree(name: str) -> None:
        directory = source / name
        if not directory.is_dir():
            raise RuntimeError(f"Renderer-Ressource fehlt: {name}")
        for path in directory.rglob("*"):
            if path.is_symlink():
                raise RuntimeError("Symlink in Renderer-Ressourcen.")
            if path.is_file():
                copy_file(path, target / path.relative_to(source))

    for name in ("templates", "filters", "fonts/static"):
        copy_tree(name)
    for name in ("builtin-templates.json", "fonts/static-manifest.json"):
        path = source / name
        if path.is_file():
            copy_file(path, target / name)
    designs = package / "template-designs.json"
    design_target = target.parent / "material_core" / "template-designs.json"
    if designs.is_file():
        copy_file(designs, design_target, allowed=package)
    return design_target


def _clean_environment(workspace: Path, support: Path, designs: Path, timeout: int,
                       *, create: bool = True, texmf_home: str | None = None,
                       source_date_epoch: str | None = None) -> dict[str, str]:
    """Kleine, explizit erlaubte Umgebung für Pandoc und die Engine."""
    package_src = Path(__file__).resolve().parent.parent
    texmf_home = texmf_home or os.environ.get("MATERIAL_RENDERER_TEXMF_HOME")
    source_date_epoch = validated_epoch(
        source_date_epoch if source_date_epoch is not None else os.environ.get("SOURCE_DATE_EPOCH")
    )
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(workspace / "home"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TMPDIR": str(workspace / "tmp"),
        "PYTHONPATH": str(package_src),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "MATERIAL_RENDERER_SUPPORT": str(support),
        "MATERIAL_RENDERER_DESIGNS": str(designs),
        "MATERIAL_PRIVATE_DIR": "_local",
        "MATERIAL_RENDER_TIMEOUT": str(timeout),
        "MATERIAL_RENDER_LOCK_TIMEOUT": str(min(timeout, 30)),
        "TEXMFVAR": str(workspace / "texmf-var"),
        "TEXMFCONFIG": str(workspace / "texmf-config"),
        "XDG_CACHE_HOME": str(workspace / "cache"),
    }
    if source_date_epoch is not None:
        env["SOURCE_DATE_EPOCH"] = source_date_epoch
    if texmf_home:
        # Nur der ausdrücklich freigegebene Paketbaum wird gelesen.  TeX
        # schreibt weiterhin nach TEXMFVAR/TEXMFCONFIG im Wegwerfordner.
        env["TEXMFHOME"] = texmf_home
        env["MATERIAL_RENDERER_TEXMF_HOME"] = texmf_home
    for variable, default in (("PANDOC", "pandoc"), ("TYPST", "typst"),
                              ("PDFLATEX", "pdflatex"), ("LUALATEX", "lualatex"),
                              ("XELATEX", "xelatex"), ("PDFTOCAIRO", "pdftocairo")):
        executable = shutil.which(default, path=env["PATH"])
        if executable:
            env[variable] = executable
    if create:
        for name in ("home", "tmp", "texmf-var", "texmf-config", "cache"):
            (workspace / name).mkdir(parents=True, exist_ok=True)
    return env


def _validate_dependencies(workspace: Path, source: Path, text: str) -> None:
    """Prüft dieselbe Abhängigkeitsmenge vor jedem eigentlichen Build."""
    from material_renderer.builds import BuildService
    from material_renderer.bundle import BundleError

    sink: set[Path] = set()
    BuildService(workspace, subprocess.run).render_signature(
        source, text, dependency_sink=sink, include_project_config=False,
    )
    package = Path(__file__).resolve().parent
    support = Path(os.environ["MATERIAL_RENDERER_SUPPORT"]).resolve()
    for dependency in sink:
        resolved = dependency.resolve()
        if resolved.is_relative_to(package.resolve()) or resolved.is_relative_to(support):
            continue
        if not resolved.is_relative_to(workspace.resolve()):
            raise BundleError("Eine Abhängigkeit liegt außerhalb des Render-Arbeitsbereichs.")
        if resolved != source.resolve() and resolved.suffix.lower() in {
            ".qmd", ".md", ".lua", ".py", ".js", ".tex", ".typ", ".typst", ".yml", ".yaml", ".json",
        }:
            raise BundleError(f"Ausführbare oder verschachtelte Abhängigkeit ist nicht erlaubt: {resolved.name}")
        if not resolved.is_file():
            raise BundleError(f"Eine benötigte Datei fehlt: {resolved.name}")


def render_request(request: Mapping, workspace: Path, *, timeout: int = 300) -> dict:
    """Führt genau einen validierten Request in ``workspace`` aus."""
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    if any(workspace.iterdir()):
        raise ValueError("Der Worker-Arbeitsbereich muss leer sein.")
    support = workspace / "src" / "support"
    designs = prepare_support(support)
    # Nur ausdrücklich freigegebene Lese- und Reproduktionsvariablen vor dem
    # Löschen sichern; alle anderen Elternvariablen werden verworfen.
    texmf_home = os.environ.get("MATERIAL_RENDERER_TEXMF_HOME")
    source_date_epoch = os.environ.get("SOURCE_DATE_EPOCH")
    # Ersetzen statt nur ergänzen: Auch ein direkter Aufruf erbt keine Secrets.
    os.environ.clear()
    os.environ.update(_clean_environment(workspace, support, designs, timeout,
                                         texmf_home=texmf_home,
                                         source_date_epoch=source_date_epoch))

    # Erst jetzt dürfen template_roots und BuildService importiert werden.
    from material_renderer.bundle import (
        MAX_OUTPUT, MAX_TEXT, BundleError, decode_bundle, extract_bundle,
    )

    if not isinstance(request, Mapping):
        raise BundleError("Request muss ein JSON-Objekt sein.")
    if set(request) - {"bundle", "text", "output"}:
        raise BundleError("Unbekannte Request-Felder.")
    output = request.get("output", "html")
    if output not in {"html", "pdf"}:
        raise BundleError("output muss 'html' oder 'pdf' sein.")
    text = request.get("text")
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_TEXT:
        raise BundleError("Bearbeitungstext fehlt oder ist zu groß.")
    bundle = decode_bundle(request.get("bundle"))
    content = workspace / "content"
    source, manifest = extract_bundle(bundle, content, text)
    rendered_text = source.read_text(encoding="utf-8")
    _validate_dependencies(content, source, rendered_text)
    if output == "html":
        from material_renderer.publication_assets import public_html
        destination = public_html(content, source)
        payload = destination.read_text(encoding="utf-8")
        if len(payload.encode("utf-8")) > MAX_OUTPUT:
            raise BundleError("HTML-Ausgabe überschreitet 80 MiB.")
        return {"ok": True, "output": "html", "content": payload,
                "warnings": manifest["profile"].get("warnings", [])}
    from material_renderer.builds import BuildService
    result = BuildService(content, subprocess.run).build_document(source, allow_source_changes=False)
    if result.returncode or result.pdf_path is None:
        raise BundleError("PDF-Rendering ist fehlgeschlagen.")
    payload = result.pdf_path.read_bytes()
    if len(payload) > MAX_OUTPUT:
        raise BundleError("PDF-Ausgabe überschreitet 80 MiB.")
    return {"ok": True, "output": "pdf", "content": base64.b64encode(payload).decode("ascii"),
            "warnings": manifest["profile"].get("warnings", [])}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    try:
        request = json.loads(args.request.read_text(encoding="utf-8"))
        result = render_request(request, args.workspace, timeout=args.timeout)
    except Exception as error:
        result = {"ok": False, "error": str(error)[:4000], "type": type(error).__name__}
    args.result.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
