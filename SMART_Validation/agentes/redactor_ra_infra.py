"""Redactor del RA: que riesgos tratan SOLO de infraestructura (caida del alojamiento o del servicio del proveedor, falla del equipo o del
servidor, red, respaldo y restauracion). Por decision del dueno van al IRA y no al RA, salvo que el respaldo sea la funcion del sistema.
Conservador: si el peligro mezcla infraestructura con una falla del sistema, no es «solo». Terminos en `redactor_ra_infra.json`. Funciones
puras; ninguna devuelve ni copia texto.
"""
import functools
import json
import os
import re

from . import redactor_afirmaciones as af, redactor_frs_urs as fu_urs, redactor_ra_cobertura as cob

_RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_ra_infra.json")
MOTIVO_AL_IRA = "Requisito de infraestructura: se evalúa en el IRA del sistema."
MOTIVO_SOLO_DELIMITA = "El requisito delimita el alcance o el entorno del sistema y no pide una función."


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


# el riesgo se escribe como posibilidad («puede no estar», «dejan de», «que no este»): los terminos estan en presente singular
_INFINITIVOS = {"estar": "esta", "quedar": "queda", "quedarse": "queda", "caer": "cae", "caerse": "se cae", "fallar": "falla",
                "dejar": "deja", "interrumpirse": "se interrumpe", "cortarse": "se corta", "romperse": "se rompe",
                "apagarse": "se apaga", "perder": "pierde", "perderse": "se pierde", "funcionar": "funciona", "responder": "responde"}
_FORMAS = {"estan": "esta", "este": "esta", "esten": "esta", "quedan": "queda", "caen": "cae", "fallan": "falla", "falle": "falla",
           "dejan": "deja", "deje": "deja", "dejen": "deja", "pierden": "pierde", "apagan": "apaga", "apague": "apaga",
           "rompen": "rompe", "disponibles": "disponible"}
_PERIFRASIS = re.compile(r"\b(?:puede|pueden|podria|podrian)(?: llegar a)? (no )?(" + "|".join(_INFINITIVOS) + r")\b")
_FORMA = re.compile(r"\b(?:" + "|".join(_FORMAS) + r")\b")


def _en_presente(t: str) -> str:
    """Solo para comparar: nunca se muestra ni se guarda. «este» delante de un sustantivo tambien cambia, sin efecto en los terminos."""
    t = _PERIFRASIS.sub(lambda m: (m.group(1) or "") + _INFINITIVOS[m.group(2)], t)
    return _FORMA.sub(lambda m: _FORMAS[m.group(0)], t)


def _cae_el_sistema(t: str, paquete: dict) -> bool:
    """El peligro empieza diciendo que el sistema entero (o su nombre) no esta disponible: es la disponibilidad del servidor."""
    nombre = af.norm((paquete.get("sistema") or {}).get("nombre") or "")
    sujetos = ["sistema", "aplicacion", "plataforma"] + ([re.escape(nombre)] if len(nombre) >= 3 else [])
    return bool(re.match(r"(?:que )?(?:(?:el|la) )?(?:" + "|".join(sujetos) + r") (?:" + cargar()["caida_del_sistema"].pattern + ")", t))


def delimita_alcance(requisito: dict) -> bool:
    """El requisito solo delimita el alcance o describe el entorno (no pide una funcion). Primero manda el grupo del URS; dentro de el, el
    texto: en «Alcance», un limite declarado, o un tramo sin una funcion concreta antes de lo que deja afuera. En la duda, False."""
    if cob.pide_auditoria(requisito.get("texto")):
        return False
    reglas, t = cargar(), af.norm(requisito.get("texto") or "")
    grupo = af.norm(requisito.get("grupo") or "").strip()
    if reglas["grupo_entorno"].search(grupo):
        return bool(reglas["alojamiento"].search(t)) and not reglas["funcion_concreta"].search(t)
    if not reglas["grupo_alcance"].search(grupo):
        return False
    if reglas["limite_declarado"].search(t):
        return True
    afirmado = reglas["exclusion_del_tramo"].split(t)[0]
    return bool(reglas["limite_de_tramo"].search(t)) and not reglas["funcion_concreta"].search(afirmado)


def cuelga_solo_de_delimitacion(urs, paquete: dict) -> bool:
    """Todos los requisitos que traza el riesgo solo delimitan el alcance o describen el entorno. En la duda, False."""
    por_id = fu_urs.por_id(paquete["urs"])
    return bool(urs) and all(u in por_id and delimita_alcance(por_id[u]) for u in urs)


def sin_funcion(riesgo: dict, paquete: dict):
    """"entorno" | "alcance" si el riesgo se apoya solo en requisitos que no piden una funcion y nada mas lo sostiene; None si se queda.
    Lo sostienen una brecha, una contradiccion, una funcion critica o un paso del mapa (puede ser un paso manual cuyo dato decide algo).
    Sobre un limite de alcance tambien cualquier documento o la ficha que lo describa; sobre el alojamiento no: esa fuente habla de otra
    funcion, que tiene su propio requisito."""
    if riesgo.get("gap") or riesgo.get("contradiccion") or riesgo.get("fc") or not cuelga_solo_de_delimitacion(riesgo.get("urs"), paquete):
        return None
    por_id, grupo = fu_urs.por_id(paquete["urs"]), cargar()["grupo_entorno"]
    entorno = all(grupo.search(af.norm(por_id[u].get("grupo") or "").strip()) for u in riesgo["urs"])
    citas = {o.get("tipo") for o in riesgo.get("origen_peligro") or []}
    if citas & ({"gap", "mapa"} if entorno else {"gap", "mapa", "manual", "ficha"}):
        return None
    return "entorno" if entorno else "alcance"


def solo_infraestructura(peligro: str, paquete: dict) -> bool:
    reglas, escrito = cargar(), af.norm(peligro)
    t = _en_presente(escrito)
    if reglas["funcional"].search(escrito) or reglas["funcional"].search(t):       # las dos formas: en la duda se queda
        return False
    if reglas["infraestructura"].search(t) or _cae_el_sistema(t, paquete):
        return True
    return bool(reglas["respaldo"].search(t)) and not _respaldo_es_la_funcion(paquete)
