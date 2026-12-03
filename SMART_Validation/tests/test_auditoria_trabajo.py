"""
Auditoria del trabajo de ejecucion (hallazgo A1): ejecuciones, evidencias, borrados masivos, optimizacion y
exportacion dejan su evento en audit_events, con el usuario de la sesion y el proyecto correctos. Ademas el
servidor fija quien ejecuto y cuando (executed_by / executed_at), y el superadministrador sigue oculto.

server.py real en un proceso aparte, base descartable (nunca la real).
"""
import base64
import shutil
import sqlite3
import tempfile
import time
import json

import pytest
import requests

from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv

SECRET = "t" * 40
P = "proj_1900000101_aaaaaa"
P2 = "proj_1900000102_bbbbbb"
PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n-fake-prueba").decode()
SNAP = {"systemInfo": {}, "groups": [], "protocols": [],
        "tests": [{"id": "PLA-001", "name": "Planilla de estabilidad"}, {"id": "PLA-002", "name": "Otra"}]}


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_audtrab_")
        self.srv = Srv(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        sembrar_usuario(self.db, "sup", "admin", superadmin=True)
        sembrar_usuario(self.db, "adm", "admin")
        sembrar_usuario(self.db, "ana", "analyst")
        sembrar_usuario(self.db, "aud", "auditor")
        for p in (P, P2):
            sembrar_proyecto(self.db, p, "Proyecto " + p[-6:])
            c = self.con()
            c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(SNAP), p))
            c.execute("DELETE FROM test_executions WHERE project_id=?", (p,))
            c.commit()
            c.close()
            for u in ("adm", "ana", "aud"):
                dar_acceso(self.db, u, p)

    def con(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def llamar(self, usuario, metodo, ruta, cuerpo=None):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]}
        kw = {"json": cuerpo} if cuerpo is not None else {}
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def eventos(self, proyecto=P, prefijo=None):
        c = self.con()
        try:
            q = "SELECT * FROM audit_events WHERE project_id=?"
            a = [proyecto]
            if prefijo:
                q += " AND action LIKE ?"
                a.append(prefijo + "%")
            return [dict(r) for r in c.execute(q + " ORDER BY id", a).fetchall()]
        finally:
            c.close()

    def ejec(self, test_id, proyecto=P):
        c = self.con()
        try:
            return dict(c.execute("SELECT * FROM test_executions WHERE project_id=? AND test_id=?",
                                  (proyecto, test_id)).fetchone())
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


def _guardar(e, usuario, test_id="PLA-001", proyecto=P, **kw):
    cuerpo = {"status": "Aprobado", "notes": "", "observations": "", "finalized": 0, "evidence_ids": []}
    cuerpo.update(kw)
    return e.llamar(usuario, "POST", f"/api/projects/{proyecto}/executions/{test_id}", cuerpo)


def test_ejecucion_primer_resultado_deja_evento_con_usuario_y_proyecto(ent):
    antes = time.time()
    r = _guardar(ent, "ana", executed_at=12345.0)
    assert r.status_code == 200
    evs = ent.eventos(prefijo="execution_")
    assert len(evs) == 1
    ev = evs[0]
    assert ev["action"] == "execution_save" and ev["username"] == "ana" and ev["project_id"] == P
    assert "PLA-001" in ev["detail"] and "sin resultado -> Aprobado" in ev["detail"]
    fila = ent.ejec("PLA-001")
    assert fila["executed_by"] == "ana"
    assert fila["executed_at"] >= antes - 1     # la fecha del cliente (12345) se ignora


def test_autoguardado_identico_no_deja_evento_y_no_pisa_ejecutor(ent):
    f0 = ent.ejec("PLA-001")
    time.sleep(0.05)
    assert _guardar(ent, "adm", notes="nota nueva").status_code == 200   # otra persona, mismo resultado
    assert _guardar(ent, "adm", notes="nota nueva").status_code == 200   # autoguardado identico
    assert len(ent.eventos(prefijo="execution_")) == 1
    f1 = ent.ejec("PLA-001")
    assert f1["executed_by"] == "ana" and f1["executed_at"] == f0["executed_at"]
    assert f1["notes"] == "nota nueva"


def test_cambio_de_resultado_cambia_ejecutor_y_audita_el_anterior(ent):
    assert _guardar(ent, "adm", status="Rechazado").status_code == 200
    ev = ent.eventos(prefijo="execution_")[-1]
    assert ev["username"] == "adm" and "Aprobado -> Rechazado" in ev["detail"] and "ejecutor anterior ana" in ev["detail"]
    assert ent.ejec("PLA-001")["executed_by"] == "adm"


def test_finalizar_y_reabrir_y_cambio_de_evidencias(ent):
    assert _guardar(ent, "adm", status="Rechazado", finalized=1).status_code == 200
    assert ent.eventos(prefijo="execution_")[-1]["action"] == "execution_finalize"
    assert _guardar(ent, "adm", status="Rechazado", finalized=0).status_code == 200
    assert ent.eventos(prefijo="execution_")[-1]["action"] == "execution_reopen"
    n = len(ent.eventos(prefijo="execution_"))
    assert _guardar(ent, "adm", status="Rechazado", evidence_ids=[P + "_PLA-001_evidence_a"]).status_code == 200
    ev = ent.eventos(prefijo="execution_")
    assert len(ev) == n + 1 and "evidencias 0 -> 1" in ev[-1]["detail"]


def test_subir_reemplazar_y_borrar_evidencia(ent):
    cid = P + "_PLA-002_evidence_u1"
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{cid}", {"data": PNG}).status_code == 200
    ev = ent.eventos(prefijo="evidence_")
    assert [e["action"] for e in ev] == ["evidence_upload"]
    assert ev[0]["username"] == "ana" and "PLA-002_evidence_u1" in ev[0]["detail"] and "PLA-002" in ev[0]["detail"]
    assert "base64" not in ev[0]["detail"]
    png2 = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n-fake-otra").decode()
    assert ent.llamar("adm", "POST", f"/api/projects/{P}/evidence/{cid}", {"data": png2}).status_code == 200
    ev = ent.eventos(prefijo="evidence_")
    assert ev[-1]["action"] == "evidence_replace" and ev[-1]["username"] == "adm"
    assert ent.llamar("adm", "DELETE", f"/api/projects/{P}/evidence/{cid}").status_code == 200
    ev = ent.eventos(prefijo="evidence_")
    assert ev[-1]["action"] == "evidence_delete" and cid in ev[-1]["detail"] and ev[-1]["project_id"] == P
    # borrar algo que no existe no inventa un evento
    n = len(ent.eventos(prefijo="evidence_"))
    ent.llamar("adm", "DELETE", f"/api/projects/{P}/evidence/{cid}")
    assert len(ent.eventos(prefijo="evidence_")) == n


def test_subida_masiva_un_evento_con_detalle_acotado(ent):
    ids = [P + "_PLA-002_evidence_m%02d_" % i + "x" * 60 for i in range(40)]
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence", {"images": {i: PNG for i in ids}})
    assert r.status_code == 200 and r.json()["saved"] == 40
    ev = [e for e in ent.eventos(prefijo="evidence_upload") if "40 evidencia" in e["detail"]]
    assert len(ev) == 1 and len(ev[0]["detail"]) <= 500 and "y 36 más" in ev[0]["detail"]


def test_borrado_masivo_audita_cantidades(ent):
    cid = P2 + "_PLA-001_evidence_z"
    assert ent.llamar("adm", "POST", f"/api/projects/{P2}/evidence/{cid}", {"data": PNG}).status_code == 200
    assert _guardar(ent, "adm", proyecto=P2).status_code == 200
    assert ent.llamar("ana", "DELETE", f"/api/projects/{P2}/evidence").status_code in (403, 404)
    assert [e for e in ent.eventos(P2, "evidence_delete_all")] == []
    r = ent.llamar("adm", "DELETE", f"/api/projects/{P2}/evidence")
    assert r.status_code == 200
    ev = ent.eventos(P2, "evidence_delete_all")
    assert len(ev) == 1 and ev[0]["username"] == "adm"
    assert "evidencias (2)" in ev[0]["detail"] or "evidencias (1)" in ev[0]["detail"]
    assert "ejecuciones (1)" in ev[0]["detail"]


def test_optimizar_esta_retirado_y_no_toca_nada(ent):
    cid = P2 + "_PLA-002_evidence_o1"
    c = ent.con()
    c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at) VALUES (?,?,?,?,?)",
              (cid, P2, PNG, len(PNG), time.time()))
    c.commit()
    c.close()
    r = ent.llamar("adm", "POST", "/admin/evidence/optimize", {"projectId": P2})
    assert r.status_code == 410 and r.json()["reason"] == "retirado"
    assert ent.eventos(P2, "evidence_optimize") == []
    c = ent.con()
    assert c.execute("SELECT data FROM evidence_images WHERE compound_id=?", (cid,)).fetchone()["data"] == PNG
    c.close()


def test_exportar_proyecto_deja_evento(ent):
    r = ent.llamar("adm", "GET", f"/api/projects/{P}/export")
    assert r.status_code == 200
    ev = ent.eventos(P, "project_export")
    assert len(ev) == 1 and ev[0]["username"] == "adm"


def test_auditoria_del_proyecto_las_muestra_y_oculta_al_superadmin(ent):
    c = ent.con()
    c.execute("INSERT INTO audit_events (project_id, doc_type, username, action, detail, ip, created_at) "
              "VALUES (?,?,?,?,?,?,?)", (P, None, "sup", "execution_save", "Prueba PLA-001: cosa del superadmin", None, time.time()))
    c.commit()
    c.close()
    r = ent.llamar("adm", "GET", f"/admin/audit-events?project_id={P}&limit=200")
    assert r.status_code == 200
    acciones = {e["action"] for e in r.json()["eventos"]}
    assert {"execution_save", "execution_finalize", "execution_reopen", "evidence_upload", "evidence_replace",
            "evidence_delete", "project_export"} <= acciones
    assert all(e["username"] != "sup" for e in r.json()["eventos"])
    r = ent.llamar("sup", "GET", f"/admin/audit-events?project_id={P}&limit=200")
    assert any(e["username"] == "sup" for e in r.json()["eventos"])
    r = ent.llamar("adm", "GET", f"/admin/audit-events?project_id={P}&accion=evidence_")
    assert r.json()["total"] >= 4 and all(e["action"].startswith("evidence_") for e in r.json()["eventos"])


def test_reporte_de_ejecuciones_muestra_ejecutor_y_fecha_del_servidor(ent):
    antes = time.time() - 5
    assert _guardar(ent, "ana", test_id="PLA-002", proyecto=P2, status="Aprobado", executed_at=1.0).status_code == 200
    r = ent.llamar("aud", "GET", f"/api/projects/{P2}/execution-report")
    assert r.status_code == 200
    e = [x for x in r.json()["ejecuciones"] if x["test_id"] == "PLA-002"][0]
    assert e["executed_by"] == "ana" and e["executed_by_name"] and e["executed_at"] >= antes
