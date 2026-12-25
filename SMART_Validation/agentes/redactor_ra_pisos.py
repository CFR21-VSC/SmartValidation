"""Redactor del RA: pisos de severidad por tema (farmacovigilancia, monitoreo microbiologico, alarmas, capacitacion, trazabilidad de un
registro critico), reglas fijas en datos.

El piso se calcula del texto de los URS que el riesgo traza + el grupo + el peligro, nunca solo del peligro editable; la autoverificacion lo
recalcula con `piso_desde_textos` sobre el URS guardado. El piso de un tema rige para su falla principal: si el peligro trata solo de una funcion accesoria (acuse, historial, listado...), no
aplica; en la duda se mantiene. El sistema al que pertenece el riesgo no pone piso. El codigo nunca sube a 5 (impacto directo en el paciente): el piso tope es 4.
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
    """La palabra o frase completa, con s/es opcional al final; «inhib*» vale cualquier terminacion."""
    fin = r"[a-z0-9]*" if termino.endswith("*") else r"(?:s|es)?(?![a-z0-9])"
    return re.compile(r"(?<![a-z0-9])" + re.escape(fu._norm(termino.rstrip("*"))) + fin)


def _grupo_ok(texto: str, grupo) -> bool:
    return any(_regex(t).search(texto) for t in grupo if isinstance(t, str) and t.strip())


def _solo_accesoria(peligro: str, comunes: list, regla: dict) -> bool:
    return (_grupo_ok(peligro, comunes + (regla.get("accesorias") or []) + (regla.get("accesorias_de_peligro") or []))
            and not _grupo_ok(peligro, regla.get("falla_principal") or []))


def _salvado(textos: list, salvo: dict) -> bool:
    """Lo que el tema declara como «no es esto»: todos los textos tienen cada grupo de `grupos` y ningun termino de `salvo_si`."""
    return bool(salvo) and all(all(_grupo_ok(t, g) for g in salvo["grupos"]) and not _grupo_ok(t, salvo["salvo_si"]) for t in textos)


def piso_desde_textos(textos, peligros=()) -> "dict | None":
    """{"piso", "tema"} del tema de mayor piso que aplica al conjunto de textos (en empate, el primero del archivo); None si ninguno.
    `peligros` son las versiones del texto del riesgo: un tema se anula solo si todas tratan de una funcion accesoria y no de su falla
    principal (sin peligros, p. ej. una exclusion, no se anula)."""
    texto = fu._norm(" ".join(t for t in (textos or []) if isinstance(t, str)))
    if not texto:
        return None
    riesgos = [fu._norm(t) for t in peligros if isinstance(t, str) and t.strip()]
    reglas = cargar()
    comunes = reglas.get("accesorias") or []
    mejor = None
    for tema, regla in (reglas.get("temas") or {}).items():
        visto = texto
        for frase in regla.get("ignorar") or []:
            visto = _regex(frase).sub(" ", visto)
        grupos = regla.get("grupos") or []
        if not grupos or not all(_grupo_ok(visto, g) for g in grupos):
            continue
        if riesgos and all(_solo_accesoria(r, comunes, regla) for r in riesgos):
            continue
        if regla.get("exige_falla_principal") and riesgos and not any(_grupo_ok(r, regla["falla_principal"]) for r in riesgos):
            continue
        if _salvado(riesgos or [texto], regla.get("salvo")):
            continue
        piso = min(int(regla["piso"]), PISO_MAX)
        if mejor is None or piso > mejor["piso"]:
            mejor = {"piso": piso, "tema": tema}
    return mejor


def piso_de_requisito(texto, grupo=None) -> "dict | None":
    """El piso que pide no cerrar un requisito con una exclusion. Un requisito accesorio del tema (nombra una funcion accesoria y ninguna
    principal) no lo pide; solo en los temas que declaran `funcion_principal`: en los demas se mantiene."""
    piso = piso_desde_textos([texto, grupo])
    if not piso:
        return None
    reglas = cargar()
    regla = reglas["temas"][piso["tema"]]
    if not regla.get("funcion_principal"):
        return piso
    visto = fu._norm(texto or "")
    accesorias = (reglas.get("accesorias") or []) + (regla.get("accesorias") or []) + (regla.get("accesorias_de_requisito") or [])
    principal = (regla.get("falla_principal") or []) + regla["funcion_principal"]
    return None if _grupo_ok(visto, accesorias) and not _grupo_ok(visto, principal) else piso


def piso_de(item, paquete) -> "dict | None":
    """El piso de un riesgo: texto de los URS que traza + su grupo + su peligro vigente (`item["texto"]`) + el peligro que propuso el modelo
    (`item["texto_original"]`): editar el peligro nunca saca el piso, solo puede dispararse de mas."""
    ids = {u for u in ((item.get("campos") or {}).get("urs") or []) if isinstance(u, str)}
    urs = [r.get("texto") for r in ((paquete.get("urs") or {}).get("requisitos") or []) if r.get("id") in ids]
    peligros = [item.get("texto"), item.get("texto_original")]
    return piso_desde_textos(urs + [item.get("grupo")] + peligros, peligros)


def con_piso(S, piso) -> int:
    """S llevada al piso (nunca la baja). Con piso None devuelve S."""
    return max(S, piso["piso"]) if isinstance(piso, dict) and isinstance(S, int) else S
