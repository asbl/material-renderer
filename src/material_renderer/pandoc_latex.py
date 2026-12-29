"""Pandoc-Eingaben und LaTeX-Builds für dokumentbezogene Ausgaben."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from material_renderer.metadata import read_metadata, split_frontmatter, yaml_parser
from material_renderer.render_inputs import resolve_render_path
from material_renderer.template_versions import dump_text

INCLUDES = {
    "include-in-header": "header-includes",
    "include-before-body": "include-before",
    "include-after-body": "include-after",
}
# Diese Felder ändern Pandoc-Metadaten oder das LaTeX-Template direkt.
PDF_METADATA = {
    "block-headings", "classoption", "colorlinks", "documentclass", "fontsize",
    "geometry", "lang", "linestretch", "mainfont", "monofont", "number-depth",
    "papersize", "sansfont", "secnumdepth", "toc-depth", "toc-title", "linkcolor", "urlcolor",
    "citecolor", "filecolor",
}
PDF_OPTIONS = PDF_METADATA | INCLUDES.keys() | {
    "keep-tex", "latex-auto-install", "latex-max-runs", "latex-min-runs",
    "number-sections", "output-file", "pdf-engine", "template", "toc",
}
BEAMER_METADATA = {
    "aspectratio", "beameroption", "colortheme", "colorthemeoptions", "fonttheme",
    "fontthemeoptions", "handout", "innertheme", "innerthemeoptions", "outertheme",
    "outerthemeoptions", "theme", "themeoptions",
}
QUARTO_DOCUMENT_FEATURES = {
    "bibliography", "crossref", "code-fold", "code-overflow", "csl", "include", "jupyter", "knitr",
    "metadata-files", "reference-location", "shortcodes", "citation-overrides",
}
QUARTO_MARKUP = re.compile(
    r"\{\{[<%]|^\s*(?:`{3,}|~{3,})\s*\{(?:python|r|julia|ojs|mermaid|dot)\b"
    r"|@(?:fig|tbl|sec|eq|lst)-[\w-]+|\{[^}\n]*\.callout-[\w-]+",
    re.M,
)
PAGEBREAK_SHORTCODE = re.compile(r"(?m)^[ \t]*\{\{<[ \t]*pagebreak[ \t]*>\}\}[ \t]*$")
TYPST_METADATA = {"fontsize", "lang", "papersize", "toc-depth", "toc-title"} | set(INCLUDES.values())
TYPST_OPTIONS = TYPST_METADATA | INCLUDES.keys() | {
    "font-paths", "keep-typ", "number-sections", "output-file", "template", "toc",
}


def items(value):
    return value if isinstance(value, list) else [value] if value is not None else []


@dataclass
class LatexInput:
    text: str
    writer: str
    metadata: dict
    options: dict
    filters: list[Path]
    template: Path | None
    includes: dict[str, list[str | Path]]
    html: dict | None = None
    partials: dict[str, Path] | None = None
    public: bool = False


def resolve_latex(root: Path, source: Path, text: str) -> LatexInput | None:
    inputs = resolve_pandoc(root, source, text)
    return inputs if inputs is not None and inputs.writer != "typst" else None


def resolve_pandoc(root: Path, source: Path, text: str, *, public=False) -> LatexInput | None:
    layers = []
    config = root / "_quarto.yml"
    project_defaults = config.is_file()
    if project_defaults:
        layers.append((root, yaml_parser().load(config.read_text(encoding="utf-8")) or {}))
    directories = [p for p in (source.parent, *source.parent.parents) if p.is_relative_to(root)]
    for directory in reversed(directories):
        config = directory / "_metadata.yml"
        if config.is_file():
            layers.append((directory, yaml_parser().load(config.read_text(encoding="utf-8")) or {}))
    layers.append((source.parent, read_metadata(text)))

    selected = "pdf"
    html = None
    for index, (_, layer) in enumerate(layers):
        if not isinstance(layer, Mapping) or QUARTO_DOCUMENT_FEATURES.intersection(layer):
            return None
        fmt = layer.get("format")
        if isinstance(fmt, str):
            selected = fmt
            html = None
        elif isinstance(fmt, Mapping) and fmt:
            if set(fmt) == {"html", "pdf"} or (public and set(fmt) == {"html"}):
                options = fmt["html"]
                if options is None or options == "default":
                    options = {}
                if not isinstance(options, Mapping) or options.keys() - {"toc", "toc-depth", "toc-title", "number-sections"}:
                    return None
                html = dict(options)
                selected = "pdf" if "pdf" in fmt else "html"
            elif len(fmt) > 1 and not (project_defaults and index == 0):
                return None
            else:
                selected = next(iter(fmt))
                html = None
        elif fmt is not None and not isinstance(fmt, Mapping):
            return None
    if public and selected == "html":
        html = html or {}
    elif selected not in {"pdf", "beamer", "typst"}:
        return None
    writer = "latex" if selected == "pdf" else selected
    format_metadata = PDF_METADATA | BEAMER_METADATA if writer == "beamer" else PDF_METADATA
    format_options = PDF_OPTIONS | BEAMER_METADATA | {"slide-level"} if writer == "beamer" else PDF_OPTIONS
    if writer == "typst":
        format_metadata, format_options = TYPST_METADATA, TYPST_OPTIONS

    metadata = {}
    options = {}
    filters = {}
    includes = {}
    template = None
    partials = {}
    for base, layer in layers:
        fmt = layer.get("format")
        settings = {key: value for key, value in layer.items() if key in format_options}
        if isinstance(fmt, Mapping):
            fields = {} if selected == "html" else fmt.get(selected) or {}
            if fields == "default":
                fields = {}
            if not isinstance(fields, Mapping) or fields.keys() - format_options:
                return None
            settings.update(fields)
        if any(not isinstance(partial, str) or not partial.endswith(".typst")
               for partial in items(layer.get("template-partials"))):
            return None
        if writer == "typst":
            for entry in items(layer.get("template-partials")):
                partials[Path(entry).name] = resolve_render_path(root, base, entry)
            if "font-paths" in settings:
                fonts = items(settings["font-paths"])
                if any(not isinstance(entry, str) for entry in fonts):
                    return None
                settings["font-paths"] = [(base / entry).resolve() for entry in fonts]
        options.update(settings)
        if "template" in settings:
            value = settings["template"]
            if not isinstance(value, str):
                return None
            template = resolve_render_path(root, base, value)
        for key in INCLUDES.keys() & settings.keys():
            paths = []
            for value in items(settings[key]):
                if isinstance(value, str):
                    paths.append(resolve_render_path(root, base, value))
                elif isinstance(value, Mapping) and isinstance(value.get("text"), str) and len(value) == 1:
                    paths.append(value["text"])
                else:
                    return None
            inherited = includes.setdefault(key, [])
            inherited.extend(path for path in paths if path not in inherited)
        for entry in items(layer.get("filters")):
            if isinstance(entry, Mapping) and set(entry) == {"path", "at"} and entry["at"] == "post-finalize":
                entry = entry["path"]
            if not isinstance(entry, str) or not entry.endswith(".lua"):
                return None
            filters[Path(entry).name] = resolve_render_path(root, base, entry)
        metadata.update({k: v for k, v in layer.items() if k not in
                         {"project", "format", "filters", "template-partials", "execute"} | format_options})
    if options.get("pdf-engine", "pdflatex") not in {"pdflatex", "lualatex", "xelatex"}:
        return None
    parts = split_frontmatter(text)
    body = parts.body if parts else text
    if QUARTO_MARKUP.search(PAGEBREAK_SHORTCODE.sub("", body)):
        return None
    for key in ("latex-max-runs", "latex-min-runs"):
        if key in options and (type(options[key]) is not int or options[key] < 1):
            return None
    if "slide-level" in options and (type(options["slide-level"]) is not int or not 1 <= options["slide-level"] <= 6):
        return None
    if "template-frozen-includes" in metadata:
        includes.clear()
    metadata.update({k: v for k, v in options.items() if k in format_metadata})
    metadata.setdefault("block-headings", True)
    if html is not None:
        language = str(metadata.get("lang", "en")).split("-")[0]
        toc_title = {"de": "Inhaltsverzeichnis", "en": "Table of contents"}.get(language)
        if toc_title:
            metadata.setdefault("toc-title", toc_title)
            html.setdefault("toc-title", toc_title)
    if writer == "latex":
        for k, v in {"colorlinks": True, "linkcolor": "blue", "filecolor": "Maroon",
                     "citecolor": "Blue", "urlcolor": "Blue"}.items():
            metadata.setdefault(k, v)
    from material_renderer.variants import configure
    inputs = LatexInput(text, writer, metadata, options, list(filters.values()), template, includes, html, partials)
    configure(inputs)
    from material_renderer import bausteine
    bausteine.configure(inputs)
    return inputs


def render_html(inputs: LatexInput, source: Path, staged: Path, destination: Path, pdf: Path | None, runner, env, timeout, *, embed=True):
    metadata = {k: v for k, v in inputs.metadata.items() if k not in
                PDF_METADATA | set(INCLUDES.values()) | {"template-frozen-includes"}}
    if "lang" in inputs.metadata:
        metadata["lang"] = inputs.metadata["lang"]
    options = inputs.html
    command = [os.environ.get("PANDOC", "pandoc"), "--from=markdown+tex_math_single_backslash",
               "--to=html5", "--standalone", "--math-method=mathml"]
    if embed:
        command.append("--embed-resources")
    if pdf is None:
        command.extend(["--lua-filter", str(Path(__file__).with_name("public_content.lua"))])
    for key in ("toc", "number-sections"):
        if options.get(key):
            command.append(f"--{key}")
    if "toc-depth" in options:
        command.extend(["--toc-depth", str(options["toc-depth"])])
    if "toc-title" in options:
        metadata["toc-title"] = options["toc-title"]
    if pdf is not None:  # öffentliche Fassung (public_html): Link setzt die Anzeige, nicht das Dokument
        pdf_link = quote(Path(os.path.relpath(pdf, destination.parent)).as_posix())
        formats = staged.with_name("formats.html")
        formats.write_text(f'<p><a href="{pdf_link}">PDF</a></p>\n', encoding="utf-8")
        command.extend(["--include-before-body", str(formats)])
    if PAGEBREAK_SHORTCODE.search(inputs.text):
        command.extend(["--lua-filter", str(Path(__file__).with_name("pagebreak.lua"))])
    for path in inputs.filters:
        command.extend(["--lua-filter", str(path)])
    command.extend(["--lua-filter", str(Path(__file__).with_name("html_raw_typst.lua")),
                    "--lua-filter", str(Path(__file__).with_name("html_links.lua")), "-o", str(staged)])
    link_base = quote(Path(os.path.relpath(source.parent, destination.parent)).as_posix())
    kwargs = dict(input=dump_text(inputs.text, metadata), cwd=source.parent,
                  env={**env, "MATERIAL_HTML_LINK_BASE": link_base}, text=True, encoding="utf-8",
                  errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, check=False)
    result = runner(command, **kwargs)
    if result.returncode and "Unknown option --math-method" in (result.stdout or ""):
        command = ["--mathml" if item == "--math-method=mathml" else item for item in command]
        result = runner(command, **kwargs)
    return result


def render_latex(inputs: LatexInput, source: Path, work: Path, runner, env, timeout):
    work.mkdir()
    engine = inputs.options.get("pdf-engine", "pdflatex")
    pandoc = os.environ.get("PANDOC", "pandoc")
    tex = work / source.with_suffix(".tex").name
    command = [pandoc, "--from=markdown+tex_math_single_backslash", f"--to={inputs.writer}", "--standalone",
               "--default-image-extension=pdf", "-V", "graphics=true", "-V", "tables=true"]
    if inputs.template:
        command.extend(["--template", str(inputs.template)])
    for key in ("toc", "number-sections"):
        if inputs.options.get(key):
            command.append(f"--{key}")
    if "slide-level" in inputs.options:
        command.extend(["--slide-level", str(inputs.options["slide-level"])])
    metadata = dict(inputs.metadata)
    for key, field in INCLUDES.items():
        includes = inputs.includes.get(key, [])
        if "template-frozen-includes" not in metadata:
            inline = items(metadata.pop(field, None))
            if inline:
                includes = [*includes, *inline]
        for number, item in enumerate(includes):
            if isinstance(item, Path):
                path = item
            else:
                path = work / f"{key}-{number}.tex"
                path.write_text(item, encoding="utf-8")
            command.extend([f"--{key}", str(path)])
    if PAGEBREAK_SHORTCODE.search(inputs.text):
        command.extend(["--lua-filter", str(Path(__file__).with_name("pagebreak.lua"))])
    for path in inputs.filters:
        command.extend(["--lua-filter", str(path)])
    assets = work / (source.stem + "_files")
    command.extend(["--lua-filter", str(Path(__file__).with_name("latex_assets.lua")), "-o", str(tex)])
    env = {**env, "MATERIAL_LATEX_ASSETS": str(assets)}
    kwargs = dict(cwd=source.parent, env=env, text=True, encoding="utf-8", errors="replace",
                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, check=False)
    result = runner(command, input=dump_text(inputs.text, metadata), **kwargs)
    logs = [result.stdout or ""]
    if result.returncode:
        return subprocess.CompletedProcess(command, result.returncode, "".join(logs))
    env["TEXINPUTS"] = str(work) + os.pathsep + env.get("TEXINPUTS", "")
    engine_cmd = [
        os.environ.get(engine.upper(), engine), "-interaction=nonstopmode", "-halt-on-error",
        f"-output-directory={work}", str(tex),
    ]
    maximum = inputs.options.get("latex-max-runs", 5)
    minimum = inputs.options.get("latex-min-runs", min(2, maximum))
    for number in range(1, maximum + 1):
        result = runner(engine_cmd, **kwargs)
        output = result.stdout or ""
        logs.extend([f"\n{engine} · Lauf {number}\n", output])
        if result.returncode or (number >= minimum and not re.search(
            r"Rerun (?:LaTeX|to get)|Please rerun", output, re.I
        )):
            break
    if result.returncode == 0 and inputs.options.get("keep-tex") is False:
        tex.unlink()
    return subprocess.CompletedProcess(command, result.returncode, "".join(logs))
