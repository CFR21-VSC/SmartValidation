"""Redactor del RA: pisos de severidad por tema (farmacovigilancia, monitoreo microbiologico, alarmas, capacitacion), reglas fijas en datos.

El piso se calcula del texto de los URS que el riesgo traza + el grupo + el peligro, nunca solo del peligro editable; la autoverificacion lo
recalcula con `piso_desde_textos` sobre el URS guardado. El codigo nunca sube a 5 (impacto directo en el paciente): el piso tope es 4.
Funciones puras. None significa solo «ningun piso aplica»: un fallo interno (reglas ilegibles, entrada rota) sube como excepcion, para que
la autoverificacion lo informe y no deje pasar un riesgo sin piso en silencio. Ningun texto sale de este modulo.
"""
import functools
import json
import os
import re

from . import redactor_urs_fuentes as fu

_RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_ra_pisos.json")
PISO_MAX = 4


@functools.lru_cache(maxsize=1)
def cargar() -> dict:
    with open(_RUTA, encoding="utf-8") as f:
        return json.load(f)


def _regex(termino: str):
    return re.compile(r"(?<![a-z0-9])" + re.escape(fu._norm(termino)) + r"(?:s|es)?(?![a-z0-9])")


def _grupo_ok(texto: str, grupo) -> bool:
    return any(_regex(t).search(texto) for t in grupo if isinstance(t, str) and t.strip())


def piso_desde_textos(textos) -> "dict | None":
    """{"piso", "tema"} del tema de mayor piso que aplica al conjunto de textos (en empate, el primero del archivo); None si ninguno."""
    texto = fu._norm(" ".join(t for t in (textos or []) if isinstance(t, str)))
    if not texto:
        return None
    mejor = None
    for tema, regla in (cargar().get("temas") or {}).items():
        grupos = regla.get("grupos") or []
        if grupos and all(_grupo_ok(texto, g) for g in grupos):
            piso = min(int(regla["piso"]), PISO_MAX)
            if mejor is None or piso > mejor["piso"]:
                mejor = {"piso": piso, "tema": tema}
    return mejor


def piso_de(item, paquete) -> "dict | None":
    """El piso de un riesgo: texto de los URS que traza + su grupo + su peligro vigente (`item["texto"]`) + el peligro que propuso el modelo
    (`item["texto_original"]`): editar el peligro nunca saca el piso, solo puede dispararse de mas."""
    ids = {u for u in ((item.get("campos") or {}).get("urs") or []) if isinstance(u, str)}
    urs = [r.get("texto") for r in ((paquete.get("urs") or {}).get("requisitos") or []) if r.get("id") in ids]
    return piso_desde_textos(urs + [item.get("grupo"), item.get("texto"), item.get("texto_original")])


def con_piso(S, piso) -> int:
    """S llevada al piso (nunca la baja). Con piso None devuelve S."""
    return max(S, piso["piso"]) if isinstance(piso, dict) and isinstance(S, int) else S
