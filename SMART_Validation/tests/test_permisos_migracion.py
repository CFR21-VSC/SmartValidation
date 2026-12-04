"""
Task 6 (roles y proyectos privados): migracion de accesos explicitos y creacion de proyectos con acceso.

server.py real en procesos aparte (puertos 12750-12799) con base descartable; la prueba de falla usa
server.py importado y una base SQLite descartable con un envoltorio que lanza. Nunca toca la base real.
La base se prepara por SQL ANTES del arranque que prueba: se arranca una vez (crea el esquema; la migracion corre
sobre la base vacia), se detiene, se borra la bandera y se siembra.
"""
import json
import shutil
import random
import socket
import sqlite3
import tempfile
import time

import pytest
import requests

import test_hallazgos_servidor as _th
from test_hallazgos_servidor import srvmod, Srv  # noqa: F401  (srvmod es fixture)
from _permisos_helper import sembrar_usuario, sembrar_proyecto, dar_acceso, cookie_para, SNAPSHOT_MINIMO

SECRET = "m" * 40
P1, P2, P3 = "proj_1700000001_aaaaaa", "proj_1700000002_bbbbbb", "proj_1700000003_cccccc"
NUEVO = "proj_1700000009_nnnnnn"
BUNDLE = {"schemaVersion": "2.0", "project": {"name": "Importado"}, "documents": [], "workflow": {}}


def _puerto_en_rango():
    puertos = list(range(12750, 12800))
    random.shuffle(puertos)                 # orden al azar: otras corridas en paralelo comparten este rango
    for p in puertos:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise RuntimeError("sin puertos libres en 12750-12799")


@pytest.fixture(autouse=True)
def _puertos(monkeypatch):
    monkeypatch.setattr(_th, "_free_port", _puerto_en_rango)


@pytest.fixture()
def tmpdir_():
    d = tempfile.mkdtemp(prefix="sv_mig_")
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _sql(db_path, sql, params=()):
    # Tras parar el servidor, Windows tarda un instante en soltar los archivos -wal/-shm: se reintenta.
    for intento in range(20):
        con = sqlite3.connect(db_path, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute(sql, params).fetchall()
            con.commit()
            return rows
        except sqlite3.OperationalError:
            if intento == 19:
                raise
            time.sleep(0.5)
        finally:
            con.close()


def _preparar(tmp, sembrar):
    """Arranque con esquema, parada, bandera borrada, siembra y arranque que se prueba."""
    s0 = Srv(tmp, AUTH_SECRET_KEY=SECRET)
    s0.stop()
    _sql(s0.db_path, "DELETE FROM schema_flags")
    _sql(s0.db_path, "DELETE FROM audit_events")
    sembrar(s0.db_path)
    return Srv(tmp, AUTH_SECRET_KEY=SECRET)


def _filas(db_path, username):
    return sorted(r["project_id"] for r in _sql(
        db_path, "SELECT pa.project_id FROM project_access pa JOIN users u ON u.id=pa.user_id WHERE u.username=?",
        (username,)))


def _sembrar_base(db):
    for u, rol, sa, act in (("adm1", "admin", False, True), ("adm2", "admin", False, False),
                            ("aud1", "auditor", False, True), ("cli1", "client", False, True),
                            ("sa", "admin", True, True)):
        sembrar_usuario(db, u, rol, superadmin=sa, activo=act)
    for p in (P1, P2, P3):
        sembrar_proyecto(db, p, "Proy " + p[-6:])
    dar_acceso(db, "cli1", P1)
    dar_acceso(db, "sa", P2)      # fila "puesta a mano" que la migracion debe borrar


# ── migracion ────────────────────────────────────────────────────────────────

def test_migracion_da_acceso_a_admin_y_auditor(tmpdir_):
    s = _preparar(tmpdir_, _sembrar_base)
    try:
        db = s.db_path
        todos = sorted([P1, P2, P3])
        assert _filas(db, "adm1") == todos
        assert _filas(db, "adm2") == todos          # inactivo: conserva lo que veia
        assert _filas(db, "aud1") == todos
        assert _filas(db, "cli1") == [P1]
        assert _filas(db, "sa") == []
        assert [r["name"] for r in _sql(db, "SELECT name FROM schema_flags")] == ["accesos_explicitos_v1"]
        ev = _sql(db, "SELECT username, project_id FROM audit_events WHERE action='migracion_accesos'")
        assert len(ev) == 1 and ev[0]["username"] == "sistema"
        gb = _sql(db, "SELECT DISTINCT granted_by FROM project_access pa JOIN users u ON u.id=pa.user_id "
                      "WHERE u.username='adm1'")
        assert [r["granted_by"] for r in gb] == ["migracion-roles-2026-12"]
        assert "[DB] accesos explicitos: 9 fila(s) creada(s), 1 fila(s) del superadministrador" in s.output()
    finally:
        s.stop()


def test_migracion_idempotente_y_respeta_revocaciones(tmpdir_):
    s = _preparar(tmpdir_, _sembrar_base)
    db = s.db_path
    s.stop()
    _sql(db, "DELETE FROM project_access WHERE user_id=(SELECT id FROM users WHERE username='adm1') AND project_id=?",
         (P1,))
    antes = _sql(db, "SELECT COUNT(*) AS n FROM project_access")[0]["n"]
    s2 = Srv(tmpdir_, AUTH_SECRET_KEY=SECRET)
    try:
        assert _filas(db, "adm1") == sorted([P2, P3])          # la revocada NO vuelve
        assert _sql(db, "SELECT COUNT(*) AS n FROM project_access")[0]["n"] == antes
        assert "accesos explicitos: ya aplicada" in s2.output()
        assert _sql(db, "SELECT COUNT(*) AS n FROM audit_events WHERE action='migracion_accesos'")[0]["n"] == 1
    finally:
        s2.stop()


_DDL_MINIMO = """
CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, role TEXT NOT NULL DEFAULT 'client',
    is_active INTEGER DEFAULT 1, is_superadmin INTEGER DEFAULT 0);
CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT, created_at REAL);
CREATE TABLE project_access (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, project_id TEXT NOT NULL,
    access_level TEXT DEFAULT 'read', granted_by TEXT, granted_at REAL, UNIQUE(user_id, project_id));
CREATE TABLE audit_events (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, doc_type TEXT, username TEXT,
    action TEXT, detail TEXT, ip TEXT, created_at REAL);
"""


class _DbQueFalla:
    """Envoltorio de una conexion SQLite: lanza cuando la sentencia contiene `parte`."""

    def __init__(self, con, parte):
        self._con, self._parte = con, parte

    def execute(self, sql, params=()):
        if self._parte in sql:
            raise RuntimeError("falla simulada")
        return self._con.execute(sql, params)


@pytest.mark.parametrize("donde", ["INSERT INTO project_access", "DELETE FROM project_access",
                                   "INSERT INTO audit_events", "INSERT INTO schema_flags"])
def test_migracion_falla_sin_bandera(srvmod, capsys, donde):
    con = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.executescript(_DDL_MINIMO)
    for i, (u, rol, sa) in enumerate((("adm", "admin", 0), ("aud", "auditor", 0), ("sa", "admin", 1))):
        con.execute("INSERT INTO users (id, username, role, is_superadmin) VALUES (?,?,?,?)", (f"u{i}", u, rol, sa))
    con.execute("INSERT INTO projects (id, name, created_at) VALUES (?,?,?)", (P1, "uno", 1.0))
    con.execute("INSERT INTO project_access (user_id, project_id) VALUES ('u2', ?)", (P1,))   # fila del SA
    r = srvmod._migrar_accesos_explicitos(_DbQueFalla(con, donde))      # no lanza
    assert "error" in r
    assert con.execute("SELECT COUNT(*) FROM schema_flags").fetchone()[0] == 0
    assert con.execute("SELECT user_id FROM project_access").fetchall()[0][0] == "u2"   # nada a medias
    assert con.execute("SELECT COUNT(*) FROM project_access").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0
    assert "ADVERTENCIA" in capsys.readouterr().out
    # el proximo arranque (sin falla) lo reintenta y lo completa
    r2 = srvmod._migrar_accesos_explicitos(con)
    assert r2["filas_creadas"] == 2 and r2["filas_superadmin_borradas"] == 1
    assert con.execute("SELECT COUNT(*) FROM schema_flags").fetchone()[0] == 1


def test_migracion_sin_usuarios_ni_proyectos(srvmod):
    con = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.executescript(_DDL_MINIMO)
    r = srvmod._migrar_accesos_explicitos(con)
    assert r["filas_creadas"] == 0 and r["filas_superadmin_borradas"] == 0
    assert srvmod._migrar_accesos_explicitos(con) == {"ya_aplicada": True}


def test_log_lista_proyectos_sin_miembros(tmpdir_):
    def sembrar(db):
        sembrar_usuario(db, "sa", "admin", superadmin=True)
        sembrar_proyecto(db, P1, "Proyecto Huerfano de Gente")
    s = _preparar(tmpdir_, sembrar)
    try:
        out = s.output()
        assert "proyectos sin miembros: 1" in out
        assert "Proyecto Huerfano de Gente" in out and P1 in out
        assert "AVISO" in out        # y ninguna cuenta de trabajo activa
        assert "ADVERTENCIA" not in out
    finally:
        s.stop()


def test_log_cuenta_huerfanas(tmpdir_):
    def sembrar(db):
        sembrar_usuario(db, "adm1", "admin")
        sembrar_proyecto(db, P1, "Real")
        sembrar_proyecto(db, P2, "Sera huerfano")
        _sql(db, "PRAGMA foreign_keys=OFF")
        _sql(db, "DELETE FROM projects WHERE id=?", (P2,))
    s = _preparar(tmpdir_, sembrar)
    try:
        out = s.output()
        assert "huerfanas (project_id inexistente)" in out
        assert "'documents': 2" in out and "'test_executions': 1" in out and "'evidence_images': 1" in out
        assert _filas(s.db_path, "adm1") == [P1]
    finally:
        s.stop()


# ── creacion de proyectos con acceso ──────────────────────────────────────────

@pytest.fixture()
def srv(tmpdir_):
    def sembrar(db):
        for u, rol, sa in (("sa", "admin", True), ("adm1", "admin", False), ("adm2", "admin", False),
                           ("ana1", "analyst", False), ("aud1", "auditor", False)):
            sembrar_usuario(db, u, rol, superadmin=sa)
    s = _preparar(tmpdir_, sembrar)
    yield s
    s.stop()


def _post(s, usuario, ruta, cuerpo):
    return requests.post(s.base + ruta, json=cuerpo, cookies=cookie_para(s.db_path, SECRET, usuario),
                         headers={"Origin": s.base}, timeout=15)


def test_admin_crea_y_queda_con_acceso(srv):
    r = _post(srv, "adm1", "/api/projects", {"name": "Nuevo"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert _filas(srv.db_path, "adm1") == [pid]
    assert _filas(srv.db_path, "adm2") == []
    ev = _sql(srv.db_path, "SELECT detail, username FROM audit_events WHERE action='admin_access_grant' "
                           "AND project_id=?", (pid,))
    assert len(ev) == 1 and "crear el proyecto" in ev[0]["detail"]
    r = requests.get(srv.base + "/api/projects", cookies=cookie_para(srv.db_path, SECRET, "adm1"), timeout=15)
    assert pid in json.dumps(r.json())


def test_superadmin_crea_sin_acceso(srv):
    r = _post(srv, "sa", "/api/projects", {"name": "Del SA"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert _sql(srv.db_path, "SELECT COUNT(*) AS n FROM project_access WHERE project_id=?", (pid,))[0]["n"] == 0
    r = requests.get(srv.base + "/api/projects", cookies=cookie_para(srv.db_path, SECRET, "sa"), timeout=15)
    assert pid in json.dumps(r.json())


@pytest.mark.parametrize("usuario", ["ana1", "aud1"])
def test_analista_y_auditor_no_crean_403(srv, usuario):
    r = _post(srv, usuario, "/api/projects", {"name": "No"})
    assert r.status_code == 403 and r.json()["reason"] == "sin_permiso"
    r = _post(srv, usuario, "/api/projects/import", BUNDLE)
    assert r.status_code == 403
    assert _sql(srv.db_path, "SELECT COUNT(*) AS n FROM projects")[0]["n"] == 0


def test_snapshot_crea_proyecto_con_acceso_del_admin(srv):
    r = _post(srv, "adm1", f"/api/projects/{NUEVO}/snapshot", {"snapshot": SNAPSHOT_MINIMO, "projectName": "Via snapshot"})
    assert r.status_code == 200, r.text
    assert _filas(srv.db_path, "adm1") == [NUEVO]
    assert _filas(srv.db_path, "adm2") == []


def test_snapshot_de_superadmin_sobre_inexistente_404(srv):
    r = _post(srv, "sa", f"/api/projects/{NUEVO}/snapshot", {"snapshot": SNAPSHOT_MINIMO})
    assert r.status_code == 404 and r.json()["reason"] == "sin_acceso"
    assert _sql(srv.db_path, "SELECT COUNT(*) AS n FROM projects")[0]["n"] == 0
    for u in ("ana1", "aud1"):
        r = _post(srv, u, f"/api/projects/{NUEVO}/snapshot", {"snapshot": SNAPSHOT_MINIMO})
        assert r.status_code == 404 and r.json()["reason"] == "sin_acceso"
    assert _sql(srv.db_path, "SELECT COUNT(*) AS n FROM projects")[0]["n"] == 0


def test_branding_sobre_inexistente_crea_con_acceso_solo_admin(srv):
    for u in ("sa", "ana1", "aud1"):
        r = _post(srv, u, f"/api/projects/{NUEVO}/branding", {"cliente": "X"})
        assert r.status_code == 404 and r.json()["reason"] == "sin_acceso", u
    assert _sql(srv.db_path, "SELECT COUNT(*) AS n FROM projects")[0]["n"] == 0
    r = _post(srv, "adm1", f"/api/projects/{NUEVO}/branding", {"cliente": "Cliente S.A."})
    assert r.status_code == 200, r.text
    assert _filas(srv.db_path, "adm1") == [NUEVO]
    assert _sql(srv.db_path, "SELECT cliente FROM projects WHERE id=?", (NUEVO,))[0]["cliente"] == "Cliente S.A."


def test_import_da_acceso_al_admin(srv):
    r = _post(srv, "adm1", "/api/projects/import", BUNDLE)
    assert r.status_code == 201, r.text
    pid = r.json()["project_id"]
    assert _filas(srv.db_path, "adm1") == [pid]
    # el superadministrador puede importar (restaurar) sin quedar con acceso
    r = _post(srv, "sa", "/api/projects/import", BUNDLE)
    assert r.status_code == 201, r.text
    assert _filas(srv.db_path, "sa") == []
