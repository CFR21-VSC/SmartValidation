"""Fuentes de los redactores con varios procesos: el paquete reune todos los procesos activos con mapa cerrado. Datos inventados."""
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _procesos_helper import agregar_proceso, area, preparar  # noqa: E402
from agentes import redactor_fuentes_procesos as rfp, redactor_urs_fuentes as fu  # noqa: E402
from test_redactor_urs_fuentes import DOCS_OK, P, mundo_ok  # noqa: E402

F1 = "F:aaaa000000000001"


def mundo2(**kw):
    """URS listo con PR1 (un paso con la funcion 1) y PR2 (dos pasos, la funcion 1 compartida y la 2 propia)."""
    m = mundo_ok()           # PR1: P1 (con la funcion 1) y P2
    preparar(m)
    agregar_proceso(m, "PR2", "Control de acceso", [("P1", "Dar de alta un usuario", [F1], False), ("P2", "Revisar permisos", [], False)],
                    funciones=[F1], **kw)
    return m


def reunir(m, **kw):
    return fu.reunir(m.db, P, DOCS_OK, **kw)


def test_un_proceso_paquete_identico_al_anterior():
    m = mundo_ok()
    antes = reunir(m)
    preparar(m)           # con las tablas de procesos pero un solo proceso activo: nada cambia
    assert reunir(m) == antes
    assert "procesos" not in antes["paquete"] and "calificado" not in antes["paquete"]


def test_bandera_apagada_con_dos_procesos_paquete_identico(monkeypatch):
    m = mundo2()
    monkeypatch.setenv("MAPEADOR_PROCESOS_HABILITADO", "no")
    r = reunir(m)
    assert r["ok"] and "procesos" not in r["paquete"]
    assert {p["id"] for p in r["paquete"]["mapa"]["pasos"]} == {"P1", "P2"}


def test_dos_procesos_ids_calificados():
    r = reunir(mundo2())
    assert r["ok"], r
    p = r["paquete"]
    assert p["calificado"] is True
    assert [x["id"] for x in p["mapa"]["pasos"]] == ["PR1.P1", "PR1.P2", "PR2.P1", "PR2.P2"]
    assert [x["proceso_codigo"] for x in p["mapa"]["pasos"]] == ["PR1", "PR1", "PR2", "PR2"]
    assert [(x["codigo"], x["nombre"]) for x in p["procesos"]] == [("PR1", "Proceso 1"), ("PR2", "Control de acceso")]
    assert p["procesos_no_incluidos"] == []


def test_los_pasos_conservan_sus_funciones_y_siguientes_calificados():
    p = reunir(mundo2())["paquete"]
    por = {x["id"]: x for x in p["mapa"]["pasos"]}
    assert por["PR2.P1"]["funciones"] == por["PR1.P1"]["funciones"] != [] and por["PR2.P2"]["funciones"] == []
    assert all(s.startswith("PR") for x in p["mapa"]["pasos"] for s in x["siguientes"])


def test_proceso_sin_mapa_cerrado_queda_en_no_incluidos_con_aviso():
    m = mundo2()
    agregar_proceso(m, "PR3", "Reclamos", [("P1", "Recibir", [], False)], mapa_estado="en_curso")
    agregar_proceso(m, "PR4", "Compras", con_mapa=False)
    r = reunir(m)
    assert r["ok"]
    assert [x["codigo"] for x in r["paquete"]["procesos"]] == ["PR1", "PR2"]
    assert r["paquete"]["procesos_no_incluidos"] == [{"codigo": "PR3", "nombre": "Reclamos", "motivo": "proceso_mapa_sin_cerrar"},
                                                     {"codigo": "PR4", "nombre": "Compras", "motivo": "proceso_sin_mapa"}]
    assert "proceso_mapa_sin_cerrar" in r["avisos"] and "proceso_sin_mapa" in r["avisos"]
    assert set(r["avisos"]) <= set(fu.AVISOS)


def test_proceso_archivado_no_cuenta_ni_aparece():
    m = mundo2()
    agregar_proceso(m, "PR3", "Viejo", [("P1", "Algo", [], False)], estado="archivado")
    p = reunir(m)["paquete"]
    assert [x["codigo"] for x in p["procesos"]] == ["PR1", "PR2"] and p["procesos_no_incluidos"] == []


def test_ningun_proceso_cerrado_falta_mapa():
    m = mundo_ok()
    m.con.execute("UPDATE mapeador_revisiones SET mapa_json = REPLACE(mapa_json, '\"cerrado\"', '\"en_curso\"')")
    preparar(m)
    agregar_proceso(m, "PR2", "Otro", [("P1", "Hacer", [], False)], mapa_estado="en_curso")
    assert reunir(m)["faltantes"] == ["mapa_sin_cerrar"]
    m2 = mundo_ok()
    preparar(m2)
    m2.con.execute("DELETE FROM mapeador_revisiones")
    agregar_proceso(m2, "PR2", "Otro", con_mapa=False)
    assert reunir(m2)["faltantes"] == ["mapa_inexistente"]


def test_alcance_filtra_y_ordena():
    m = mundo2()
    agregar_proceso(m, "PR3", "Reclamos", [("P1", "Recibir", [], False)])
    r = reunir(m, alcance={"procesos": ["PR3", "PR1"]})
    p = r["paquete"]
    assert [x["codigo"] for x in p["procesos"]] == ["PR1", "PR3"]          # orden del proyecto, no el del pedido
    assert p["calificado"] is True and [x["id"] for x in p["mapa"]["pasos"]][0] == "PR1.P1"
    assert p["procesos_no_incluidos"] == [{"codigo": "PR2", "nombre": "Control de acceso", "motivo": "proceso_no_elegido"}]


def test_huella_incluye_revision_de_cada_proceso():
    m = mundo2()
    h1 = fu.huella_paquete(reunir(m)["paquete"])
    m.con.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en, proceso) "
                  "SELECT 'x2', project_id, 9, mapa_json, 'edicion', 0, 'adm', 3.0, proceso FROM mapeador_revisiones WHERE proceso = 'PR2'")
    p = reunir(m)["paquete"]
    assert fu.huella_paquete(p) != h1 and [x["rev"] for x in p["procesos"]][1] == 9 and p["mapa"]["rev"] == 9


def test_funcion_huerfana_no_entra():
    m = mundo2()
    agregar_proceso(m, "PR3", "Reclamos", [("P1", "Recibir", [], False)], funciones=["F:ffff000000000009"])
    r = reunir(m)
    por = {x["codigo"]: x for x in r["paquete"]["procesos"]}
    assert por["PR3"]["funciones"] == [] and "funcion_del_mapa_sin_item" in r["avisos"]


def test_funciones_del_proceso_son_refs_de_documento():
    por = {x["codigo"]: x for x in reunir(mundo2())["paquete"]["procesos"]}
    assert por["PR2"]["funciones"] == por["PR1"]["funciones"] and len(por["PR2"]["funciones"]) == 1


def test_sin_tablas_de_procesos_es_modo_de_un_proceso():
    m = mundo_ok()
    assert rfp.reunir_procesos(m.db, P)["calificado"] is False
