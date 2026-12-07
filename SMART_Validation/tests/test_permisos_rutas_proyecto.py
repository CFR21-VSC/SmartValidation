"""
Task 9 (roles y proyectos privados): rutas de proyecto, documentos y globales decididas con la funcion unica.
Pruebas puntuales que la matriz (test_permisos_matriz.py) no cubre: campos por identidad en el listado,
snapshot de un analista (lo que se ignora), IA sin consumir cupo y el superadministrador fantasma en las salidas.

server.py real en un proceso aparte, base descartable, puertos 13000-13049 (nunca el servidor real).
"""
import json
import random
import shutil
import socket
import sqlite3
import tempfile
import time

import pytest
import requests

import test_hallazgos_servidor as _hs
from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv

SECRET = "t" * 40
RANGO = range(13000, 13050)
P1 = "proj_1900000001_aaaaaa"
P_SIN_MIEMBROS = "proj_1900000002_bbbbbb"
P_AJENO = "proj_1900000003_cccccc"

USUARIOS = {"sa_u": ("admin", True), "adm_a": ("admin", False), "adm_b": ("admin", False),
            "ana_a": ("analyst", False), "aud_a": ("auditor", False), "cli_a": ("client", False)}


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
    raise RuntimeError("no hay puertos libres en 13000-13049")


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
        raise RuntimeError("no se pudo levantar server.py en 13000-13049")
    finally:
        _hs._free_port = original


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_rutasproy_")
        self.srv = _levantar(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        for u, (rol, sa) in USUARIOS.items():
            sembrar_usuario(self.db, u, rol, superadmin=sa)
        sembrar_proyecto(self.db, P1, "Proyecto uno", creado_por="sa_u")
        sembrar_proyecto(self.db, P_SIN_MIEMBROS, "Sin miembros")
        sembrar_proyecto(self.db, P_AJENO, "Ajeno")
        for u in ("adm_a", "ana_a", "aud_a", "cli_a"):
            dar_acceso(self.db, u, P1)
        dar_acceso(self.db, "adm_b", P_AJENO)
        con = self.con()
        con.execute("UPDATE documents SET updated_by='sa_u', created_by='sa_u' WHERE project_id=?", (P1,))
        con.commit()
        con.close()

    def con(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def llamar(self, usuario, metodo, ruta, cuerpo=None):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]} if usuario else {}
        kw = {"json": cuerpo} if cuerpo is not None else {}
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def cerrar(self):
        self.srv.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.cerrar()


@pytest.fixture(scope="module")
def ent_dev():
    e = Ent.__new__(Ent)
    e.tmp = tempfile.mkdtemp(prefix="sv_rutasproy_dev_")
    e.srv = _levantar(e.tmp, ALLOW_NO_AUTH="true")
    e.db = e.srv.db_path
    sembrar_proyecto(e.db, P1, "Proyecto uno")
    yield e
    e.cerrar()


def _rev(ent, usuario, pid=P1):
    r = ent.llamar(usuario, "GET", f"/api/projects/{pid}/rev")
    assert r.status_code == 200, r.text
    return r.json()["rev"]


def _fila(ent, sql, args=()):
    c = ent.con()
    try:
        return c.execute(sql, args).fetchone()
    finally:
        c.close()


# ───────────────────────────── listado ─────────────────────────────

_BASE = {"id", "name", "system_name", "cliente", "gamp_category", "status", "created_at", "updated_at"}


def _campos(p):
    return set(p) - {"code", "last_opened_by_me"}


def test_listado_por_identidad(ent):
    r = ent.llamar("sa_u", "GET", "/api/projects")
    assert r.status_code == 200, r.text
    por_id = {p["id"]: p for p in r.json()["projects"]}
    assert P_SIN_MIEMBROS in por_id and P1 in por_id and P_AJENO in por_id      # SA ve todos, aun sin miembros
    assert _campos(por_id[P_SIN_MIEMBROS]) == _BASE | {"access_count"}
    assert por_id[P_SIN_MIEMBROS]["access_count"] == 0
    assert por_id[P1]["access_count"] == 4          # adm_a, ana_a, aud_a, cli_a (el superadministrador no cuenta)

    r = ent.llamar("adm_a", "GET", "/api/projects")
    assert r.status_code == 200
    ps = r.json()["projects"]
    assert [p["id"] for p in ps] == [P1]
    assert _campos(ps[0]) == _BASE | {"system_type", "partner_logo", "created_by", "doc_status", "access_count", "marca_blanca", "marca_blanca_nombre"}
    assert ps[0]["created_by"] is None               # lo creo el superadministrador: no figura

    for u in ("ana_a", "aud_a"):
        r = ent.llamar(u, "GET", "/api/projects")
        assert r.status_code == 200, (u, r.text)
        ps = r.json()["projects"]
        assert [p["id"] for p in ps] == [P1]
        assert _campos(ps[0]) == _BASE | {"system_type", "partner_logo", "created_by", "marca_blanca", "marca_blanca_nombre"}, (u, sorted(ps[0]))
        assert "doc_status" not in ps[0] and "access_count" not in ps[0] and "access_level" not in ps[0]

    assert ent.llamar("cli_a", "GET", "/api/projects").status_code == 401      # sesion de cliente: invalida
    assert ent.llamar(None, "GET", "/api/projects").status_code == 401


def test_listado_dev_ve_todo_con_los_campos_del_administrador(ent_dev):
    r = requests.get(ent_dev.srv.base + "/api/projects", timeout=20)
    assert r.status_code == 200
    ps = r.json()["projects"]
    assert [p["id"] for p in ps] == [P1]
    assert {"doc_status", "access_count"} <= set(ps[0])


# ───────────────────────────── documentos ─────────────────────────────


def test_superadmin_en_documentos_403_superadmin(ent):
    for metodo, ruta, cuerpo in (("GET", f"/api/projects/{P1}/documents", None),
                                 ("GET", f"/api/projects/{P1}/documents/URS", None),
                                 ("PUT", f"/api/projects/{P1}/documents/URS", {}),
                                 ("DELETE", f"/api/projects/{P1}/documents/URS", None)):
        r = ent.llamar("sa_u", metodo, ruta, cuerpo)
        assert (r.status_code, r.json().get("reason")) == (403, "superadmin_sin_tareas"), (metodo, ruta, r.text)
    # y no borro nada
    assert _fila(ent, "SELECT COUNT(*) n FROM documents WHERE project_id=?", (P1,))["n"] == 2


def test_analista_lista_solo_protocolos_y_lee_solo_protocolos(ent):
    r = ent.llamar("ana_a", "GET", f"/api/projects/{P1}/documents")
    assert r.status_code == 200, r.text
    assert sorted(d["doc_type"] for d in r.json()["documents"]) == ["PIQ"]
    assert ent.llamar("ana_a", "GET", f"/api/projects/{P1}/documents/PIQ").status_code == 200
    r = ent.llamar("ana_a", "GET", f"/api/projects/{P1}/documents/URS")
    assert (r.status_code, r.json()["reason"]) == (403, "sin_permiso")
    r = ent.llamar("adm_a", "GET", f"/api/projects/{P1}/documents")
    assert sorted(d["doc_type"] for d in r.json()["documents"]) == ["PIQ", "URS"]
    assert ent.llamar("aud_a", "GET", f"/api/projects/{P1}/documents").status_code == 403


def test_created_by_superadmin_enmascarado(ent):
    # administrador: el superadministrador no figura en ninguna salida
    r = ent.llamar("adm_a", "GET", f"/api/projects/{P1}")
    assert r.status_code == 200 and r.json()["project"]["created_by"] is None
    r = ent.llamar("adm_a", "GET", f"/api/projects/{P1}/documents")
    assert all(d["updated_by"] is None for d in r.json()["documents"])
    r = ent.llamar("adm_a", "GET", f"/api/projects/{P1}/documents/URS")
    d = r.json()["document"]
    assert d["updated_by"] is None and d["created_by"] is None
    # un usuario comun sigue figurando
    c = ent.con()
    c.execute("UPDATE documents SET updated_by='adm_a' WHERE project_id=? AND doc_type='PIQ'", (P1,))
    c.commit()
    c.close()
    r = ent.llamar("adm_a", "GET", f"/api/projects/{P1}/documents")
    assert {d["doc_type"]: d["updated_by"] for d in r.json()["documents"]}["PIQ"] == "adm_a"
    # el superadministrador si se ve a si mismo
    r = ent.llamar("sa_u", "GET", f"/api/projects/{P1}")
    assert r.status_code == 200 and r.json()["project"]["created_by"] == "sa_u"


def test_conflicto_no_revela_superadmin(ent):
    r = ent.llamar("adm_a", "PUT", f"/api/projects/{P1}/documents/URS",
                   {"content": {"docType": "URS", "title": "x"}, "expectedRev": 0})
    assert r.status_code == 409 and r.json()["reason"] == "conflict", r.text
    assert r.json().get("updated_by") is None, r.text
    assert "sa_u" not in r.text


# ───────────────────────────── snapshot de un analista ─────────────────────────────


def _proyecto_snapshot(ent, pid):
    sembrar_proyecto(ent.db, pid, "Original")
    for u in ("adm_a", "ana_a"):
        dar_acceso(ent.db, u, pid)
    c = ent.con()
    c.execute("UPDATE projects SET snapshot_json=? WHERE id=?",
              (json.dumps({"systemInfo": {"systemName": "Sistema real"}, "tests": [{"id": "t1", "name": "uno"}],
                           "groups": [], "protocols": [], "projectData": {"finalized": False},
                           "exportConfig": {"a": 1}}), pid))
    c.execute("UPDATE projects SET system_name='Sistema real' WHERE id=?", (pid,))
    c.commit()
    c.close()


def test_analista_snapshot_ignora_documentos_y_datos_de_proyecto(ent):
    pid = "proj_1900000010_dddddd"
    _proyecto_snapshot(ent, pid)
    antes_doc = _fila(ent, "SELECT json_data, rev FROM documents WHERE project_id=? AND doc_type='URS'", (pid,))
    ev_antes = _fila(ent, "SELECT COUNT(*) n FROM audit_events WHERE project_id=? AND action='doc_update'", (pid,))["n"]
    cuerpo = {
        "baseRev": _rev(ent, "ana_a", pid), "projectName": "Renombrado por el analista",
        "snapshot": {"systemInfo": {"systemName": "Otro sistema"},
                     "tests": [{"id": "t1", "name": "uno"}, {"id": "t2", "name": "nueva"}],
                     "groups": [], "protocols": [], "projectData": {"finalized": True}, "exportConfig": {"a": 2},
                     "packageDocs": [{"type": "URS", "code": "URS-001", "data": {"docType": "URS", "title": "PISADO"}}]}}
    r = ent.llamar("ana_a", "POST", f"/api/projects/{pid}/snapshot", cuerpo)
    assert r.status_code == 200, r.text
    ign = set(r.json()["ignorado"])
    assert {"packageDocs", "systemInfo", "exportConfig", "projectData", "projectName"} <= ign, ign
    fila = _fila(ent, "SELECT name, system_name, snapshot_json FROM projects WHERE id=?", (pid,))
    snap = json.loads(fila["snapshot_json"])
    assert {t["id"] for t in snap["tests"]} == {"t1", "t2"}                  # la prueba nueva se guardo
    assert snap["systemInfo"] == {"systemName": "Sistema real"}
    assert snap["projectData"] == {"finalized": False} and snap["exportConfig"] == {"a": 1}
    assert "packageDocs" not in snap
    assert fila["name"] == "Original" and fila["system_name"] == "Sistema real"
    despues_doc = _fila(ent, "SELECT json_data, rev FROM documents WHERE project_id=? AND doc_type='URS'", (pid,))
    assert tuple(despues_doc) == tuple(antes_doc)
    assert _fila(ent, "SELECT COUNT(*) n FROM audit_events WHERE project_id=? AND action='doc_update'",
                 (pid,))["n"] == ev_antes


def test_analista_snapshot_sin_diferencias_no_ignora_nada(ent):
    pid = "proj_1900000011_eeeeee"
    _proyecto_snapshot(ent, pid)
    cuerpo = {"baseRev": _rev(ent, "ana_a", pid),
              "snapshot": {"systemInfo": {"systemName": "Sistema real"}, "tests": [{"id": "t1", "name": "uno"}],
                           "groups": [], "protocols": [], "projectData": {"finalized": False},
                           "exportConfig": {"a": 1}}}
    r = ent.llamar("ana_a", "POST", f"/api/projects/{pid}/snapshot", cuerpo)
    assert r.status_code == 200, r.text
    assert r.json()["ignorado"] == []


def test_analista_delta_ignora_meta(ent):
    pid = "proj_1900000012_ffffff"
    _proyecto_snapshot(ent, pid)
    cuerpo = {"baseRev": _rev(ent, "ana_a", pid),
              "changes": {"tests": {"upsert": [{"id": "t3", "name": "tres"}], "remove": []},
                          "meta": {"systemInfo": {"systemName": "Hackeado"}, "projectData": {"finalized": True},
                                   "exportConfig": {"a": 9}, "executor": "Pepe"},
                          "packageDocs": [{"type": "URS", "code": "URS-001", "data": {"x": 1}}]}}
    r = ent.llamar("ana_a", "POST", f"/api/projects/{pid}/snapshot/delta", cuerpo)
    assert r.status_code == 200, r.text
    assert {"systemInfo", "projectData", "exportConfig", "packageDocs"} <= set(r.json()["ignorado"])
    snap = json.loads(_fila(ent, "SELECT snapshot_json FROM projects WHERE id=?", (pid,))["snapshot_json"])
    assert {t["id"] for t in snap["tests"]} == {"t1", "t3"}
    assert snap["systemInfo"] == {"systemName": "Sistema real"}
    assert snap["projectData"] == {"finalized": False} and snap["exportConfig"] == {"a": 1}
    assert snap.get("executor") == "Pepe"                       # el ejecutor si lo puede cambiar
    # el servidor le devuelve lo que realmente guardo, para alinear la base del cliente
    meta = r.json()["serverChanges"]["meta"]
    assert meta.get("systemInfo") == {"systemName": "Sistema real"}


def test_admin_snapshot_sigue_igual(ent):
    pid = "proj_1900000013_gggggg"
    _proyecto_snapshot(ent, pid)
    cuerpo = {"baseRev": _rev(ent, "adm_a", pid), "projectName": "Nuevo nombre",
              "snapshot": {"systemInfo": {"systemName": "Sistema nuevo"}, "tests": [{"id": "t1", "name": "uno"}],
                           "groups": [], "protocols": [], "projectData": {"finalized": False},
                           "packageDocs": [{"type": "URS", "code": "URS-001",
                                            "data": {"docType": "URS", "title": "Editado"}}]}}
    r = ent.llamar("adm_a", "POST", f"/api/projects/{pid}/snapshot", cuerpo)
    assert r.status_code == 200, r.text
    assert "ignorado" not in r.json()
    fila = _fila(ent, "SELECT name, system_name FROM projects WHERE id=?", (pid,))
    assert (fila["name"], fila["system_name"]) == ("Nuevo nombre", "Sistema nuevo")
    assert r.json()["docs_synced"] == 1


def test_auditor_y_ajeno_no_guardan_snapshot(ent):
    cuerpo = {"baseRev": 0, "snapshot": {"systemInfo": {}, "tests": [], "groups": [], "protocols": []}}
    r = ent.llamar("aud_a", "POST", f"/api/projects/{P1}/snapshot", cuerpo)
    assert (r.status_code, r.json()["reason"]) == (403, "sin_permiso")
    r1 = ent.llamar("adm_b", "POST", f"/api/projects/{P1}/snapshot", cuerpo)
    r2 = ent.llamar("adm_b", "POST", "/api/projects/proj_1999999999_zzzzzz/snapshot/delta", {"baseRev": 1, "changes": {}})
    assert r1.status_code == 404 and r1.json()["reason"] == "sin_acceso"
    assert r2.status_code == 404 and r2.json() == r1.json()


# ───────────────────────────── ultimo proyecto, aex, IA ─────────────────────────────


def test_ultimo_proyecto_ajeno_es_404_identico_a_inexistente(ent):
    ra = ent.llamar("adm_a", "POST", "/api/me/last-project", {"projectId": P_AJENO})
    rb = ent.llamar("adm_a", "POST", "/api/me/last-project", {"projectId": "proj_1999999998_yyyyyy"})
    assert ra.status_code == 404 and ra.json() == rb.json() and ra.json()["reason"] == "sin_acceso"
    assert ent.llamar("adm_a", "POST", "/api/me/last-project", {"projectId": P1}).status_code == 200
    assert ent.llamar("adm_a", "POST", "/api/me/last-project", {"projectId": 5}).status_code in (400, 404)


def test_ai_generate_rechazado_no_consume_cupo(ent):
    def usado():
        return _fila(ent, "SELECT COALESCE(SUM(n),0) s FROM usage_counters")["s"]

    n0 = usado()
    for u in ("ana_a", "aud_a"):
        r = ent.llamar(u, "POST", "/ai/generate", {"userPrompt": "hola"})
        assert r.status_code == 403, (u, r.status_code, r.text)
    assert ent.llamar("cli_a", "POST", "/ai/generate", {"userPrompt": "hola"}).status_code == 401
    r = ent.llamar("sa_u", "POST", "/ai/generate", {"userPrompt": "hola"})
    assert (r.status_code, r.json()["reason"]) == (403, "superadmin_sin_tareas")
    assert usado() == n0


def test_analitica_y_mapeo_por_rol(ent):
    assert ent.llamar("ana_a", "GET", "/api/mapeo/projects").status_code == 403
    assert ent.llamar("adm_a", "GET", "/api/mapeo/projects").status_code == 200
    r = ent.llamar("ana_a", "POST", "/api/analytics/coherence-pack", {})
    assert (r.status_code, r.json()["reason"]) == (403, "sin_permiso")
    for u in ("ana_a", "aud_a"):
        assert ent.llamar(u, "GET", "/ai/status").status_code == 403


def test_aex_registro_por_rol(ent):
    cuerpo = {"codigo": "AEX-1", "protocolo": "", "evidencias": 3, "pruebas": 1, "pdf_sha256": "a" * 64,
              "pdf_bytes": 100, "ancho_max": 1600, "calidad": 0.7}
    for u in ("adm_a", "ana_a"):          # el analista tambien genera el AEX
        assert ent.llamar(u, "POST", f"/api/projects/{P1}/aex-registro", cuerpo).status_code == 200, u
    r = ent.llamar("aud_a", "POST", f"/api/projects/{P1}/aex-registro", cuerpo)
    assert (r.status_code, r.json()["reason"]) == (403, "sin_permiso")
    r = ent.llamar("sa_u", "POST", f"/api/projects/{P1}/aex-registro", cuerpo)
    assert (r.status_code, r.json()["reason"]) == (403, "superadmin_sin_tareas")
    r = ent.llamar("adm_b", "POST", f"/api/projects/{P1}/aex-registro", cuerpo)
    assert (r.status_code, r.json()["reason"]) == (404, "sin_acceso")
    assert ent.llamar("cli_a", "POST", f"/api/projects/{P_AJENO}/aex-registro", cuerpo).status_code == 401


def test_analista_con_copia_local_vieja_no_entra_en_bucle_de_conflictos(ent):
    """Review Focus 2: la secuencia de la clasica (guardado completo y despues deltas con la revision que devolvio
    el servidor) no genera conflictos aunque el analista siga mandando su copia local de systemInfo."""
    pid = "proj_1900000014_hhhhhh"
    _proyecto_snapshot(ent, pid)
    local = {"systemName": "Copia vieja del analista"}
    full = {"baseRev": _rev(ent, "ana_a", pid),
            "snapshot": {"systemInfo": local, "tests": [{"id": "t1", "name": "uno"}], "groups": [], "protocols": [],
                         "projectData": {"finalized": False}, "exportConfig": {"a": 1}}}
    r1 = ent.llamar("ana_a", "POST", f"/api/projects/{pid}/snapshot", full)
    assert r1.status_code == 200 and r1.json()["ignorado"] == ["systemInfo"], r1.text
    rev = r1.json()["rev"]
    # delta con una prueba nueva: sin conflictos
    d2 = {"baseRev": rev, "changes": {"tests": {"upsert": [{"id": "t9", "name": "nueve"}], "remove": []}}}
    r2 = ent.llamar("ana_a", "POST", f"/api/projects/{pid}/snapshot/delta", d2)
    assert r2.status_code == 200 and r2.json()["conflicts"] == [] and r2.json()["ignorado"] == [], r2.text
    # el cliente vuelve a mandar su systemInfo viejo en meta: se ignora, sin conflicto, y se le devuelve el real
    d3 = {"baseRev": r2.json()["rev"], "changes": {"meta": {"systemInfo": local}}}
    r3 = ent.llamar("ana_a", "POST", f"/api/projects/{pid}/snapshot/delta", d3)
    assert r3.status_code == 200 and r3.json()["conflicts"] == [], r3.text
    assert r3.json()["ignorado"] == ["systemInfo"]
    assert r3.json()["serverChanges"]["meta"]["systemInfo"] == {"systemName": "Sistema real"}
    # y la prueba nueva sigue guardada
    snap = json.loads(_fila(ent, "SELECT snapshot_json FROM projects WHERE id=?", (pid,))["snapshot_json"])
    assert {t["id"] for t in snap["tests"]} == {"t1", "t9"}


_RUTAS_PROYECTO = (
    ("GET", "", None), ("GET", "/export", None), ("GET", "/folder-scan", None), ("GET", "/documents", None),
    ("GET", "/documents/URS", None), ("GET", "/documents/URS/firmas-comments", None), ("GET", "/firma-status", None),
    ("GET", "/people-book", None), ("GET", "/coherence-pack?for=FRS", None), ("GET", "/snapshot", None),
    ("GET", "/rev", None), ("POST", "/folder", {"path": "x"}),
    ("POST", "/folder-import", {"filenames": ["a.json"]}), ("POST", "/snapshot/delta", {"baseRev": 1, "changes": {}}),
    ("POST", "/documents/URS", {}), ("PUT", "/documents/URS", {}), ("DELETE", "/documents/URS", None),
    ("POST", "/documents/URS/send-to-firmas", {}), ("DELETE", "", None),
    ("POST", "/aex-registro", {"codigo": "A"}),
)
# Fuera de la lista, a proposito: branding y snapshot completo sobre un id inexistente CREAN el proyecto (creacion
# implicita para quien puede crear proyectos), asi que ahi inexistente y ajeno no son iguales por diseno del plan.


@pytest.mark.parametrize("usuario", ["adm_b", "ana_a", "aud_a", "cli_a"])
def test_ajeno_e_inexistente_son_indistinguibles_en_las_rutas_de_proyecto(ent, usuario):
    """Un proyecto de otro (o, para ana/aud/cli, uno donde no son miembros) responde igual que uno que no existe."""
    inexistente = "proj_1999999997_xxxxxx"
    ajeno = P_AJENO if usuario != "adm_b" else P1
    for metodo, sufijo, cuerpo in _RUTAS_PROYECTO:
        a = ent.llamar(usuario, metodo, f"/api/projects/{ajeno}{sufijo}", cuerpo)
        b = ent.llamar(usuario, metodo, f"/api/projects/{inexistente}{sufijo}", cuerpo)
        assert (a.status_code, a.content) == (b.status_code, b.content), (usuario, metodo, sufijo, a.text[:160], b.text[:160])
        if usuario == "cli_a":      # sesion de cliente: 401 en toda ruta, exista o no el proyecto
            assert a.status_code == 401, (usuario, metodo, sufijo, a.status_code)
        elif usuario == "adm_b" and not (metodo == "DELETE" and sufijo == ""):
            assert (a.status_code, a.json().get("reason")) == (404, "sin_acceso"), (usuario, metodo, sufijo)


def test_snapshot_del_analista_solo_indexa_protocolos(ent):
    r = ent.llamar("ana_a", "GET", f"/api/projects/{P1}/snapshot")
    assert r.status_code == 200, r.text
    assert sorted(e["type"] for e in r.json()["snapshot"]["packageDocs"]) == ["PIQ"]
    r = ent.llamar("adm_a", "GET", f"/api/projects/{P1}/snapshot")
    assert sorted(e["type"] for e in r.json()["snapshot"]["packageDocs"]) == ["PIQ", "URS"]
