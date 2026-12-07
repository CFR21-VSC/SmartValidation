"""
GET /api/projects extendido (parte 1.4): doc_status por proyecto y access_count solo para admin.
Usa bases descartables (nunca la real). El servidor con auth siembra usuarios directo en SQLite.
"""
import hashlib
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest
import requests

from _permisos_helper import sesion_directa

SERVER_PY = Path(__file__).resolve().parent.parent / "server.py"
CAMPOS_PREVIOS = {"id", "name", "system_name", "system_type", "gamp_category", "cliente",
                  "partner_logo", "status", "created_by", "created_at", "updated_at"}
PASS = "clave-de-prueba-1"


def _hash(plain):
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", plain.encode(), salt, 1000)
    return f"pbkdf2_sha256$1000${salt.hex()}${dk.hex()}"


@pytest.fixture(scope="module")
def auth_env():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    tmp = tempfile.mkdtemp(prefix="smart_validation_test_plist_")
    db_path = os.path.join(tmp, "smart_validation.db")
    env = {**os.environ, "DATA_DIR": tmp, "DB_PATH": db_path,
           "AUTH_SECRET_KEY": "test-secret-" + "x" * 40, "FIRMAS_BASE_URL": "",
           "BRIDGE_API_KEY": "", "DATABASE_URL": "", "PORT": str(port)}
    env.pop("ALLOW_NO_AUTH", None)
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
                raise RuntimeError("server.py con auth no levanto")
            time.sleep(0.3)
        else:
            raise RuntimeError("server.py con auth no respondio /health")

        now = time.time()
        con = sqlite3.connect(db_path, timeout=10)
        ids = {k: str(uuid.uuid4()) for k in ("p1", "p2", "p3")}
        for k, name in (("p1", "Proyecto Uno"), ("p2", "Proyecto Dos"), ("p3", "Proyecto Tres")):
            con.execute("INSERT INTO projects (id, name, system_name, cliente, status, created_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?)", (ids[k], name, "SYS-" + k, "Cliente " + k, "in_progress", now, now))
        docs = [("p1", "URS", "draft"), ("p1", "VP", "approved"), ("p1", "EVRA", "needs_revision"),
                ("p2", "URS", "approved")]
        for k, tipo, st in docs:
            con.execute("INSERT INTO documents (id, project_id, doc_type, status, json_data, created_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?)", (f"{ids[k]}_{tipo}", ids[k], tipo, st, "{}", now, now))
        users = {}
        for uname, role, sa in (("adm", "admin", 0), ("sup", "admin", 1), ("aud", "auditor", 0),
                                ("cli1", "client", 0), ("cli2", "client", 0)):
            uid = str(uuid.uuid4())
            users[uname] = uid
            con.execute("INSERT INTO users (id, username, display_name, password_hash, role, is_active, is_superadmin, "
                        "created_at, updated_at) VALUES (?,?,?,?,?,1,?,?,?)",
                        (uid, uname, uname, _hash(PASS), role, sa, now, now))
        # roles y proyectos privados: el administrador es miembro de los tres; el auditor, de p1 y p2
        for uname, k in (("cli1", "p1"), ("cli2", "p1"), ("cli2", "p2"), ("adm", "p1"), ("adm", "p2"), ("adm", "p3"),
                         ("aud", "p1"), ("aud", "p2")):
            con.execute("INSERT INTO project_access (user_id, project_id, access_level, granted_at) VALUES (?,?,?,?)",
                        (users[uname], ids[k], "read", now))
        con.commit()
        con.close()
        yield {"base": base, "ids": ids, "db_path": db_path, "secret": env["AUTH_SECRET_KEY"]}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        shutil.rmtree(tmp, ignore_errors=True)


def _listar(auth_env, usuario):
    # una sesion por usuario (el login tiene limite de intentos por minuto)
    sesiones = auth_env.setdefault("sesiones", {})
    s = sesiones.get(usuario)
    if s is None:
        s = sesiones[usuario] = requests.Session()
        r = s.post(f"{auth_env['base']}/auth/login", json={"username": usuario, "password": PASS}, timeout=15)
        assert r.status_code == 200, r.text
    r = s.get(f"{auth_env['base']}/api/projects", timeout=10)
    assert r.status_code == 200, r.text
    return {p["id"]: p for p in r.json()["projects"]}


def test_admin_recibe_doc_status_y_access_count(auth_env):
    ps = _listar(auth_env, "adm")
    ids = auth_env["ids"]
    assert ps[ids["p1"]]["doc_status"] == {"URS": "draft", "VP": "approved", "EVRA": "needs_revision"}
    assert ps[ids["p2"]]["doc_status"] == {"URS": "approved"}
    # miembros por proyecto (sin contar superadministradores): p1 = cli1, cli2, adm, aud; p2 = cli2, adm, aud; p3 = adm
    assert ps[ids["p1"]]["access_count"] == 4
    assert ps[ids["p2"]]["access_count"] == 3
    assert ps[ids["p3"]]["access_count"] == 1


def test_proyecto_sin_documentos_da_objeto_vacio(auth_env):
    ps = _listar(auth_env, "adm")
    assert ps[auth_env["ids"]["p3"]]["doc_status"] == {}


def test_superadmin_recibe_access_count(auth_env):
    ps = _listar(auth_env, "sup")
    assert ps[auth_env["ids"]["p1"]]["access_count"] == 4
    assert set(ps) == set(auth_env["ids"].values())          # el superadministrador lista todos los proyectos


def test_auditor_ve_todo_pero_no_recibe_access_count(auth_env):
    # modelo nuevo: el auditor ve solo los proyectos donde es miembro y no recibe ni access_count ni doc_status
    ps = _listar(auth_env, "aud")
    ids = auth_env["ids"]
    assert set(ps) == {ids["p1"], ids["p2"]}
    for p in ps.values():
        assert "access_count" not in p
        assert "doc_status" not in p


def test_cliente_solo_ve_sus_proyectos_sin_access_count(auth_env):
    # modelo nuevo: el cliente quedo fuera de SMART Validation; el listado le responde 403 sin_permiso
    for u in ("cli1", "cli2"):
        # los clientes ya no ingresan por /auth/login: sesion preexistente simulada
        s = sesion_directa(auth_env["base"], auth_env["db_path"], auth_env["secret"], u)
        r = s.get(f"{auth_env['base']}/api/projects", timeout=10)
        assert r.status_code == 403 and r.json()["reason"] == "sin_permiso", r.text
        assert "projects" not in r.json()


def test_campos_previos_no_cambian(auth_env):
    ps = _listar(auth_env, "adm")
    p = ps[auth_env["ids"]["p1"]]
    assert CAMPOS_PREVIOS <= set(p)
    assert p["name"] == "Proyecto Uno" and p["system_name"] == "SYS-p1" and p["cliente"] == "Cliente p1"
    assert "snapshot_json" not in p and "code" not in p
    ana = _listar(auth_env, "aud")[auth_env["ids"]["p1"]]
    assert "access_level" not in p and "access_level" not in ana   # access_level dejo de devolverse


def test_doc_status_via_put_en_servidor_dev(live_server):
    r = requests.post(f"{live_server}/api/projects", json={"name": "Dev doc status"}, timeout=5)
    pid = r.json()["id"]
    vacio = {p["id"]: p for p in requests.get(f"{live_server}/api/projects", timeout=5).json()["projects"]}
    assert vacio[pid]["doc_status"] == {}
    requests.put(f"{live_server}/api/projects/{pid}/documents/URS", json={"status": "draft", "content": {"a": 1}}, timeout=5)
    ps = {p["id"]: p for p in requests.get(f"{live_server}/api/projects", timeout=5).json()["projects"]}
    assert ps[pid]["doc_status"] == {"URS": "draft"}
    assert ps[pid]["access_count"] == 0
