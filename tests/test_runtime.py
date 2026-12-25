from pathlib import Path

import pytest

from material_renderer import resource_path
from material_renderer.builds import BuildService
from material_renderer.runtime import PACKAGE_ROOT
from material_renderer.template_versions import TemplateVersions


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


@pytest.mark.parametrize("paket", ["material_core", "material_renderer"])
def test_lokaler_design_katalog_haelt_vorlagen_privat(tmp_path, monkeypatch, paket):
    monkeypatch.setenv("MATERIAL_PRIVATE_DIR", "_local")
    support = tmp_path / "src/support"
    templates = support / "templates"
    templates.mkdir(parents=True)
    (templates / "worksheet-test.typst").write_text("#let private = true\n", encoding="utf-8")

    catalog = tmp_path / "src" / paket
    catalog.mkdir()
    (catalog / "template-designs.json").write_text("[]", encoding="utf-8")
    private = support / "_local"
    private.mkdir()
    (private / "template-designs.json").write_text('[{"id": "test"}]', encoding="utf-8")

    reference = TemplateVersions(tmp_path).initial("worksheet-test.typst")

    assert reference.startswith("src/support/_local/template-releases/worksheet-test/")
    assert not (support / "template-releases").exists()
