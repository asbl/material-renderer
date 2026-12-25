from pathlib import Path

import pytest

from material_renderer import resource_path
from material_renderer.builds import BuildService
from material_renderer.runtime import PACKAGE_ROOT


def test_oeffentliche_engine_ressourcen_sind_vorhanden():
    assert resource_path("public_content.lua").is_file()
    assert (PACKAGE_ROOT / "support" / "builtin-templates.json").is_file()
    assert (PACKAGE_ROOT / "support" / "templates").is_dir()


def test_build_weist_quellen_ausserhalb_der_wurzel_ab(tmp_path):
    outside = tmp_path / "outside.qmd"
    outside.write_text("# Aufgabe\n", encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError, match="innerhalb"):
        BuildService(root, None).build_document(outside)


def test_build_akzeptiert_nur_qmd_und_markdown(tmp_path):
    source = tmp_path / "aufgabe.txt"
    source.write_text("# Aufgabe\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Markdown"):
        BuildService(tmp_path, None).build_document(source)
