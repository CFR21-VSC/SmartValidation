"""
GET /api/projects/{id}/people-book: firmantes sellados segun Firmas (sealed-signers), filtrados a los tipos
aprobados que tienen un solo documento en Validation. Firmas simulado (stub HTTP); server.py real con base descartable.
Son nombres de personas: control de acceso por proyecto, validacion campo por campo y falla cerrada.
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
from test_firma_status import doc, sellado

BRIDGE_KEY = "test-bridge-key-" + uuid.uuid4().hex
SCRATCH = os.environ.get("SV_SCRATCH_APROB") or (
    os.path.join(tempfile.gettempdir(), "sv_tests_aprob"))

_RE_STATUS = re.compile(r"^/bridge/projects/([^/]+)/documents-status$")
_RE_SIGNERS = re.compile(r"^/bridge/projects/([^/]+)/sealed-signers$")


def firmante(doc_type, nombre="Ana Perez", **kw):
    e = {"doc_type": doc_type, "round_status": "sealed", "phase": "approval", "signed_at": 1764691200.5,
         "role_label": "Aprobador", "display_name": nombre, "signature_name": nombre, "username": "ana.perez",
         "sign_order": 1, "audit_hash": "b" * 64, "json_hash": "a" * 64}
    e.update(kw)
    return e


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
                if _RE_STATUS.match(self.path):
                    return self._r(200, {"ok": True, "documents": outer.docs})
                if _RE_SIGNERS.match(self.path):
                    if outer.demora:
                        time.sleep(outer.demora)
                    if outer.modo == "500":
                        return self._r(500, {"detail": "boom"})
                    if outer.modo == "lista":
                        return self._r(200, [1])
                    if outer.modo == "sin_entries":
                        return self._r(200, {"ok": True})
                    cuerpo = {"ok": True, "entries": outer.entries}
                    if outer.review is not None:
                        cuerpo["review_entries"] = outer.review
                    return self._r(200, cuerpo)
                self._r(404, {"detail": "nf"})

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
        self.docs = []
        self.entries = []
        self.review = None
        self.calls = []


def _tmp(prefijo):
    os.makedirs(SCRATCH, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefijo, dir=SCRATCH)


@pytest.fixture(scope="module")
def entorno():
    d = _tmp("pb_")
    f = Firmas()
    s = Srv(d, ALLOW_NO_AUTH="true", FIRMAS_BASE_URL=f.url, BRIDGE_API_KEY=BRIDGE_KEY, FIRMA_STATUS_TTL_FALLO_S="1")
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


def _pb(s, pid):
    r = requests.get(f"{s.base}/api/projects/{pid}/people-book", timeout=15)
    return r.status_code, r.json()


def test_solo_entradas_de_tipos_aprobados(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA", "URS", "FRS"))
    f.docs = [sellado("HLRA"), doc("URS", approval_round="open", signers_total=2, signers_signed=1), doc("FRS")]
    f.entries = [firmante("HLRA"), firmante("URS", "Beto"), firmante("FRS", "Carla"), firmante("hlra", "Dora", sign_order=2)]
    code, j = _pb(s, pid)
    assert code == 200 and j["ok"] is True and j["disponible"] is True
    assert [e["doc_type"] for e in j["entries"]] == ["HLRA", "HLRA"]
    assert j["entries"][0]["display_name"] == "Ana Perez"
    assert set(j["entries"][0]) == {"doc_type", "round_status", "phase", "signed_at", "role_label", "display_name",
                                    "signature_name", "username", "sign_order", "audit_hash", "json_hash"}


def test_firmas_de_revision_se_reenvian_con_fase_review(entorno):
    """Parte 4 de los libros: Firmas informa tambien la revision (clave review_entries); llega con phase 'review',
    solo de los tipos aprobados y validada campo por campo; la aprobacion no cambia."""
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA", "URS"))
    f.docs = [sellado("HLRA"), doc("URS", approval_round="open", signers_total=2, signers_signed=1)]
    f.entries = [firmante("HLRA")]
    f.review = [firmante("HLRA", "Revisora", phase="review", sign_order=None, role_label="Revisor"),
                firmante("URS", "Otro", phase="review", sign_order=None),
                firmante("HLRA", "Mala", phase="review", signed_at="x"), "basura"]
    code, j = _pb(s, pid)
    assert code == 200 and j["disponible"] is True
    por_fase = sorted((e["phase"], e["display_name"]) for e in j["entries"])
    assert por_fase == [("approval", "Ana Perez"), ("review", "Revisora")]


def test_sin_review_entries_sigue_igual(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA",))
    f.docs = [sellado("HLRA")]
    f.entries = [firmante("HLRA")]
    code, j = _pb(s, pid)
    assert code == 200 and [e["phase"] for e in j["entries"]] == ["approval"]


def test_no_reenvia_campos_fuera_del_contrato(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA",))
    f.docs = [sellado("HLRA")]
    f.entries = [firmante("HLRA", justification_text="secreto", pin_hash="x", json_data={"a": 1})]
    _, j = _pb(s, pid)
    assert len(j["entries"]) == 1
    assert not ({"justification_text", "pin_hash", "json_data"} & set(j["entries"][0]))


@pytest.mark.parametrize("malo", [
    {"signed_at": "1764691200"}, {"signed_at": True}, {"signed_at": 0}, {"signed_at": -5}, {"signed_at": float("inf")},
    {"display_name": "x" * 201}, {"display_name": 5}, {"display_name": ""}, {"role_label": "r" * 201},
    {"audit_hash": "h" * 129}, {"json_hash": 7}, {"sign_order": "1"}, {"round_status": "open"},
    {"doc_type": "../x"}, {"doc_type": 5},
])
def test_entrada_invalida_se_omite(entorno, malo):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA",))
    f.docs = [sellado("HLRA")]
    mala = {**firmante("HLRA", "Mala"), **malo}
    f.entries = [firmante("HLRA", "Buena"), mala, "basura", 7]
    code, j = _pb(s, pid)
    assert code == 200 and j["disponible"] is True
    assert [e["display_name"] for e in j["entries"]] == ["Buena"]


def test_tipo_con_dos_documentos_no_tiene_entradas(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA",))
    r = requests.post(f"{s.base}/api/projects/{pid}/documents/URS", json={"type": "URS", "title": "x"}, timeout=10)
    assert r.status_code in (200, 201)
    con = sqlite3.connect(s.db_path, timeout=10)
    fila = con.execute("SELECT * FROM documents WHERE project_id=? AND doc_type='URS'", (pid,)).fetchone()
    cols = [c[1] for c in con.execute("PRAGMA table_info(documents)")]
    nuevo = dict(zip(cols, fila))
    nuevo["id"] = str(uuid.uuid4())
    if "code" in nuevo:
        nuevo["code"] = "URS-OTRO"
    con.execute("INSERT INTO documents (%s) VALUES (%s)" % (",".join(nuevo), ",".join("?" * len(nuevo))), list(nuevo.values()))
    con.commit()
    con.close()
    f.docs = [sellado("HLRA"), sellado("URS")]
    f.entries = [firmante("HLRA"), firmante("URS", "Beto")]
    _, j = _pb(s, pid)
    assert [e["doc_type"] for e in j["entries"]] == ["HLRA"]


@pytest.mark.parametrize("modo", ["500", "lista", "sin_entries"])
def test_firmas_roto_es_no_disponible(entorno, modo):
    s, f = entorno
    f.reset()
    f.modo = modo
    pid = _proyecto(s, ("HLRA",))
    f.docs = [sellado("HLRA")]
    code, j = _pb(s, pid)
    assert code == 200 and j == {"ok": True, "disponible": False, "entries": []}


def test_firmas_lento_responde_en_menos_de_4s(entorno):
    s, f = entorno
    f.reset()
    f.demora = 6
    pid = _proyecto(s, ("HLRA",))
    f.docs = [sellado("HLRA")]
    t0 = time.time()
    code, j = _pb(s, pid)
    assert time.time() - t0 < 4.5
    assert code == 200 and j == {"ok": True, "disponible": False, "entries": []}


def test_cache_una_sola_llamada(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA",))
    f.docs = [sellado("HLRA")]
    f.entries = [firmante("HLRA")]
    _pb(s, pid)
    _pb(s, pid)
    assert len([c for c in f.calls if pid in c and "sealed-signers" in c]) == 1


def test_sin_aprobados_no_pide_firmantes(entorno):
    s, f = entorno
    f.reset()
    pid = _proyecto(s, ("HLRA",))
    f.docs = [doc("HLRA")]
    f.entries = [firmante("HLRA")]
    _, j = _pb(s, pid)
    assert j == {"ok": True, "disponible": True, "entries": []}
    assert not [c for c in f.calls if pid in c and "sealed-signers" in c]


def test_proyecto_invalido_o_inexistente_404_sin_llamar(entorno):
    s, f = entorno
    f.reset()
    for pid in ("..%2F..%2Fetc", "a%20b", "x" * 200, "no-existe-123"):
        r = requests.get(f"{s.base}/api/projects/{pid}/people-book", timeout=10)
        assert r.status_code == 404, (pid, r.status_code)
    assert f.calls == []


def test_puente_sin_configurar_es_no_disponible():
    d = _tmp("pbn_")
    s = Srv(d, ALLOW_NO_AUTH="true", FIRMAS_BASE_URL="", BRIDGE_API_KEY="")
    try:
        pid = _proyecto(s)
        code, j = _pb(s, pid)
        assert code == 200 and j == {"ok": True, "disponible": False, "entries": []}
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


# ───── control de acceso ─────

def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


@pytest.fixture(scope="module")
def con_auth():
    d = _tmp("pba_")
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
    f.docs = [sellado("HLRA")]
    f.entries = [firmante("HLRA", "Nombre Secreto")]
    assert requests.get(f"{s.base}/api/projects/{P1}/people-book", timeout=10).status_code == 401
    # el administrador miembro es el control positivo; sin acceso es 404 sin_acceso; una sesion de cliente es invalida (401)
    adm = _sesion(s, "adm")
    r = adm.get(f"{s.base}/api/projects/{P1}/people-book", timeout=10)                 # control positivo
    assert r.status_code == 200 and r.json()["entries"][0]["display_name"] == "Nombre Secreto"
    r = adm.get(f"{s.base}/api/projects/{P2}/people-book", timeout=10)                 # sin acceso
    assert r.status_code == 404 and "entries" not in r.json() and "Nombre Secreto" not in r.text
    assert _sesion(s, "cli").get(f"{s.base}/api/projects/{P1}/people-book", timeout=10).status_code == 401
    assert _sesion(s, "cli2").get(f"{s.base}/api/projects/{P1}/people-book", timeout=10).status_code == 401
