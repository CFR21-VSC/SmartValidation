"""Guardados simultaneos del snapshot (escritura condicionada a la revision leida), /rev liviano e indices.

Todo corre contra bases descartables en carpetas temporales; nunca contra la base real.
"""
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

import pytest
import requests

import server
import sync_delta

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------- escritura condicionada (nivel de funcion, SQLite en memoria) ----------

def _base_memoria():
    con = sqlite3.connect(":memory:", isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, system_name TEXT, system_type TEXT,"
                " gamp_category TEXT, gamp_origen TEXT, cliente TEXT, status TEXT, snapshot_json TEXT, snapshot_rev REAL,"
                " snapshot_stamp REAL, created_by TEXT, created_at REAL, updated_at REAL, code TEXT)")
    return con


DATOS = ("Planilla de estabilidad", None, None, None, None)


def test_guardado_completo_solo_gana_uno_con_la_misma_revision_base():
    db = _base_memoria()
    # alta: ambos esperan que el proyecto no exista (revision NULL)
    assert server._snapshot_guardar_completo(db, "PLA-001", DATOS, '{"a":1}', 100.0, 0.0, "u", "PLA-001", None) is True
    # dos sesiones leyeron la revision 100.0: la primera escribe, la segunda pierde la carrera
    assert server._snapshot_guardar_completo(db, "PLA-001", DATOS, '{"a":2}', 200.0, 0.0, "u1", "PLA-001", 100.0) is True
    assert server._snapshot_guardar_completo(db, "PLA-001", DATOS, '{"a":3}', 300.0, 0.0, "u2", "PLA-001", 100.0) is False
    fila = db.execute("SELECT snapshot_json, snapshot_rev FROM projects WHERE id='PLA-001'").fetchone()
    assert fila["snapshot_json"] == '{"a":2}' and fila["snapshot_rev"] == 200.0


def test_guardado_completo_alta_simultanea_solo_gana_una():
    db = _base_memoria()
    assert server._snapshot_guardar_completo(db, "PLA-002", DATOS, '{"a":1}', 100.0, 0.0, "u1", None, None) is True
    assert server._snapshot_guardar_completo(db, "PLA-002", DATOS, '{"a":2}', 101.0, 0.0, "u2", None, None) is False
    assert db.execute("SELECT snapshot_json FROM projects WHERE id='PLA-002'").fetchone()[0] == '{"a":1}'


def test_guardado_completo_no_pisa_una_categoria_decidida_en_el_medio():
    """H-2: la decision llega despues de la lectura del manejador y antes del upsert (en Postgres BEGIN no bloquea);
    el upsert, con la categoria vieja de la pantalla, no debe pisarla. Lo garantiza el SQL, no la lectura previa."""
    db = _base_memoria()
    assert server._snapshot_guardar_completo(db, "PLA-005", ("Planilla", None, None, "GAMP 3", None), '{"a":1}',
                                             100.0, 0.0, "u", None, None) is True
    # el manejador leyo rev 100.0 sin decision; ahora llega la decision (no toca snapshot_rev)
    db.execute("UPDATE projects SET gamp_category='GAMP 5', gamp_origen='aceptada_agente', updated_at=150.0 "
               "WHERE id='PLA-005'")
    assert server._snapshot_guardar_completo(db, "PLA-005", ("Planilla", None, None, "GAMP 3", None), '{"a":2}',
                                             200.0, 0.0, "u", None, 100.0) is True
    fila = db.execute("SELECT gamp_category, gamp_origen, snapshot_json FROM projects WHERE id='PLA-005'").fetchone()
    assert (fila["gamp_category"], fila["gamp_origen"]) == ("GAMP 5", "aceptada_agente")
    assert fila["snapshot_json"] == '{"a":2}'      # el resto del guardado si se aplica


def test_guardado_completo_sin_decision_toma_la_categoria_de_la_pantalla():
    db = _base_memoria()
    server._snapshot_guardar_completo(db, "PLA-006", ("Planilla", None, None, "GAMP 3", None), '{}', 100.0, 0.0, "u", None, None)
    server._snapshot_guardar_completo(db, "PLA-006", ("Planilla", None, None, "GAMP 4", None), '{}', 200.0, 0.0, "u", None, 100.0)
    assert db.execute("SELECT gamp_category FROM projects WHERE id='PLA-006'").fetchone()[0] == "GAMP 4"


def test_guardado_delta_solo_gana_uno_con_la_misma_revision_base():
    db = _base_memoria()
    db.execute("INSERT INTO projects (id, name, snapshot_json, snapshot_rev, updated_at) VALUES ('PLA-003','x','{}',100.0,100.0)")
    assert server._snapshot_guardar_delta(db, "PLA-003", '{"a":2}', 200.0, 0.0, None, 100.0) is True
    assert server._snapshot_guardar_delta(db, "PLA-003", '{"a":3}', 300.0, 0.0, None, 100.0) is False
    assert db.execute("SELECT snapshot_json FROM projects WHERE id='PLA-003'").fetchone()[0] == '{"a":2}'


def test_guardado_delta_con_revision_nula():
    db = _base_memoria()
    db.execute("INSERT INTO projects (id, name, snapshot_json, snapshot_rev, updated_at) VALUES ('PLA-004','x','{}',NULL,100.0)")
    assert server._snapshot_guardar_delta(db, "PLA-004", '{"a":2}', 200.0, 0.0, None, None) is True
    assert server._snapshot_guardar_delta(db, "PLA-004", '{"a":3}', 300.0, 0.0, None, None) is False


# ---------- servidor de prueba como subproceso ----------

def _puerto():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Srv:
    def __init__(self, tmp):
        self.tmp = tmp
        self.db = os.path.join(tmp, "t.db")
        self.proc = None

    def start(self):
        self.port = _puerto()
        env = {**os.environ, "DB_PATH": self.db, "DATA_DIR": self.tmp, "DATABASE_URL": "", "FIRMAS_BASE_URL": "",
               "BRIDGE_API_KEY": "", "RESEND_API_KEY": "", "ENV": "", "ALLOW_NO_AUTH": "true", "PORT": str(self.port)}
        env.pop("AUTH_SECRET_KEY", None)
        self.proc = subprocess.Popen([sys.executable, "-u", "server.py", str(self.port)], cwd=RAIZ, env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.base = f"http://127.0.0.1:{self.port}"
        fin = time.time() + 40
        while time.time() < fin:
            try:
                if requests.get(self.base + "/health", timeout=1).status_code == 200:
                    return self
            except requests.RequestException:
                time.sleep(0.3)
        raise AssertionError("el servidor de prueba no arranco")

    def stop(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except Exception:
                self.proc.kill()
            self.proc = None

    def sql(self, q, params=()):
        for _ in range(30):
            try:
                con = sqlite3.connect(self.db, timeout=5)
                try:
                    cur = con.execute(q, params)
                    filas = cur.fetchall()
                    con.commit()
                    return filas
                finally:
                    con.close()
            except sqlite3.OperationalError:
                time.sleep(0.3)
        raise AssertionError("base ocupada")


@pytest.fixture
def srv():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        s = Srv(tmp).start()
        try:
            yield s
        finally:
            s.stop()


PID = "proj_rev_prueba"


def _guardar(s, snap, base_rev=0):
    r = requests.post(f"{s.base}/api/projects/{PID}/snapshot", json={"snapshot": snap, "baseRev": base_rev}, timeout=10)
    assert r.status_code == 200, r.text
    return r.json()


def _rev_esperada(s):
    """Lo que devolvia /rev antes del cambio: effective_rev leyendo y parseando el snapshot entero."""
    col, upd, js = s.sql("SELECT snapshot_rev, updated_at, snapshot_json FROM projects WHERE id=?", (PID,))[0]
    return sync_delta.effective_rev(col, upd, json.loads(js) if js else {}), (upd or 0)


def _snap():
    return {"systemInfo": {"nombreSistema": "Planilla de estabilidad"}, "tests": [{"id": "t1", "name": "Prueba 1"}],
            "groups": [], "protocols": []}


def test_rev_responde_lo_mismo_que_antes(srv):
    _guardar(srv, _snap())
    esperado, upd = _rev_esperada(srv)
    r = requests.get(f"{srv.base}/api/projects/{PID}/rev", timeout=10).json()
    assert r["ok"] is True and r["rev"] == esperado and r["updated_at"] == upd and "docs_sig" in r
    # tras una sincronizacion por diferencias tambien coincide
    d = requests.post(f"{srv.base}/api/projects/{PID}/snapshot/delta", timeout=10, json={
        "baseRev": r["rev"], "changes": {"tests": {"upsert": [{"id": "t2", "name": "Prueba 2"}], "remove": []}}})
    assert d.status_code == 200, d.text
    esperado, upd = _rev_esperada(srv)
    r2 = requests.get(f"{srv.base}/api/projects/{PID}/rev", timeout=10).json()
    assert r2["rev"] == esperado == d.json()["rev"] and r2["rev"] > r["rev"]


def test_rev_no_lee_el_snapshot(srv):
    _guardar(srv, _snap())
    antes = requests.get(f"{srv.base}/api/projects/{PID}/rev", timeout=10).json()
    # con el JSON roto, /rev sigue respondiendo igual: no lo lee ni lo parsea
    srv.sql("UPDATE projects SET snapshot_json=? WHERE id=?", ("{esto no es json" * 10, PID))
    despues = requests.get(f"{srv.base}/api/projects/{PID}/rev", timeout=10).json()
    assert despues["rev"] == antes["rev"] and despues["updated_at"] == antes["updated_at"]


def test_rev_con_fila_vieja_sin_dato_derivado_responde_igual(srv):
    _guardar(srv, _snap())
    antes = requests.get(f"{srv.base}/api/projects/{PID}/rev", timeout=10).json()
    srv.sql("UPDATE projects SET snapshot_stamp=NULL WHERE id=?", (PID,))
    despues = requests.get(f"{srv.base}/api/projects/{PID}/rev", timeout=10).json()
    assert despues["rev"] == antes["rev"]


def test_migracion_calcula_el_dato_derivado_en_proyectos_existentes(srv):
    _guardar(srv, _snap())
    esperado, _ = _rev_esperada(srv)
    # simula una base anterior al cambio: sin la columna
    srv.stop()
    srv.sql("ALTER TABLE projects DROP COLUMN snapshot_stamp")
    srv.start()
    cols = {f[1] for f in srv.sql("PRAGMA table_info(projects)")}
    assert "snapshot_stamp" in cols
    assert srv.sql("SELECT snapshot_stamp FROM projects WHERE id=?", (PID,))[0][0] is not None
    assert requests.get(f"{srv.base}/api/projects/{PID}/rev", timeout=10).json()["rev"] == esperado


def test_indices_de_auditoria(srv):
    nombres = {f[0] for f in srv.sql("SELECT name FROM sqlite_master WHERE type='index'")}
    for n in ("idx_audit_created", "idx_audit_proj_created", "idx_audit_user_created", "idx_audit_proj_action",
              "idx_sync_sess_creator"):
        assert n in nombres, n
