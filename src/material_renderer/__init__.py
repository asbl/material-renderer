"""Gemeinsame QMD-/Markdown-Rendering-Engine für Desktop- und Web-Anwendungen.

Die Implementierung liegt bewusst nicht in einer der konsumierenden Apps. Die
öffentliche Python-API ist `material_renderer.builds.BuildService`; Ressourcen und
Vorlagen werden über `material_renderer.runtime` adressiert.
"""
from __future__ import annotations

__version__ = "0.1.0"

from .runtime import resource_path, support_root

__all__ = ["__version__", "resource_path", "support_root"]
