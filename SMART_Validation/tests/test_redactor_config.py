"""Interruptor por documento de los redactores (REDACTORES_HABILITADOS manda; REDACTOR_URS_HABILITADO solo sin lista y solo para URS)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import config

CASOS = [
    # (lista, urs_var, prod, tipo, esperado)
    (None, None, False, "URS", True), (None, None, True, "URS", False), (None, None, False, "FRS", True), (None, None, True, "FRS", False),
    (None, "0", False, "URS", False), (None, "0", False, "FRS", True), (None, "1", True, "URS", True), (None, "1", True, "FRS", False),
    ("URS,FRS", None, True, "URS", True), ("urs, frs", None, True, "FRS", True), ("URS,FRS", None, False, "DS", False),
    ("FRS", "1", False, "URS", False), ("NINGUNO", "1", False, "URS", False), ("ninguno", None, False, "FRS", False),
    ("URS,PEPE", None, False, "URS", False), ("PEPE", None, False, "FRS", False), ("", "1", True, "URS", True),
    ("URS", None, True, "XYZ", False),
]


@pytest.mark.parametrize("lista,urs,prod,tipo,esperado", CASOS)
def test_interruptor_matriz(monkeypatch, lista, urs, prod, tipo, esperado):
    for k, v in (("REDACTORES_HABILITADOS", lista), ("REDACTOR_URS_HABILITADO", urs)):
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    assert config.redactor_habilitado(prod, tipo) is esperado


def test_estimado_del_hlra_con_la_medicion_real_queda_cerca_del_costo_real():
    """Corrida real del HLRA: mensaje de 132283 caracteres, 63899 tokens de entrada (con el sistema), 5167 de salida, costo USD 0,182."""
    from agentes import config, lector_lecturas as ll
    e = ll.estimado_usd("redactor_hlra", "claude-sonnet-5-5", 132283)
    assert 0.16 <= e <= 0.20
    assert ll.techo_usd("redactor_hlra", "claude-sonnet-5-5", 132283) > 2 * 0.182


def test_el_estimado_de_urs_y_frs_no_cambia():
    from agentes import lector_lecturas as ll
    m = "claude-sonnet-5-5"
    assert ll.estimado_usd("redactor_urs", m, 10000) == round((int(10000 / 3.5) + 1500) * 2 / 1e6 + 6000 * 10 / 1e6, 6)
    assert ll.estimado_usd("redactor_frs", m, 10000) == round((int(10000 / 3.5) + 1500) * 2 / 1e6 + 6000 * 10 / 1e6, 6)
