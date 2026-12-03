"""
Evidencia de una prueba o de un proyecto finalizado: el servidor rechaza con 409 subir (reemplazando), editar o
borrar, con la misma regla que el canal snapshot/delta (lo finalizado es inmutable). Agregar a una prueba abierta
sigue permitido. server.py real en un proceso aparte, base descartable.
"""
import base64
import json
import shutil
import sqlite3
import tempfile

import pytest
import requests

from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv

SECRET = "t" * 40
P = "proj_1900000201_aaaaaa"      # PLA-001 abierta, PLA-002 finalizada (snapshot), PLA-003 finalizada solo en ejecuciones
PF = "proj_1900000202_bbbbbb"     # proyecto finalizado
PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG-fake-prueba").decode()
PNG2 = "data:image/png;base64," + base64.b64encode(b"\x89PNG-fake-otra").decode()
SNAP = {"systemInfo": {}, "groups": [], "protocols": [], "projectData": {},
        "tests": [{"id": "PLA-001", "finalized": False},
                  {"id": "PLA-002", "finalized": True,
                   "evidences": [{"uid": "f1"}, {"uid": "ref1"}, {"step": 3}]}]}
SNAP_FIN = {"systemInfo": {}, "groups": [], "protocols": [], "projectData": {"finalized": True},
            "tests": [{"id": "PLA-001", "finalized": True, "evidences": [{"uid": "ref1"}]}]}


def cid(p, t, u):
    return f"{p}_{t}_evidence_{u}"


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_evfin_")
        self.srv = Srv(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        sembrar_usuario(self.db, "ana", "analyst")
        sembrar_usuario(self.db, "adm", "admin")
        for p, snap in ((P, SNAP), (PF, SNAP_FIN)):
            sembrar_proyecto(self.db, p, "Proyecto " + p[-6:])
            dar_acceso(self.db, "ana", p)
            dar_acceso(self.db, "adm", p)
            c = self.con()
            c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(snap), p))
            c.execute("DELETE FROM test_executions WHERE project_id=?", (p,))
            for t, u in (("PLA-002", "f1"), ("PLA-001", "a1"), ("PLA-003", "g1")):
                c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
                          "VALUES (?,?,?,?,?,?)", (cid(p, t, u), p, PNG, len(PNG), 1.0, "h"))
            c.execute("INSERT INTO test_executions (id, project_id, test_id, status, evidence_ids, finalized, executed_by, "
                      "executed_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                      (f"{p}_PLA-003", p, "PLA-003", "Aprobado", json.dumps([cid(p, "PLA-003", "ref2")]), 1, "ana", 1.0, 1.0))
            c.commit()
            c.close()

    def con(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def llamar(self, usuario, metodo, ruta, cuerpo=None):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]}
        kw = {"json": cuerpo} if cuerpo is not None else {}
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def existe(self, c_id):
        c = self.con()
        try:
            return c.execute("SELECT data FROM evidence_images WHERE compound_id=?", (c_id,)).fetchone()
        finally:
            c.close()


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.srv.stop()
    shutil.rmtree(e.tmp, ignore_errors=True)


def test_reemplazar_en_prueba_finalizada_se_rechaza(ent):
    c = cid(P, "PLA-002", "f1")
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{c}", {"data": PNG2})
    assert r.status_code == 409 and r.json()["reason"] == "finalizado"
    assert "PLA-002" in r.json()["error"] and "finalizada" in r.json()["error"]
    assert ent.existe(c)["data"] == PNG


def test_finalizada_solo_en_ejecuciones_tambien(ent):
    c = cid(P, "PLA-003", "g1")
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{c}", {"data": PNG2})
    assert r.status_code == 409
    assert ent.llamar("ana", "DELETE", f"/api/projects/{P}/evidence/{c}").status_code == 409
    assert ent.existe(c)


def test_borrar_en_prueba_finalizada_se_rechaza(ent):
    c = cid(P, "PLA-002", "f1")
    r = ent.llamar("adm", "DELETE", f"/api/projects/{P}/evidence/{c}")
    assert r.status_code == 409 and "finalizada" in r.json()["error"]
    assert ent.existe(c)


def test_agregar_nueva_a_prueba_finalizada_se_rechaza(ent):
    c = cid(P, "PLA-002", "nueva")
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{c}", {"data": PNG}).status_code == 409
    assert ent.existe(c) is None


def test_prueba_abierta_permite_agregar_reemplazar_y_borrar(ent):
    nueva = cid(P, "PLA-001", "n1")
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{nueva}", {"data": PNG}).status_code == 200
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{nueva}", {"data": PNG2}).status_code == 200
    assert ent.llamar("adm", "DELETE", f"/api/projects/{P}/evidence/{nueva}").status_code == 200
    assert ent.existe(nueva) is None


def test_subida_masiva_es_todo_o_nada(ent):
    ok = cid(P, "PLA-001", "m1")
    mal = cid(P, "PLA-002", "m2")
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence", {"images": {ok: PNG, mal: PNG}})
    assert r.status_code == 409
    assert ent.existe(ok) is None and ent.existe(mal) is None
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence", {"images": {ok: PNG}}).status_code == 200


def test_ruta_vieja_api_evidence_tambien_rechaza(ent):
    c = cid(P, "PLA-002", "f1")
    assert ent.llamar("ana", "POST", f"/api/evidence/{c}", {"data": PNG2}).status_code == 409


def test_proyecto_finalizado_rechaza_todo(ent):
    c = cid(PF, "PLA-001", "a1")
    r = ent.llamar("ana", "POST", f"/api/projects/{PF}/evidence/{c}", {"data": PNG2})
    assert r.status_code == 409 and "proyecto está finalizado" in r.json()["error"]
    assert ent.llamar("adm", "DELETE", f"/api/projects/{PF}/evidence/{c}").status_code == 409
    assert ent.llamar("adm", "DELETE", f"/api/projects/{PF}/evidence").status_code == 409
    assert ent.existe(c)


def test_borrado_masivo_con_pruebas_finalizadas_se_rechaza(ent):
    r = ent.llamar("adm", "DELETE", f"/api/projects/{P}/evidence")
    assert r.status_code == 409 and ent.existe(cid(P, "PLA-001", "a1"))


def _auditoria(ent, proyecto, accion):
    c = ent.con()
    try:
        return [dict(r) for r in c.execute("SELECT * FROM audit_events WHERE project_id=? AND action=? ORDER BY id",
                                           (proyecto, accion)).fetchall()]
    finally:
        c.close()


def test_primera_subida_tardia_de_imagen_referenciada_se_acepta_y_se_audita(ent):
    c = cid(P, "PLA-002", "ref1")
    assert ent.existe(c) is None
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{c}", {"data": PNG})
    assert r.status_code == 200
    assert ent.existe(c)
    ev = [e for e in _auditoria(ent, P, "evidence_upload") if "PLA-002_evidence_ref1" in e["detail"]]
    assert len(ev) == 1 and ev[0]["username"] == "ana" and "ya estaba finalizada" in ev[0]["detail"]
    # ahora la fila existe: otra subida es un reemplazo y se rechaza
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{c}", {"data": PNG2}).status_code == 409
    assert ent.llamar("adm", "DELETE", f"/api/projects/{P}/evidence/{c}").status_code == 409


def test_subida_tardia_referenciada_solo_en_ejecuciones(ent):
    c = cid(P, "PLA-003", "ref2")
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{c}", {"data": PNG}).status_code == 200
    assert ent.existe(c)


def test_finalizada_con_fila_existente_y_referenciada_es_reemplazo_409(ent):
    c = cid(P, "PLA-002", "f1")      # referenciada y con fila
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{c}", {"data": PNG2}).status_code == 409


def test_finalizada_con_id_no_referenciado_409(ent):
    c = cid(P, "PLA-002", "no-esta")
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{c}", {"data": PNG}).status_code == 409
    assert ent.existe(c) is None


def test_masiva_tardia_regla_por_imagen_todo_o_nada(ent):
    ok = cid(P, "PLA-002", "3")        # referenciada por step
    mal = cid(P, "PLA-002", "otra")
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence", {"images": {ok: PNG, mal: PNG}}).status_code == 409
    assert ent.existe(ok) is None and ent.existe(mal) is None
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence", {"images": {ok: PNG}}).status_code == 200
    assert ent.existe(ok)
    ev = [e for e in _auditoria(ent, P, "evidence_upload") if "evidence_3" in e["detail"]]
    assert ev and "ya estaba finalizada" in ev[0]["detail"]


def test_proyecto_finalizado_acepta_primera_subida_referenciada(ent):
    c = cid(PF, "PLA-001", "ref1")
    assert ent.llamar("ana", "POST", f"/api/projects/{PF}/evidence/{c}", {"data": PNG}).status_code == 200
    assert ent.llamar("ana", "POST", f"/api/projects/{PF}/evidence/{c}", {"data": PNG2}).status_code == 409
