"""
Estado de aprobacion consultado a Firmas: GET /api/projects/{id}/firma-status y el campo `firma` de
GET /api/projects/{id}/documents. Firmas simulado (stub HTTP) con respuestas configurables; server.py
real con base descartable. Nunca se muestra "aprobado" algo que Firmas no afirma.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from test_hallazgos_servidor import Srv
from _permisos_helper import sesion_directa

BRIDGE_KEY = "test-bridge-key-" + uuid.uuid4().hex
SCRATCH = os.environ.get("SV_SCRATCH_APROB") or (
    os.path.join(tempfile.gettempdir(), "sv_tests_aprob"))

_RE_STATUS = re.compile(r"^/bridge/projects/([^/]+)/documents-status$")


def doc(doc_type, **kw):
    d = {"doc_type": doc_type, "status": "in_review", "locked": False, "review_closed": False,
         "approval_round": None, "sealed_at": None, "json_hash": None, "signers_total": 0, "signers_signed": 0}
    d.update(kw)
    return d


def sellado(doc_type):
    return doc(doc_type, status="locked", locked=True, review_closed=True, approval_round="sealed",
               sealed_at="2026-12-02T15:04:05.123456+00:00", json_hash="a" * 64, signers_total=2, signers_signed=2)


class Firmas:
    def __init__(self):
        self.reset()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.calls.append(self.path)
                if self.headers.get("X-Bridge-Key") != BRIDGE_KEY:
                    return self._r(401, {"detail": "Bridge key invalida"})
                m = _RE_STATUS.match(self.path)
                if not m:
                    return self._r(404, {"detail": "nf"})
                if outer.demora:
                    time.sleep(outer.demora)
                if outer.modo == "500":
                    return self._r(500, {"detail": "boom"})
                if outer.modo == "basura":
                    raw = b"<html>no soy json</html>"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                if outer.modo == "lista":
                    return self._r(200, [1, 2, 3])
                if outer.modo == "sin_documents":
                    return self._r(200, {"ok": True})
                self._r(200, {"ok": True, "documents": outer.docs.get(m.group(1), outer.docs.get("*", []))})

            def _r(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def reset(self):
        self.modo = "ok"
        self.demora = 0
        self.docs = {}
        self.calls = []


def _tmp(prefijo):
    os.makedirs(SCRATCH, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefijo, dir=SCRATCH)


@pytest.fixture(scope="module")
def entorno():
    d = _tmp("fs_")
    f = Firmas()
    s = Srv(d, ALLOW_NO_AUTH="true", FIRMAS_BASE_URL=f.url, BRIDGE_API_KEY=BRIDGE_KEY,
            FIRMA_STATUS_TTL_FALLO_S="1")
    yield s, f
    s.stop()
    f.srv.shutdown()
    shutil.rmtree(d, ignore_errors=True)


def _proyecto(s, docs=("HLRA", "URS")):
    r = requests.post(s.base + "/api/projects", json={"name": "P" + uuid.uuid4().hex[:6]}, timeout=10)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    for t in docs:
        r = requests.post(f"{s.base}/api/projects/{pid}/documents/{t}", json={"type": t, "title": "x"}, timeout=10)
        assert r.status_code in (200, 201), r.text
    return pid


def _fs(s, pid):
    r = requests.get(f"{s.base}/api/projects/{pid}/firma-status", timeout=15)
    return r.status_code, r.json()


def test_aprobado_en_aprobacion_en_revision_no_enviado(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA", "URS", "FRS", "DS"))
    f.docs["*"] = [sellado("HLRA"),
                   doc("URS", approval_round="open", signers_total=3, signers_signed=1),
                   doc("FRS")]
    code, j = _fs(s, pid)
    assert code == 200 and j["ok"] is True and j["disponible"] is True
    d = j["documentos"]
    assert d["HLRA"] == {"estado": "aprobado", "sealed_at": "2026-12-02T15:04:05.123456+00:00",
                         "signers_total": 2, "signers_signed": 2}
    assert d["URS"]["estado"] == "en_aprobacion" and d["URS"]["signers_signed"] == 1
    assert d["FRS"]["estado"] == "en_revision" and d["FRS"]["sealed_at"] is None
    assert d["DS"] == {"estado": "no_enviado", "sealed_at": None, "signers_total": 0, "signers_signed": 0}
    assert not any("json_hash" in v for v in d.values())


def test_reabierto_o_cancelado_nunca_es_aprobado(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA", "URS"))
    f.docs["*"] = [doc("HLRA", approval_round="cancelled"),
                   doc("URS", locked=True, status="locked", approval_round="cancelled")]
    _, j = _fs(s, pid)
    assert j["documentos"]["HLRA"]["estado"] == "en_revision"
    assert j["documentos"]["URS"]["estado"] == "en_revision"


def test_sellado_pero_no_locked_no_es_aprobado(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA",))
    f.docs["*"] = [doc("HLRA", approval_round="sealed", locked=False)]
    _, j = _fs(s, pid)
    assert j["documentos"]["HLRA"]["estado"] != "aprobado"


@pytest.mark.parametrize("modo", ["500", "basura", "lista", "sin_documents"])
def test_firmas_roto_es_no_disponible_sin_500(entorno, modo):
    s, f = entorno
    f.reset()
    f.modo = modo
    pid = _proyecto(s)
    code, j = _fs(s, pid)
    assert code == 200 and j == {"ok": True, "disponible": False, "documentos": {}}


def test_firmas_lento_timeout_3s(entorno):
    s, f = entorno
    f.reset()
    f.demora = 5
    pid = _proyecto(s)
    t0 = time.time()
    code, j = _fs(s, pid)
    assert time.time() - t0 < 4.5
    assert code == 200 and j["disponible"] is False and j["documentos"] == {}


def test_tipos_incorrectos_invalidan_solo_ese_documento(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA", "URS", "FRS", "DS", "RA"))
    malo_locked = sellado("URS")
    malo_locked["locked"] = "true"
    malo_firmantes = sellado("FRS")
    malo_firmantes["signers_signed"] = "2"
    malo_bool = sellado("DS")
    malo_bool["signers_total"] = True
    malo_fuera = sellado("RA")
    malo_fuera["signers_signed"] = 9      # firmaron mas de los que hay
    f.docs["*"] = [sellado("HLRA"), malo_locked, malo_firmantes, malo_bool, malo_fuera,
                   doc("X", approval_round="rara"), 7, {"doc_type": 5}]
    _, j = _fs(s, pid)
    assert j["disponible"] is True
    assert j["documentos"]["HLRA"]["estado"] == "aprobado"
    for t in ("URS", "FRS", "DS", "RA"):
        assert t not in j["documentos"], t          # omitido, nunca "arreglado" ni "no_enviado"


def test_documento_duplicado_en_respuesta_se_omite(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA",))
    f.docs["*"] = [sellado("HLRA"), doc("HLRA")]
    _, j = _fs(s, pid)
    assert "HLRA" not in j["documentos"]


def test_cache_una_sola_llamada(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA",))
    f.docs["*"] = [sellado("HLRA")]
    _fs(s, pid)
    _fs(s, pid)
    r = requests.get(f"{s.base}/api/projects/{pid}/documents", timeout=10)
    assert r.status_code == 200
    assert len([c for c in f.calls if pid in c]) == 1


def test_fallo_se_cachea_poco_y_se_reintenta(entorno):
    s, f = entorno
    f.reset()
    f.modo = "500"
    pid = _proyecto(s, ("HLRA",))
    _fs(s, pid)
    _fs(s, pid)
    assert len([c for c in f.calls if pid in c]) == 1       # el fallo se cachea (corto)
    time.sleep(1.3)                                          # FIRMA_STATUS_TTL_FALLO_S=1 en esta prueba
    f.modo = "ok"
    f.docs["*"] = [sellado("HLRA")]
    _, j = _fs(s, pid)
    assert j["disponible"] is True and j["documentos"]["HLRA"]["estado"] == "aprobado"


def test_documents_suma_firma_por_documento(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA", "URS"))
    f.docs["*"] = [sellado("HLRA")]
    r = requests.get(f"{s.base}/api/projects/{pid}/documents", timeout=10).json()
    por = {d["doc_type"]: d for d in r["documents"]}
    assert r["firma_disponible"] is True
    assert por["HLRA"]["firma"]["estado"] == "aprobado"
    assert por["URS"]["firma"]["estado"] == "no_enviado"


def test_documents_con_firmas_caido_firma_nula(entorno):
    s, f = entorno
    f.reset()
    f.modo = "500"
    pid = _proyecto(s, ("HLRA",))
    r = requests.get(f"{s.base}/api/projects/{pid}/documents", timeout=10).json()
    assert r["firma_disponible"] is False and r["documents"][0]["firma"] is None


def test_project_id_invalido_o_inexistente_no_llega_a_firmas(entorno):
    s, f = entorno
    f.reset()
    for pid in ("..%2F..%2Fetc", "a%20b", "x" * 200, "no-existe-123"):
        r = requests.get(f"{s.base}/api/projects/{pid}/firma-status", timeout=10)
        assert r.status_code == 404, (pid, r.status_code)
    assert f.calls == []


def test_listado_de_proyectos_no_llama_a_firmas(entorno):
    s, f = entorno
    f.reset()
    _proyecto(s, ("HLRA",))
    assert requests.get(s.base + "/api/projects", timeout=10).status_code == 200
    assert f.calls == []


# ───── control de acceso (autenticacion real) y puente sin configurar ─────

def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


@pytest.fixture(scope="module")
def con_auth():
    d = _tmp("fsa_")
    f = Firmas()
    s = Srv(d, AUTH_SECRET_KEY="t" * 40, FIRMAS_BASE_URL=f.url, BRIDGE_API_KEY=BRIDGE_KEY)
    con = sqlite3.connect(s.db_path, timeout=10)
    now = time.time()
    ids = {}
    for u, role in (("adm", "admin"), ("cli", "client"), ("cli2", "client")):
        ids[u] = str(uuid.uuid4())
        con.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,"
                    "failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ids[u], u, u, None, _pbkdf2("clave-de-prueba-1"), role, 1, 0, 1, 0, None, now, now))
    P1, P2 = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
    for p in (P1, P2):
        con.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                    (p, "P" + p[:2], "S", "C", "in_progress", now, now))
        con.execute("INSERT INTO documents (id,project_id,doc_type,version,status,json_data,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), p, "HLRA", 1, "draft", "{}", now, now))
    con.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (ids["cli"], P1, "read", now))
    # roles y proyectos privados: el administrador necesita acceso explicito (solo a P1; P2 le es ajeno)
    con.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)", (ids["adm"], P1, "read", now))
    con.commit()
    con.close()
    yield s, f, P1, P2
    s.stop()
    f.srv.shutdown()
    shutil.rmtree(d, ignore_errors=True)


def _sesion(s, u):
    if u.startswith("cli"):   # los clientes ya no ingresan por /auth/login: sesion preexistente simulada
        return sesion_directa(s.base, s.db_path, "t" * 40, u)
    se = requests.Session()
    r = se.post(s.base + "/auth/login", json={"username": u, "password": "clave-de-prueba-1"}, timeout=10)
    assert r.status_code == 200, r.text
    return se


def test_acceso_por_proyecto(con_auth):
    s, f, P1, P2 = con_auth
    f.docs["*"] = [sellado("HLRA")]
    assert requests.get(f"{s.base}/api/projects/{P1}/firma-status", timeout=10).status_code == 401
    # el administrador miembro es el control positivo; sin acceso es 404 sin_acceso; una sesion de cliente es invalida (401)
    adm = _sesion(s, "adm")
    r = adm.get(f"{s.base}/api/projects/{P1}/firma-status", timeout=10)            # control positivo
    assert r.status_code == 200 and r.json()["documentos"]["HLRA"]["estado"] == "aprobado"
    r = adm.get(f"{s.base}/api/projects/{P2}/firma-status", timeout=10)            # sin acceso
    assert r.status_code == 404 and "documentos" not in r.json()
    assert _sesion(s, "cli").get(f"{s.base}/api/projects/{P1}/firma-status", timeout=10).status_code == 401
    assert _sesion(s, "cli2").get(f"{s.base}/api/projects/{P1}/firma-status", timeout=10).status_code == 401


def test_puente_sin_configurar_es_no_disponible():
    d = _tmp("fsn_")
    s = Srv(d, ALLOW_NO_AUTH="true", FIRMAS_BASE_URL="", BRIDGE_API_KEY="")
    try:
        pid = _proyecto(s)
        code, j = _fs(s, pid)
        assert code == 200 and j == {"ok": True, "disponible": False, "documentos": {}}
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)
