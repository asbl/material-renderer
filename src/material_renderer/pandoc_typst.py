"""Kompiliert QMD über Pandoc und die Typst-CLI."""

import os
import re
import shutil
import subprocess
from pathlib import Path

from material_renderer.pandoc_latex import INCLUDES, PAGEBREAK_SHORTCODE, items
from material_renderer.template_versions import dump_text

PARTIAL = re.compile(r"\$([\w.-]+\.typst)\(\)\$")
SKYLIGHTING = "--syntax-highlighting=pygments"


def _stage_template(template: Path, partials: dict[str, Path], directory: Path, *, public=False) -> Path:
    directory.mkdir()

    def stage(path: Path):
        destination = directory / path.name
        if destination.exists():
            return destination
        text = path.read_text(encoding="utf-8")
        if public:
            from material_renderer.publication_assets import PUBLIC_ART, asset_rules, neutral_template
            text = (PUBLIC_ART if path == template else "") + neutral_template(text, asset_rules().get(path.name))
        destination.write_text(text, encoding="utf-8")
        for name in PARTIAL.findall(text):
            stage(partials.get(name, path.with_name(name)))
        return destination

    return stage(template)


def render_typst(inputs, root: Path, source: Path, work: Path, temporary_source: Path, runner, env, timeout):
    work.mkdir()
    media = work / (source.stem + "_files")
    filters_dir = Path(__file__).parent
    command = [
        os.environ.get("PANDOC", "pandoc"), "--from=markdown+tex_math_single_backslash",
        "--to=typst", "--standalone", "--wrap=none", "--default-image-extension=svg",
        "--extract-media", Path(os.path.relpath(media, source.parent)).as_posix(),
        "--lua-filter", str(filters_dir / "typst_headings.lua"),
    ]
    if inputs.template:
        template_dir = work / "template"
        template = _stage_template(inputs.template, inputs.partials, template_dir, public=getattr(inputs, "public", False))
        command.extend(["--template", str(template)])
        definitions = "\n".join(path.read_text(encoding="utf-8") for path in template_dir.iterdir())
        if re.search(r"(?m)^\s*#let\s+horizontalrule\b", definitions):
            command.extend(["-M", "material-typst-horizontalrule=true"])
        if re.search(r"(?m)^\s*#let\s+Skylighting\s*\(", definitions):
            # Neuere Pandoc-Versionen verwenden sonst Typsts native Codeblöcke.
            command.append(SKYLIGHTING)
    for key in ("toc", "number-sections"):
        if inputs.options.get(key):
            command.append(f"--{key}")
    if "toc-depth" in inputs.options:
        command.extend(["--toc-depth", str(inputs.options["toc-depth"])])
    metadata = dict(inputs.metadata)
    for key, field in INCLUDES.items():
        includes = inputs.includes.get(key, [])
        if "template-frozen-includes" not in metadata:
            includes = [*includes, *items(metadata.pop(field, None))]
        for number, item in enumerate(includes):
            if isinstance(item, Path):
                include = item
            else:
                include = work / f"{key}-{number}.typ"
                include.write_text(item, encoding="utf-8")
            command.extend([f"--{key}", str(include)])
    if PAGEBREAK_SHORTCODE.search(inputs.text):
        command.extend(["--lua-filter", str(filters_dir / "pagebreak.lua")])
    for path in inputs.filters:
        command.extend(["--lua-filter", str(path)])
    command.extend(["--lua-filter", str(filters_dir / "typst_layout.lua")])
    command.extend(["-o", str(temporary_source)])
    settings = dict(cwd=source.parent, env=env, encoding="utf-8", errors="replace",
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, check=False)
    text = dump_text(inputs.text, metadata)
    parsed = runner(command, input=text, **settings)
    if (parsed.returncode and SKYLIGHTING in command
            and "Unknown option --syntax-highlighting" in (parsed.stdout or "")):
        command[command.index(SKYLIGHTING)] = "--highlight-style=pygments"
        parsed = runner(command, input=text, **settings)
    if parsed.returncode:
        return parsed

    pdf = work / source.with_suffix(".pdf").name
    compile_command = [os.environ.get("TYPST", "typst"), "compile", "--root", str(root)]
    font_paths = [str(path) for path in inputs.options.get("font-paths", []) if path.is_dir()]
    font_paths += list(filter(None, env.get("TYPST_FONT_PATHS", "").split(os.pathsep)))
    if getattr(inputs, "public", False):
        compile_command.extend(["--input", "publication=public"])
    for path in dict.fromkeys(font_paths):
        compile_command.extend(["--font-path", path])
    compile_command.extend([str(temporary_source), str(pdf)])
    result = runner(compile_command, **settings)
    if inputs.options.get("keep-typ"):
        shutil.copyfile(temporary_source, work / source.with_suffix(".typ").name)
    return subprocess.CompletedProcess(compile_command, result.returncode, (parsed.stdout or "") + (result.stdout or ""))
