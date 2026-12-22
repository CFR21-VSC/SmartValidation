"""Borrar un proyecto borra sus corridas de agentes (agent_runs); la auditoria no se toca nunca."""
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _permisos_helper import cookie_para, sembrar_proyecto, sembrar_usuario
from agentes import bitacora
from test_hallazgos_servidor import Srv

SECRET = "t" * 40
P = "proj_1900000401_aaaaaa"
Q = "proj_1900000402_bbbbbb"
MARCA = "TEXTO-SECRETO-DEL-SISTEMA"


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_borra_ag_")
        self.srv = Srv(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        sembrar_usuario(self.db, "sup", "admin", superadmin=True)
        for p in (P, Q):
            sembrar_proyecto(self.db, p, "Proyecto " + p[-6:])

    def con(self):
        c = sqlite3.connect(self.db, timeout=10, isolation_level=None)
        c.row_factory = sqlite3.Row
        return c

    def llamar(self, usuario, metodo, ruta):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]}
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40)

    def n(self, sql, *a):
        c = self.con()
        try:
            return c.execute(sql, a).fetchone()[0]
        finally:
            c.close()

    def sembrar_corridas(self, proyecto, cuantas):
        salida = {"estado": "BORRADOR_PENDIENTE_QA", "resultado": "propuesta", "categoria_propuesta": "4",
                  "respuestas": [{"pregunta_id": "Q1", "opcion": "software", "fundamento": MARCA, "cita": "c"}],
                  "error": None,
                  "uso": {"modelo": "simulado", "proveedor": "simulado", "version_prompt": "abc123abc123",
                          "version_guia": "g", "tokens_entrada": 10, "tokens_salida": 5, "costo_usd": 0.0,
                          "latencia_ms": 1, "intentos": 1}}
        c = self.con()
        try:
            for _ in range(cuantas):
                bitacora.registrar(c, agente="clasificador_gamp", project_id=proyecto, usuario="sup",
                                   entrada=MARCA, salida=salida)
                c.execute("INSERT INTO audit_events (project_id, username, action, detail, created_at) "
                          "VALUES (?, 'sup', 'agente_corrida', 'corrida de prueba', ?)", (proyecto, time.time()))
        finally:
            c.close()


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.srv.stop()
    shutil.rmtree(e.tmp, ignore_errors=True)


def test_borrar_el_proyecto_borra_sus_corridas_y_no_las_de_otro(ent):
    ent.sembrar_corridas(P, 2)
    ent.sembrar_corridas(Q, 1)
    assert ent.n("SELECT COUNT(*) FROM agent_runs WHERE project_id=?", P) == 2
    r = ent.llamar("sup", "DELETE", f"/api/projects/{P}")
    assert r.status_code == 200, r.text
    assert ent.n("SELECT COUNT(*) FROM agent_runs WHERE project_id=?", P) == 0
    assert ent.n("SELECT COUNT(*) FROM agent_runs WHERE project_id=?", Q) == 1
    det = ent.n("SELECT detail FROM audit_events WHERE action='project_delete' ORDER BY id DESC LIMIT 1")
    assert "; borrado: " in det and det.endswith(", 2 corridas de agentes")
    assert MARCA not in det


def test_la_auditoria_de_las_corridas_no_se_borra(ent):
    R = "proj_1900000403_cccccc"
    sembrar_proyecto(ent.db, R, "Proyecto cccccc")
    ent.sembrar_corridas(R, 2)
    assert ent.n("SELECT COUNT(*) FROM audit_events WHERE project_id=? AND action='agente_corrida'", R) == 2
    assert ent.llamar("sup", "DELETE", f"/api/projects/{R}").status_code == 200
    assert ent.n("SELECT COUNT(*) FROM agent_runs WHERE project_id=?", R) == 0
    # la auditoria sigue, y el borrado quedo anotado
    assert ent.n("SELECT COUNT(*) FROM audit_events WHERE project_id=? AND action='agente_corrida'", R) == 2
    assert ent.n("SELECT COUNT(*) FROM audit_events WHERE action='project_delete' AND detail LIKE ?", f"%{R}%") == 1


def test_borrar_el_proyecto_borra_las_tablas_del_redactor_de_urs(ent):
    T = "proj_1900000405_eeeeee"
    sembrar_proyecto(ent.db, T, "Proyecto eeeeee")
    c = ent.con()
    try:
        c.execute("INSERT INTO redactor_trabajos (id, project_id, clave, huella_fuentes, modo, modelo, versiones_json, estado, plan_json, "
                  "tandas_total, tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, descartados_json, "
                  "creado_por, creado_en, actualizado_en) VALUES ('t1', ?, 'k', 'h', 'nuevo', 'm', '{}', 'listo', '[]', 0, 0, 0, 0, 0, 0, "
                  "'[]', '{}', 'sup', 1.0, 1.0)", (T,))
        c.execute("INSERT INTO redactor_items (id, trabajo_id, project_id, tipo, tanda, orden, clase, grupo, texto, origenes_json, "
                  "campos_json, estado) VALUES ('p1', 't1', ?, 'URS', 'T01', 0, 'funcional', 'g', ?, '[]', '{}', 'propuesto')", (T, MARCA))
        c.execute("INSERT INTO redactor_reservas (id, project_id, trabajo_id, clave, estado, reserva_usd, costo_usd, creado_por, creado_en) "
                  "VALUES ('r1', ?, 't1', 'k', 'lista', 0.1, 0.1, 'sup', 1.0)", (T,))
    finally:
        c.close()
    r = ent.llamar("sup", "DELETE", f"/api/projects/{T}")
    assert r.status_code == 200, r.text
    for tabla in ("redactor_trabajos", "redactor_items", "redactor_reservas"):
        assert ent.n(f"SELECT COUNT(*) FROM {tabla} WHERE project_id=?", T) == 0
    det = ent.n("SELECT detail FROM audit_events WHERE action='project_delete' ORDER BY id DESC LIMIT 1")
    assert MARCA not in det


def test_borrar_proyecto_deja_cero_filas_de_procesos(ent):
    U = "proj_1900000406_ffffff"
    sembrar_proyecto(ent.db, U, "Proyecto ffffff")
    c = ent.con()
    try:
        c.execute("INSERT INTO mapeador_procesos (id, project_id, codigo, nombre, nombre_norm, orden, estado, origen, creado_por, creado_en) "
                  "VALUES ('u:PR1', ?, 'PR1', ?, 'x', 1, 'activo', 'persona', 'sup', 1.0)", (U, MARCA))
        c.execute("INSERT INTO mapeador_areas (id, project_id, codigo, nombre, nombre_norm, orden, estado, creado_por, creado_en) "
                  "VALUES ('u:AR1', ?, 'AR1', ?, 'x', 1, 'activa', 'sup', 1.0)", (U, MARCA))
        c.execute("INSERT INTO mapeador_procesos_lista (project_id, version, sig_codigo, sig_area, actualizado_en) VALUES (?, 1, 2, 2, 1.0)", (U,))
        c.execute("INSERT INTO mapeador_proceso_funciones (project_id, proceso, funcion_id, origen, creado_en) VALUES (?, 'PR1', 'F-1', 'persona', 1.0)", (U,))
        c.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en, proceso) "
                  "VALUES ('u1', ?, 1, '{}', 'edicion', 0, 'sup', 1.0, 'PR1')", (U,))
    finally:
        c.close()
    r = ent.llamar("sup", "DELETE", f"/api/projects/{U}")
    assert r.status_code == 200, r.text
    for tabla in ("mapeador_procesos", "mapeador_areas", "mapeador_procesos_lista", "mapeador_revisiones", "mapeador_proceso_funciones"):
        assert ent.n(f"SELECT COUNT(*) FROM {tabla} WHERE project_id=?", U) == 0, tabla
    det = ent.n("SELECT detail FROM audit_events WHERE action='project_delete' ORDER BY id DESC LIMIT 1")
    assert "1 procesos del mapeador" in det and "1 funciones por proceso del mapeador" in det and MARCA not in det



def test_borrar_el_proyecto_borra_las_fuentes_usadas_de_los_documentos(ent):
    V = "proj_1900000407_aaaaab"
    sembrar_proyecto(ent.db, V, "Proyecto aaaaab")
    c = ent.con()
    try:
        c.execute("INSERT INTO redactor_fuentes_usadas (project_id, doc_type, doc_rev, proceso, proceso_rev, huellas_json, funciones_json, creado_en) "
                  "VALUES (?, 'URS', 1, 'PR1', 1, '{}', '[]', 1.0)", (V,))
    finally:
        c.close()
    assert ent.n("SELECT COUNT(*) FROM redactor_fuentes_usadas WHERE project_id=?", V) == 1
    r = ent.llamar("sup", "DELETE", f"/api/projects/{V}")
    assert r.status_code == 200, r.text
    assert ent.n("SELECT COUNT(*) FROM redactor_fuentes_usadas WHERE project_id=?", V) == 0


def test_borrar_un_proyecto_no_revienta_si_la_tabla_del_lector_no_se_creo(ent, monkeypatch):
    import server
    S = "proj_1900000404_dddddd"
    sembrar_proyecto(ent.db, S, "Proyecto dddddd")
    c = ent.con()
    c.execute("DROP TABLE lector_documentos")
    c.close()
    h = object.__new__(server.SyncHandler)
    h.respuestas = []
    h._send_json = lambda estado, cuerpo, comprimir=True: h.respuestas.append((estado, cuerpo))
    h._exigir = lambda *a, **k: True
    h._get_client_ip = lambda: "127.0.0.1"
    monkeypatch.setattr(server, "_get_db", ent.con)
    monkeypatch.setattr(server, "_borrar_objetos_de_proyecto", lambda p: (0, False))
    monkeypatch.setattr(server._ag_lector_docs, "_TABLA_OK", False)
    h._api_project_delete(S, {"u": "sup"})
    assert h.respuestas == [(200, {"ok": True})]
    assert ent.n("SELECT COUNT(*) FROM projects WHERE id=?", S) == 0
