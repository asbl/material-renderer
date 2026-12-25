"""Validierte, transportierbare Renderpakete für die gemeinsame Engine.

Ein Paket enthält eine bereinigte QMD-Datei, erlaubte Bild-/PDF Assets und ein
deklaratives Renderprofil.  Es enthält weder private Vorlagen noch beliebige
Lua-/Python-Filter.  Die eigentliche Abhängigkeitsauflösung bleibt in
``BuildService.render_signature``; dieses Modul darf keine zweite aufbauen.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
import subprocess
import time
import zipfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

from material_renderer import template_roots
from material_renderer.metadata import read_metadata, split_frontmatter, yaml_parser
from material_renderer.public_solutions import strip_solutions
from material_renderer.publication_assets import public_body
from material_renderer.reproducible import source_date_epoch

SCHEMA = "material-renderer.bundle/1"
SCHEMA_V2 = "material-renderer.bundle/2"
SUPPORTED_SCHEMAS = frozenset({SCHEMA, SCHEMA_V2})
MAX_BUNDLE = 32 * 1024 * 1024
MAX_CONTENT = 64 * 1024 * 1024
MAX_FILES = 500
MAX_TEXT = 512 * 1024
MAX_OUTPUT = 80 * 1024 * 1024

_ENGINES = ("pdf", "typst", "beamer")
_FALLBACK = {
    "pdf": "latex-template.tex",
    "beamer": "slides-template.tex",
    "typst": "worksheet-mini.typst",
}
# Nur statische, aus dem öffentlichen Support bekannte Werte.  Insbesondere
# keine Pfade, Includes oder ausführbaren Metadaten aus dem Bearbeitungstext.
_OPTION_KEYS = frozenset({
    "toc", "toc-depth", "toc-title", "number-sections", "fontsize", "papersize",
    "pdf-engine", "keep-tex", "keep-typ", "lang", "mainfont", "sansfont",
    "monofont", "geometry", "colorlinks", "linkcolor", "urlcolor", "citecolor",
    "filecolor", "block-headings", "slide-level", "aspectratio",
})
_INCLUDE_KEYS = ("include-in-header", "include-before-body", "include-after-body")
_FILTERS = frozenset({
    "exam.lua", "rechenfolge.lua", "antwortfelder.lua", "autorenlayout.lua",
    "fraction-rectangle.lua", "written-multiplication.lua", "algorithm_sketches.lua",
    "zeichnungen.lua", "student-dialog.lua", "mini-diagnose.lua", "checkup.lua",
    "lernkarten.lua",
})
_ASSETS = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".pdf", ".wmf", ".emf", ".bmp", ".webp",
})
_CODE_SUFFIXES = frozenset({".lua", ".py", ".js", ".css", ".html", ".htm", ".yaml", ".yml", ".json"})
_EXECUTABLE_CELL = re.compile(r"^\s*(?:`{3,}|~{3,})\s*\{(?:python|r|julia|bash|sh|shell)\b", re.I | re.M)
_EXTERNAL_REFERENCE = re.compile(
    r"!\[[^\]]*\]\(\s*(?!data:image/)(?:[a-z][a-z0-9+.-]*:|//)|\\(?:includegraphics|includepdf|input|include)(?:\[[^\]]*\])?"
    r"\{\s*(?!data:image/)(?:[a-z][a-z0-9+.-]*:|//)|\{\{<\s*include\s+(?!data:image/)(?:[a-z][a-z0-9+.-]*:|//)", re.I)


class BundleError(ValueError):
    """Ein Paket ist unvollständig, unsicher oder nicht renderbar."""


def _relative(value: str) -> PurePosixPath:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise BundleError("Ungültiger Pfad im Renderpaket.")
    # Vor PurePosixPath prüfen: Dieses normalisiert ``a/./b`` und leere
    # Segmente stillschweigend, wodurch zwei ZIP-Namen kollidieren könnten.
    if any(part in {"", ".", ".."} for part in value.split("/")):
        raise BundleError(f"Unsicherer Pfad im Renderpaket: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute():
        raise BundleError(f"Unsicherer Pfad im Renderpaket: {value!r}")
    return path


def _public_file(directory: str, name: str, allowed: frozenset[str] | None = None) -> str:
    clean = PurePosixPath(str(name).replace("\\", "/")).name
    if not clean or clean != str(name).replace("\\", "/").split("/")[-1]:
        raise BundleError(f"Ungültiger Name: {name!r}")
    if allowed is not None and clean not in allowed:
        raise BundleError(f"Datei ist nicht für Renderpakete freigegeben: {clean}")
    path = template_roots.SUPPORT / directory / clean
    if not path.is_file() or path.is_symlink():
        raise BundleError(f"Öffentliche Renderdatei fehlt: {clean}")
    return clean


def _scalar(value, key: str):
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (str, int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise BundleError(f"Ungültiger Wert für {key}.")
        if isinstance(value, str) and (len(value) > 500 or "\x00" in value):
            raise BundleError(f"Ungültiger Wert für {key}.")
        return value
    if (isinstance(value, list) and len(value) <= 30
            and all(isinstance(v, (str, int, float, bool))
                    and (not isinstance(v, float) or math.isfinite(v)) for v in value)):
        return value
    raise BundleError(f"Ungültiger Wert für {key}.")


def _teilbarkeit_options(value) -> dict:
    """Validiert ausschließlich die vorhandene deklarative Aufgabendefinition."""
    from material_renderer.variants import division_tasks

    if not isinstance(value, Mapping):
        raise BundleError("teilbarkeit muss eine YAML-Tabelle sein.")
    options = dict(value)
    try:
        # Die vorhandene Generatorfunktion bleibt die einzige fachliche
        # Validierung und Erzeugung der Aufgaben.
        division_tasks(options)
    except (KeyError, TypeError, ValueError) as error:
        raise BundleError(f"Ungültiges teilbarkeit-Profil: {error}") from error
    return {
        "version": options["version"],
        "startwert": options["startwert"],
        "anzahl": options.get("anzahl", 5),
        "bis": options.get("bis", 60),
        "stufe": options.get("stufe", 1),
    }


def _profile_from_metadata(metadata: Mapping, root: Path | None = None) -> dict:
    """Liest nur deklarative Formatwerte; Projektdateien liefern höchstens Defaults."""
    project: Mapping = {}
    if root is not None:
        config = root / "_quarto.yml"
        if config.is_file():
            import yaml
            loaded = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
            if isinstance(loaded, Mapping):
                project = loaded
    formats = metadata.get("format") if isinstance(metadata.get("format"), Mapping) else {}
    project_formats = project.get("format") if isinstance(project.get("format"), Mapping) else {}
    engine = next((key for key in _ENGINES if key in formats), None)
    if engine is None:
        engine = next((key for key in _ENGINES if key in project_formats), "pdf")
    source_options = formats.get(engine) if isinstance(formats.get(engine), Mapping) else {}
    default_options = project_formats.get(engine) if isinstance(project_formats.get(engine), Mapping) else {}
    options = dict(default_options)
    options.update(source_options)
    clean_options = {key: _scalar(value, key) for key, value in options.items() if key in _OPTION_KEYS}
    if "pdf-engine" in clean_options and clean_options["pdf-engine"] not in {"pdflatex", "lualatex", "xelatex"}:
        raise BundleError("Ungültige PDF-Engine im Renderprofil.")
    template = str(source_options.get("template") or default_options.get("template")
                   or metadata.get("template") or "")
    warnings: list[str] = []
    unsupported = sorted(set(options) - _OPTION_KEYS - set(_INCLUDE_KEYS) - {"template", "output-file"})
    if unsupported:
        warnings.append("Nicht übernommene Formatoptionen: " + ", ".join(unsupported) + ".")
    try:
        template_name = _public_file("templates", template) if template else ""
    except BundleError:
        template_name = ""
    if not template_name:
        template_name = _public_file("templates", _FALLBACK[engine])
        if template:
            warnings.append(f"Vorlage {Path(template).name} ist nicht öffentlich; Standardvorlage verwendet.")
    clean_options["template"] = template_name
    includes = {}
    for key in _INCLUDE_KEYS:
        value = source_options.get(key, default_options.get(key))
        if not value:
            continue
        values = value if isinstance(value, list) else [value]
        names = []
        for item in values:
            if not isinstance(item, str):
                raise BundleError(f"Ungültiger Wert für {key}.")
            try:
                names.append(_public_file("templates", item))
            except BundleError:
                warnings.append(f"{key}: {Path(item).name} ist nicht öffentlich; Include ausgelassen.")
        if names:
            includes[key] = names[0] if isinstance(value, str) else names
    # Die öffentliche LaTeX-Standardvorlage nutzt die Makros aus exam-header.
    # Projektkonfigurationen liefern ihn normalerweise mit; für eine einzelne
    # Quelle ohne _quarto.yml ist der gleiche öffentliche Default nötig.
    if (engine in {"pdf", "beamer"} and template_name in {"latex-template.tex", "slides-template.tex"}
            and "include-in-header" not in includes
            and (template_roots.SUPPORT / "templates" / "exam-header.tex").is_file()):
        includes["include-in-header"] = "exam-header.tex"
    filters = []
    configured = metadata.get("filters", project.get("filters", []))
    if isinstance(configured, str):
        configured = [configured]
    if isinstance(configured, list):
        for item in configured:
            if not isinstance(item, str):
                continue
            name = Path(item).name
            if name in _FILTERS:
                try:
                    filters.append(_public_file("filters", name, _FILTERS))
                except BundleError as error:
                    raise BundleError(str(error)) from error
            elif item:
                warnings.append(f"Filter {name} ist nicht paketierbar und wurde nicht übernommen.")
    for name in ("exam.lua", "rechenfolge.lua", "antwortfelder.lua", "autorenlayout.lua"):
        if name not in filters and (template_roots.SUPPORT / "filters" / name).is_file():
            filters.append(name)
    partials = []
    configured_partials = metadata.get("template-partials", project.get("template-partials", []))
    if isinstance(configured_partials, str):
        configured_partials = [configured_partials]
    if isinstance(configured_partials, list):
        for item in configured_partials:
            if isinstance(item, str):
                try:
                    partials.append(_public_file("templates", item))
                except BundleError:
                    warnings.append(f"Template-Partial {Path(item).name} ist nicht öffentlich.")
    profile = {
        "engine": engine,
        "options": clean_options,
        "includes": includes,
        "filters": filters,
        "partials": partials,
        "warnings": warnings,
    }
    if "teilbarkeit" in metadata:
        profile["teilbarkeit"] = _teilbarkeit_options(metadata["teilbarkeit"])
    return profile


def validate_profile(profile: Mapping, *, schema: str | None = None) -> dict:
    """Validiert ein Profil auch beim Entpacken; kein Frontmatter wird vertraut."""
    if schema is not None and schema not in SUPPORTED_SCHEMAS:
        raise BundleError("Unbekannte Renderpaket-Version.")
    if not isinstance(profile, Mapping) or profile.get("engine") not in _ENGINES:
        raise BundleError("Unbekanntes Renderprofil.")
    if schema == SCHEMA and "teilbarkeit" in profile:
        raise BundleError("teilbarkeit erfordert material-renderer.bundle/2.")
    engine = profile["engine"]
    options = profile.get("options", {})
    if not isinstance(options, Mapping):
        raise BundleError("Ungültige Renderoptionen.")
    clean = {key: _scalar(value, key) for key, value in options.items() if key in _OPTION_KEYS}
    template = _public_file("templates", str(options.get("template") or _FALLBACK[engine]))
    if str(options.get("template") or "") != template and options.get("template"):
        raise BundleError("Vorlage entspricht nicht dem öffentlichen Profil.")
    clean["template"] = template
    includes = {}
    raw_includes = profile.get("includes", {})
    if not isinstance(raw_includes, Mapping):
        raise BundleError("Ungültige Includes.")
    for key in _INCLUDE_KEYS:
        value = raw_includes.get(key)
        if not value:
            continue
        values = value if isinstance(value, list) else [value]
        names = [_public_file("templates", str(item)) for item in values]
        includes[key] = names if isinstance(value, list) else names[0]
    raw_filters = profile.get("filters", [])
    if not isinstance(raw_filters, list):
        raise BundleError("Ungültige Filterliste.")
    filters = [_public_file("filters", str(name), _FILTERS) for name in raw_filters]
    raw_partials = profile.get("partials", [])
    if not isinstance(raw_partials, list):
        raise BundleError("Ungültige Template-Partials.")
    partials = [_public_file("templates", str(name)) for name in raw_partials]
    warnings = profile.get("warnings", [])
    if not isinstance(warnings, list) or not all(isinstance(item, str) and len(item) < 1000 for item in warnings):
        raise BundleError("Ungültige Profilwarnungen.")
    cleaned = {"engine": engine, "options": clean, "includes": includes,
               "filters": filters, "partials": partials, "warnings": warnings[:30]}
    if "teilbarkeit" in profile:
        cleaned["teilbarkeit"] = _teilbarkeit_options(profile["teilbarkeit"])
    return cleaned


def sanitize_text(text: str, profile: Mapping, *, resolve: bool = True,
                  warning_sink: list[str] | None = None,
                  schema: str | None = None) -> str:
    """Übernimmt Text und sichere Kopfangaben, ersetzt aber alles Ausführende.

    Mit ``resolve=False`` bleiben logische Dateinamen im transportierten ZIP;
    der Worker löst sie erst in seinem eigenen Support-Verzeichnis auf.
    """
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_TEXT:
        raise BundleError("Der Bearbeitungstext ist zu groß oder ungültig.")
    if _EXECUTABLE_CELL.search(text) or _EXTERNAL_REFERENCE.search(text):
        raise BundleError("Ausführbare Codezellen oder externe Ressourcen sind im Online-Rendering nicht erlaubt.")
    profile = validate_profile(profile, schema=schema)
    parts = split_frontmatter(text)
    metadata = read_metadata(text) if parts else {}
    if warning_sink is not None:
        for key in ("execute", "template-release", "template-context", "template-update-reviewed",
                    "template-preview-draft", "include-in-header", "include-before-body",
                    "include-after-body", "bibliography", "csl", "css"):
            if key in metadata:
                warning_sink.append(f"{key} wird durch das geprüfte Online-Profil ersetzt.")
    body = parts.body if parts else text
    body = public_body(strip_solutions(body))
    body = re.sub(r"<!--.*?(?:-->|\Z)", "", body, flags=re.S)
    public = {key: metadata[key] for key in ("title", "subtitle", "lang", "lizenz")
              if isinstance(metadata.get(key), str) and len(metadata[key]) <= 500}
    supplied_teilbarkeit = (_teilbarkeit_options(metadata["teilbarkeit"])
                            if "teilbarkeit" in metadata else None)
    if supplied_teilbarkeit != profile.get("teilbarkeit"):
        raise BundleError("teilbarkeit muss mit dem geprüften Profil übereinstimmen.")
    if "teilbarkeit" in profile:
        public["teilbarkeit"] = profile["teilbarkeit"]
    options = dict(profile["options"])
    for key, value in profile["includes"].items():
        options[key] = value
    # Beim Rendern zeigen absolute Pfade ausschließlich in den öffentlichen
    # Support. Im ZIP bleiben dagegen logische Namen ohne Rechnerpfade.
    def template_path(name):
        return str(template_roots.SUPPORT / "templates" / name) if resolve else name

    def filter_path(name):
        if name == "public_content.lua" and resolve:
            return str(Path(__file__).with_name(name))
        return str(template_roots.SUPPORT / "filters" / name) if resolve else name

    options["template"] = template_path(options["template"])
    for key, value in list(options.items()):
        if key in _INCLUDE_KEYS:
            values = value if isinstance(value, list) else [value]
            resolved = [template_path(item) for item in values]
            options[key] = resolved if isinstance(value, list) else resolved[0]
    public["format"] = {profile["engine"]: options}
    # public_content.lua wird von render_html selbst ergänzt; in der
    # transportablen Quelle würde ein logischer Name sonst fälschlich neben
    # der QMD-Datei gesucht. Die PDF-Fassung ist bereits durch sanitize_text
    # von Lösungsblöcken befreit.
    public["filters"] = [filter_path(name) for name in profile["filters"]]
    if profile["partials"]:
        public["template-partials"] = [template_path(name) for name in profile["partials"]]
    header = io.StringIO()
    yaml_parser().dump(public, header)
    return f"---\n{header.getvalue()}---\n{body}"


def _dependencies(root: Path, source: Path, text: str, runner=subprocess.run) -> set[Path]:
    from material_renderer.builds import BuildService
    sink: set[Path] = set()
    BuildService(root, runner).render_signature(
        source, text, dependency_sink=sink, include_project_config=False,
    )
    return sink


def _asset_path(path: Path, root: Path, package: Path) -> str | None:
    if path.is_symlink():
        raise BundleError(f"Symlinks sind im Renderpaket nicht erlaubt: {path.name}")
    resolved = path.resolve()
    if resolved.is_relative_to(package.resolve()):
        return None
    support = template_roots.SUPPORT.resolve()
    if resolved.is_relative_to(support):
        relative_support = resolved.relative_to(support)
        if relative_support.parts and relative_support.parts[0] == template_roots.private_dirname():
            raise BundleError(f"Private Abhängigkeit ist nicht paketierbar: {relative_support.as_posix()}")
        return None
    if not resolved.is_relative_to(root.resolve()):
        raise BundleError(f"Abhängigkeit liegt außerhalb des Arbeitsbereichs: {resolved.name}")
    relative = resolved.relative_to(root.resolve())
    if relative.parts[:2] == ("src", "support"):
        # Öffentliche Supportdateien stellt der Worker selbst bereit.  Private
        # Supportdateien dürfen nicht über diesen Weg ins Paket gelangen.
        if len(relative.parts) > 2 and relative.parts[2] == template_roots.private_dirname():
            raise BundleError(f"Private Abhängigkeit ist nicht paketierbar: {relative.as_posix()}")
        return None
    if resolved.suffix.lower() in _CODE_SUFFIXES or resolved.suffix.lower() in {".qmd", ".md", ".tex", ".typst", ".typ"}:
        raise BundleError(f"Code oder verschachtelte Quelle ist nicht paketierbar: {relative.as_posix()}")
    if resolved.suffix.lower() not in _ASSETS:
        raise BundleError(f"Dateityp ist nicht paketierbar: {relative.as_posix()}")
    if not resolved.is_file():
        raise BundleError(f"Bild oder Asset fehlt: {relative.as_posix()}")
    return relative.as_posix()


_ZIP_MIN_EPOCH = 315532800  # 1980-01-01T00:00:00Z
_ZIP_MAX_EPOCH = 4354819198  # 2107-12-31T23:59:58Z


def _reproducible_zip_date() -> tuple[int, ...] | None:
    try:
        epoch = source_date_epoch()
    except ValueError as error:
        raise BundleError(str(error)) from error
    if epoch is None:
        return None
    timestamp = min(max(epoch, _ZIP_MIN_EPOCH), _ZIP_MAX_EPOCH)
    return time.gmtime(timestamp)[:6]


def build_bundle(root: Path, source: Path, *, runner=subprocess.run) -> bytes:
    """Baut ein Paket aus einer freigegebenen Quelle und ihren Assets."""
    root, source = Path(root).resolve(), Path(source).resolve()
    if not source.is_relative_to(root) or source.suffix.lower() != ".qmd":
        raise BundleError("Nur QMD-Quellen innerhalb des Arbeitsbereichs sind erlaubt.")
    original = source.read_text(encoding="utf-8")
    profile = _profile_from_metadata(read_metadata(original), root)
    schema = SCHEMA_V2 if "teilbarkeit" in profile else SCHEMA
    clean = sanitize_text(original, profile, resolve=False, warning_sink=profile["warnings"],
                          schema=schema)
    dependencies = _dependencies(root, source, clean, runner)
    package = Path(__file__).resolve().parent
    files: dict[str, str] = {}
    total = len(clean.encode("utf-8"))
    for dependency in sorted(dependencies, key=lambda p: str(p)):
        name = _asset_path(dependency, root, package)
        if name is None or name == source.relative_to(root).as_posix():
            continue
        data = dependency.read_bytes()
        total += len(data)
        if total > MAX_CONTENT or len(files) >= MAX_FILES:
            raise BundleError("Renderpaket überschreitet die Größen- oder Dateigrenze.")
        files[name] = hashlib.sha256(data).hexdigest()
    source_name = source.relative_to(root).as_posix()
    files[source_name] = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    manifest = {"schema": schema, "source": source_name, "profile": profile,
                "files": files, "renderer": 2 if schema == SCHEMA_V2 else 1}
    output = io.BytesIO()
    reproducible_date = _reproducible_zip_date()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        def write(name: str, data: bytes = b"", path: Path | None = None) -> None:
            if reproducible_date is None:
                if path is None:
                    archive.writestr(name, data)
                else:
                    archive.write(path, name)
                return
            info = zipfile.ZipInfo(name, date_time=reproducible_date)
            info.compress_type = archive.compression
            info.compress_level = archive.compresslevel
            info.external_attr = 0o600 << 16
            archive.writestr(info, path.read_bytes() if path is not None else data)

        write("manifest.json", json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        write(source_name, clean.encode("utf-8"))
        for name in files:
            if name != source_name:
                write(name, path=root / name)
    data = output.getvalue()
    if len(data) > MAX_BUNDLE:
        raise BundleError("Renderpaket ist größer als 32 MiB.")
    return data


def read_manifest(data: bytes) -> dict:
    if not isinstance(data, bytes) or not data or len(data) > MAX_BUNDLE:
        raise BundleError("Renderpaket fehlt oder überschreitet 32 MiB.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_FILES + 1:
                raise BundleError("Zu viele Dateien im Renderpaket.")
            names = [info.filename for info in infos]
            if len(names) != len(set(names)):
                raise BundleError("Doppelte Dateinamen im Renderpaket.")
            total = 0
            for info in infos:
                _relative(info.filename)
                if info.is_dir() or info.flag_bits & 0x1 or (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise BundleError("Ungültiger ZIP-Eintrag im Renderpaket.")
                total += info.file_size
                if total > MAX_CONTENT:
                    raise BundleError("Renderpaket ist entpackt zu groß.")
            manifest = json.loads(archive.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise BundleError("Renderpaket ist kein gültiges ZIP mit Manifest.") from error
    if not isinstance(manifest, dict) or manifest.get("schema") not in SUPPORTED_SCHEMAS:
        raise BundleError("Unbekannte Renderpaket-Version.")
    schema = manifest["schema"]
    source = _relative(manifest.get("source")).as_posix()
    if not source.endswith(".qmd"):
        raise BundleError("Die Paketquelle muss eine QMD-Datei sein.")
    profile = validate_profile(manifest.get("profile"), schema=schema)
    files = manifest.get("files")
    if not isinstance(files, dict) or source not in files or len(files) > MAX_FILES:
        raise BundleError("Ungültige Dateiliste im Renderpaket.")
    for name, digest in files.items():
        _relative(name)
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise BundleError("Ungültige Prüfsumme im Renderpaket.")
    return {"schema": schema, "source": source, "profile": profile, "files": files,
            "renderer": manifest.get("renderer")}


def extract_bundle(data: bytes, root: Path, text: str | None = None) -> tuple[Path, dict]:
    """Prüft alle Hashes und schreibt das Paket in einen leeren Arbeitsbereich."""
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise BundleError("Der Render-Arbeitsbereich muss leer sein.")
    manifest = read_manifest(data)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            if names != {"manifest.json", *manifest["files"]}:
                raise BundleError("Dateiliste und ZIP-Inhalt stimmen nicht überein.")
            for name, digest in manifest["files"].items():
                payload = archive.read(name)
                if hashlib.sha256(payload).hexdigest() != digest:
                    raise BundleError(f"Prüfsumme stimmt nicht: {name}")
                destination = root / _relative(name)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(payload)
    except (zipfile.BadZipFile, KeyError, RuntimeError) as error:
        raise BundleError("Renderpaket konnte nicht gelesen werden.") from error
    source = root / manifest["source"]
    original = source.read_text(encoding="utf-8")
    warnings = list(manifest["profile"].get("warnings", []))
    source.write_text(sanitize_text(original if text is None else text, manifest["profile"],
                                    warning_sink=warnings, schema=manifest["schema"]),
                      encoding="utf-8")
    manifest["profile"]["warnings"] = warnings[:30]
    return source, manifest


def bundle_source(data: bytes) -> str:
    """Liefert den bereinigten Ausgangstext für den Classroom-Editor."""
    manifest = read_manifest(data)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return archive.read(manifest["source"]).decode("utf-8")
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as error:
        raise BundleError("Quelltext im Renderpaket ist ungültig.") from error


def encode_bundle(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def decode_bundle(value: str) -> bytes:
    try:
        data = base64.b64decode(value, validate=True)
    except (ValueError, TypeError) as error:
        raise BundleError("Renderpaket ist nicht korrekt base64-kodiert.") from error
    if len(data) > MAX_BUNDLE:
        raise BundleError("Renderpaket überschreitet 32 MiB.")
    return data
