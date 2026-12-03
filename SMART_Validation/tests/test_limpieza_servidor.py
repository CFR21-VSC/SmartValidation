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


# ---------- 5. Paso 1.0: todo id de evidencia empieza con el proyecto; R2 solo se toca con fila propia ----------

import os
import subprocess
import sys
from pathlib import Path

LANZADOR_R2 = Path(__file__).resolve().parent / "_servidor_r2_falso.py"
RAIZ = Path(__file__).resolve().parent.parent
AJENO_SIN_PREFIJO = "otro_proyecto_PLA-001_evidence_x1"
R = "proj_1900000303_cccccc"      # proyecto propio de esta seccion (P se borra en la prueba 1)


@pytest.fixture(autouse=True)
def _proyecto_r(ent):
    if ent.n("SELECT COUNT(*) FROM projects WHERE id=?", R) == 0:
        sembrar_proyecto(ent.db, R, "Proyecto R")
        dar_acceso(ent.db, "ana", R)


def _sin_fila(ent, c):
    return ent.n("SELECT COUNT(*) FROM evidence_images WHERE compound_id=?", c) == 0


def test_subida_individual_con_id_sin_prefijo_del_proyecto_da_403(ent):
    for c in (AJENO_SIN_PREFIJO, cid(Q, "cruzada")):             # sin prefijo y con el prefijo de OTRO proyecto
        r = ent.llamar("ana", "POST", f"/api/projects/{R}/evidence/{c}", {"data": PNG})
        assert r.status_code == 403, (c, r.status_code, r.text)
        assert _sin_fila(ent, c)


def test_subida_masiva_con_un_id_sin_prefijo_rechaza_todo_el_pedido(ent):
    buenos = cid(R, "masiva_ok")
    r = ent.llamar("ana", "POST", f"/api/projects/{R}/evidence", {"images": {buenos: PNG, AJENO_SIN_PREFIJO: PNG}})
    assert r.status_code == 403, r.text
    assert _sin_fila(ent, buenos) and _sin_fila(ent, AJENO_SIN_PREFIJO)       # todo o nada


def test_borrado_individual_con_id_sin_prefijo_da_403_aunque_tenga_fila_propia(ent):
    # fila heredada (anterior a esta regla) del proyecto P con un id sin prefijo: no se borra por esta ruta
    c = ent.con()
    c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
              "VALUES (?,?,?,?,?,?)", ("heredada_sin_prefijo_1", R, PNG, len(PNG), 1.0, "h"))
    c.commit()
    c.close()
    r = ent.llamar("ana", "DELETE", f"/api/projects/{R}/evidence/heredada_sin_prefijo_1")
    assert r.status_code == 403, r.text
    assert ent.n("SELECT COUNT(*) FROM evidence_images WHERE compound_id='heredada_sin_prefijo_1'") == 1


class _Srv2:
    """server.py con R2 falso: registra cada llamada a R2 en un archivo."""

    def __init__(self, tmp, seed="", extra_env=None):
        import test_hallazgos_servidor as h
        self.tmp = tmp
        self.db = os.path.join(tmp, "smart_validation.db")
        self.log_r2 = os.path.join(tmp, "r2.log")
        Path(self.log_r2).write_text("", encoding="utf-8")
        port = h._free_port()
        env = {**os.environ, "DATA_DIR": tmp, "DB_PATH": self.db, "DATABASE_URL": "", "FIRMAS_BASE_URL": "",
               "BRIDGE_API_KEY": "", "PORT": str(port), "AUTH_SECRET_KEY": SECRET, "FAKE_R2_LOG": self.log_r2,
               "FAKE_R2_SEED": seed, **(extra_env or {})}
        for k in ("ALLOW_NO_AUTH", "ALLOW_NO_AUTH_LAN", "ENV"):
            env.pop(k, None)
        self.out = open(os.path.join(tmp, "srv2.log"), "w", encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, "-u", str(LANZADOR_R2), str(port)], cwd=str(RAIZ), env=env,
                                     stdout=self.out, stderr=subprocess.STDOUT)
        self.base = f"http://127.0.0.1:{port}"
        fin = time.time() + 25
        while time.time() < fin:
            try:
                if requests.get(self.base + "/health", timeout=1).status_code == 200:
                    return
            except requests.RequestException:
                pass
            time.sleep(0.3)
        self.stop()
        raise RuntimeError("no levanto el servidor con R2 falso")

    def llamadas(self):
        return [l for l in Path(self.log_r2).read_text(encoding="utf-8").splitlines() if l]

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.out.close()


def test_borrado_individual_no_toca_r2_sin_fila_propia():
    tmp = tempfile.mkdtemp(prefix="sv_r2f_")
    propia, huerfana, ajena = cid(P, "propia"), cid(P, "huerfana"), cid(Q, "ajena")
    # el servidor arranca primero (crea la base); se siembra despues y se llama
    s = _Srv2(tmp, seed=",".join([propia, huerfana, ajena, AJENO_SIN_PREFIJO]))
    try:
        sembrar_usuario(s.db, "ana", "analyst")
        for p in (P, Q):
            sembrar_proyecto(s.db, p, "Proyecto " + p[-6:])
        dar_acceso(s.db, "ana", P)
        c = sqlite3.connect(s.db, timeout=10)
        c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
                  "VALUES (?,?,?,?,?,?)", (propia, P, PNG, len(PNG), 1.0, "h"))
        c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
                  "VALUES (?,?,?,?,?,?)", (ajena, Q, PNG, len(PNG), 1.0, "h"))
        c.commit()
        c.close()
        h = {"Cookie": "smart_token=" + cookie_para(s.db, SECRET, "ana")["smart_token"]}

        def borrar(c_):
            return requests.delete(f"{s.base}/api/projects/{P}/evidence/{c_}", headers=h, timeout=20)

        assert borrar(AJENO_SIN_PREFIJO).status_code == 403          # sin prefijo: ni se mira R2
        assert borrar(ajena).status_code == 403                      # fila de otro proyecto
        r = borrar(huerfana)                                         # prefijo propio pero SIN fila: objeto de nadie
        assert r.status_code == 200, r.text
        assert [l for l in s.llamadas() if l.startswith("delete ")] == [], s.llamadas()
        assert borrar(propia).status_code == 200                     # con fila propia si se borra el objeto
        assert [l for l in s.llamadas() if l.startswith("delete ")] == ["delete " + propia], s.llamadas()
    finally:
        s.stop()
        shutil.rmtree(tmp, ignore_errors=True)


# ---------- 6. rutas globales (/api/evidence*): mismo criterio de permisos que las del proyecto ----------

PL = R + "_secreto"        # proyecto distinto cuyo id EMPIEZA con el id de P (los ids admiten guion bajo)


def _sembrar_largo(ent):
    if ent.n("SELECT COUNT(*) FROM projects WHERE id=?", PL) == 0:
        sembrar_proyecto(ent.db, PL, "Proyecto largo")       # ana NO tiene acceso a PL
    ed = Path(ent.tmp) / "evidence"
    ed.mkdir(exist_ok=True)
    c = f"{PL}_PLA-001_evidence_g1"
    (ed / (c + ".png")).write_bytes(b"\x89PNG-secreto-de-PL")
    (ed / (c + ".meta")).write_text("image/png")
    return c


def test_globales_no_dejan_leer_evidencia_de_un_proyecto_sin_acceso(ent):
    c = _sembrar_largo(ent)
    r = ent.llamar("ana", "GET", f"/api/evidence/{c}")
    assert r.status_code in (403, 404), r.text
    assert "data" not in r.json()
    r = ent.llamar("ana", "POST", "/api/evidence-batch", {"ids": [c]})
    assert r.status_code == 200 and r.json()["results"].get(c) is None, r.text


def test_globales_no_dejan_escribir_evidencia_de_un_proyecto_sin_acceso(ent):
    c = _sembrar_largo(ent)
    archivo = Path(ent.tmp) / "evidence" / (c + ".png")
    antes = archivo.read_bytes()
    r = ent.llamar("ana", "POST", f"/api/evidence/{c}", {"data": PNG})
    assert r.status_code in (403, 404), r.text
    nueva = f"{PL}_PLA-001_evidence_g2"
    r = ent.llamar("ana", "POST", f"/api/evidence/{nueva}", {"data": PNG})
    assert r.status_code in (403, 404), r.text
    r = ent.llamar("ana", "POST", "/api/evidence-batch-upload", {"images": {c: PNG, nueva: PNG}})
    assert r.status_code == 200 and r.json()["saved"] == 0, r.text
    assert archivo.read_bytes() == antes
    assert not (Path(ent.tmp) / "evidence" / (nueva + ".png")).exists()
    assert _sin_fila(ent, nueva)


def test_globales_siguen_funcionando_para_el_proyecto_propio(ent):
    propio = cid(R, "global_ok")
    r = ent.llamar("ana", "POST", f"/api/evidence/{propio}", {"data": PNG})
    assert r.status_code == 200, r.text
    r = ent.llamar("ana", "GET", f"/api/evidence/{propio}")
    assert r.status_code == 200 and r.json()["data"].startswith("data:image/png"), r.text
