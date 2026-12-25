from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from material_renderer.bundle import build_bundle, bundle_source, encode_bundle
from material_renderer.service import MAX_REQUEST, _run_worker, create_app
from material_renderer.worker import _clean_environment
import material_renderer.service as service

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
TOKEN = "0123456789abcdef"


@pytest.fixture(scope="module")
def payload(tmp_path_factory):
    root = tmp_path_factory.mktemp("service-source")
    source = root / "unterricht" / "ab.qmd"
    source.parent.mkdir()
    (source.parent / "bild.png").write_bytes(PNG)
    source.write_text(
        "---\ntitle: Service\nformat:\n  pdf:\n    template: latex-template.tex\n"
        "    pdf-engine: pdflatex\n---\n# Aufgabe\n\nFormel $x^2$\n\n"
        "![Bild](bild.png)\n\n| A | B |\n|---|---|\n| 1 | 2 |\n",
        encoding="utf-8",
    )
    data = build_bundle(root, source)
    return {"bundle": encode_bundle(data), "text": bundle_source(data), "output": "html"}


def test_worker_umgebung_ist_klein_und_explizit(tmp_path):
    env = _clean_environment(tmp_path, tmp_path / "src/support", tmp_path / "designs.json", 30,
                             create=False, texmf_home="/freigegeben/texmf")
    assert env["TEXMFHOME"] == "/freigegeben/texmf"
    assert env["TEXMFVAR"].startswith(str(tmp_path))
    assert "LD_LIBRARY_PATH" not in env
    assert "MATERIAL_RENDERER_TOKEN" not in env
    assert "SECRET" not in env


def test_run_worker_uebernimmt_heim_texmf_nicht_automatisch(monkeypatch, tmp_path):
    home = tmp_path / "home"
    (home / "texmf").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("MATERIAL_RENDERER_TEXMF_HOME", raising=False)
    gesehen = {}

    def clean(*args, **kwargs):
        gesehen.update(kwargs)
        return {}

    monkeypatch.setattr(service, "_clean_environment", clean)
    monkeypatch.setattr(service.subprocess, "run",
                        lambda *args, **kwargs: SimpleNamespace(returncode=1))
    result = service._run_worker({}, sys.executable, 1)
    assert not result["ok"]
    assert gesehen["texmf_home"] is None


def test_service_verweigert_fehlendes_und_falsches_token(payload):
    app = create_app(token=TOKEN, python=sys.executable, timeout=120)
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.post("/v1/render", json=payload).status_code == 401
    assert client.post("/v1/render", json=payload,
                       headers={"Authorization": "Bearer falsch"}).status_code == 401
    assert client.post("/v1/render", content="{kaputt",
                       headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 400


def test_service_rendert_html_und_pdf_ueber_echten_worker(payload):
    app = create_app(token=TOKEN, python=sys.executable, timeout=120, concurrency=1)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TOKEN}"}
    response = client.post("/v1/render", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    html = response.json()["content"]
    assert "<math" in html and "<table" in html and "data:image" in html

    response = client.post("/v1/render", json={**payload, "output": "pdf"}, headers=headers)
    assert response.status_code == 200, response.text
    pdf = base64.b64decode(response.json()["content"])
    assert pdf.startswith(b"%PDF") and len(pdf) > 1000


def test_service_begrenzt_request_und_worker_fehler(payload):
    app = create_app(token=TOKEN, python=sys.executable, timeout=120)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TOKEN}"}
    response = client.post("/v1/render", content=b"x" * (MAX_REQUEST + 1), headers=headers)
    assert response.status_code == 413
    response = client.post("/v1/render", json={**payload, "bundle": "!!!"}, headers=headers)
    assert response.status_code == 422
    assert "base64" in response.json()["error"]


def test_run_worker_gibt_keine_rohen_prozesslogs_zurueck(payload):
    result = _run_worker({**payload, "text": "```{python}\nprint(1)\n```"}, sys.executable, 30)
    assert not result["ok"]
    assert "Traceback" not in result.get("error", "")
    assert "/tmp/" not in result.get("error", "")
