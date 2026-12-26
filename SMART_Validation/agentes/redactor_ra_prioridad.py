"""Redactor del RA: la clase de riesgo y la prioridad GAMP 5, por codigo. Los cortes y las dos matrices estan en
`redactor_ra_prioridad.json`. Funciones puras: con un valor ilegible o fuera de escala devuelven None.
"""
import functools
import json
import os

_RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_ra_prioridad.json")


@functools.lru_cache(maxsize=1)
def cargar() -> dict:
    with open(_RUTA, encoding="utf-8") as f:
        return json.load(f)


def _nivel(escala: str, valor):
    if not isinstance(valor, int) or isinstance(valor, bool):
        return None
    return cargar()[escala].get(str(valor))


def clase(S, P):
    """1, 2 o 3 (1 = la mas grave) desde la severidad y la probabilidad."""
    s, p = _nivel("severidad", S), _nivel("probabilidad", P)
    return None if s is None or p is None else cargar()["clase"][s][p]


def prioridad(S, P, D):
    """"alta" | "media" | "baja" desde la clase de riesgo y la detectabilidad."""
    c, d = clase(S, P), _nivel("detectabilidad", D)
    return None if c is None or d is None else cargar()["prioridad"][str(c)][d]
