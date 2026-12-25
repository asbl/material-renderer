"""Laufzeitpfade der eigenständigen Rendering-Engine.

Die Engine kennt keinen Materialwerkstatt-Arbeitsbereich. Applications können ihren
Vorlagenbestand über `MATERIAL_RENDERER_SUPPORT` bereitstellen; ohne Angabe werden die
mit dem Paket ausgelieferten öffentlichen Ressourcen verwendet.
"""
from __future__ import annotations

import os
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
SUPPORT_ENV = "MATERIAL_RENDERER_SUPPORT"
DESIGNS_ENV = "MATERIAL_RENDERER_DESIGNS"


def support_root() -> Path:
    configured = os.environ.get(SUPPORT_ENV)
    if configured:
        return Path(configured).expanduser().resolve()
    home = os.environ.get("MATERIAL_HOME")
    if home:
        return (Path(home).expanduser().resolve() / "src" / "support")
    return PACKAGE_ROOT / "support"


SUPPORT = support_root()


def resource_path(name: str) -> Path:
    """Liefert eine mitgelieferte Engine-Ressource, ohne Pfade aus Eingaben zu öffnen."""
    candidate = (PACKAGE_ROOT / name).resolve()
    if not candidate.is_relative_to(PACKAGE_ROOT) or not candidate.is_file():
        raise FileNotFoundError(f"Engine-Ressource fehlt: {name}")
    return candidate


def design_catalog_path() -> Path:
    """Katalog der App oder der paketierte öffentliche Standardkatalog."""
    configured = os.environ.get(DESIGNS_ENV)
    if configured:
        path = Path(configured).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Design-Katalog fehlt: {path}")
        return path
    return resource_path("template-designs.json")
