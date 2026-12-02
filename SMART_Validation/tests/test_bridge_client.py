"""
test_bridge_client.py
======================
Pruebas de integracion del puente Documental -> Firmas (Fase 4): send-to-firmas y
firmas-comments.

Autocontenido: levanta SU PROPIO server.py (DB_PATH/DATA_DIR temporales, ALLOW_NO_AUTH=true,
puerto libre) apuntado a un Firmas simulado (stub HTTP en este archivo) con BRIDGE_API_KEY
configurada. No toca el servidor del usuario en 11294 ni su base. La contraparte real del
puente (rutas /bridge/* de Firmas) se prueba en suite-revision-firmas/tests/test_bridge.py.

Antes esta prueba apuntaba a http://localhost:11294 fijo: contra el servidor real del usuario
(con auth) devolvia 401 "No autenticado", y sin Firmas levantado el puente da 503.

Endpoint reference:
  POST /api/projects/{proj}/documents/{type}/send-to-firmas    -> push document
  GET  /api/projects/{proj}/documents/{type}/firmas-comments   -> pull comments
"""

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import requests

SERVER_PY = Path(__file__).resolve().parent.parent / "server.py"
BRIDGE_KEY = "test-bridge-key-" + uuid.uuid4().hex

# Estado del Firmas simulado: (proyecto, doc_type) enviados.
_pushed: set = set()
_RE_PUSH = re.compile(r"^/bridge/projects/([^/]+)/documents/([^/]+)$")
_RE_COMM = re.compile(r"^/bridge/projects/([^/]+)/documents/([^/]+)/comments$")
_RE_PROJ = re.compile(r"^/bridge/projects/([^/]+)$")
_RE_STATUS = re.compile(r"^/bridge/projects/([^/]+)/documents-status$")


class _FirmasStub(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silencio
        pass

    def _reply(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authed(self):
        if self.headers.get("X-Bridge-Key") != BRIDGE_KEY:
            self._reply(401, {"detail": "Bridge key invalida"})
            return False
        return True

    def do_PUT(self):
        if not self._authed():
            return
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        m = _RE_PUSH.match(self.path)
        if m:
            _pushed.add((m.group(1), m.group(2)))
            return self._reply(200, {"ok": True})
        if _RE_PROJ.match(self.path):
            return self._reply(200, {"ok": True, "created": True})
        self._reply(404, {"detail": "Not Found"})

    def do_GET(self):
        if not self._authed():
            return
        ms = _RE_STATUS.match(self.path)
        if ms:
            # Igual que el Firmas real (bridge.documents_status): un documento enviado y todavia en
            # revision (sin ronda de aprobacion, sin sellar) figura in_review/locked=false/sealed_at=null.
            docs = [{"doc_type": t, "status": "in_review", "locked": False, "review_closed": False,
                     "approval_round": None, "sealed_at": None, "json_hash": None,
                     "signers_total": 0, "signers_signed": 0}
                    for (p, t) in sorted(_pushed) if p == ms.group(1)]
            return self._reply(200, {"ok": True, "documents": docs})
        m = _RE_COMM.match(self.path)
        if m:
            if (m.group(1), m.group(2)) not in _pushed:
                return self._reply(404, {"detail": "Documento no encontrado en Firmas"})
            return self._reply(200, {"ok": True, "comments": []})
        self._reply(404, {"detail": "Not Found"})


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def bridge_base():
    stub = ThreadingHTTPServer(("127.0.0.1", 0), _FirmasStub)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    port = _free_port()
    tmp = tempfile.mkdtemp(prefix="smart_validation_bridge_")
    env = {
        **os.environ,
        "DATA_DIR": tmp,
        "DB_PATH": os.path.join(tmp, "smart_validation.db"),
        "ALLOW_NO_AUTH": "true",
        "PORT": str(port),
        "FIRMAS_BASE_URL": f"http://127.0.0.1:{stub.server_address[1]}",
        "BRIDGE_API_KEY": BRIDGE_KEY,
    }
    env.pop("AUTH_SECRET_KEY", None)
    env["DATABASE_URL"] = ""
    log = open(os.path.join(tmp, "server_test.log"), "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, "-u", str(SERVER_PY), str(port)],
                            cwd=str(SERVER_PY.parent), env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                if requests.get(f"{base}/health", timeout=1).status_code == 200:
                    break
            except requests.RequestException:
                pass
            if proc.poll() is not None:
                raise RuntimeError("server.py termino antes de levantar; ver " + log.name)
            time.sleep(0.3)
        else:
            raise RuntimeError("server.py no respondio /health a tiempo")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        stub.shutdown()


@pytest.fixture(autouse=True)
def _bind_base(bridge_base):
    global BASE
    BASE = bridge_base


BASE = ""
sess = requests.Session()


def create_test_project() -> str:
    name = f"TEST_BRIDGE_{uuid.uuid4().hex[:8]}"
    resp = sess.post(f"{BASE}/api/projects", json={"name": name, "cliente": "TBRIDGE_Test"})
    assert resp.status_code == 201, f"Failed to create project: {resp.status_code} {resp.text}"
    return resp.json()["id"]


def upsert_doc(proj_id: str, doc_type: str) -> None:
    # NOTA: server.py enruta el upsert de documentos por POST (do_PUT es un stub que
    # siempre devuelve 405) -- a diferencia de lo que documenta (desactualizado) el
    # docstring de test_revision_workflow.py.
    payload = {"type": doc_type, "title": "Doc de prueba bridge"}
    resp = sess.post(f"{BASE}/api/projects/{proj_id}/documents/{doc_type}", json=payload)
    assert resp.status_code in (200, 201), f"Failed to upsert {doc_type}: {resp.status_code} {resp.text}"


class TestSendToFirmas:
    def test_send_to_firmas_pushes_document(self):
        proj_id = create_test_project()
        upsert_doc(proj_id, "HLRA")

        resp = sess.post(f"{BASE}/api/projects/{proj_id}/documents/HLRA/send-to-firmas")
        assert resp.status_code == 200, resp.text
        assert resp.json()["ok"] is True

    def test_send_to_firmas_missing_local_document_404(self):
        proj_id = create_test_project()
        resp = sess.post(f"{BASE}/api/projects/{proj_id}/documents/URS/send-to-firmas")
        assert resp.status_code == 404

    def test_send_to_firmas_invalid_doc_type_400(self):
        proj_id = create_test_project()
        too_long = "X" * 61  # _DOC_TYPE_RE permite hasta 60 caracteres
        resp = sess.post(f"{BASE}/api/projects/{proj_id}/documents/{too_long}/send-to-firmas")
        assert resp.status_code == 400

    def test_send_to_firmas_can_be_called_again_for_a_revision(self):
        """Confirma explícitamente lo que pidió el usuario: el mismo botón sirve para
        la primera versión y para reenviar una corrección -- sin endpoint separado."""
        proj_id = create_test_project()
        upsert_doc(proj_id, "FRS")
        first = sess.post(f"{BASE}/api/projects/{proj_id}/documents/FRS/send-to-firmas")
        assert first.status_code == 200, first.text

        upsert_doc(proj_id, "FRS")  # simula la corrección
        second = sess.post(f"{BASE}/api/projects/{proj_id}/documents/FRS/send-to-firmas")
        assert second.status_code == 200, second.text


class TestFirmasComments:
    def test_firmas_comments_returns_empty_list_for_fresh_document(self):
        proj_id = create_test_project()
        upsert_doc(proj_id, "URS")
        sess.post(f"{BASE}/api/projects/{proj_id}/documents/URS/send-to-firmas")

        resp = sess.get(f"{BASE}/api/projects/{proj_id}/documents/URS/firmas-comments")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["ok"] is True
        assert data["comments"] == []

    def test_firmas_comments_document_never_sent_404(self):
        """El documento existe localmente pero nunca se envió a Firmas -- Firmas no lo
        conoce, así que propaga su propio 404."""
        proj_id = create_test_project()
        upsert_doc(proj_id, "PIQ")

        resp = sess.get(f"{BASE}/api/projects/{proj_id}/documents/PIQ/firmas-comments")
        assert resp.status_code == 404
