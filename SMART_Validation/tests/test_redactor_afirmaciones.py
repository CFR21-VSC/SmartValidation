"""Comprobaciones deterministas de lo que afirman los redactores (modulo puro, datos inventados)."""
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import redactor_afirmaciones as af  # noqa: E402


@pytest.mark.parametrize("texto", [
    "El sistema es viable de validar con un enfoque proporcional al riesgo.",
    "Se concluye que las funciones críticas están descriptas y son verificables.",
    "La viabilidad depende de definir el respaldo.", "Se recomienda validar el sistema.", "El sistema resulta apto para su uso previsto.",
    "Es posible validar el sistema con el proveedor.", "Conviene priorizar el control de acceso."])
def test_juicios_de_viabilidad_aptitud_o_recomendacion_se_detectan(texto):
    assert af.tiene_juicio(texto)


@pytest.mark.parametrize("texto", [
    "El sistema registra cada muestra recibida y conserva el respaldo semanal.",
    "Las funciones críticas se describen con su impacto y su control.", "El manual describe tres roles y un respaldo manual los viernes."])
def test_un_resumen_de_lo_relevado_no_es_un_juicio(texto):
    assert not af.tiene_juicio(texto)
