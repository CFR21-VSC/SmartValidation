"""Con un solo proceso activo que no es PR1 (o ninguno), URS, FRS, el registro de fuentes y el impacto de quitar un tramo usan ese proceso,
nunca el mapa de PR1 archivado. Datos inventados."""
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from _frs_helper import docs_ok, mundo_frs_ok  # noqa: E402
from _procesos_helper import agregar_proceso, preparar  # noqa: E402
from agentes import mapeador_citas as mc, redactor_fuentes_procesos as rfp, redactor_fuentes_usadas as rfu, redactor_frs_fuentes as ffu, redactor_urs_fuentes as fu  # noqa: E402
from test_redactor_urs_almacen import con, db  # noqa: E402,F401
from test_redactor_urs_fuentes import DOCS_OK, P, mundo_ok  # noqa: E402

F1 = "F:aaaa000000000001"
PASOS_PR2 = [("P1", "Dar de alta un usuario", [F1], False), ("P2", "Revisar permisos", [], False)]


def archivar(m, codigo):
    m.con.execute("UPDATE mapeador_procesos SET estado = 'archivado' WHERE project_id = ? AND codigo = ?", (P, codigo))


def mundo_pr2_unico(maker=mundo_ok):
    m = maker()
    preparar(m)
    agregar_proceso(m, "PR2", "Control de acceso", PASOS_PR2, funciones=[F1])
    archivar(m, "PR1")
    return m


@pytest.fixture(autouse=True)
def _tabla(monkeypatch):
    monkeypatch.setattr(rfu, "_TABLA_OK", False)


def test_helper_resuelve_el_unico_activo_o_falla_cerrado():
    m = mundo_pr2_unico()
    assert rfp.proceso_unico(m.db, P) == "PR2"
    archivar(m, "PR2")
    assert rfp.proceso_unico(m.db, P) is None                    # lista no vacia y ninguno activo
    assert rfp.proceso_unico(mundo_ok().db, P) == "PR1"          # sin tablas de procesos: camino viejo


def test_urs_usa_el_proceso_activo_y_no_el_pr1_archivado_y_registra_su_rev():
    m = mundo_pr2_unico()
    r = fu.reunir(m.db, P, DOCS_OK)
    assert r["ok"], r
    pas = r["paquete"]["mapa"]["pasos"]
    assert {p["id"] for p in pas} == {"P1", "P2"} and {p["proceso"] for p in pas} == {"Dar de alta un usuario", "Revisar permisos"}
    rev2 = m.con.execute("SELECT MAX(rev) FROM mapeador_revisiones WHERE proceso = 'PR2'").fetchone()[0]
    assert r["paquete"]["mapa"]["rev"] == rev2
    rfu.crear_tabla(m.db)
    assert rfu.registrar(m.db, P, "URS", 1, r["paquete"]) == 1
    (fila,) = rfu.leer(m.db, P, "URS", 1)
    assert fila["proceso"] == "PR2" and fila["proceso_rev"] == rev2


def test_urs_con_todos_archivados_falla_cerrado_con_codigo():
    m = mundo_pr2_unico()
    archivar(m, "PR2")
    r = fu.reunir(m.db, P, DOCS_OK)
    assert not r["ok"] and "mapa_inexistente" in r["faltantes"] and r["paquete"] is None


def test_urs_con_la_bandera_apagada_y_pr1_archivado_usa_el_activo(monkeypatch):
    m = mundo_pr2_unico()
    monkeypatch.setenv("MAPEADOR_PROCESOS_HABILITADO", "no")
    r = fu.reunir(m.db, P, DOCS_OK)
    assert r["ok"] and r["paquete"]["mapa"]["pasos"][0]["proceso"] == "Dar de alta un usuario"
    archivar(m, "PR2")
    assert "mapa_inexistente" in fu.reunir(m.db, P, DOCS_OK)["faltantes"]


def test_proyecto_viejo_sin_procesos_registrados_igual_que_antes():
    m = mundo_ok()
    r = fu.reunir(m.db, P, DOCS_OK)
    assert r["ok"] and "proceso_unico" not in r["paquete"]
    rfu.crear_tabla(m.db)
    rfu.registrar(m.db, P, "URS", 1, r["paquete"])
    assert [f["proceso"] for f in rfu.leer(m.db, P, "URS", 1)] == ["PR1"]


def test_frs_usa_el_proceso_activo_y_con_todos_archivados_no_toma_pr1():
    m = mundo_pr2_unico(mundo_frs_ok)
    mapa = ffu._mapa(m.db, P)
    assert mapa is not None and [p["proceso"] for p in mapa["pasos"]] == ["Dar de alta un usuario", "Revisar permisos"]
    archivar(m, "PR2")
    assert ffu._mapa(m.db, P) is None                            # sin mapa: aviso mapa_faltante, nunca el de PR1 archivado


def test_frs_registra_el_proceso_y_la_rev_que_uso():
    m = mundo_pr2_unico(mundo_frs_ok)
    r = ffu.reunir(m.db, P, docs_ok())
    assert r["ok"], r
    rev2 = m.con.execute("SELECT MAX(rev) FROM mapeador_revisiones WHERE proceso = 'PR2'").fetchone()[0]
    rfu.crear_tabla(m.db)
    rfu.registrar(m.db, P, "FRS", 1, r["paquete"])
    (fila,) = rfu.leer(m.db, P, "FRS", 1)
    assert fila["proceso"] == "PR2" and fila["proceso_rev"] == rev2


def test_el_impacto_de_quitar_un_tramo_cuenta_la_cita_sin_prefijo_del_unico_activo():
    m = mundo_pr2_unico()
    doc = {"document": {"code": "URS-001", "version": "1"}, "secciones": [{"tipo": "tabla", "filas": [
        ["URS-001", "Mapa P1", "Texto del requisito", "M", "Alta"], ["URS-002", "Mapa PR1 P1", "Otro", "M", "Alta"]]}]}
    m.con.execute("CREATE TABLE IF NOT EXISTS documents (project_id TEXT, doc_type TEXT, json_data TEXT)")
    m.con.execute("INSERT INTO documents VALUES (?, 'URS', ?)", (P, json.dumps(doc)))
    r = mc.citas_de_pasos(m.db, P, "PR2", ["P1"])
    assert r["por_paso"] == {"P1": ["URS-001"]} and r["items"] == 1
    assert mc.citas_de_pasos(m.db, P, "PR1", ["P1"])["por_paso"] == {"P1": ["URS-002"]}
