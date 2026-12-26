"""Redactor del RA: prioridad GAMP 5 por codigo (clase = severidad x probabilidad; prioridad = clase x detectabilidad)."""
import os
import sys

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_ra_documento as trd  # noqa: E402
from agentes import redactor_perfil_ra as pra, redactor_ra_calculo as ca, redactor_ra_modelo as mod, redactor_ra_prioridad as pr  # noqa: E402

# severidad alta/media/baja = 5/3/1; probabilidad alta/media/baja = 3/2/1
CLASES = [(5, 3, 1), (5, 2, 1), (5, 1, 2), (3, 3, 1), (3, 2, 2), (3, 1, 3), (1, 3, 2), (1, 2, 3), (1, 1, 3)]


@pytest.mark.parametrize("S,P,esperada", CLASES)
def test_clase_de_riesgo(S, P, esperada):
    assert pr.clase(S, P) == esperada


def test_cortes_de_severidad():
    assert [pr.clase(s, 2) for s in (1, 2, 3, 4, 5)] == [3, 3, 2, 1, 1]


@pytest.mark.parametrize("S,P,esperadas", [(5, 3, ("media", "alta", "alta")), (3, 2, ("baja", "media", "alta")), (1, 1, ("baja", "baja", "media"))])
def test_prioridad_por_clase_y_deteccion(S, P, esperadas):
    assert tuple(pr.prioridad(S, P, D) for D in (1, 2, 3)) == esperadas


@pytest.mark.parametrize("S,P,D", [(None, 2, 2), (4, 0, 2), (4, 2, 4), (6, 2, 2), (True, 2, 2), ("4", 2, 2)])
def test_un_valor_ilegible_no_tiene_prioridad(S, P, D):
    assert pr.prioridad(S, P, D) is None


def test_el_calculo_la_fila_y_el_documento_llevan_inicial_y_residual():
    it = trd.riesgo("f1", S=5, P=3, D=3, Pres=1, Dres=1)
    c = ca.calcular(it, trd._p())
    assert (c["prioridad"], c["prioridad_residual"]) == ("alta", "baja" if (c["Pres"], c["Dres"]) == (1, 1) else pr.prioridad(5, c["Pres"], c["Dres"]))
    fila = pra.fila_publica({**it, "doc_id": None}, trd._p())
    assert fila["calculado"]["prioridad"] == "alta" and fila["calculado"]["prioridad_residual"] == c["prioridad_residual"]
    doc = trd.filas_fmea(trd.armar([it], trd._p())["documento"])
    f = next(x for x in doc if x.get("id") == "RA-001")
    assert (f["prioridad"], f["prioridadResidual"]) == ("alta", c["prioridad_residual"])


def test_la_huella_de_verificacion_cubre_la_prioridad():
    assert {"redactor_ra_prioridad.py", "redactor_ra_prioridad.json"} <= set(mod._ARCHIVOS_DEL_RA)
