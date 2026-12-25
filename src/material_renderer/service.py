"""Authentifizierter interner HTTP-Dienst für die gemeinsame Render-Engine.

Classroom spricht niemals selbst Pandoc/Typst an.  Der Dienst akzeptiert nur
validierte Renderpakete und startet für jeden Request einen frischen Worker
mit kleiner Umgebung und Wegwerf-Arbeitsbereich.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from material_renderer import __version__
from material_renderer.worker import _clean_environment

MAX_REQUEST = 48 * 1024 * 1024
DEFAULT_PORT = 18108


def _environment_token() -> str:
    value = os.environ.get("MATERIAL_RENDERER_TOKEN", "")
    filename = os.environ.get("MATERIAL_RENDERER_TOKEN_FILE", "")
    if filename:
        value = Path(filename).read_text(encoding="utf-8").strip()
    return value


def _bearer(request: Request) -> str:
    value = request.headers.get("authorization", "")
    scheme, _, token = value.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def _safe_error(value: object, root: Path) -> str:
    text = str(value or "Rendering fehlgeschlagen")[:2000]
    package = Path(__file__).resolve().parent
    return text.replace(str(root), "<arbeitsbereich>").replace(str(package), "<renderer>")


def create_app(*, token: str | None = None, python: str | None = None,
               timeout: int = 300, concurrency: int = 2) -> FastAPI:
    """Erzeugt die ASGI-App; ohne Token wird absichtlich nicht gestartet."""
    token = token if token is not None else _environment_token()
    if not token or len(token) < 16:
        raise RuntimeError("MATERIAL_RENDERER_TOKEN (mindestens 16 Zeichen) oder TOKEN_FILE ist erforderlich.")
    if not 1 <= timeout <= 300:
        raise ValueError("timeout muss zwischen 1 und 300 Sekunden liegen.")
    if not 1 <= concurrency <= 8:
        raise ValueError("concurrency muss zwischen 1 und 8 liegen.")
    executable = python or sys.executable
    app = FastAPI(title="material-renderer", version=__version__)
    app.state.render_semaphore = asyncio.Semaphore(concurrency)

    @app.get("/health")
    async def health():
        return {"ok": True, "service": "material-renderer", "version": __version__}

    @app.post("/v1/render")
    async def render(request: Request):
        supplied = _bearer(request)
        if not supplied or not hmac.compare_digest(supplied, token):
            return JSONResponse({"ok": False, "error": "Nicht authentifiziert."},
                                status_code=401, headers={"WWW-Authenticate": "Bearer"})
        try:
            length = int(request.headers.get("content-length", "0"))
        except ValueError:
            length = 0
        if length > MAX_REQUEST:
            return JSONResponse({"ok": False, "error": "Request ist zu groß."}, status_code=413)
        body = await request.body()
        if len(body) > MAX_REQUEST:
            return JSONResponse({"ok": False, "error": "Request ist zu groß."}, status_code=413)
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return JSONResponse({"ok": False, "error": "Request muss gültiges JSON sein."}, status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"ok": False, "error": "Request muss ein JSON-Objekt sein."}, status_code=400)

        async with app.state.render_semaphore:
            result = await asyncio.to_thread(_run_worker, payload, executable, timeout)
        if not result.get("ok"):
            error_type = result.get("type", "")
            status = 422 if error_type in {
                "BundleError", "BuildFailure", "PublicationError", "ValueError", "JSONDecodeError",
            } else 500
            return JSONResponse({"ok": False, "error": result.get("error", "Rendering fehlgeschlagen.")},
                                status_code=status)
        return JSONResponse(result)

    return app


def _run_worker(payload: dict, executable: str, timeout: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="material-renderer-") as temporary:
        root = Path(temporary)
        workspace = root / "workspace"
        support = workspace / "src" / "support"
        designs = workspace / "src" / "material_core" / "template-designs.json"
        request_path = root / "request.json"
        result_path = root / "result.json"
        request_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        texmf_home = os.environ.get("MATERIAL_RENDERER_TEXMF_HOME", "")
        try:
            env = _clean_environment(workspace, support, designs, timeout, create=False,
                                     texmf_home=texmf_home or None)
        except ValueError as error:
            return {"ok": False, "type": "ValueError", "error": str(error)[:2000]}
        command = [executable, "-I", "-m", "material_renderer.worker",
                   "--request", str(request_path), "--result", str(result_path),
                   "--workspace", str(workspace), "--timeout", str(timeout)]
        try:
            completed = subprocess.run(command, env=env, capture_output=True, text=True,
                                       timeout=timeout + 30, check=False)
        except subprocess.TimeoutExpired:
            return {"ok": False, "type": "TimeoutError", "error": "Rendering-Zeitlimit überschritten."}
        if result_path.is_file():
            try:
                result = json.loads(result_path.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                result = {}
            if isinstance(result, dict):
                if not result.get("ok"):
                    result["error"] = _safe_error(result.get("error"), root)
                return result
        # Keine Rohlogs an den Aufrufer: Sie können lokale Pfade oder Material
        # enthalten. Der Dienst protokolliert nur den Exitstatus selbst.
        return {"ok": False, "type": "WorkerError",
                "error": f"Renderer-Worker ohne verwertbares Ergebnis (Exit {completed.returncode})."}


def main() -> None:
    import uvicorn

    host = os.environ.get("MATERIAL_RENDERER_HOST", "127.0.0.1")
    if host not in {"127.0.0.1", "localhost", "::1"} and os.environ.get("MATERIAL_RENDERER_ALLOW_REMOTE") != "1":
        raise RuntimeError("Externer Bind nur mit ausdrücklichem MATERIAL_RENDERER_ALLOW_REMOTE=1.")
    port = int(os.environ.get("MATERIAL_RENDERER_PORT", str(DEFAULT_PORT)))
    timeout = int(os.environ.get("MATERIAL_RENDERER_TIMEOUT", "300"))
    concurrency = int(os.environ.get("MATERIAL_RENDERER_CONCURRENCY", "2"))
    uvicorn.run(create_app(timeout=timeout, concurrency=concurrency), host=host, port=port)


if __name__ == "__main__":
    main()
