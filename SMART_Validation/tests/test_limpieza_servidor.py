"""
Limpieza del servidor: borrar proyecto elimina todo lo suyo (menos la auditoria), tope de 500 MB por proyecto
en la subida de evidencias, huellas sin leer los bytes y registro de pedidos sin query string.
server.py real en un proceso aparte, base descartable.
"""
import base64
import shutil
import sqlite3
import tempfile
import time

import pytest
import requests

from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv

SECRET = "t" * 40
P = "proj_1900000301_aaaaaa"
Q = "proj_1900000302_bbbbbb"
PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG-fake-prueba").decode()
MB = 1024 * 1024


def cid(p, n):
    return f"{p}_PLA-001_evidence_{n}"


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_limp_")
        self.srv = Srv(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        sembrar_usuario(self.db, "sup", "admin", superadmin=True)
        sembrar_usuario(self.db, "ana", "analyst")
        for p in (P, Q):
            sembrar_proyecto(self.db, p, "Proyecto " + p[-6:])
            dar_acceso(self.db, "ana", p)

    def con(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def llamar(self, usuario, metodo, ruta, cuerpo=None):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]}
        kw = {"json": cuerpo} if cuerpo is not None else {}
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def n(self, sql, *a):
        c = self.con()
        try:
            return c.execute(sql, a).fetchone()[0]
        finally:
            c.close()


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.srv.stop()
    shutil.rmtree(e.tmp, ignore_errors=True)


# ---------- 1. borrar proyecto ----------

def test_borrar_proyecto_limpia_todo_menos_auditoria(ent):
    c = ent.con()
    now = time.time()
    c.execute("INSERT INTO sync_sessions (token, session_data, project_id, created_by, created_at, expires_at) "
              "VALUES ('tok1', '{}', ?, 'ana', ?, ?)", (P, now, now + 999))
    c.execute("INSERT INTO user_last_project (username, project_id, updated_at) VALUES ('ana', ?, 'x')", (P,))
    c.execute("INSERT INTO audit_events (project_id, username, action, detail, created_at) "
              "VALUES (?, 'ana', 'prueba', 'previo', ?)", (P, now))
    c.commit()
    c.close()
    assert ent.n("SELECT COUNT(*) FROM evidence_images WHERE project_id=?", P) >= 1
    r = ent.llamar("sup", "DELETE", f"/api/projects/{P}")
    assert r.status_code == 200, r.text
    for tabla in ("evidence_images", "test_executions", "documents", "project_access", "sync_sessions",
                  "user_last_project"):
        assert ent.n(f"SELECT COUNT(*) FROM {tabla} WHERE project_id=?", P) == 0, tabla
    assert ent.n("SELECT COUNT(*) FROM projects WHERE id=?", P) == 0
    # La auditoria no se borra nunca: queda la previa y la del borrado, con el conteo.
    assert ent.n("SELECT COUNT(*) FROM audit_events WHERE detail='previo'") == 1
    det = ent.n("SELECT detail FROM audit_events WHERE action='project_delete' ORDER BY id DESC LIMIT 1")
    assert "evidencia" in det and "ejecucion" in det
    # El otro proyecto queda intacto.
    assert ent.n("SELECT COUNT(*) FROM evidence_images WHERE project_id=?", Q) >= 1
    assert ent.n("SELECT COUNT(*) FROM documents WHERE project_id=?", Q) >= 1


# ---------- 2. tope por proyecto ----------

def _fijar_uso(ent, p, total):
    """Deja la evidencia del proyecto con un uso declarado (size_bytes) sin guardar bytes reales."""
    c = ent.con()
    c.execute("UPDATE evidence_images SET size_bytes=0 WHERE project_id=?", (p,))
    c.execute("INSERT OR REPLACE INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
              "VALUES (?,?,?,?,?,?)", (cid(p, "lleno"), p, PNG, total, 1.0, "h"))
    c.commit()
    c.close()


def test_subida_que_supera_tope_da_413(ent):
    _fijar_uso(ent, Q, 500 * MB - 10)
    r = ent.llamar("ana", "POST", f"/api/projects/{Q}/evidence/{cid(Q, 'nueva')}", {"data": PNG * 2})
    assert r.status_code == 413
    j = r.json()
    assert j["reason"] == "tope_proyecto" and "error" in j and "500" in j["error"]
    assert ent.n("SELECT COUNT(*) FROM evidence_images WHERE compound_id=?", cid(Q, "nueva")) == 0
    # masiva: todo o nada
    r = ent.llamar("ana", "POST", f"/api/projects/{Q}/evidence", {"images": {cid(Q, "m1"): PNG * 2}})
    assert r.status_code == 413 and r.json()["reason"] == "tope_proyecto"
    assert ent.n("SELECT COUNT(*) FROM evidence_images WHERE compound_id=?", cid(Q, "m1")) == 0


def test_subida_que_cabe_se_acepta_y_reemplazo_cuenta_diferencia(ent):
    _fijar_uso(ent, Q, 500 * MB - 10)     # solo caben 10 bytes mas
    r = ent.llamar("ana", "POST", f"/api/projects/{Q}/evidence/{cid(Q, 'lleno')}", {"data": PNG})
    # reemplaza la imagen "llena" (500 MB - 10) por una chica: cabe aunque uso + nuevo supere el tope
    assert r.status_code == 200, r.text


def test_uso_sin_size_bytes_se_calcula_con_length(ent):
    c = ent.con()
    c.execute("DELETE FROM evidence_images WHERE project_id=?", (Q,))
    c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at) VALUES (?,?,?,?,?)",
              (cid(Q, "viejo"), Q, "x" * 1000, 0, 1.0))
    c.commit()
    c.close()
    uso = ent.llamar("ana", "POST", f"/api/projects/{Q}/evidence/{cid(Q, 'a')}", {"data": PNG})
    assert uso.status_code == 200


# ---------- 3. huellas sin bytes ----------

def test_indice_de_huellas_no_trae_data_y_completa_las_faltantes(ent):
    c = ent.con()
    c.execute("DELETE FROM evidence_images WHERE project_id=?", (Q,))
    c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
              "VALUES (?,?,?,?,?,?)", (cid(Q, "con"), Q, PNG, len(PNG), 1.0, "abc"))
    c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
              "VALUES (?,?,?,?,?,NULL)", (cid(Q, "sin"), Q, PNG, len(PNG), 1.0))
    c.commit()
    c.close()
    r = ent.llamar("ana", "GET", f"/api/projects/{Q}/evidence?index=1")
    assert r.status_code == 200
    idx = r.json()["index"]
    assert idx[cid(Q, "con")]["sha256"] == "abc"
    h = idx[cid(Q, "sin")]["sha256"]
    assert h and len(h) == 64
    assert "images" not in r.json()
    # idempotente: la huella quedo guardada y no cambia
    assert ent.n("SELECT sha256 FROM evidence_images WHERE compound_id=?", cid(Q, "sin")) == h
    assert ent.llamar("ana", "GET", f"/api/projects/{Q}/evidence?index=1").json()["index"][cid(Q, "sin")]["sha256"] == h


# ---------- 4. registro de pedidos ----------

def test_log_no_guarda_query_string(ent):
    requests.get(ent.srv.base + "/health?secreto=VALOR-SENSIBLE-123", timeout=5)
    time.sleep(0.3)
    log = ent.srv.output()
    assert "VALOR-SENSIBLE-123" not in log
    assert "secreto" not in log
    assert "GET /health 200" in log
