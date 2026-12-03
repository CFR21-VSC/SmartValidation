"""
Task 10 (roles y proyectos privados): ejecuciones, evidencias, fotos, sesion movil y reporte de ejecuciones
decididos con la funcion unica de permisos.

Pruebas puntuales que la matriz (test_permisos_matriz.py) no cubre: forma exacta del reporte de ejecuciones,
sesion movil que se corta al quitar el acceso (Review Focus 3), proyecto obligatorio en las rutas con proyecto en el
cuerpo, indice de evidencia sin leer los bytes de las imagenes y el cruce de proyectos que sigue bloqueado.

server.py real en un proceso aparte, base descartable, puertos 13100-13149 (nunca el servidor real).
"""
import base64
import json
import random
import shutil
import socket
import sqlite3
import tempfile
import time
from pathlib import Path

import pytest
import requests

import test_hallazgos_servidor as _hs
from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv, srvmod  # noqa: F401  (srvmod es fixture)

SECRET = "t" * 40
RANGO = range(13100, 13150)
P1 = "proj_1900000001_aaaaaa"
P_VACIO = "proj_1900000002_bbbbbb"        # sin snapshot
P_AJENO = "proj_1900000003_cccccc"
P_GRANDE = "proj_1900000004_dddddd"       # snapshot enorme
P_BORRAR = "proj_1900000005_eeeeee"       # para las pruebas destructivas
CID = P1 + "_TC-IQ-001_1"                 # lo siembra sembrar_proyecto
PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG-fake-prueba").decode()

USUARIOS = {"sa_u": ("admin", True), "adm_a": ("admin", False), "adm_b": ("admin", False),
            "ana_a": ("analyst", False), "aud_a": ("auditor", False), "cli_a": ("client", False)}

CLAVES_REPORTE = {"ok", "project", "generado", "protocolos", "carpetas", "pruebas", "ejecuciones"}
CLAVES_EJECUCION = {"test_id", "status", "finalized", "notes", "observations", "pasos", "evidence_ids", "executed_by",
                    "executed_by_name", "executed_at", "updated_at"}

SNAPSHOT = {
    "systemInfo": {"empresa": "Secreta SA"},
    "exportConfig": {"x": 1},
    "projectData": {"finalized": False},
    "packageDocs": [{"type": "URS"}],
    "protocols": [{"id": "pr1", "name": "IQ", "_srev": 5}],
    "groups": [{"id": "g1", "name": "Carpeta", "protocolId": "pr1"}],
    "tests": [{"id": "t1", "name": "Prueba uno", "groupId": "g1", "_srev": 3,
               "evidences": [{"step": 1, "image": "data:image/png;base64,AAAA", "thumb": "data:image/jpeg;base64,BBBB",
                              "description": "texto normal"}]}],
}


def _puerto():
    cand = list(RANGO)
    random.shuffle(cand)
    for p in cand:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as c:
            c.settimeout(0.3)
            if c.connect_ex(("127.0.0.1", p)) == 0:
                continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind(("0.0.0.0", p))
            except OSError:
                continue
        return p
    raise RuntimeError("no hay puertos libres en 13100-13149")


def _levantar(tmp, **env):
    original = _hs._free_port
    _hs._free_port = _puerto
    try:
        for _ in range(6):
            srv = Srv(tmp, ANTHROPIC_API_KEY="", **env)
            time.sleep(0.6)
            if srv.proc.poll() is None:
                return srv
            srv.stop()
        raise RuntimeError("no se pudo levantar server.py en 13100-13149")
    finally:
        _hs._free_port = original


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_ejec_")
        self.srv = _levantar(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        for u, (rol, sa) in USUARIOS.items():
            sembrar_usuario(self.db, u, rol, superadmin=sa)
        sembrar_proyecto(self.db, P1, "Proyecto uno", creado_por="sa_u", archivo_evidencia=True)
        sembrar_proyecto(self.db, P_VACIO, "Sin snapshot")
        sembrar_proyecto(self.db, P_AJENO, "Ajeno")
        sembrar_proyecto(self.db, P_GRANDE, "Grande")
        sembrar_proyecto(self.db, P_BORRAR, "Para borrar")
        for p in (P1, P_VACIO, P_GRANDE, P_BORRAR):
            for u in ("adm_a", "ana_a", "aud_a", "cli_a"):
                dar_acceso(self.db, u, p)
        dar_acceso(self.db, "adm_b", P_AJENO)
        c = self.con()
        c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(SNAPSHOT), P1))
        c.execute("UPDATE projects SET snapshot_json=NULL WHERE id=?", (P_VACIO,))
        grande = {"tests": [{"id": "t%d" % i, "name": "x" * 1000} for i in range(9500)], "groups": [], "protocols": []}
        c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(grande), P_GRANDE))
        c.execute("UPDATE test_executions SET executed_by='adm_a' WHERE project_id=?", (P1,))
        c.execute("INSERT INTO test_executions (id, project_id, test_id, status, notes, observations, evidence_ids, "
                  "finalized, executed_by, executed_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (f"{P1}_t2", P1, "t2", "fail", "n2", "o2", json.dumps([CID]), 1, "sa_u", 10.0, 11.0))
        c.commit()
        c.close()

    def con(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def llamar(self, usuario, metodo, ruta, cuerpo=None):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]} if usuario else {}
        kw = {"json": cuerpo} if cuerpo is not None else {}
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def fila(self, sql, args=()):
        c = self.con()
        try:
            return c.execute(sql, args).fetchone()
        finally:
            c.close()

    def todas(self, sql, args=()):
        c = self.con()
        try:
            return [tuple(r) for r in c.execute(sql, args).fetchall()]
        finally:
            c.close()

    def cerrar(self):
        self.srv.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.cerrar()


def _razon(r):
    try:
        return r.json().get("reason")
    except Exception:
        return None


def _estado_ejec(ent, pid):
    return (ent.todas("SELECT * FROM test_executions WHERE project_id=? ORDER BY id", (pid,)),
            ent.todas("SELECT compound_id, data FROM evidence_images WHERE project_id=? ORDER BY compound_id", (pid,)))


# ───────────────────────── analista registra, auditor no ─────────────────────────

def test_analista_registra_y_auditor_no(ent):
    r = ent.llamar("ana_a", "POST", f"/api/projects/{P1}/executions/TC-IQ-050", {"status": "pass", "notes": "x"})
    assert r.status_code == 200, r.text
    r = ent.llamar("ana_a", "POST", f"/api/projects/{P1}/evidence/{P1}_TC-IQ-050_1", {"data": PNG})
    assert r.status_code == 200, r.text
    r = ent.llamar("ana_a", "POST", f"/api/projects/{P1}/evidence", {"images": {f"{P1}_TC-IQ-051_1": PNG}})
    assert r.status_code == 200, r.text
    antes = _estado_ejec(ent, P1)
    for metodo, ruta, cuerpo in (
            ("POST", f"/api/projects/{P1}/executions/TC-IQ-060", {"status": "pass"}),
            ("POST", f"/api/projects/{P1}/evidence/{P1}_TC-IQ-060_1", {"data": PNG}),
            ("POST", f"/api/projects/{P1}/evidence", {"images": {f"{P1}_TC-IQ-061_1": PNG}}),
            ("POST", f"/api/evidence/{P1}_TC-IQ-062_1", {"data": PNG}),
            ("DELETE", f"/api/projects/{P1}/evidence/{CID}", None)):
        r = ent.llamar("aud_a", metodo, ruta, cuerpo)
        assert (r.status_code, _razon(r)) == (403, "sin_permiso"), (ruta, r.status_code, r.text)
    assert _estado_ejec(ent, P1) == antes
    assert not (Path(ent.tmp) / "evidence" / f"{P1}_TC-IQ-062_1.png").exists()


def test_cliente_y_ajeno_reciben_404_sin_acceso(ent):
    for u in ("cli_a", "adm_b"):
        for metodo, ruta, cuerpo in (
                ("GET", f"/api/projects/{P1}/executions", None),
                ("POST", f"/api/projects/{P1}/executions/TC-9", {"status": "x"}),
                ("GET", f"/api/projects/{P1}/evidence/{CID}", None),
                ("GET", f"/api/projects/{P1}/execution-report", None),
                ("GET", f"/api/projects/{P1}/photos", None)):
            r = ent.llamar(u, metodo, ruta, cuerpo)
            assert (r.status_code, _razon(r)) == (404, "sin_acceso"), (u, ruta, r.status_code, r.text)
            assert r.json() == {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"}


def test_superadmin_no_toca_ejecuciones(ent):
    for metodo, ruta in (("GET", f"/api/projects/{P1}/executions"), ("GET", f"/api/projects/{P1}/execution-report"),
                         ("GET", f"/api/projects/{P1}/evidence/{CID}"), ("GET", f"/api/evidence/{CID}")):
        r = ent.llamar("sa_u", metodo, ruta)
        assert (r.status_code, _razon(r)) == (403, "superadmin_sin_tareas"), (ruta, r.status_code, r.text)


def test_auditor_lee_reporte_y_evidencia_pero_no_snapshot(ent):
    assert ent.llamar("aud_a", "GET", f"/api/projects/{P1}/execution-report").status_code == 200
    r = ent.llamar("aud_a", "GET", f"/api/projects/{P1}/evidence/{CID}")
    assert r.status_code == 200 and r.json()["data"].startswith("data:image/png")
    assert ent.llamar("aud_a", "GET", f"/api/projects/{P1}/evidence?index=1").status_code == 200
    assert ent.llamar("aud_a", "GET", f"/api/evidence/{CID}").status_code == 200
    assert ent.llamar("aud_a", "POST", f"/api/projects/{P1}/evidence/batch", {"ids": [CID]}).json()["results"][CID]
    for ruta in ("/snapshot", "/executions", "/photos", "/rev"):
        r = ent.llamar("aud_a", "GET", f"/api/projects/{P1}{ruta}")
        assert (r.status_code, _razon(r)) == (403, "sin_permiso"), (ruta, r.status_code)


# ───────────────────────── reporte de ejecuciones ─────────────────────────

def test_reporte_forma_exacta(ent):
    r = ent.llamar("aud_a", "GET", f"/api/projects/{P1}/execution-report")
    assert r.status_code == 200, r.text
    d = r.json()
    assert set(d) == CLAVES_REPORTE
    assert d["ok"] is True and isinstance(d["generado"], (int, float))
    assert set(d["project"]) == {"id", "name", "code"} and d["project"]["id"] == P1
    assert d["project"]["name"] == "Proyecto uno"
    texto = r.text
    for prohibido in ("systemInfo", "Secreta SA", "exportConfig", "packageDocs", "projectData", "_srev", "base64"):
        assert prohibido not in texto, prohibido
    assert d["protocolos"] == [{"id": "pr1", "name": "IQ"}]
    assert d["carpetas"] == [{"id": "g1", "name": "Carpeta", "protocolId": "pr1"}]
    ev = d["pruebas"][0]["evidences"][0]
    assert ev["image"] is None and ev["thumb"] is None and ev["description"] == "texto normal"
    por_id = {e["test_id"]: e for e in d["ejecuciones"]}
    assert {"t1", "t2"} <= set(por_id)      # otras pruebas del modulo pueden haber agregado ejecuciones
    assert all(set(e) == CLAVES_EJECUCION for e in d["ejecuciones"])
    assert por_id["t1"]["executed_by"] == "adm_a"
    assert por_id["t2"]["executed_by"] is None                # lo ejecuto el superadministrador: no figura
    assert por_id["t2"]["evidence_ids"] == [CID] and por_id["t2"]["finalized"] in (1, True)
    assert por_id["t2"]["status"] == "fail" and por_id["t2"]["notes"] == "n2"


def test_reporte_observaciones_json_se_interpreta_en_el_servidor(ent):
    meta = {"evidences": [{"uid": "ev_secreto", "step": 1, "description": "Paso 001", "resultado": "PASA",
                           "size": "1 KB", "dimensions": "0x0", "captureTimestamp": "2026-11-02T14:03:00.000Z",
                           "observacion": "demora"}]}
    c = ent.con()
    try:
        for tid, obs, quien in (("t_json", json.dumps(meta), "dev"), ("t_libre", "Texto libre real.", "adm_a"),
                                ("t_roto", '{"evidences":[{"uid":"ev_se', "ghost")):
            c.execute("INSERT INTO test_executions (id, project_id, test_id, status, notes, observations, evidence_ids, "
                      "finalized, executed_by, executed_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (f"{P1}_{tid}", P1, tid, "", "", obs, "[]", 0, quien, 5.0, 6.0))
        c.commit()
        r = ent.llamar("aud_a", "GET", f"/api/projects/{P1}/execution-report")
        assert r.status_code == 200
        assert "ev_secreto" not in r.text and "dimensions" not in r.text and "uid" not in r.text
        por = {e["test_id"]: e for e in r.json()["ejecuciones"]}
        assert por["t_json"]["observations"] == "" and por["t_json"]["pasos"][0]["observacion"] == "demora"
        assert por["t_json"]["executed_by_name"] == "Modo desarrollo"
        assert por["t_libre"]["observations"] == "Texto libre real." and por["t_libre"]["pasos"] == []
        assert por["t_libre"]["executed_by_name"]
        assert por["t_roto"]["observations"] == "" and por["t_roto"]["executed_by_name"] is None
        assert por["t2"]["executed_by_name"] is None            # el superadministrador no figura
    finally:
        c.execute("DELETE FROM test_executions WHERE project_id=? AND test_id IN ('t_json','t_libre','t_roto')", (P1,))
        c.commit()
        c.close()


def test_reporte_lo_ven_administrador_y_analista(ent):
    for u in ("adm_a", "ana_a"):
        assert ent.llamar(u, "GET", f"/api/projects/{P1}/execution-report").status_code == 200


def test_reporte_proyecto_sin_snapshot_vacio(ent):
    r = ent.llamar("aud_a", "GET", f"/api/projects/{P_VACIO}/execution-report")
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["protocolos"], d["carpetas"], d["pruebas"]) == ([], [], [])
    assert [e["test_id"] for e in d["ejecuciones"]] == ["t1"]


def test_reporte_demasiado_grande_413(ent):
    r = ent.llamar("adm_a", "GET", f"/api/projects/{P_GRANDE}/execution-report")
    assert r.status_code == 413, r.status_code
    assert r.json() == {"ok": False, "reason": "too_large", "error": "El reporte es demasiado grande para mostrarse."}


# ───────────────────────── compound_id no deducible, borrado, notificaciones, optimize ─────────────────────────

def test_evidencia_cid_no_deducible_404(ent):
    for u in ("adm_a", "ana_a", "aud_a"):
        r = ent.llamar(u, "GET", "/api/evidence/abc123")
        assert (r.status_code, _razon(r)) == (404, "sin_acceso"), (u, r.status_code, r.text)
    for u in ("adm_a", "ana_a"):
        r = ent.llamar(u, "POST", "/api/evidence/abc123", {"data": PNG})
        assert (r.status_code, _razon(r)) == (404, "sin_acceso"), (u, r.status_code, r.text)
    assert ent.llamar(None, "GET", "/api/evidence/abc123").status_code == 401


def test_borrado_masivo_solo_admin(ent):
    antes = _estado_ejec(ent, P_BORRAR)
    assert antes[0] and antes[1]
    for u in ("ana_a", "aud_a"):
        r = ent.llamar(u, "DELETE", f"/api/projects/{P_BORRAR}/evidence")
        assert (r.status_code, _razon(r)) == (403, "sin_permiso"), (u, r.status_code)
    assert _estado_ejec(ent, P_BORRAR) == antes
    r = ent.llamar("adm_a", "DELETE", f"/api/projects/{P_BORRAR}/evidence")
    assert r.status_code == 200, r.text
    assert _estado_ejec(ent, P_BORRAR) == ([], [])


def test_notify_desvios_exige_proyecto(ent):
    desv = [{"tcId": "TC-1", "tcName": "x", "step": 1, "dictamen": "NO PASA"}]
    r = ent.llamar("adm_a", "POST", "/api/notify-desvios", {"desvios": desv, "recipients": []})
    assert r.status_code == 400 and "projectId requerido" in r.json()["error"], r.text
    r = ent.llamar("adm_a", "POST", "/api/notify-desvios", {"projectId": 7, "desvios": desv})
    assert r.status_code == 400, r.text
    r = ent.llamar("ana_a", "POST", "/api/notify-desvios", {"projectId": P_AJENO, "desvios": desv})
    assert (r.status_code, _razon(r)) == (404, "sin_acceso"), r.text
    r = ent.llamar("aud_a", "POST", "/api/notify-desvios", {"projectId": P1, "desvios": desv})
    assert (r.status_code, _razon(r)) == (403, "sin_permiso"), r.text
    r = ent.llamar("sa_u", "POST", "/api/notify-desvios", {"projectId": P1, "desvios": desv})
    assert (r.status_code, _razon(r)) == (403, "superadmin_sin_tareas"), r.text
    r = ent.llamar("ana_a", "POST", "/api/notify-desvios", {"projectId": P1, "desvios": desv, "recipients": ["a@b.co"]})
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
    r = ent.llamar("adm_a", "POST", "/api/notify-desvios", {"projectId": P1, "desvios": []})
    assert r.status_code == 400 and "Sin desv" in r.json()["error"], r.text       # el permiso paso; falla la validacion


def test_optimize_exige_proyecto(ent):
    r = ent.llamar("adm_a", "POST", "/admin/evidence/optimize", {})
    assert r.status_code == 400 and "projectId" in r.json()["error"], r.text
    r = ent.llamar("adm_a", "POST", "/admin/evidence/optimize", {"projectId": 5})
    assert r.status_code == 400, r.text
    r = ent.llamar("adm_a", "POST", "/admin/evidence/optimize", {"projectId": P_AJENO})
    assert (r.status_code, _razon(r)) == (404, "sin_acceso"), r.text
    for u in ("ana_a", "aud_a"):
        r = ent.llamar(u, "POST", "/admin/evidence/optimize", {"projectId": P1})
        assert (r.status_code, _razon(r)) == (403, "sin_permiso"), (u, r.status_code, r.text)
    r = ent.llamar("cli_a", "POST", "/admin/evidence/optimize", {"projectId": P1})
    assert (r.status_code, _razon(r)) == (404, "sin_acceso"), r.text
    r = ent.llamar("sa_u", "POST", "/admin/evidence/optimize", {"projectId": P1})
    assert (r.status_code, _razon(r)) == (403, "superadmin_sin_tareas"), r.text
    r = ent.llamar("adm_a", "POST", "/admin/evidence/optimize", {"projectId": P1})
    assert r.status_code == 200 and r.json()["ok"] is True, r.text


# ───────────────────────── lotes: un id sin permiso se omite ─────────────────────────

def test_lote_global_omite_ids_sin_permiso(ent):
    ajena = P_AJENO + "_TC-IQ-001_1"
    sembrar = ent.con()
    sembrar.execute("INSERT OR IGNORE INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at) "
                    "VALUES (?,?,?,?,?)", (ajena, P_AJENO, PNG, len(PNG), 1.0))
    sembrar.commit()
    sembrar.close()
    r = ent.llamar("ana_a", "POST", "/api/evidence-batch", {"ids": [CID, ajena]})
    assert r.status_code == 200
    res = r.json()["results"]
    assert res.get(CID) is not None and res.get(ajena) is None
    r = ent.llamar("aud_a", "POST", "/api/evidence-batch-upload", {"images": {P1 + "_TC-IQ-070_1": PNG}})
    assert r.status_code == 200 and r.json()["saved"] == 0, r.text           # el auditor no registra: se omite
    assert not (Path(ent.tmp) / "evidence" / (P1 + "_TC-IQ-070_1.png")).exists()


# ───────────────────────── sesion movil (Review Focus 3, lado servidor) ─────────────────────────

def _abrir_sesion(ent, usuario, proyecto):
    r = ent.llamar(usuario, "POST", "/sync/session", {"session_data": {"k": 1}, "project_id": proyecto})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _foto(token):
    return {"token": token, "image": PNG, "testId": "t1", "step": 1}


def _fotos_en_disco(ent, proyecto):
    d = Path(ent.tmp) / "photos" / proyecto
    return sorted(p.name for p in d.glob("*.json")) if d.is_dir() else []


def test_sesion_movil_se_corta_al_quitar_acceso(ent):
    token = _abrir_sesion(ent, "ana_a", P1)
    base = ent.srv.base
    assert requests.get(f"{base}/sync/session/{token}", timeout=10).status_code == 200
    r = requests.post(f"{base}/sync/photo", json=_foto(token), timeout=10)
    assert r.status_code == 200, r.text
    assert len(_fotos_en_disco(ent, P1)) == 1
    # el administrador le quita el acceso al proyecto (aca, por SQL: la ruta de accesos es de otra tarea)
    c = ent.con()
    c.execute("DELETE FROM project_access WHERE project_id=? AND user_id=(SELECT id FROM users WHERE username='ana_a')",
              (P1,))
    c.commit()
    c.close()
    assert requests.get(f"{base}/sync/session/{token}", timeout=10).status_code == 404
    r = requests.post(f"{base}/sync/photo", json=_foto(token), timeout=10)
    assert r.status_code == 404, r.text
    assert requests.get(f"{base}/sync/photos/{token}", timeout=10).status_code == 404
    assert len(_fotos_en_disco(ent, P1)) == 1              # nada nuevo en disco
    assert ent.fila("SELECT 1 FROM sync_sessions WHERE token=?", (token,)) is None     # y la sesion ya no existe
    dar_acceso(ent.db, "ana_a", P1)
    assert requests.get(f"{base}/sync/session/{token}", timeout=10).status_code == 404   # no revive


def test_sesion_movil_se_corta_al_desactivar_al_usuario_o_cambiarle_el_rol(ent):
    t1 = _abrir_sesion(ent, "adm_a", P1)
    t2 = _abrir_sesion(ent, "adm_a", "")
    base = ent.srv.base
    assert requests.get(f"{base}/sync/session/{t2}", timeout=10).status_code == 200
    c = ent.con()
    c.execute("UPDATE users SET role='auditor' WHERE username='adm_a'")
    c.commit()
    c.close()
    try:
        assert requests.get(f"{base}/sync/session/{t1}", timeout=10).status_code == 404     # auditor: no registra
        assert requests.get(f"{base}/sync/session/{t2}", timeout=10).status_code == 404     # ni usa la captura movil
    finally:
        c = ent.con()
        c.execute("UPDATE users SET role='admin' WHERE username='adm_a'")
        c.commit()
        c.close()
    t3 = _abrir_sesion(ent, "ana_a", P1)
    c = ent.con()
    c.execute("UPDATE users SET is_active=0 WHERE username='ana_a'")
    c.commit()
    c.close()
    try:
        assert requests.get(f"{base}/sync/photos/{t3}", timeout=10).status_code == 404
    finally:
        c = ent.con()
        c.execute("UPDATE users SET is_active=1 WHERE username='ana_a'")
        c.commit()
        c.close()


def test_sesion_movil_restaurada_de_la_base_revalida_al_creador(ent):
    """Una sesion que solo esta en sync_sessions (reinicio del servidor) tambien se revalida con created_by."""
    ahora = time.time()
    c = ent.con()
    for tok, creador in (("tokrest_ana", "ana_a"), ("tokrest_aud", "aud_a"), ("tokrest_nadie", "no_existe")):
        c.execute("INSERT INTO sync_sessions (token, session_data, project_id, created_by, created_at, expires_at) "
                  "VALUES (?,?,?,?,?,?)", (tok, "{}", P1, creador, ahora, ahora + 3600))
    c.commit()
    c.close()
    base = ent.srv.base
    assert requests.get(f"{base}/sync/session/tokrest_ana", timeout=10).status_code == 200
    assert requests.get(f"{base}/sync/session/tokrest_aud", timeout=10).status_code == 404
    assert requests.get(f"{base}/sync/session/tokrest_nadie", timeout=10).status_code == 404
    assert ent.fila("SELECT 1 FROM sync_sessions WHERE token='tokrest_aud'") is None


def test_sesion_movil_del_superadmin_403(ent):
    for proyecto in (P1, ""):
        r = ent.llamar("sa_u", "POST", "/sync/session", {"session_data": {"k": 1}, "project_id": proyecto})
        assert (r.status_code, _razon(r)) == (403, "superadmin_sin_tareas"), (proyecto, r.status_code, r.text)
    r = ent.llamar("sa_u", "GET", "/sync/info")
    assert (r.status_code, _razon(r)) == (403, "superadmin_sin_tareas")


def test_sesion_movil_exige_permiso_sobre_el_proyecto(ent):
    r = ent.llamar("aud_a", "POST", "/sync/session", {"session_data": {"k": 1}, "project_id": P1})
    assert (r.status_code, _razon(r)) == (403, "sin_permiso"), r.text
    r = ent.llamar("aud_a", "POST", "/sync/session", {"session_data": {"k": 1}, "project_id": ""})
    assert (r.status_code, _razon(r)) == (403, "sin_permiso"), r.text      # el auditor no usa la captura movil
    r = ent.llamar("ana_a", "POST", "/sync/session", {"session_data": {"k": 1}, "project_id": P_AJENO})
    assert (r.status_code, _razon(r)) == (404, "sin_acceso"), r.text
    r = ent.llamar("ana_a", "POST", "/sync/session", {"session_data": {"k": 1}, "project_id": "../x"})
    assert (r.status_code, _razon(r)) == (404, "sin_acceso"), r.text       # un id invalido ya no se degrada a "sin proyecto"
    r = ent.llamar("ana_a", "POST", "/sync/session", {"session_data": {"k": 1}})
    assert r.status_code == 200, r.text                                  # sin proyecto: usar_captura_movil
    r = ent.llamar("cli_a", "POST", "/sync/session", {"session_data": {"k": 1}})
    assert (r.status_code, _razon(r)) == (403, "sin_permiso"), r.text


# ───────────────────────── cruce de evidencia: las protecciones siguen ─────────────────────────

def test_cruce_de_evidencia_sigue_bloqueado(ent):
    ajena = P_AJENO + "_TC-IQ-001_1"
    sembrar = ent.con()
    sembrar.execute("INSERT OR IGNORE INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at) "
                    "VALUES (?,?,?,?,?)", (ajena, P_AJENO, PNG, len(PNG), 1.0))
    sembrar.commit()
    sembrar.close()
    antes = ent.fila("SELECT data, project_id FROM evidence_images WHERE compound_id=?", (ajena,))
    otro = "data:image/png;base64," + base64.b64encode(b"\x89PNG-atacante").decode()
    r = ent.llamar("adm_a", "POST", f"/api/projects/{P1}/evidence/{ajena}", {"data": otro})
    assert r.status_code == 403, r.text
    r = ent.llamar("adm_a", "POST", f"/api/projects/{P1}/evidence", {"images": {ajena: otro, P1 + "_ok_1": otro}})
    assert r.status_code == 403, r.text
    assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id=?", (P1 + "_ok_1",)) is None
    r = ent.llamar("adm_a", "DELETE", f"/api/projects/{P1}/evidence/{ajena}")
    assert r.status_code == 403, r.text
    despues = ent.fila("SELECT data, project_id FROM evidence_images WHERE compound_id=?", (ajena,))
    assert tuple(antes) == tuple(despues)


def test_fotos_del_proyecto_las_lee_analista_y_no_el_auditor(ent):
    d = Path(ent.tmp) / "photos" / P1
    d.mkdir(parents=True, exist_ok=True)
    (d / "foto_x.json").write_text(json.dumps({"id": "foto_x", "image": PNG, "testId": "t1"}), encoding="utf-8")
    r = ent.llamar("ana_a", "GET", f"/api/projects/{P1}/photos")
    assert r.status_code == 200 and any(p["id"] == "foto_x" for p in r.json()["photos"])
    r = ent.llamar("ana_a", "GET", f"/api/projects/{P1}/photos/foto_x")
    assert r.status_code == 200 and r.json()["photo"]["id"] == "foto_x"
    r = ent.llamar("aud_a", "GET", f"/api/projects/{P1}/photos/foto_x")
    assert (r.status_code, _razon(r)) == (403, "sin_permiso")


# ───────────────────────── indice de evidencia sin leer los bytes ─────────────────────────

class _EspiaDb:
    def __init__(self, db):
        self.db, self.sql = db, []

    def execute(self, sql, args=()):
        self.sql.append(sql)
        return self.db.execute(sql, args)


def test_indice_de_evidencia_no_lee_los_bytes_de_las_imagenes(srvmod):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("CREATE TABLE evidence_images (compound_id TEXT PRIMARY KEY, project_id TEXT, data TEXT, "
                     "size_bytes INTEGER, updated_at REAL, sha256 TEXT, orig_sha256 TEXT, "
                     "storage TEXT DEFAULT 'db', object_key TEXT, mime TEXT);")
    db.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, orig_sha256) VALUES ('p_a', 'P', 'data:image/png;base64,AAAA', 24, 1, 'h-a', 'o-a')")
    db.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, orig_sha256) VALUES ('p_b', 'P', 'data:image/png;base64,BBBB', 24, 1, 'h-b', 'h-b')")
    db.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, orig_sha256) VALUES ('p_viejo', 'P', 'data:image/png;base64,CCCC', 24, 1, NULL, NULL)")
    db.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, orig_sha256) VALUES ('q_otro', 'Q', 'data:image/png;base64,DDDD', 24, 1, 'h-q', NULL)")
    espia = _EspiaDb(db)
    h = object.__new__(srvmod.SyncHandler)
    indice = h._evidence_index(espia, "P")
    assert set(indice) == {"p_a", "p_b", "p_viejo"}
    assert indice["p_a"] == {"sha256": "h-a", "size": 24, "orig_sha256": "o-a"}
    assert indice["p_b"] == {"sha256": "h-b", "size": 24}
    assert indice["p_viejo"]["sha256"] == srvmod.image_opt.sha256_data_uri("data:image/png;base64,CCCC")
    assert db.execute("SELECT sha256 FROM evidence_images WHERE compound_id='p_viejo'").fetchone()[0] == indice["p_viejo"]["sha256"]
    # el SELECT del indice no trae la columna data; solo se lee la de la imagen que no tiene huella (una por una)
    selects = [s for s in espia.sql if s.lstrip().upper().startswith("SELECT")]
    del_indice = [s for s in selects if "compound_id=?" not in s.split("WHERE")[-1]]
    assert del_indice and all("data" not in s.split("FROM")[0].replace("size_bytes", "") for s in del_indice), selects
    por_imagen = [s for s in selects if "compound_id=?" in s.split("WHERE")[-1]]
    assert len(por_imagen) == 1, selects


# ───────────────────────── helpers puros ─────────────────────────

def test_reporte_sanear(srvmod):
    s = srvmod._reporte_sanear
    assert s({"a": 1, "_b": 2, "c": "data:image/png;base64,xx", "d": "normal"}) == {"a": 1, "c": None, "d": "normal"}
    assert s([{"_x": 1, "y": [1, "data:foo"]}]) == [{"y": [1, None]}]
    assert s(5) == 5 and s(None) is None and s("hola") == "hola"
    profundo = cur = {}
    for _ in range(40):
        cur["n"] = {}
        cur = cur["n"]
    afuera, niveles = s(profundo), 0
    while isinstance(afuera, dict) and "n" in afuera:
        afuera, niveles = afuera["n"], niveles + 1
    assert afuera is None and niveles <= 21


def test_cerrar_sesiones_moviles(srvmod):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE sync_sessions (token TEXT PRIMARY KEY, session_data TEXT, project_id TEXT, "
               "created_by TEXT, created_at REAL, expires_at REAL)")
    filas = (("t1", "u1", "P1"), ("t2", "u1", "P2"), ("t3", "u2", "P1"), ("t4", "u1", ""))
    for tok, u, p in filas:
        db.execute("INSERT INTO sync_sessions VALUES (?,?,?,?,?,?)", (tok, "{}", p, u, 1.0, 9e12))
        srvmod.SESSIONS[tok] = {"created_by": u, "project_id": p, "photos": [], "created_at": time.time(),
                                "session_data": {}}
    try:
        assert srvmod._cerrar_sesiones_moviles(db, "u1", "P1") == 1
        assert {r[0] for r in db.execute("SELECT token FROM sync_sessions")} == {"t2", "t3", "t4"}
        assert "t1" not in srvmod.SESSIONS and "t2" in srvmod.SESSIONS
        assert srvmod._cerrar_sesiones_moviles(db, "u1") == 2
        assert {r[0] for r in db.execute("SELECT token FROM sync_sessions")} == {"t3"}
        assert srvmod._cerrar_sesiones_moviles(db, "nadie") == 0
    finally:
        for tok, _u, _p in filas:
            srvmod.SESSIONS.pop(tok, None)
