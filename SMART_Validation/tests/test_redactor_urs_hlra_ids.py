"""Las funciones criticas del HLRA se referencian por el id guardado (FC-NN); los HLRA anteriores siguen con H1.. por posicion."""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import redactor_urs_fuentes as fu  # noqa: E402
from test_redactor_urs_fuentes import hlra_minimo  # noqa: E402

COLS = ["ID", "Función", "Impacto GxP", "Criticidad", "Verif. OQ"]


def con_id(filas):
    return {"secciones": [{"tipo": "tabla", "titulo": "FUNCIONES CRÍTICAS GxP", "columnas": COLS, "filas": filas}]}


def fila(i, nombre, crit="Crítica"):
    return [i, nombre, "Impacto", crit, "Sí"]


def refs(h):
    return [f["ref"] for f in fu.hlra_de_documento(h)["funciones"]]


def test_ids_guardados_son_el_ref_y_se_leen_las_cinco_columnas():
    h = fu.hlra_de_documento(con_id([fila("FC-01", "Control de acceso"), fila("FC-02", "Registro", "Alta")]))
    assert [f["ref"] for f in h["funciones"]] == ["FC-01", "FC-02"]
    assert [f["criticidad"] for f in h["funciones"]] == ["CRITICO", "ALTO"] and h["funciones"][1]["funcion"] == "Registro"


def test_ids_estables_si_se_reordena_o_se_borra():
    a, b, c = fila("FC-01", "Uno"), fila("FC-02", "Dos"), fila("FC-03", "Tres")
    assert refs(con_id([c, a, b])) == ["FC-03", "FC-01", "FC-02"]
    assert refs(con_id([a, c])) == ["FC-01", "FC-03"]


def test_fila_agregada_sin_choque():
    assert refs(con_id([fila("FC-01", "Uno"), fila("FC-02", "Dos"), fila("H1", "Nueva")])) == ["FC-01", "FC-02", "H1"]
    assert refs(con_id([fila("FC-01", "Uno"), fila("", "Nueva"), fila("H1", "Vieja")])) == ["FC-01", "H2", "H1"]


def test_id_mal_formado_o_repetido_recibe_uno_provisional_sin_chocar():
    r = refs(con_id([fila("FC-01", "Uno"), fila("xx", "Dos"), fila("FC-01", "Tres"), fila("H2", "Cuatro")]))
    assert r[3] == "H2" and r[0] != r[2] and len(set(r)) == 4 and all(x.startswith("H") for x in (r[1],))
    assert refs(con_id([fila("FC-07", "A"), fila("FC-07", "B")])) == ["H1", "H2"]


def test_hlra_anterior_sin_columna_id_queda_igual():
    h = hlra_minimo()
    assert refs(h) == ["H1", "H2", "H3"]
    esperado = {"funciones": [{"ref": "H1", "funcion": "Control de acceso", "criticidad": "CRITICO"},
                              {"ref": "H2", "funcion": "Registro de muestras", "criticidad": "ALTO"},
                              {"ref": "H3", "funcion": "Reportes", "criticidad": None}],
                "gaps": fu.hlra_de_documento(h)["gaps"]}
    assert json.dumps(fu.hlra_de_documento(h), sort_keys=True) == json.dumps(esperado, sort_keys=True)


def test_docs_aplicables():
    h = {"secciones": [{"tipo": "tabla-docs-aplicables", "filas": [
        {"documento": "PPQ - Protocolo de Calificación", "estado": "No aplica", "aplicacion": "No se requiere"},
        {"documento": "IOQ Instalación", "estado": "Requerido", "aplicacion": "Se ejecuta"}, "x"]}]}
    assert fu.docs_aplicables_de_hlra(h) == {"PPQ": {"estado": "No aplica", "aplicacion": "No se requiere"},
                                            "IOQ": {"estado": "Requerido", "aplicacion": "Se ejecuta"}}
    assert fu.docs_aplicables_de_hlra(hlra_minimo()) is None and fu.docs_aplicables_de_hlra({}) is None

