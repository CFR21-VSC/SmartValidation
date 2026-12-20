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
