"""Rutas del tablero de trazabilidad: GET /api/projects/{id}/tablero-excel y .../verificar.

server.py real en un proceso aparte, con base descartable. Permiso: `exportar_proyecto` (administrador miembro del
proyecto); analista, auditor, cliente, ajeno y sin sesion quedan afuera. La descarga deja la huella en audit_events.
"""
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import uuid

import openpyxl
import pytest
import requests

import _tablero_sintetico as sint
from _permisos_helper import _insertar, sesion_directa
from test_hallazgos_servidor import Srv

PA = sint.PROYECTO
PB = "proj_1800000001_bbbbbb"
PW = "clave-de-prueba-1"


def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


def _con(s):
    c = sqlite3.connect(s.db_path, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _sembrar_proyecto(con, pid, entrada):
    now = time.time()
    snap = {"systemInfo": {}, "tests": entrada["pruebas"], "groups": [], "protocols": []}
    _insertar(con, "projects", {"id": pid, "name": "Proyecto sintético", "code": "SINT-001", "system_name": "Sistema Sintético", "cliente": "Cliente de prueba",
                                "status": "in_progress", "snapshot_json": json.dumps(snap), "snapshot_rev": now, "created_at": now, "updated_at": now,
                                "marca_blanca": 0, "gamp_category": "GAMP 4"})
    for d in entrada["documentos"]:
        _insertar(con, "documents", {"id": f"{pid}_{d['codigo']}", "project_id": pid, "doc_type": d["tipo"], "code": d["codigo"], "title": d["codigo"],
                                     "version": 1, "rev": d["rev"], "status": d["estado"], "json_data": json.dumps(d["contenido"]),
                                     "created_by": "seed", "created_at": now, "updated_at": d["actualizado"], "updated_by": "admin"})
    for e in entrada["ejecuciones"]:
        _insertar(con, "test_executions", {"id": f"{pid}_{e['test_id']}", "project_id": pid, "test_id": e["test_id"], "status": e["status"],
                                           "notes": "", "observations": "", "evidence_ids": json.dumps(e["evidence_ids"]),
                                           "finalized": 1 if e["finalized"] else 0, "executed_by": "anl", "executed_at": e["executed_at"],
                                           "updated_at": e["executed_at"]})
    for ev in entrada["evidencias"]:
        cid = ev["id"].replace(sint.PROYECTO, pid)
        _insertar(con, "evidence_images", {"compound_id": cid, "project_id": pid, "data": "data:image/png;base64,AAAA", "size_bytes": ev["size"],
                                           "updated_at": ev["creada"], "created_at": ev["creada"], "created_by": "anl", "sha256": ev["sha256"],
                                           "mime": ev["mime"], "storage": "db"})


@pytest.fixture(scope="module")
def entorno():
    d = tempfile.mkdtemp(prefix="sv_tablero_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40)
    con = _con(s)
    now = time.time()
    ids = {}
    for u, role in (("adm", "admin"), ("adm2", "admin"), ("anl", "analyst"), ("aud", "auditor"), ("cread", "client")):
        ids[u] = str(uuid.uuid4())
        _insertar(con, "users", {"id": ids[u], "username": u, "display_name": "Nombre " + u, "password_hash": _pbkdf2(PW), "role": role,
                                 "is_active": 1, "is_superadmin": 0, "pin_set": 1, "failed_attempts": 0, "created_at": now, "updated_at": now})
    ent = sint.entrada_sintetica(30, 40, 60)
    _sembrar_proyecto(con, PA, ent)
    _insertar(con, "projects", {"id": PB, "name": "Otro", "system_name": "S", "cliente": "C", "status": "in_progress", "created_at": now, "updated_at": now})
    for u in ("adm", "anl", "aud"):
        _insertar(con, "project_access", {"user_id": ids[u], "project_id": PA, "access_level": "read", "granted_at": now})
    _insertar(con, "project_access", {"user_id": ids["adm2"], "project_id": PB, "access_level": "read", "granted_at": now})
    _insertar(con, "project_access", {"user_id": ids["cread"], "project_id": PA, "access_level": "read", "granted_at": now})
    con.commit()
    con.close()
    ses = {"sin_sesion": requests.Session()}
    for u in ("adm", "adm2", "anl", "aud"):
        se = requests.Session()
        r = se.post(s.base + "/auth/login", json={"username": u, "password": PW}, timeout=10)
        assert r.status_code == 200, (u, r.status_code, r.text)
        ses[u] = se
    ses["cread"] = sesion_directa(s.base, s.db_path, "t" * 40, "cread")
    yield s, ses
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def _get(se, s, pid, sufijo=""):
    return se.get(f"{s.base}/api/projects/{pid}/tablero-excel{sufijo}", timeout=60)


def _eventos(s, pid=None):
    con = _con(s)
    try:
        q = "SELECT project_id, doc_type, username, action, detail FROM audit_events WHERE action='tablero_excel_emitido'"
        a = ()
        if pid:
            q += " AND project_id=?"
            a = (pid,)
        return [tuple(r) for r in con.execute(q + " ORDER BY id", a).fetchall()]
    finally:
        con.close()


def test_admin_miembro_descarga_el_libro_con_las_cabeceras_correctas(entorno):
    s, ses = entorno
    antes = len(_eventos(s, PA))
    r = _get(ses["adm"], s, PA)
    assert r.status_code == 200, r.text[:300]
    h = r.headers
    assert h["Content-Type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert h["Cache-Control"] == "no-store" and h["X-Content-Type-Options"] == "nosniff"
    m = re.fullmatch(r'attachment; filename="(Tablero-trazabilidad-[A-Za-z0-9_-]+-\d{8}\.xlsx)"', h["Content-Disposition"])
    assert m, h["Content-Disposition"]
    assert int(h["Content-Length"]) == len(r.content)
    assert h["X-Tablero-Sha256"] == hashlib.sha256(r.content).hexdigest()
    assert re.fullmatch(r"EMI-\d{8}-[0-9A-F]{8}", h["X-Tablero-Emision"]) and h["X-Tablero-Preliminar"] == "1"
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames[0] == "Tablero" and wb.security.lockStructure and all(ws.protection.sheet for ws in wb)
    assert wb["Trazabilidad"].max_row == 5 + 30 and wb["Casos de prueba"].max_row == 5 + 40
    assert wb["Evidencias"].max_row == 5 + 60
    # el servidor le pasa al tablero el paquete del motor de coherencia (no el calculo de reserva)
    assert "Motor de coherencia no disponible" not in {c.value for c in wb["Observaciones del armado"]["B"]}
    assert "Motor de coherencia" in {c.value for c in wb["Huecos"]["F"]}
    # el estado de Omega no esta configurado en la base de prueba: sin dato, nunca inventado
    assert any("Sin dato" in str(c.value) for c in wb["Documentos"]["G"])
    ev = _eventos(s, PA)
    assert len(ev) == antes + 1
    pid, doc_type, usuario, accion, detalle = ev[-1]
    assert usuario == "adm" and doc_type == "TABLERO" and h["X-Tablero-Emision"] in detalle and h["X-Tablero-Sha256"] in detalle
    assert "PRELIMINAR" in detalle and "30 requisitos" in detalle and "40 casos" in detalle and "60 evidencias" in detalle
    assert "Proyecto sintético" not in detalle and "Cliente de prueba" not in detalle


def test_cada_descarga_es_una_emision_nueva(entorno):
    s, ses = entorno
    a, b = _get(ses["adm"], s, PA), _get(ses["adm"], s, PA)
    assert a.headers["X-Tablero-Emision"] != b.headers["X-Tablero-Emision"]
    assert a.headers["X-Tablero-Sha256"] != b.headers["X-Tablero-Sha256"]


@pytest.mark.parametrize("rol,esperado", [("adm", 200), ("anl", 403), ("aud", 403), ("cread", 401), ("sin_sesion", 401)])
def test_permisos_por_rol(entorno, rol, esperado):
    s, ses = entorno
    n0 = len(_eventos(s))
    r = _get(ses[rol], s, PA)
    assert r.status_code == esperado, (rol, r.status_code, r.text[:200])
    assert len(_eventos(s)) == n0 + (1 if esperado == 200 else 0)
    if esperado != 200:
        assert r.headers.get("Content-Type", "").startswith("application/json")
        assert b"PK" != r.content[:2]


def test_proyecto_ajeno_o_inexistente(entorno):
    s, ses = entorno
    n0 = len(_eventos(s))
    assert _get(ses["adm2"], s, PA).status_code == 404                  # administrador de otro proyecto
    assert _get(ses["adm"], s, PB).status_code == 404                   # el administrador no es miembro de PB
    assert _get(ses["adm"], s, "no-es-un-proyecto").status_code == 404
    assert _get(ses["adm"], s, "proj_1800000009_zzzzzz").status_code == 404
    assert len(_eventos(s)) == n0


def test_la_descarga_no_filtra_texto_del_proyecto_a_los_errores(entorno):
    s, ses = entorno
    r = _get(ses["adm2"], s, PA)
    assert "Proyecto sintético" not in r.text and "Cliente de prueba" not in r.text


def test_verificar_huella_e_identificador(entorno):
    s, ses = entorno
    r = _get(ses["adm"], s, PA)
    sha, emi = r.headers["X-Tablero-Sha256"], r.headers["X-Tablero-Emision"]
    v = ses["adm"].get(f"{s.base}/api/projects/{PA}/tablero-excel/verificar", params={"sha256": sha}, timeout=15)
    assert v.status_code == 200 and v.json()["coincide"] is True
    e0 = v.json()["emisiones"][0]
    assert e0["emision"] == emi and e0["quien"] == "adm" and e0["preliminar"] is True and v.headers["Cache-Control"] == "no-store"
    v2 = ses["adm"].get(f"{s.base}/api/projects/{PA}/tablero-excel/verificar", params={"emision": emi}, timeout=15)
    assert v2.json()["coincide"] is True and v2.json()["emisiones"][0]["sha256"] == sha
    alterado = bytearray(r.content)
    alterado[200] ^= 1
    v3 = ses["adm"].get(f"{s.base}/api/projects/{PA}/tablero-excel/verificar", params={"sha256": hashlib.sha256(bytes(alterado)).hexdigest()}, timeout=15)
    assert v3.status_code == 200 and v3.json()["coincide"] is False and v3.json()["emisiones"] == []


@pytest.mark.parametrize("params", [{}, {"sha256": "x"}, {"sha256": "A" * 65}, {"emision": "EMI-1"}, {"sha256": "a" * 64, "emision": "EMI-20261219-AAAAAAAA"},
                                    {"sha256": "' OR '1'='1"}, {"emision": "EMI-20261219-AAAAAAA%"}])
def test_verificar_rechaza_entradas_invalidas(entorno, params):
    s, ses = entorno
    r = ses["adm"].get(f"{s.base}/api/projects/{PA}/tablero-excel/verificar", params=params, timeout=15)
    assert r.status_code == 400 and r.json()["ok"] is False


@pytest.mark.parametrize("rol,esperado", [("adm", 200), ("anl", 403), ("aud", 403), ("cread", 401), ("sin_sesion", 401), ("adm2", 404)])
def test_verificar_mismos_permisos(entorno, rol, esperado):
    s, ses = entorno
    r = ses[rol].get(f"{s.base}/api/projects/{PA}/tablero-excel/verificar", params={"sha256": "a" * 64}, timeout=15)
    assert r.status_code == esperado, (rol, r.status_code, r.text[:200])


def test_una_emision_de_otro_proyecto_no_figura(entorno):
    s, ses = entorno
    r = _get(ses["adm"], s, PA)
    v = ses["adm2"].get(f"{s.base}/api/projects/{PB}/tablero-excel/verificar", params={"sha256": r.headers["X-Tablero-Sha256"]}, timeout=15)
    assert v.status_code == 200 and v.json()["coincide"] is False


def test_el_servidor_sigue_sano_y_sin_traceback(entorno):
    s, ses = entorno
    assert requests.get(s.base + "/health", timeout=10).status_code == 200
    log = s.output()
    assert "Traceback" not in log, log[-800:]


def test_pedido_declarado_de_otro_sitio_se_rechaza_sin_registrar(entorno):
    s, ses = entorno
    n0 = len(_eventos(s))
    r = ses["adm"].get(f"{s.base}/api/projects/{PA}/tablero-excel", headers={"Sec-Fetch-Site": "cross-site"}, timeout=15)
    assert r.status_code == 403 and r.json()["ok"] is False
    assert len(_eventos(s)) == n0
    ok = ses["adm"].get(f"{s.base}/api/projects/{PA}/tablero-excel", headers={"Sec-Fetch-Site": "same-origin"}, timeout=60)
    assert ok.status_code == 200
