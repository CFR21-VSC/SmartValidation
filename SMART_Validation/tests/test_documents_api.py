"""
Task 6 del guardado de documentos: API de documentos por codigo, version esperada (rev) y bloqueo por
aprobacion segun Firmas. server.py real en un proceso aparte con base descartable (nunca la base real);
Firmas es un servidor falso local (como en test_firma_status.py).
"""
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import pytest
import requests

from test_hallazgos_servidor import Srv
from _permisos_helper import sesion_directa
from test_firma_status import BRIDGE_KEY, Firmas, doc as firma_doc, sellado

ROOT = Path(__file__).resolve().parent.parent
PW = "clave-de-prueba-1"
SCRATCH = os.environ.get("SV_SCRATCH_DOCAPI") or (
    os.path.join(tempfile.gettempdir(), "sv_tests_docapi"))


def _tmp(prefijo):
    os.makedirs(SCRATCH, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefijo, dir=SCRATCH)


# ───────────────────────── utilitarios ─────────────────────────

def contrato(code, typ="URS", titulo="Titulo", extra=None):
    d = {"type": typ, "document": {"code": code, "titleEs": titulo, "version": "1.0"},
         "secciones": [{"id": "s1", "titulo": "Alcance", "texto": extra or "texto base"}]}
    return d


def _con(s):
    for i in range(6):
        try:
            c = sqlite3.connect(s.db_path, timeout=10)
            c.row_factory = sqlite3.Row
            c.execute("SELECT 1 FROM documents LIMIT 1")
            return c
        except sqlite3.OperationalError:
            time.sleep(0.5)
    raise RuntimeError("no se pudo abrir la base")


def _rows(s, pid):
    c = _con(s)
    try:
        return [dict(r) for r in c.execute("SELECT * FROM documents WHERE project_id=? ORDER BY created_at, id", (pid,))]
    finally:
        c.close()


def _audit(s, pid, prefijo="doc_"):
    c = _con(s)
    try:
        return [dict(r) for r in c.execute(
            "SELECT * FROM audit_events WHERE project_id=? AND action LIKE ? ORDER BY id", (pid, prefijo + "%"))]
    finally:
        c.close()


def _sql(s, sql, params=()):
    c = _con(s)
    try:
        c.execute(sql, params)
        c.commit()
    finally:
        c.close()


def proyecto(s):
    r = requests.post(s.base + "/api/projects", json={"name": "P" + uuid.uuid4().hex[:6]}, timeout=10)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def url(s, pid, t, code=None):
    u = f"{s.base}/api/projects/{pid}/documents/{t}"
    return u + (f"?code={code}" if code is not None else "")


def put(s, pid, t, body, code=None, **kw):
    return requests.put(url(s, pid, t, code), json=body, timeout=20, **kw)


def get(s, pid, t, code=None):
    return requests.get(url(s, pid, t, code), timeout=20)


def sembrar(s, pid, doc_type, code, content, status="draft", rev=1, did=None, sin_code=False):
    """Fila insertada por SQL (como lo hacian los escritores viejos o los datos reales)."""
    did = did or f"{pid}_{doc_type}"
    now = time.time()
    _sql(s, "INSERT INTO documents (id, project_id, doc_type, code, version, rev, status, json_data, created_by, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
         (did, pid, doc_type, None if sin_code else code, 1, rev, status, json.dumps(content, ensure_ascii=False),
          "seed", now, now))
    return did


# ───────────────────────── servidores ─────────────────────────

@pytest.fixture(scope="module")
def srv():
    d = _tmp("da_")
    s = Srv(d, ALLOW_NO_AUTH="true")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def entorno_firmas():
    d = _tmp("daf_")
    f = Firmas()
    s = Srv(d, ALLOW_NO_AUTH="true", FIRMAS_BASE_URL=f.url, BRIDGE_API_KEY=BRIDGE_KEY)
    yield s, f
    s.stop()
    f.srv.shutdown()
    shutil.rmtree(d, ignore_errors=True)


def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


PA = "proj_1700000000_aaaaaa"


@pytest.fixture(scope="module")
def entorno_auth():
    d = _tmp("daa_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40)
    c = sqlite3.connect(s.db_path, timeout=10)
    now = time.time()
    ids = {}
    for u, role in (("adm", "admin"), ("aud", "auditor"), ("cread", "client"), ("cnone", "client")):
        ids[u] = str(uuid.uuid4())
        c.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,"
                  "failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (ids[u], u, u, None, _pbkdf2(PW), role, 1, 0, 1, 0, None, now, now))
    c.execute("INSERT INTO projects (id,name,system_name,cliente,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
              (PA, "PA", "S", "C", "in_progress", now, now))
    c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)",
              (ids["cread"], PA, "read", now))
    # roles y proyectos privados: el administrador y el auditor necesitan acceso explicito al proyecto
    for u in ("adm", "aud"):
        c.execute("INSERT INTO project_access (user_id,project_id,access_level,granted_at) VALUES (?,?,?,?)",
                  (ids[u], PA, "read", now))
    c.commit()
    c.close()
    ses = {}
    for u in ("adm", "aud", "cread", "cnone"):
        if u.startswith("c"):   # los clientes ya no ingresan por /auth/login: sesion preexistente simulada
            ses[u] = sesion_directa(s.base, s.db_path, "t" * 40, u)
            continue
        se = requests.Session()
        r = se.post(s.base + "/auth/login", json={"username": u, "password": PW}, timeout=10)
        assert r.status_code == 200, (u, r.status_code, r.text)
        ses[u] = se
    yield s, ses
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


# ───────────────────────── alta / actualizacion por tipo y por codigo ─────────────────────────

def test_put_without_code_updates_single_doc_of_type(srv):
    pid = proyecto(srv)
    r = put(srv, pid, "URS", contrato("URS-DOC"))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True and j["created"] is True and j["changed"] is True
    assert j["code"] == "URS-DOC" and j["doc_type"] == "URS" and j["rev"] == 1
    r2 = put(srv, pid, "URS", contrato("URS-DOC", extra="otro texto"))
    j2 = r2.json()
    assert r2.status_code == 200 and j2["created"] is False and j2["changed"] is True
    assert j2["rev"] == 2 and j2["id"] == j["id"]
    filas = _rows(srv, pid)
    assert len(filas) == 1 and filas[0]["rev"] == 2 and filas[0]["version"] == 1
    assert filas[0]["code"] == "URS-DOC" and filas[0]["doc_type"] == "URS"
    assert filas[0]["title"] == "Titulo" and filas[0]["updated_by"] == "dev"


def test_post_behaves_like_put(srv):
    pid = proyecto(srv)
    r = requests.post(url(srv, pid, "HLRA"), json=contrato("HLRA-1", "HLRA"), timeout=10)
    assert r.status_code == 200 and r.json()["created"] is True
    r = requests.post(url(srv, pid, "HLRA"), json=contrato("HLRA-1", "HLRA", extra="v2"), timeout=10)
    assert r.json()["rev"] == 2


def test_put_with_code_creates_second_doc_same_type(srv):
    pid = proyecto(srv)
    assert put(srv, pid, "URS", contrato("URS-A")).status_code == 200
    r = put(srv, pid, "URS", contrato("URS-B"), code="URS-B")
    assert r.status_code == 200, r.text
    assert r.json()["created"] is True and r.json()["code"] == "URS-B" and r.json()["rev"] == 1
    filas = _rows(srv, pid)
    assert sorted(f["code"] for f in filas) == ["URS-A", "URS-B"]
    assert len({f["id"] for f in filas}) == 2
    # se siguen actualizando por separado
    r = put(srv, pid, "URS", contrato("URS-B", extra="nuevo"), code="URS-B")
    assert r.json()["rev"] == 2 and r.json()["created"] is False
    assert {f["code"]: f["rev"] for f in _rows(srv, pid)} == {"URS-A": 1, "URS-B": 2}


def test_get_without_code_ambiguous_409_lists_codes(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-Z"))
    put(srv, pid, "URS", contrato("URS-B"), code="URS-B")
    r = get(srv, pid, "URS")
    assert r.status_code == 409
    j = r.json()
    assert j["ok"] is False and j["reason"] == "ambiguous" and j["codes"] == ["URS-B", "URS-Z"] and j["error"]
    # el PUT sin codigo tampoco adivina
    r = put(srv, pid, "URS", contrato("URS-Z", extra="x"))
    assert r.status_code == 409 and r.json()["reason"] == "ambiguous"
    # ni el DELETE
    r = requests.delete(url(srv, pid, "URS"), timeout=10)
    assert r.status_code == 409 and r.json()["reason"] == "ambiguous"
    assert len(_rows(srv, pid)) == 2


def test_get_and_delete_with_code(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-A", titulo="Uno"))
    put(srv, pid, "URS", contrato("URS-B", titulo="Dos"), code="URS-B")
    g = get(srv, pid, "URS", "URS-B")
    assert g.status_code == 200
    d = g.json()["document"]
    assert d["code"] == "URS-B" and d["doc_type"] == "URS" and d["title"] == "Dos" and d["rev"] == 1
    assert d["content"] == contrato("URS-B", titulo="Dos")
    assert json.loads(d["json_data"]) == d["content"]
    assert d["doc_version"] == "1.0" and d["project_id"] == pid and d["status"] == "draft"
    assert set(d) == {"id", "project_id", "doc_type", "code", "title", "file_name", "version", "doc_version", "rev",
                      "status", "created_by", "created_at", "updated_by", "updated_at", "content", "json_data"}
    assert get(srv, pid, "URS", "NO-EXISTE").status_code == 404
    assert get(srv, pid, "URS", "NO-EXISTE").json()["reason"] == "not_found"
    r = requests.delete(url(srv, pid, "URS", "URS-B"), timeout=10)
    assert r.status_code == 200 and r.json()["ok"] is True
    assert [f["code"] for f in _rows(srv, pid)] == ["URS-A"]
    assert get(srv, pid, "URS", "URS-B").status_code == 404
    # sin codigo ahora es el unico
    assert get(srv, pid, "URS").json()["document"]["code"] == "URS-A"
    a = _audit(srv, pid, "doc_delete")
    assert len(a) == 1 and "URS-B" in a[0]["detail"] and a[0]["doc_type"].upper() == "URS"
    # borrar uno que no existe
    r = requests.delete(url(srv, pid, "URS", "URS-B"), timeout=10)
    assert r.status_code == 404 and r.json()["reason"] == "not_found"


def test_type_in_path_is_case_insensitive(srv):
    pid = proyecto(srv)
    assert put(srv, pid, "urs", contrato("URS-DOC")).status_code == 200
    assert put(srv, pid, "Urs", contrato("URS-DOC", extra="b")).json()["rev"] == 2
    assert len(_rows(srv, pid)) == 1
    assert _rows(srv, pid)[0]["doc_type"] == "URS"
    for t in ("URS", "urs", "UrS"):
        j = get(srv, pid, t).json()
        assert j["document"]["doc_type"] == "URS"
    assert requests.delete(url(srv, pid, "uRs"), timeout=10).status_code == 200
    assert _rows(srv, pid) == []


# ───────────────────────── version esperada ─────────────────────────

def test_expected_rev_mismatch_409_conflict(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", {"content": contrato("URS-DOC"), "expectedRev": 0})
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="a"), "expectedRev": 1})
    assert r.status_code == 200 and r.json()["rev"] == 2
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="b"), "expectedRev": 1})
    assert r.status_code == 409
    j = r.json()
    assert j["ok"] is False and j["reason"] == "conflict" and j["current_rev"] == 2
    assert j["updated_by"] == "dev" and j["updated_at"] and "URS-DOC" in j["error"]
    assert "status" not in j or j.get("status") in (None, 409)
    assert json.loads(_rows(srv, pid)[0]["json_data"]) == contrato("URS-DOC", extra="a")


def test_stale_expected_rev_with_identical_content_is_ok_no_change(srv):
    """Reintento tras un corte de red: el servidor ya tiene exactamente lo que llega -> ok, sin 409."""
    pid = proyecto(srv)
    put(srv, pid, "URS", {"content": contrato("URS-DOC"), "expectedRev": 0})
    put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="a"), "expectedRev": 1})  # rev 2
    antes = _audit(srv, pid)
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="a"), "expectedRev": 1})  # reintento
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True and j["changed"] is False and j["rev"] == 2
    assert j["code"] == "URS-DOC" and j["created"] is False
    assert _audit(srv, pid) == antes and _rows(srv, pid)[0]["rev"] == 2


def test_stale_expected_rev_with_different_content_or_status_is_still_409(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", {"content": contrato("URS-DOC"), "expectedRev": 0})
    put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="a"), "expectedRev": 1})  # rev 2
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="b"), "expectedRev": 1})
    assert r.status_code == 409 and r.json()["reason"] == "conflict" and r.json()["current_rev"] == 2
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="a"), "expectedRev": 1,
                              "status": "needs_revision"})
    assert r.status_code == 409 and r.json()["reason"] == "conflict"
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC", titulo="Otro", extra="a"), "expectedRev": 1})
    assert r.status_code == 409 and r.json()["reason"] == "conflict"
    f = _rows(srv, pid)
    assert len(f) == 1 and f[0]["rev"] == 2 and json.loads(f[0]["json_data"]) == contrato("URS-DOC", extra="a")


def test_expected_rev_zero_on_existing_409(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-DOC"))
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="x"), "expectedRev": 0})
    assert r.status_code == 409 and r.json()["reason"] == "conflict" and r.json()["current_rev"] == 1


def test_expected_rev_on_deleted_404(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-DOC"))
    requests.delete(url(srv, pid, "URS"), timeout=10)
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC"), "expectedRev": 1})
    assert r.status_code == 404 and r.json()["reason"] == "not_found" and "URS-DOC" in r.json()["error"]
    assert _rows(srv, pid) == []
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC"), "expectedRev": 3}, code="URS-DOC")
    assert r.status_code == 404 and r.json()["reason"] == "not_found"
    assert _rows(srv, pid) == []


@pytest.mark.parametrize("malo", ["1", -1, 1.5, True, [], {}])
def test_expected_rev_invalid_400(srv, malo):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-DOC"))
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="x"), "expectedRev": malo})
    assert r.status_code == 400 and r.json()["ok"] is False
    assert _rows(srv, pid)[0]["rev"] == 1


def test_concurrent_puts_same_expected_rev_only_one_wins(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-DOC"))
    res = [None, None]
    barrera = threading.Barrier(2)

    def hilo(i):
        barrera.wait()
        res[i] = put(srv, pid, "URS", {"content": contrato("URS-DOC", extra=f"hilo {i}"), "expectedRev": 1})

    ts = [threading.Thread(target=hilo, args=(i,)) for i in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    codigos = sorted(r.status_code for r in res)
    assert codigos == [200, 409], [r.text for r in res]
    perdedor = next(r for r in res if r.status_code == 409)
    assert perdedor.json()["reason"] == "conflict"
    f = _rows(srv, pid)
    assert len(f) == 1 and f[0]["rev"] == 2


def test_identical_content_is_noop(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-DOC"))
    antes = _audit(srv, pid)
    r = put(srv, pid, "URS", contrato("URS-DOC"))
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True and j["changed"] is False and j["rev"] == 1 and j["created"] is False
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC"), "expectedRev": 1})
    assert r.json()["changed"] is False and r.json()["rev"] == 1
    assert _audit(srv, pid) == antes and _rows(srv, pid)[0]["rev"] == 1
    # cambiar el estado pedido SI es un cambio
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC"), "expectedRev": 1, "status": "needs_revision"})
    assert r.json()["changed"] is True and r.json()["rev"] == 2
    assert _rows(srv, pid)[0]["status"] == "needs_revision"
    # sin status pedido se conserva
    r = put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="x"), "expectedRev": 2})
    assert _rows(srv, pid)[0]["status"] == "needs_revision"
    # 'approved' del sistema viejo no se puede pedir: queda draft
    put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="x"), "expectedRev": 3, "status": "approved"})
    assert _rows(srv, pid)[0]["status"] == "draft"


def test_no_expected_rev_is_audited_as_such(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-DOC"))
    put(srv, pid, "URS", contrato("URS-DOC", extra="x"))
    put(srv, pid, "URS", {"content": contrato("URS-DOC", extra="y"), "expectedRev": 2})
    a = _audit(srv, pid)
    assert [x["action"] for x in a] == ["doc_create", "doc_update", "doc_update"]
    assert "sin versión esperada" in a[1]["detail"] and "sin versión esperada" not in a[2]["detail"]
    assert "URS-DOC" in a[1]["detail"] and "rev 2" in a[1]["detail"] and "hash_previo" in a[1]["detail"]
    assert a[1]["doc_type"].upper() == "URS"


# ───────────────────────── forma de json_data, tipo y codigo ─────────────────────────

def test_wrapped_payload_stored_as_contract(srv):
    pid = proyecto(srv)
    inner = {"zeta": 1, "type": "URS", "document": {"code": "URS-W", "titleEs": "Título ñandú"}, "secciones": [{"a": "é"}],
             "alfa": 2}
    envoltura = {"type": "URS", "code": "URS-W", "version": "1.0", "title": "Titulo cliente", "data": inner,
                 "fileName": "urs.json", "loadedAt": "2026-01-01", "derivedRefs": None}
    r = requests.put(url(srv, pid, "URS"), data=json.dumps(envoltura), headers={"Content-Type": "application/json"}, timeout=10)
    assert r.status_code == 200, r.text
    f = _rows(srv, pid)[0]
    assert f["json_data"] == json.dumps(inner, ensure_ascii=False)
    stored = json.loads(f["json_data"])
    assert "data" not in stored and list(stored.keys()) == ["zeta", "type", "document", "secciones", "alfa"]
    assert f["title"] == "Título ñandú" and f["file_name"] == "urs.json" and f["code"] == "URS-W"
    # el cliente tambien puede mandar la envoltura dentro de {content, expectedRev}? el contenido se desenvuelve igual
    r = put(srv, pid, "URS", {"content": envoltura, "expectedRev": 1})
    assert r.json()["changed"] is False


def test_meta_code_used_when_contract_has_no_document_code(srv):
    pid = proyecto(srv)
    envoltura = {"type": "URS", "code": "URS-META", "title": "T", "data": {"type": "URS", "secciones": []}}
    r = requests.put(url(srv, pid, "URS"), json=envoltura, timeout=10)
    assert r.status_code == 200 and r.json()["code"] == "URS-META"


def test_type_mismatch_400(srv):
    pid = proyecto(srv)
    r = put(srv, pid, "URS", contrato("RA-1", "RA"))
    assert r.status_code == 400 and r.json()["reason"] == "type_mismatch" and r.json()["ok"] is False
    assert _rows(srv, pid) == []
    # el tipo del contrato se compara sin importar mayusculas
    assert put(srv, pid, "URS", contrato("URS-1", "urs")).status_code == 200
    # y un documento existente se pide con el tipo equivocado
    r = get(srv, pid, "RA", "URS-1")
    assert r.status_code == 400 and r.json()["reason"] == "type_mismatch"
    r = put(srv, pid, "RA", contrato("URS-1", "RA"), code="URS-1")
    assert r.status_code == 400 and r.json()["reason"] == "type_mismatch"
    r = requests.delete(url(srv, pid, "RA", "URS-1"), timeout=10)
    assert r.status_code == 400 and r.json()["reason"] == "type_mismatch"
    assert len(_rows(srv, pid)) == 1


def test_invalid_code_400(srv):
    pid = proyecto(srv)
    for malo in ("URS 001", "URS/001", "-URS", "x" * 81, "URS<1>"):
        r = put(srv, pid, "URS", contrato(malo))
        assert r.status_code == 400 and r.json()["reason"] == "invalid_code", (malo, r.text)
        assert "letras, números, punto, guion y guion bajo" in r.json()["error"]
    for malo in ("URS%20001", "..%2Fx", "a%00b", "URS-1%0A"):
        r = requests.get(f"{srv.base}/api/projects/{pid}/documents/URS?code={malo}", timeout=10)
        assert r.status_code == 400 and r.json()["reason"] == "invalid_code", (malo, r.text)
    r = requests.get(f"{srv.base}/api/projects/{pid}/documents/URS?code=", timeout=10)
    assert r.status_code == 400 and r.json()["reason"] == "invalid_code"
    assert _rows(srv, pid) == []


def test_rename_code(srv):
    pid = proyecto(srv)
    r1 = put(srv, pid, "URS", contrato("URS-001"))
    r = put(srv, pid, "URS", {"content": contrato("URS-002"), "expectedRev": 1}, code="URS-001")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["code"] == "URS-002" and j["rev"] == 2 and j["id"] == r1.json()["id"] and j["created"] is False
    filas = _rows(srv, pid)
    assert len(filas) == 1 and filas[0]["code"] == "URS-002"
    assert get(srv, pid, "URS", "URS-001").status_code == 404
    a = _audit(srv, pid, "doc_update")
    assert len(a) == 1 and "URS-001" in a[0]["detail"] and "URS-002" in a[0]["detail"]


def test_rename_to_taken_code_409(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-A"))
    put(srv, pid, "URS", contrato("URS-B"), code="URS-B")
    antes = _rows(srv, pid)
    r = put(srv, pid, "URS", {"content": contrato("URS-A", extra="cambia"), "expectedRev": 1}, code="URS-B")
    assert r.status_code == 409 and r.json()["reason"] == "code_taken" and r.json()["ok"] is False
    assert _rows(srv, pid) == antes


def test_rename_ignores_taken_code_of_other_type_but_alta_explicit_conflicts(srv):
    """Aclaracion B: el codigo coincide con el de OTRO tipo -> no es renombre; en alta explicita (?code=) es code_taken."""
    pid = proyecto(srv)
    put(srv, pid, "HLRA", contrato("P-1", "HLRA"))
    r = put(srv, pid, "URS", contrato("P-1"), code="P-1")
    assert r.status_code == 400 and r.json()["reason"] == "type_mismatch"   # ese codigo pertenece a un HLRA
    r = put(srv, pid, "URS", contrato("P-1"), code="URS-NUEVO")
    assert r.status_code == 409 and r.json()["reason"] == "code_taken"
    assert [f["code"] for f in _rows(srv, pid)] == ["P-1"]


# ───────────────────────── codigo compartido entre tipos (aclaracion B) ─────────────────────────

def test_same_document_code_across_types(srv):
    pid = proyecto(srv)
    tipos = ("HLRA", "URS", "FRS")
    for t in tipos:
        r = put(srv, pid, t, contrato("PROYECTO-1", t))
        assert r.status_code == 200, (t, r.text)
    codigos = {f["doc_type"]: f["code"] for f in _rows(srv, pid)}
    assert codigos == {"HLRA": "PROYECTO-1", "URS": "PROYECTO-1-URS", "FRS": "PROYECTO-1-FRS"}
    for vuelta in range(3):
        for t in tipos:
            r = put(srv, pid, t, contrato("PROYECTO-1", t, extra=f"vuelta {vuelta}"))
            assert r.status_code == 200, (vuelta, t, r.text)
            assert r.json()["changed"] is True and r.json()["created"] is False
            assert r.json()["code"] == codigos[t]
        # contenido igual = sin cambios, tampoco 409
        for t in tipos:
            r = put(srv, pid, t, contrato("PROYECTO-1", t, extra=f"vuelta {vuelta}"))
            assert r.status_code == 200 and r.json()["changed"] is False
    filas = _rows(srv, pid)
    assert len(filas) == 3 and {f["doc_type"]: f["code"] for f in filas} == codigos
    assert {f["doc_type"]: f["rev"] for f in filas} == {"HLRA": 4, "URS": 4, "FRS": 4}
    # con version esperada tambien
    r = put(srv, pid, "URS", {"content": contrato("PROYECTO-1", "URS", extra="z"), "expectedRev": 4})
    assert r.status_code == 200 and r.json()["rev"] == 5 and r.json()["code"] == "PROYECTO-1-URS"


def test_shared_code_suffix_also_taken_is_code_taken(srv):
    pid = proyecto(srv)
    put(srv, pid, "HLRA", contrato("P-2", "HLRA"))
    sembrar(srv, pid, "OTRO", "P-2-URS", contrato("P-2-URS", "OTRO"))
    r = put(srv, pid, "URS", contrato("P-2"))
    assert r.status_code == 409 and r.json()["reason"] == "code_taken"
    assert len(_rows(srv, pid)) == 2


def test_shared_code_row_inserted_by_sql_with_null_code_is_healed(srv):
    pid = proyecto(srv)
    sembrar(srv, pid, "HLRA", None, contrato("P-3", "HLRA"), sin_code=True)
    r = put(srv, pid, "URS", contrato("P-3"))
    assert r.status_code == 200 and r.json()["code"] == "P-3-URS"
    assert {f["doc_type"]: f["code"] for f in _rows(srv, pid)} == {"HLRA": "P-3", "URS": "P-3-URS"}


# ───────────────────────── doc_type en minuscula en datos reales (aclaracion A) ─────────────────────────

def test_lowercase_doc_type_row_found_by_any_case_without_second_row(srv):
    pid = proyecto(srv)
    sembrar(srv, pid, "hlra", "HLRA-1", contrato("HLRA-1", "HLRA", titulo="Original"))
    for t in ("HLRA", "hlra"):
        g = get(srv, pid, t)
        assert g.status_code == 200, (t, g.text)
        d = g.json()["document"]
        assert d["doc_type"] == "HLRA" and d["code"] == "HLRA-1" and d["rev"] == 1
    assert get(srv, pid, "HLRA", "HLRA-1").status_code == 200
    # listado
    lst = requests.get(f"{srv.base}/api/projects/{pid}/documents", timeout=10).json()["documents"]
    assert [d["doc_type"] for d in lst] == ["HLRA"]
    # PUT con ambas grafias actualiza la misma fila
    r = put(srv, pid, "HLRA", contrato("HLRA-1", "HLRA", titulo="Cambiado"))
    assert r.status_code == 200 and r.json()["created"] is False and r.json()["rev"] == 2 and r.json()["doc_type"] == "HLRA"
    r = put(srv, pid, "hlra", contrato("HLRA-1", "HLRA", titulo="Cambiado 2"))
    assert r.status_code == 200 and r.json()["created"] is False and r.json()["rev"] == 3
    assert len(_rows(srv, pid)) == 1
    # DELETE por cualquiera de las dos
    assert requests.delete(url(srv, pid, "hlra"), timeout=10).status_code == 200
    assert _rows(srv, pid) == []
    sembrar(srv, pid, "hlra", "HLRA-1", contrato("HLRA-1", "HLRA"))
    assert requests.delete(url(srv, pid, "HLRA"), timeout=10).status_code == 200
    assert _rows(srv, pid) == []


def test_lowercase_row_new_rows_are_uppercase_and_multi_doc_count_is_case_insensitive(srv):
    pid = proyecto(srv)
    sembrar(srv, pid, "urs", "URS-1", contrato("URS-1"))
    # segundo documento del tipo, ya hay uno en minuscula: sin ?code= es el mismo documento
    r = put(srv, pid, "URS", contrato("URS-2"), code="URS-2")
    assert r.status_code == 200 and r.json()["created"] is True
    assert get(srv, pid, "urs").status_code == 409 and get(srv, pid, "URS").json()["codes"] == ["URS-1", "URS-2"]
    assert {f["code"]: f["doc_type"] for f in _rows(srv, pid)} == {"URS-1": "urs", "URS-2": "URS"}
    # lista: firma None (el tipo tiene dos documentos) y ambos con doc_type en mayuscula
    lst = requests.get(f"{srv.base}/api/projects/{pid}/documents", timeout=10).json()["documents"]
    assert [d["doc_type"] for d in lst] == ["URS", "URS"] and all(d["firma"] is None for d in lst)


def test_lowercase_row_locked_by_firmas_upper_type(entorno_firmas):
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    sembrar(s, pid, "hlra", "HLRA-1", contrato("HLRA-1", "HLRA"))
    f.docs["*"] = [sellado("HLRA")]
    r = put(s, pid, "hlra", contrato("HLRA-1", "HLRA", extra="x"))
    assert r.status_code == 409 and r.json()["reason"] == "aprobado"
    assert requests.delete(url(s, pid, "HLRA"), timeout=10).status_code == 409


# ───────────────────────── bloqueo por aprobacion ─────────────────────────

def test_legacy_approved_status_blocks_put_and_delete(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-DOC"))
    _sql(srv, "UPDATE documents SET status='approved' WHERE project_id=?", (pid,))
    antes = _rows(srv, pid)
    r = put(srv, pid, "URS", contrato("URS-DOC", extra="cambio"))
    assert r.status_code == 409 and r.json()["reason"] == "aprobado" and r.json()["ok"] is False
    assert "«URS-DOC» está aprobado y sellado en Omega" in r.json()["error"]
    assert "No se puede modificar" in r.json()["error"] and "reabr" not in r.json()["error"]
    r = requests.delete(url(srv, pid, "URS"), timeout=10)
    assert r.status_code == 409 and r.json()["reason"] == "aprobado"
    assert _rows(srv, pid) == antes


def test_firmas_aprobado_blocks_put(entorno_firmas):
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    assert put(s, pid, "URS", contrato("URS-DOC")).status_code == 200
    assert put(s, pid, "HLRA", contrato("HLRA-1", "HLRA")).status_code == 200
    f.docs["*"] = [sellado("URS"), firma_doc("HLRA")]
    antes = _rows(s, pid)
    r = put(s, pid, "URS", contrato("URS-DOC", extra="cambio"))
    assert r.status_code == 409 and r.json()["reason"] == "aprobado"
    assert requests.delete(url(s, pid, "URS"), timeout=10).status_code == 409
    # una alta de otro documento del mismo tipo aprobado tambien se frena
    r = put(s, pid, "URS", contrato("URS-OTRO"), code="URS-OTRO")
    assert r.status_code == 409 and r.json()["reason"] == "aprobado"
    assert _rows(s, pid) == antes
    # un tipo en revision (no aprobado) sigue editable
    assert put(s, pid, "HLRA", contrato("HLRA-1", "HLRA", extra="x")).status_code == 200


def test_firmas_down_blocks_only_docs_sent_to_firmas(entorno_firmas):
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    put(s, pid, "URS", contrato("URS-DOC"))
    put(s, pid, "HLRA", contrato("HLRA-1", "HLRA"))
    _sql(s, "INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
            "VALUES (?,?,?,?,?,?,?)", (pid, "URS", "dev", "sent_to_firmas", "Envio", "127.0.0.1", time.time()))
    f.modo = "500"
    antes = _rows(s, pid)
    r = put(s, pid, "URS", contrato("URS-DOC", extra="cambio"))
    assert r.status_code == 503 and r.json()["reason"] == "firmas_sin_dato" and r.json()["ok"] is False
    assert "No se pudo confirmar con Omega si «URS-DOC» está aprobado" in r.json()["error"]
    assert "No se guardó" in r.json()["error"]
    assert requests.delete(url(s, pid, "URS"), timeout=10).status_code == 503
    assert _rows(s, pid) == antes
    # el que nunca se mando a Firmas se guarda aunque Firmas este caido
    r = put(s, pid, "HLRA", contrato("HLRA-1", "HLRA", extra="x"))
    assert r.status_code == 200 and r.json()["changed"] is True
    f.modo = "ok"


def test_firmas_unreachable_entirely_blocks_only_docs_sent(entorno_firmas):
    """Firmas responde basura/lista invalida: igual que caido."""
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    put(s, pid, "URS", contrato("URS-DOC"))
    _sql(s, "INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
            "VALUES (?,?,?,?,?,?,?)", (pid, "urs", "dev", "sent_to_firmas", "Envio", "127.0.0.1", time.time()))
    f.modo = "basura"
    assert put(s, pid, "URS", contrato("URS-DOC", extra="x")).status_code == 503
    f.modo = "ok"


def test_lock_check_bypasses_cache(entorno_firmas):
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    f.docs["*"] = [firma_doc("URS")]
    assert put(s, pid, "URS", contrato("URS-DOC")).status_code == 200
    # el estado de lectura (con cache de 30 s) todavia dice "en revision"
    assert requests.get(f"{s.base}/api/projects/{pid}/firma-status", timeout=10).json()["documentos"]["URS"]["estado"] == "en_revision"
    f.docs["*"] = [sellado("URS")]     # se sella justo ahora
    r = put(s, pid, "URS", contrato("URS-DOC", extra="despues de sellar"))
    assert r.status_code == 409 and r.json()["reason"] == "aprobado"
    assert json.loads(_rows(s, pid)[0]["json_data"]) == contrato("URS-DOC")


def test_firmas_not_configured_means_free(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-DOC"))
    _sql(srv, "INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
              "VALUES (?,?,?,?,?,?,?)", (pid, "URS", "dev", "sent_to_firmas", "Envio", "127.0.0.1", time.time()))
    assert put(srv, pid, "URS", contrato("URS-DOC", extra="x")).status_code == 200


def _py(s, codigo, extra_env=None):
    env = {**os.environ, "DATA_DIR": s.tmp, "DB_PATH": s.db_path, "DATABASE_URL": "", "FIRMAS_BASE_URL": "",
           "BRIDGE_API_KEY": "", "PORT": "1"}
    env.update(extra_env or {})
    p = subprocess.run([sys.executable, "-c", codigo], cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=90)
    assert p.returncode == 0, p.stdout[-1500:] + p.stderr[-1500:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def _puente(s, pid, c):
    return requests.post(f"{s.base}/api/bridge/projects/{pid}/documents/URS/validate-and-push", timeout=30,
                         headers={"X-Bridge-Key": BRIDGE_KEY},
                         json={"json_data": c, "confirmed": True, "actor_username": "suite-firmas"})


def test_el_puente_respeta_lo_aprobado_y_sigue_corrigiendo_la_ronda_en_curso(entorno_firmas):
    """Lo aprobado o sellado en Omega no se reabre ni por el puente (la correccion va por adenda); una ronda en curso sigue
    recibiendo sus correcciones. Falla cerrado: sin respuesta de Omega de un documento ya enviado, no se escribe."""
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    put(s, pid, "URS", contrato("URS-DOC"))
    r = _puente(s, pid, contrato("URS-DOC", extra="corregido en la ronda"))             # ronda en curso: pasa
    assert r.status_code == 200 and r.json()["changed"] is True, r.text
    assert len(_audit(s, pid, "corrected_via_firmas")) == 1
    f.docs["*"] = [sellado("URS")]
    antes = _rows(s, pid)
    r = _puente(s, pid, contrato("URS-DOC", extra="corregido tras el sellado"))
    assert r.status_code == 409 and r.json()["reason"] == "aprobado", r.text
    assert _rows(s, pid) == antes and len(_audit(s, pid, "corrected_via_firmas")) == 1
    _sql(s, "UPDATE documents SET status = 'approved' WHERE project_id = ?", (pid,))      # aprobado local (dato heredado)
    f.reset()
    r = _puente(s, pid, contrato("URS-DOC", extra="otra"))
    assert r.status_code == 409 and r.json()["reason"] == "aprobado", r.text


def test_el_puente_en_un_proyecto_cerrado_tampoco_escribe(entorno_firmas):
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    put(s, pid, "URS", contrato("URS-DOC"))
    _sql(s, "UPDATE projects SET status = 'closed' WHERE id = ?", (pid,))
    antes = _rows(s, pid)
    r = _puente(s, pid, contrato("URS-DOC", extra="x"))
    assert r.status_code == 409 and r.json()["reason"] == "proyecto_cerrado", r.text
    assert _rows(s, pid) == antes


def test_multi_disabled_when_server_has_no_multi_support(srv):
    pid = proyecto(srv)
    put(srv, pid, "URS", contrato("URS-A"))
    prog = (
        "import json, server\n"
        "server._db_init()\n"
        "db = server._get_db()\n"
        "server._DOCS_MULTI_PER_TYPE = False\n"
        f"r = server._doc_write(db, {pid!r}, 'URS', {json.dumps(contrato('URS-B'))}, code='URS-B', expected_rev=None, "
        "username='x', ip='', source='api')\n"
        "print(json.dumps(r))\n")
    out = _py(srv, prog)
    assert out["ok"] is False and out["status"] == 409 and out["reason"] == "multi_disabled"
    assert "avisá al administrador" in out["error"]
    assert [f["code"] for f in _rows(srv, pid)] == ["URS-A"]


# ───────────────────────── listado, rev y firma ─────────────────────────

def test_documents_list_shape(entorno_firmas):
    s, f = entorno_firmas
    f.reset()
    pid = proyecto(s)
    put(s, pid, "HLRA", contrato("HLRA-1", "HLRA", titulo="Hl"))
    time.sleep(0.02)
    put(s, pid, "URS", contrato("URS-A"))
    time.sleep(0.02)
    put(s, pid, "URS", contrato("URS-B"), code="URS-B")
    f.docs["*"] = [sellado("HLRA"), firma_doc("URS")]
    assert put(s, pid, "HLRA", contrato("HLRA-1", "HLRA", titulo="otro")).status_code == 409   # refresca la cache
    j = requests.get(f"{s.base}/api/projects/{pid}/documents", timeout=10).json()
    assert set(j) == {"ok", "documents", "firma_disponible", "docs_sig"} and j["ok"] is True and j["firma_disponible"] is True
    assert re.fullmatch(r"[0-9a-f]{16}", j["docs_sig"])
    claves = {"id", "doc_type", "code", "title", "file_name", "version", "doc_version", "rev", "status", "created_at",
              "updated_at", "updated_by", "firma"}
    docs = j["documents"]
    assert [d["code"] for d in docs] == ["HLRA-1", "URS-A", "URS-B"]       # por created_at
    for d in docs:
        assert set(d) == claves, set(d) ^ claves
    h = docs[0]
    assert h["doc_type"] == "HLRA" and h["title"] == "Hl" and h["doc_version"] == "1.0" and h["rev"] == 1
    assert h["firma"] == {"estado": "aprobado", "sealed_at": "2026-12-02T15:04:05.123456+00:00", "signers_total": 2,
                          "signers_signed": 2}
    assert docs[1]["firma"] is None and docs[2]["firma"] is None          # URS tiene dos documentos
    # Firmas caido -> firma None y firma_disponible False
    f.modo = "500"
    time.sleep(1.2)
    pid2 = proyecto(s)
    put(s, pid2, "URS", contrato("URS-A"))
    j2 = requests.get(f"{s.base}/api/projects/{pid2}/documents", timeout=15).json()
    assert j2["firma_disponible"] is False and j2["documents"][0]["firma"] is None
    f.modo = "ok"


def test_documents_list_without_firmas_configured(srv):
    pid = proyecto(srv)
    j = requests.get(f"{srv.base}/api/projects/{pid}/documents", timeout=10).json()
    assert j["documents"] == [] and j["firma_disponible"] is False and j["docs_sig"] == "0"


def test_rev_docs_sig_changes_on_create_update_delete(srv):
    pid = proyecto(srv)

    def sig():
        j = requests.get(f"{srv.base}/api/projects/{pid}/rev", timeout=10).json()
        assert j["ok"] is True and "rev" in j and "updated_at" in j
        return j["docs_sig"]

    s0 = sig()
    assert s0 == "0"
    put(srv, pid, "URS", contrato("URS-A"))
    s1 = sig()
    assert s1 != s0 and re.fullmatch(r"[0-9a-f]{16}", s1)
    put(srv, pid, "URS", contrato("URS-A"))                       # sin cambios
    assert sig() == s1
    put(srv, pid, "URS", contrato("URS-A", extra="x"))
    s2 = sig()
    assert s2 != s1
    put(srv, pid, "URS", contrato("URS-B"), code="URS-B")
    s3 = sig()
    assert s3 not in (s1, s2)
    requests.delete(url(srv, pid, "URS", "URS-B"), timeout=10)
    s4 = sig()
    assert s4 == s2 or s4 != s3
    requests.delete(url(srv, pid, "URS", "URS-A"), timeout=10)
    assert sig() == "0"
    # el docs_sig del listado coincide con el de /rev
    put(srv, pid, "URS", contrato("URS-A"))
    assert requests.get(f"{srv.base}/api/projects/{pid}/documents", timeout=10).json()["docs_sig"] == sig()


# ───────────────────────── acceso y permisos ─────────────────────────

def test_client_without_access_403_no_leak(entorno_auth):
    s, ses = entorno_auth
    adm, cnone = ses["adm"], ses["cnone"]
    r = adm.put(url(s, PA, "URS"), json=contrato("URS-A"), timeout=10)
    assert r.status_code == 200, r.text
    existe = cnone.get(url(s, PA, "URS", "URS-A"), timeout=10)
    no_existe = cnone.get(url(s, PA, "URS", "URS-NO"), timeout=10)
    sin_codigo = cnone.get(url(s, PA, "URS"), timeout=10)
    # las cuentas cliente ya no entran: su sesion (preexistente) es invalida -> 401, el mismo cuerpo exista o no el codigo
    assert existe.status_code == no_existe.status_code == sin_codigo.status_code == 401
    assert existe.json() == no_existe.json() == sin_codigo.json()
    assert "URS-A" not in existe.text
    assert cnone.get(f"{s.base}/api/projects/{PA}/documents", timeout=10).status_code == 401
    assert cnone.get(f"{s.base}/api/projects/{PA}/rev", timeout=10).status_code == 401
    # escritura: 404 igual exista o no el codigo
    for cod in ("URS-A", "URS-NO"):
        assert cnone.put(url(s, PA, "URS", cod), json=contrato(cod), timeout=10).status_code == 401
        assert cnone.delete(url(s, PA, "URS", cod), timeout=10).status_code == 401
    # el cliente (aun con fila de acceso) quedo fuera de SMART Validation: 401 en todo, lectura incluida
    cread = ses["cread"]
    assert cread.get(url(s, PA, "URS", "URS-A"), timeout=10).status_code == 401
    assert cread.put(url(s, PA, "URS", "URS-A"), json=contrato("URS-A", extra="x"), timeout=10).status_code == 401
    assert cread.delete(url(s, PA, "URS", "URS-A"), timeout=10).status_code == 401
    assert json.loads(_rows(s, PA)[0]["json_data"]) == contrato("URS-A")


def test_auditor_can_read_cannot_write(entorno_auth):
    # modelo nuevo: el auditor de un proyecto solo ve el reporte de ejecuciones; ni lee ni lista documentos (403)
    s, ses = entorno_auth
    aud = ses["aud"]
    ses["adm"].put(url(s, PA, "RA"), json=contrato("RA-1", "RA"), timeout=10)
    assert aud.get(url(s, PA, "RA"), timeout=10).status_code == 403
    assert aud.get(url(s, PA, "RA", "RA-1"), timeout=10).status_code == 403
    assert aud.get(f"{s.base}/api/projects/{PA}/documents", timeout=10).status_code == 403
    assert aud.get(f"{s.base}/api/projects/{PA}/rev", timeout=10).status_code == 403
    assert ses["adm"].get(f"{s.base}/api/projects/{PA}/rev", timeout=10).json()["docs_sig"] != "0"
    antes = _rows(s, PA)
    assert aud.put(url(s, PA, "RA"), json=contrato("RA-1", "RA", extra="x"), timeout=10).status_code == 403
    assert aud.post(url(s, PA, "RA"), json=contrato("RA-1", "RA", extra="x"), timeout=10).status_code == 403
    assert aud.delete(url(s, PA, "RA"), timeout=10).status_code == 403
    assert _rows(s, PA) == antes


def test_unauthenticated_401(entorno_auth):
    s, _ = entorno_auth
    assert requests.get(url(s, PA, "URS", "URS-A"), timeout=10).status_code == 401
    assert requests.put(url(s, PA, "URS"), json=contrato("URS-A"), timeout=10).status_code == 401


# ───────────────────────── tamano y compresion (aclaracion C) ─────────────────────────

def _cuerpo_de(bytes_aprox):
    return contrato("URS-BIG", extra="x" * bytes_aprox)


def test_put_accepts_document_of_3_mb_uncompressed(srv):
    pid = proyecto(srv)
    r = put(srv, pid, "URS", _cuerpo_de(3 * 1024 * 1024))
    assert r.status_code == 200, r.text[:300]
    assert len(_rows(srv, pid)[0]["json_data"]) > 3 * 1024 * 1024
    # con version esperada, y de cuerpo envuelto
    r = put(srv, pid, "URS", {"content": _cuerpo_de(3 * 1024 * 1024 + 7), "expectedRev": 1})
    assert r.status_code == 200 and r.json()["rev"] == 2


def test_put_rejects_document_over_5_mb_with_413_too_large(srv):
    pid = proyecto(srv)
    r = put(srv, pid, "URS", _cuerpo_de(5 * 1024 * 1024 + 1024))
    assert r.status_code == 413 and r.json()["reason"] == "too_large" and r.json()["ok"] is False
    assert _rows(srv, pid) == []
    # justo debajo del tope entra
    base = len(json.dumps(contrato("URS-BIG", extra=""), ensure_ascii=False))
    r = put(srv, pid, "URS", _cuerpo_de(5 * 1024 * 1024 - base - 10))
    assert r.status_code == 200, r.text[:200]


def test_put_accepts_valid_gzip_body(srv):
    pid = proyecto(srv)
    cuerpo = json.dumps({"content": _cuerpo_de(2 * 1024 * 1024), "expectedRev": 0}).encode()
    comp = gzip.compress(cuerpo)
    assert len(comp) < len(cuerpo)
    r = requests.put(url(srv, pid, "URS"), data=comp, timeout=30,
                     headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
    assert r.status_code == 200, r.text[:300]
    assert r.json()["rev"] == 1 and len(_rows(srv, pid)) == 1
    # y la que pasa de 5 MB ya descomprimida sigue siendo 413 too_large
    grande = gzip.compress(json.dumps(_cuerpo_de(5 * 1024 * 1024 + 4096)).encode())
    r = requests.put(url(srv, proyecto(srv), "URS"), data=grande, timeout=30,
                     headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
    assert r.status_code == 413 and r.json()["reason"] == "too_large"


def test_put_gzip_bomb_rejected_without_expanding(srv):
    pid = proyecto(srv)
    bomba = gzip.compress(b"[" + b"0," * (200 * 1024 * 1024 // 2) + b"0]", compresslevel=9)
    assert len(bomba) < 1024 * 1024
    r = requests.put(url(srv, pid, "URS"), data=bomba, timeout=60,
                     headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
    assert r.status_code == 413 and r.json()["reason"] == "too_large"
    assert _rows(srv, pid) == []


def test_put_invalid_gzip_and_unknown_encoding(srv):
    pid = proyecto(srv)
    r = requests.put(url(srv, pid, "URS"), data=b"no soy gzip", timeout=10,
                     headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
    assert r.status_code == 400 and r.json()["ok"] is False
    r = requests.put(url(srv, pid, "URS"), data=b"{}", timeout=10,
                     headers={"Content-Type": "application/json", "Content-Encoding": "br"})
    assert r.status_code == 415
    r = requests.put(url(srv, pid, "URS"), data=b"{no json", timeout=10, headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["ok"] is False
    r = requests.put(url(srv, pid, "URS"), data=b"[1,2]", timeout=10, headers={"Content-Type": "application/json"})
    assert r.status_code == 400
    assert _rows(srv, pid) == []
