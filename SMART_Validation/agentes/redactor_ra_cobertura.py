"""Redactor del RA: pisos de cobertura detectados por codigo sobre los requisitos (terminos en `redactor_ra_cobertura.json`). Un requisito
que pide un registro de auditoria de los cambios no se excluye ni se trata como infraestructura, y un URS que no pide ninguno se informa al
guardar. Modulo hoja y funciones puras; ninguna devuelve ni copia texto.
"""
import functools
import json
import os
import re

from . import redactor_afirmaciones as af

_RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_ra_cobertura.json")


@functools.lru_cache(maxsize=1)
def cargar() -> dict:
    with open(_RUTA, encoding="utf-8") as f:
        return {k: re.compile("|".join(v)) for k, v in json.load(f).items() if not k.startswith("_")}


def pide_auditoria(texto) -> bool:
    return bool(cargar()["auditoria"].search(af.norm(str(texto or ""))))
