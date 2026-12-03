"""Configuracion comun de las pruebas del motor de analisis.

Las funciones del motor son puras: se prueban importandolas, sin levantar el servicio.
Se ejecutan desde analytics-service/ con el Python de SMART_Validation/.venv.
"""
import glob
import json
import os
import sys

import pytest

_AQUI = os.path.dirname(os.path.abspath(__file__))
_RAIZ_SERVICIO = os.path.dirname(_AQUI)
_FIXTURES = os.path.normpath(os.path.join(_RAIZ_SERVICIO, '..', 'SMART_Validation', 'tests', 'fixtures'))

for _p in (_RAIZ_SERVICIO, _AQUI):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _cargar_fixtures() -> dict:
    docs = {}
    for ruta in sorted(glob.glob(os.path.join(_FIXTURES, '*-drp-sis-001.json'))):
        tipo = os.path.basename(ruta).split('-')[0].lower()
        with open(ruta, encoding='utf-8') as fh:
            docs[tipo] = json.load(fh)
    return docs


@pytest.fixture(scope='session')
def docs_min():
    """Documentos de ejemplo con claves en minuscula (como los manda el panel del navegador)."""
    docs = _cargar_fixtures()
    assert 'urs' in docs and 'ra' in docs, f'faltan fixtures en {_FIXTURES}'
    return docs


@pytest.fixture(scope='session')
def docs_may(docs_min):
    """Los mismos documentos con claves en MAYUSCULA (como se guardan en la base)."""
    return {k.upper(): v for k, v in docs_min.items()}
