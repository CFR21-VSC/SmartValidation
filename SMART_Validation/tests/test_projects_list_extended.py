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
        for uname, k in (("cli1", "p1"), ("cli2", "p1"), ("cli2", "p2")):
            con.execute("INSERT INTO project_access (user_id, project_id, access_level, granted_at) VALUES (?,?,?,?)",
                        (users[uname], ids[k], "read", now))
        con.commit()
        con.close()
        yield {"base": base, "ids": ids}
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
    assert ps[ids["p1"]]["access_count"] == 2
    assert ps[ids["p2"]]["access_count"] == 1
    assert ps[ids["p3"]]["access_count"] == 0


def test_proyecto_sin_documentos_da_objeto_vacio(auth_env):
    ps = _listar(auth_env, "adm")
    assert ps[auth_env["ids"]["p3"]]["doc_status"] == {}


def test_superadmin_recibe_access_count(auth_env):
    ps = _listar(auth_env, "sup")
    assert ps[auth_env["ids"]["p1"]]["access_count"] == 2


def test_auditor_ve_todo_pero_no_recibe_access_count(auth_env):
    ps = _listar(auth_env, "aud")
    assert set(ps) == set(auth_env["ids"].values())
    for p in ps.values():
        assert "access_count" not in p
        assert "doc_status" in p


def test_cliente_solo_ve_sus_proyectos_sin_access_count(auth_env):
    ids = auth_env["ids"]
    ps1 = _listar(auth_env, "cli1")
    assert set(ps1) == {ids["p1"]}
    assert ps1[ids["p1"]]["doc_status"] == {"URS": "draft", "VP": "approved", "EVRA": "needs_revision"}
    assert "access_count" not in ps1[ids["p1"]]
    ps2 = _listar(auth_env, "cli2")
    assert set(ps2) == {ids["p1"], ids["p2"]}
    # el estado de documentos de un proyecto ajeno nunca se filtra
    assert ids["p3"] not in ps2
    assert all("access_count" not in p for p in ps2.values())


def test_campos_previos_no_cambian(auth_env):
    ps = _listar(auth_env, "adm")
    p = ps[auth_env["ids"]["p1"]]
    assert CAMPOS_PREVIOS <= set(p)
    assert p["name"] == "Proyecto Uno" and p["system_name"] == "SYS-p1" and p["cliente"] == "Cliente p1"
    assert "snapshot_json" not in p and "code" not in p
    cli = _listar(auth_env, "cli1")[auth_env["ids"]["p1"]]
    assert "access_level" in cli  # el campo previo para clientes se conserva


def test_doc_status_via_put_en_servidor_dev(live_server):
    r = requests.post(f"{live_server}/api/projects", json={"name": "Dev doc status"}, timeout=5)
    pid = r.json()["id"]
    vacio = {p["id"]: p for p in requests.get(f"{live_server}/api/projects", timeout=5).json()["projects"]}
    assert vacio[pid]["doc_status"] == {}
    requests.put(f"{live_server}/api/projects/{pid}/documents/URS", json={"status": "draft", "content": {"a": 1}}, timeout=5)
    ps = {p["id"]: p for p in requests.get(f"{live_server}/api/projects", timeout=5).json()["projects"]}
    assert ps[pid]["doc_status"] == {"URS": "draft"}
    assert ps[pid]["access_count"] == 0
