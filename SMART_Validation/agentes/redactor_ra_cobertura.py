"""Redactor del RA: pisos de cobertura detectados por codigo sobre los requisitos (terminos en `redactor_ra_cobertura.json`). Un requisito
que pide un registro de auditoria de los cambios no se excluye ni se trata como infraestructura, y un URS que no pide ninguno se informa al
guardar. Un requisito CRITICO que manda impedir o limitar algo necesita un riesgo de que esa restriccion no actue. Modulo hoja y funciones puras; ninguna devuelve ni copia texto.
"""
import functools
import json
import os
import re

from . import redactor_afirmaciones as af, redactor_ra_tandas as tr

_RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_ra_cobertura.json")


@functools.lru_cache(maxsize=1)
def cargar() -> dict:
    with open(_RUTA, encoding="utf-8") as f:
        return {k: re.compile("|".join(v)) for k, v in json.load(f).items() if not k.startswith("_")}


def pide_auditoria(texto) -> bool:
    return bool(cargar()["auditoria"].search(af.norm(str(texto or ""))))


def pide_bloqueo(requisito: dict) -> bool:
    """Criticidad CRITICO (no ALTO) y un texto que manda bloquear, impedir, rechazar, no permitir o limitar."""
    r = requisito or {}
    return r.get("criticidad") == "CRITICO" and bool(cargar()["bloqueo_requisito"].search(af.norm(str(r.get("texto") or ""))))


def trata_el_bloqueo(peligro, requisito_texto) -> bool:
    """El peligro dice que la restriccion no actua y habla del mismo objeto que el requisito. Sin objeto reconocible, basta lo primero."""
    reglas = cargar()
    t = af.norm(str(peligro or ""))
    if not reglas["falla_de_bloqueo"].search(reglas["no_es_falla"].sub(" ", t)):
        return False
    comunes = tr.raices(reglas["comunes"].pattern.replace("|", " "))
    objeto = tr.raices(requisito_texto) - comunes
    return not objeto or bool(objeto & tr.raices(t))


def bloqueos_sin_riesgo(riesgos: list, paquete: dict, excluidos=()) -> list:
    """[URS-id] de los requisitos que piden un bloqueo y que ningun riesgo trata como bloqueo que no actua. `riesgos`: [(urs, [versiones del
    peligro])] de los riesgos vivos. Un requisito sin ningun riesgo solo cuenta si esta en `excluidos` (sin nada ya lo dice otro control)."""
    out = []
    for r in (paquete.get("urs") or {}).get("requisitos") or []:
        if not pide_bloqueo(r):
            continue
        propios = [p for urs, peligros in riesgos if r["id"] in urs for p in peligros]
        if not propios and r["id"] not in excluidos:
            continue
        if not any(trata_el_bloqueo(p, r.get("texto")) for p in propios):
            out.append(r["id"])
    return out
