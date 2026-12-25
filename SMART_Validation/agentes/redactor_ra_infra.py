"""Redactor del RA: que riesgos tratan SOLO de infraestructura (caida del alojamiento o del servicio del proveedor, falla del equipo o del
servidor, red, respaldo y restauracion). Por decision del dueno van al IRA y no al RA, salvo que el respaldo sea la funcion del sistema.
Conservador: si el peligro mezcla infraestructura con una falla del sistema, no es «solo». Terminos en `redactor_ra_infra.json`. Funciones
puras; ninguna devuelve ni copia texto.
"""
import functools
import json
import os
import re

from . import redactor_afirmaciones as af

_RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_ra_infra.json")
MOTIVO_AL_IRA = "Requisito de infraestructura: se evalúa en el IRA del sistema."


@functools.lru_cache(maxsize=1)
def cargar() -> dict:
    with open(_RUTA, encoding="utf-8") as f:
        return {k: re.compile("|".join(v)) for k, v in json.load(f).items()}


def _respaldo_es_la_funcion(paquete: dict) -> bool:
    """El sistema se llama como de respaldos, o la mitad o mas de sus requisitos son de respaldo."""
    propio = cargar()["respaldo_propio"]
    if propio.search(af.norm((paquete.get("sistema") or {}).get("nombre") or "")):
        return True
    requisitos = (paquete.get("urs") or {}).get("requisitos") or []
    return bool(requisitos) and sum(1 for r in requisitos if propio.search(af.norm(r.get("texto") or ""))) * 2 >= len(requisitos)


def _cae_el_sistema(t: str, paquete: dict) -> bool:
    """El peligro empieza diciendo que el sistema entero (o su nombre) no esta disponible: es la disponibilidad del servidor."""
    nombre = af.norm((paquete.get("sistema") or {}).get("nombre") or "")
    sujetos = ["sistema", "aplicacion", "plataforma"] + ([re.escape(nombre)] if len(nombre) >= 3 else [])
    return bool(re.match(r"(?:(?:el|la) )?(?:" + "|".join(sujetos) + r") (?:" + cargar()["caida_del_sistema"].pattern + ")", t))


def solo_infraestructura(peligro: str, paquete: dict) -> bool:
    reglas, t = cargar(), af.norm(peligro)
    if reglas["funcional"].search(t):
        return False
    if reglas["infraestructura"].search(t) or _cae_el_sistema(t, paquete):
        return True
    return bool(reglas["respaldo"].search(t)) and not _respaldo_es_la_funcion(paquete)
