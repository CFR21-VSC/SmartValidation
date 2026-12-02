"""
Task 8 del guardado de documentos: lectores, importadores y puente con la forma unica de json_data.
server.py real en un proceso aparte con base descartable (nunca la base real). El motor de analitica y la Suite
de Firmas son servidores falsos locales en puertos libres que capturan lo que reciben.
"""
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

BRIDGE_KEY = "test-bridge-key-" + uuid.uuid4().hex

_RE_PUSH = re.compile(r"^/bridge/projects/([^/]+)/documents/([^/]+)$")
_RE_COMM = re.compile(r"^/bridge/projects/([^/]+)/documents/([^/]+)/comments$")
_RE_STATUS = re.compile(r"^/bridge/projects/([^/]+)/documents-status$")


def _servidor_falso(handler_cls):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_address[1]}"


class Motor:
    """Motor de analitica falso: guarda lo que recibe y contesta un resultado limpio."""

    def __init__(self):
        self.recibido = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                outer.recibido.append((self.path, body))
                if self.path == "/coherence-pack":
                    resp = {"isClean": True, "idInventory": {}, "sequenceGaps": []}
                else:
                    resp = {"gaps": [], "coherenceIssues": [], "cascadeIssues": []}
                raw = json.dumps(resp).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.srv, self.url = _servidor_falso(H)

    def reset(self):
        self.recibido.clear()


class Firmas:
    """Suite de Firmas falsa: captura los PUT de documentos y responde estado/comentarios de lo enviado."""

    def __init__(self):
        self.puts = []          # (path, body)
        self.enviados = set()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _r(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_PUT(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                if self.headers.get("X-Bridge-Key") != BRIDGE_KEY:
                    return self._r(401, {"detail": "clave"})
                m = _RE_PUSH.match(self.path)
                if m:
                    outer.puts.append((self.path, body))
                    outer.enviados.add((m.group(1), m.group(2)))
                    return self._r(200, {"ok": True})
                self._r(200, {"ok": True})

            def do_GET(self):
                if self.headers.get("X-Bridge-Key") != BRIDGE_KEY:
                    return self._r(401, {"detail": "clave"})
                ms = _RE_STATUS.match(self.path)
                if ms:
                    docs = [{"doc_type": t, "status": "in_review", "locked": False, "review_closed": False,
                             "approval_round": None, "sealed_at": None, "json_hash": None,
                             "signers_total": 0, "signers_signed": 0}
                            for (p, t) in sorted(outer.enviados) if p == ms.group(1)]
                    return self._r(200, {"ok": True, "documents": docs})
                if _RE_COMM.match(self.path):
                    return self._r(200, {"ok": True, "comments": []})
                self._r(404, {"detail": "nf"})

        self.srv, self.url = _servidor_falso(H)

    def reset(self):
        self.puts.clear()
        self.enviados.clear()


@pytest.fixture(scope="module")
def env():
    d = tempfile.mkdtemp(prefix="smart_validation_readers_")
    motor, firmas = Motor(), Firmas()
    s = Srv(d, ALLOW_NO_AUTH="true", FIRMAS_BASE_URL=firmas.url, BRIDGE_API_KEY=BRIDGE_KEY,
            ANALYTICS_BASE_URL=motor.url)
    yield s, motor, firmas, d
    s.stop()
    motor.srv.shutdown()
    firmas.srv.shutdown()
    shutil.rmtree(d, ignore_errors=True)


# ───────────────────────── utilitarios ─────────────────────────

def contrato(code, typ="URS", extra="texto base", secciones=None):
    return {"type": typ, "document": {"code": code, "titleEs": "Titulo " + code, "version": "1.0"},
            "secciones": secciones if secciones is not None else [{"id": "s-" + code, "texto": extra}]}


def envuelto(code, typ, data):
    return {"type": typ, "code": code, "version": "1.0", "title": "Titulo " + code, "data": data,
            "fileName": code + ".json", "loadedAt": "2026-01-01T00:00:00Z", "derivedRefs": {}}


def _con(s):
    c = sqlite3.connect(s.db_path, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _sql(s, sql, params=()):
    c = _con(s)
    try:
        c.execute(sql, params)
        c.commit()
    finally:
        c.close()


def _rows(s, pid):
    c = _con(s)
    try:
        return [dict(r) for r in c.execute("SELECT * FROM documents WHERE project_id=? ORDER BY created_at, id",
                                           (pid,))]
    finally:
        c.close()


def _audit(s, pid, like):
    c = _con(s)
    try:
        return [dict(r) for r in c.execute("SELECT * FROM audit_events WHERE project_id=? AND action LIKE ? "
                                           "ORDER BY id", (pid, like))]
    finally:
        c.close()


def proyecto(s):
    r = requests.post(s.base + "/api/projects", json={"name": "P" + uuid.uuid4().hex[:6]}, timeout=10)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def sembrar(s, pid, doc_type, code, content, status="draft", rev=1, did=None):
    """Fila insertada por SQL, como los datos reales (tipo en minuscula, contenido a veces envuelto)."""
    did = did or f"{pid}_{doc_type}_{uuid.uuid4().hex[:6]}"
    now = time.time()
    _sql(s, "INSERT INTO documents (id, project_id, doc_type, code, version, rev, status, json_data, created_by, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
         (did, pid, doc_type, code, 1, rev, status, json.dumps(content, ensure_ascii=False), "seed", now, now))
    return did


def put(s, pid, t, body, code=None):
    u = f"{s.base}/api/projects/{pid}/documents/{t}" + (f"?code={code}" if code else "")
    return requests.put(u, json=body, timeout=20)


def pack(s, pid, para="IOQ"):
    return requests.get(f"{s.base}/api/projects/{pid}/coherence-pack?for={para}", timeout=20)


def bridge_correccion(s, pid, t, content, confirmed=False):
    return requests.post(f"{s.base}/api/bridge/projects/{pid}/documents/{t}/validate-and-push",
                         json={"json_data": content, "confirmed": confirmed, "actor_username": "firmante"},
                         headers={"X-Bridge-Key": BRIDGE_KEY}, timeout=20)


# ───────────────────────── coherence-pack ─────────────────────────

def test_coherence_pack_receives_contracts_for_legacy_wrapped_rows(env):
    s, motor, _f, _d = env
    pid = proyecto(s)
    c_urs = contrato("URS-001", "URS", "uno")
    sembrar(s, pid, "urs", "URS-001", envuelto("URS-001", "URS", c_urs))     # envuelta + tipo en minuscula
    c_ra = contrato("RA-001", "RA", "dos")
    sembrar(s, pid, "RA", "RA-001", c_ra)                                    # cruda
    motor.reset()
    r = pack(s, pid)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    paths = [p for p, _b in motor.recibido]
    assert paths == ["/coherence-pack"]
    body = motor.recibido[0][1]
    assert body["projectId"] == pid and body["generatingFor"] == "IOQ"
    assert body["documents"] == {"URS": c_urs, "RA": c_ra}      # contratos crudos, tipos en mayuscula


def test_coherence_pack_merges_two_piq_modules(env):
    s, motor, _f, _d = env
    pid = proyecto(s)
    s1 = [{"id": "iq1", "texto": "uno"}, {"id": "iq2", "texto": "dos"}]
    s2 = [{"id": "iq3", "texto": "tres"}]
    # se crean en orden inverso al de los codigos: el motor recibe las secciones en orden de codigo
    assert put(s, pid, "PIQ", contrato("PIQ-MOD02", "PIQ", secciones=s2), code="PIQ-MOD02").status_code == 200
    assert put(s, pid, "PIQ", contrato("PIQ-MOD01", "PIQ", secciones=s1), code="PIQ-MOD01").status_code == 200
    motor.reset()
    r = pack(s, pid)
    assert r.status_code == 200, r.text
    docs = motor.recibido[0][1]["documents"]
    assert list(docs) == ["PIQ"]
    assert docs["PIQ"]["secciones"] == s1 + s2
    assert docs["PIQ"]["document"]["code"] == "PIQ-MOD01"     # copia superficial del primero por codigo
    # no se modifico nada de lo guardado
    por_codigo = {r_["code"]: json.loads(r_["json_data"]) for r_ in _rows(s, pid)}
    assert por_codigo["PIQ-MOD01"]["secciones"] == s1 and por_codigo["PIQ-MOD02"]["secciones"] == s2


# ───────────────────────── envio a Firmas ─────────────────────────

def test_send_to_firmas_sends_contract(env):
    s, _m, firmas, _d = env
    pid = proyecto(s)
    c_urs = contrato("URS-001", "URS", "para firmas")
    sembrar(s, pid, "urs", "URS-001", envuelto("URS-001", "URS", c_urs))
    firmas.reset()
    r = requests.post(f"{s.base}/api/projects/{pid}/documents/URS/send-to-firmas", timeout=20)
    assert r.status_code == 200, r.text
    assert len(firmas.puts) == 1
    path, body = firmas.puts[0]
    assert path.endswith("/documents/URS")
    assert body["json_data"] == c_urs                       # contrato crudo, no la envoltura
    # con ?code= tambien
    r = requests.post(f"{s.base}/api/projects/{pid}/documents/URS/send-to-firmas?code=URS-001", timeout=20)
    assert r.status_code == 200, r.text
    # codigo que no existe -> 404; codigo de otro tipo -> 400 type_mismatch
    r = requests.post(f"{s.base}/api/projects/{pid}/documents/URS/send-to-firmas?code=URS-999", timeout=20)
    assert r.status_code == 404 and r.json()["reason"] == "not_found"
    r = requests.post(f"{s.base}/api/projects/{pid}/documents/URS/send-to-firmas?code=URS%20001", timeout=20)
    assert r.status_code == 400 and r.json()["reason"] == "invalid_code"


def test_send_to_firmas_multi_type_409(env):
    s, _m, firmas, _d = env
    pid = proyecto(s)
    assert put(s, pid, "PIQ", contrato("PIQ-MOD01", "PIQ"), code="PIQ-MOD01").status_code == 200
    assert put(s, pid, "PIQ", contrato("PIQ-MOD02", "PIQ"), code="PIQ-MOD02").status_code == 200
    firmas.reset()
    # sin decir cual (hay dos): no se adivina
    r = requests.post(f"{s.base}/api/projects/{pid}/documents/PIQ/send-to-firmas", timeout=20)
    assert r.status_code == 409 and r.json()["reason"] == "multi_firmas", r.text
    # el segundo (mas nuevo) no se manda por ahora, y el aviso explica cual si se puede
    r = requests.post(f"{s.base}/api/projects/{pid}/documents/PIQ/send-to-firmas?code=PIQ-MOD02", timeout=20)
    assert r.status_code == 409, r.text
    j = r.json()
    assert j["ok"] is False and j["reason"] == "multi_firmas"
    assert j["error"].startswith("La Suite de Firmas todavía recibe un documento por tipo; «PIQ-MOD02»")
    assert "otro PIQ en el proyecto" in j["error"] and "solo se puede enviar «PIQ-MOD01»" in j["error"]
    g = requests.get(f"{s.base}/api/projects/{pid}/documents/PIQ/firmas-comments?code=PIQ-MOD02", timeout=20)
    assert g.status_code == 409 and g.json()["reason"] == "multi_firmas"
    g = requests.get(f"{s.base}/api/projects/{pid}/documents/PIQ/firmas-comments", timeout=20)
    assert g.status_code == 409 and g.json()["reason"] == "multi_firmas"
    assert firmas.puts == []                                  # nada llego a Firmas
    assert _audit(s, pid, "sent_to_firmas") == []
    # el primero (el mas antiguo) SI se puede enviar
    r = requests.post(f"{s.base}/api/projects/{pid}/documents/PIQ/send-to-firmas?code=PIQ-MOD01", timeout=20)
    assert r.status_code == 200, r.text
    assert len(firmas.puts) == 1 and firmas.puts[0][1]["json_data"]["document"]["code"] == "PIQ-MOD01"
    assert len(_audit(s, pid, "sent_to_firmas")) == 1


# ───────────────────────── correcciones desde Firmas ─────────────────────────

def test_firmas_correction_multi_type_409(env):
    s, motor, _f, _d = env
    pid = proyecto(s)
    assert put(s, pid, "PIQ", contrato("PIQ-MOD01", "PIQ", "a"), code="PIQ-MOD01").status_code == 200
    assert put(s, pid, "PIQ", contrato("PIQ-MOD02", "PIQ", "b"), code="PIQ-MOD02").status_code == 200
    antes = _rows(s, pid)
    motor.reset()
    r = bridge_correccion(s, pid, "PIQ", contrato("PIQ-MOD01", "PIQ", "corregido"))
    assert r.status_code == 409, r.text
    assert r.json()["reason"] == "multi_firmas" and r.json()["ok"] is False
    assert _rows(s, pid) == antes                              # ninguna fila cambio
    assert _audit(s, pid, "corrected_via_firmas") == []


def test_firmas_correction_single_type_updates_rev(env):
    s, motor, _f, _d = env
    pid = proyecto(s)
    sembrar(s, pid, "urs", "URS-001", envuelto("URS-001", "URS", contrato("URS-001", "URS", "vieja")))
    nuevo = contrato("URS-001", "URS", "corregida por firmas")
    motor.reset()
    r = bridge_correccion(s, pid, "URS", nuevo)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True and j["rev"] == 2 and j["code"] == "URS-001" and j["changed"] is True
    filas = _rows(s, pid)
    assert len(filas) == 1 and filas[0]["rev"] == 2
    assert json.loads(filas[0]["json_data"]) == nuevo           # forma unica (cruda)
    a = _audit(s, pid, "corrected_via_firmas")
    assert len(a) == 1 and a[0]["username"] == "firmante" and "origen: bridge" in a[0]["detail"]
    # el motor recibio contratos crudos (antes: el contenido envuelto desenvuelto; despues: la correccion)
    analisis = [b for p, b in motor.recibido if p == "/analyze"]
    assert len(analisis) == 2
    assert analisis[0]["documents"]["urs"]["secciones"][0]["texto"] == "vieja"
    assert analisis[1]["documents"]["urs"] == nuevo
    assert all("data" not in d for b in analisis for d in b["documents"].values())


# ───────────────────────── listado de proyectos ─────────────────────────

def test_projects_list_doc_status_aggregated(env):
    s, _m, _f, _d = env
    pid = proyecto(s)
    sembrar(s, pid, "PIQ", "PIQ-MOD01", contrato("PIQ-MOD01", "PIQ"), status="draft")
    sembrar(s, pid, "PIQ", "PIQ-MOD02", contrato("PIQ-MOD02", "PIQ"), status="needs_revision")
    sembrar(s, pid, "PIQ", "PIQ-MOD03", contrato("PIQ-MOD03", "PIQ"), status="draft")
    sembrar(s, pid, "urs", "URS-001", contrato("URS-001", "URS"), status="draft")
    r = requests.get(f"{s.base}/api/projects", timeout=15)
    assert r.status_code == 200, r.text
    p = next(x for x in r.json()["projects"] if x["id"] == pid)
    assert p["doc_status"] == {"PIQ": "needs_revision", "URS": "draft"}


def test_firma_status_uses_uppercase_types(env):
    s, _m, firmas, _d = env
    pid = proyecto(s)
    sembrar(s, pid, "urs", "URS-001", contrato("URS-001", "URS"))
    sembrar(s, pid, "piq", "PIQ-MOD01", contrato("PIQ-MOD01", "PIQ"))
    sembrar(s, pid, "piq", "PIQ-MOD02", contrato("PIQ-MOD02", "PIQ"))
    r = requests.get(f"{s.base}/api/projects/{pid}/firma-status", timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["disponible"] is True
    assert sorted(j["documentos"]) == ["PIQ", "URS"]


# ───────────────────────── exportar / importar ─────────────────────────

def test_export_includes_code_and_contract(env):
    s, _m, _f, _d = env
    pid = proyecto(s)
    c_urs = contrato("URS-001", "URS", "uno")
    sembrar(s, pid, "urs", "URS-001", envuelto("URS-001", "URS", c_urs))
    assert put(s, pid, "PIQ", contrato("PIQ-MOD01", "PIQ"), code="PIQ-MOD01").status_code == 200
    assert put(s, pid, "PIQ", contrato("PIQ-MOD02", "PIQ"), code="PIQ-MOD02").status_code == 200
    r = requests.get(f"{s.base}/api/projects/{pid}/export", timeout=15)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["schemaVersion"] == "2.0"
    docs = {d["code"]: d for d in b["documents"]}
    assert sorted(docs) == ["PIQ-MOD01", "PIQ-MOD02", "URS-001"]
    u = docs["URS-001"]
    assert u["docType"] == "URS" and u["content"] == c_urs and u["rev"] == 1 and u["status"] == "draft"
    for k in ("docType", "code", "title", "version", "rev", "status", "content"):
        assert k in u
    assert docs["PIQ-MOD01"]["docType"] == "PIQ" and docs["PIQ-MOD01"]["title"] == "Titulo PIQ-MOD01"


def test_import_two_piq_and_wrapped_content(env):
    s, _m, _f, _d = env
    c1 = contrato("PIQ-MOD01", "PIQ", "uno")
    c2 = contrato("PIQ-MOD02", "PIQ", "dos")
    c_urs = contrato("URS-001", "URS", "urs")
    bundle = {"schemaVersion": "2.0", "project": {"name": "Importado"}, "workflow": {"x": 1}, "documents": [
        {"docType": "PIQ", "code": "PIQ-MOD01", "version": 1, "status": "draft", "content": c1},
        {"docType": "PIQ", "code": "PIQ-MOD02", "version": 1, "status": "needs_revision", "content": c2},
        {"docType": "urs", "content": envuelto("URS-001", "URS", c_urs)},            # envuelto, sin code
        {"docType": "NO VALIDO!", "code": "X-1", "content": {"type": "X"}},         # tipo invalido
        {"docType": "RA", "content": contrato("RA-001", "RA", "ra") | {"type": "URS"}},   # tipo no coincide
    ]}
    r = requests.post(f"{s.base}/api/projects/import", json=bundle, timeout=20)
    assert r.status_code == 201, r.text
    j = r.json()
    pid = j["project_id"]
    assert j["ok"] is True and j["doc_count"] == 3 and j["workflow"] == {"x": 1}
    sk = {(x["docType"], x.get("code")): x["reason"] for x in j["skipped"]}
    assert len(j["skipped"]) == 2
    assert ("NO VALIDO!", "X-1") in sk
    assert sk[("RA", "RA-001")] == "type_mismatch"       # sin code en el bundle: se informa el derivado del contenido
    filas = {f["code"]: f for f in _rows(s, pid)}
    assert sorted(filas) == ["PIQ-MOD01", "PIQ-MOD02", "URS-001"]
    assert json.loads(filas["PIQ-MOD01"]["json_data"]) == c1
    assert json.loads(filas["PIQ-MOD02"]["json_data"]) == c2
    assert json.loads(filas["URS-001"]["json_data"]) == c_urs             # el contenido envuelto queda crudo
    assert filas["PIQ-MOD02"]["status"] == "needs_revision" and filas["PIQ-MOD01"]["status"] == "draft"
    assert all(f["doc_type"] == "PIQ" for c, f in filas.items() if c.startswith("PIQ"))
    assert filas["URS-001"]["doc_type"] == "URS" and all(f["rev"] == 1 for f in filas.values())
    # ida y vuelta: exportar el importado y volver a importarlo conserva los dos PIQ
    b2 = requests.get(f"{s.base}/api/projects/{pid}/export", timeout=15).json()
    r2 = requests.post(f"{s.base}/api/projects/import", json=b2, timeout=20).json()
    assert r2["doc_count"] == 3 and r2["skipped"] == []


def test_import_shared_project_code_across_types(env):
    s, _m, _f, _d = env
    bundle = {"schemaVersion": "2.0", "project": {"name": "Compartido"}, "documents": [
        {"docType": t, "content": contrato("EMQC-001", t, t)} for t in ("HLRA", "URS", "FRS")]}
    r = requests.post(f"{s.base}/api/projects/import", json=bundle, timeout=20)
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["doc_count"] == 3 and j["skipped"] == []
    codigos = sorted(f["code"] for f in _rows(s, j["project_id"]))
    assert codigos == ["EMQC-001", "EMQC-001-FRS", "EMQC-001-URS"]


# ───────────────────────── carpeta vinculada ─────────────────────────

def test_folder_import_by_code(env):
    s, _m, _f, d = env
    pid = proyecto(s)
    carpeta = os.path.join(d, "ai-docs-" + uuid.uuid4().hex[:6])
    os.makedirs(carpeta)
    c1 = contrato("PIQ-MOD01", "PIQ", "uno")
    c2 = contrato("PIQ-MOD02", "PIQ", "dos")
    for nombre, c in (("a.json", c1), ("b.json", c2)):
        with open(os.path.join(carpeta, nombre), "w", encoding="utf-8-sig") as f:
            json.dump(c, f)
    r = requests.post(f"{s.base}/api/projects/{pid}/folder", json={"folder_path": carpeta}, timeout=15)
    assert r.status_code == 200, r.text
    sc = requests.get(f"{s.base}/api/projects/{pid}/folder-scan", timeout=15).json()
    assert [(f["filename"], f["already_imported"], f.get("code")) for f in sc["files"]] == [
        ("a.json", False, "PIQ-MOD01"), ("b.json", False, "PIQ-MOD02")]
    r = requests.post(f"{s.base}/api/projects/{pid}/folder-import", json={"filenames": ["a.json", "b.json"]},
                      timeout=20)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["imported"] == 2 and all(x["ok"] for x in j["results"])
    filas = {f["code"]: f for f in _rows(s, pid)}
    assert sorted(filas) == ["PIQ-MOD01", "PIQ-MOD02"]
    assert json.loads(filas["PIQ-MOD01"]["json_data"]) == c1
    assert json.loads(filas["PIQ-MOD02"]["json_data"]) == c2
    # ya importados, por codigo (no por tipo)
    sc = requests.get(f"{s.base}/api/projects/{pid}/folder-scan", timeout=15).json()
    assert [f["already_imported"] for f in sc["files"]] == [True, True]
    # un tercer archivo del mismo tipo con otro codigo NO esta importado aunque el tipo si
    c3 = contrato("PIQ-MOD03", "PIQ", "tres")
    with open(os.path.join(carpeta, "c.json"), "w", encoding="utf-8") as f:
        json.dump(c3, f)
    sc = requests.get(f"{s.base}/api/projects/{pid}/folder-scan", timeout=15).json()
    assert {f["filename"]: f["already_imported"] for f in sc["files"]} == {"a.json": True, "b.json": True,
                                                                          "c.json": False}
    # reimportar uno cambia SOLO su fila (rev +1) y deja audit "vía folder"
    c1b = contrato("PIQ-MOD01", "PIQ", "uno cambiado")
    with open(os.path.join(carpeta, "a.json"), "w", encoding="utf-8") as f:
        json.dump(c1b, f)
    r = requests.post(f"{s.base}/api/projects/{pid}/folder-import", json={"filenames": ["a.json", "c.json"]},
                      timeout=20)
    assert r.status_code == 200 and r.json()["imported"] == 2, r.text
    filas = {f["code"]: f for f in _rows(s, pid)}
    assert sorted(filas) == ["PIQ-MOD01", "PIQ-MOD02", "PIQ-MOD03"]
    assert filas["PIQ-MOD01"]["rev"] == 2 and filas["PIQ-MOD02"]["rev"] == 1
    assert json.loads(filas["PIQ-MOD02"]["json_data"]) == c2
    assert any("vía folder" in a["detail"] for a in _audit(s, pid, "doc_%"))
