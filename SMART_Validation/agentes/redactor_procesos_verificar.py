"""Autoverificacion de los documentos armados con varios procesos (HLRA, URS y FRS). Solo actua con el paquete `calificado`: sin el, todas
las funciones devuelven [] y el documento se verifica exactamente como siempre. Los hallazgos son (codigo cerrado, donde), y `donde` es una
referencia (PRn, PRn.Pm, un id): nunca texto del documento."""
import re

from . import mapeador_refs as refs

_RE_PR = re.compile(r"(?<![A-Za-z0-9])(PR[1-9][0-9]{0,2})(?![A-Za-z0-9.])", re.ASCII)
_RE_PROCESO_HLRA = re.compile(r"\bProceso\s+(PR[1-9][0-9]{0,2})\b", re.ASCII)


def _calificado(ctx) -> bool:
    return bool(ctx["paquete"].get("calificado"))


def _incluidos(ctx) -> set:
    return {p["codigo"] for p in ctx["paquete"].get("procesos") or []}


def _no_incluidos(ctx) -> set:
    return {p["codigo"] for p in ctx["paquete"].get("procesos_no_incluidos") or []}


def _pasos(ctx) -> set:
    return {p["id"] for p in (ctx["paquete"].get("mapa") or {}).get("pasos") or [] if isinstance(p, dict)}


def _cadenas_nuevas(ctx) -> list:
    """Cadenas del documento que el documento base no traia (lo de antes no es de este armado)."""
    g = ctx["g"]
    previas = set(g._cadenas(ctx["base"])) if isinstance(ctx["base"], dict) else set()
    return [t for t in g._cadenas(ctx["doc"]) if t not in previas]


def citas(ctx) -> list:
    """Comprobaciones comunes a los tres documentos. ref_mapa_ambigua: cita sin prefijo con 2+ procesos. ref_mapa_inexistente: el paso no
    existe. proceso_no_incluido_citado: cita un proceso archivado, sin mapa cerrado, no elegido o desconocido."""
    if not _calificado(ctx):
        return []
    out, pasos, no_inc, inc = [], _pasos(ctx), _no_incluidos(ctx), _incluidos(ctx)
    for t in _cadenas_nuevas(ctx):
        for pr, p in refs.RE_CITA_MAPA.findall(t):
            if not pr:
                out.append(("ref_mapa_ambigua", p))
                continue
            canon = f"{pr}.{p}"
            if pr in no_inc or (pr not in inc and pr not in no_inc):
                out.append(("proceso_no_incluido_citado", pr))
            elif canon not in pasos:
                out.append(("ref_mapa_inexistente", canon))
        for pr in _RE_PR.findall(t):
            if pr not in inc:
                out.append(("proceso_no_incluido_citado", pr))
    return sorted(set(out))


def _citados_por_item(item, ctx) -> set:
    return {refs.canonica(o.get("ref")) for o in item.get("origenes") or [] if isinstance(o, dict) and o.get("tipo") == "mapa"} - {None}


def urs(ctx) -> list:
    """V3 y V4 del URS: cada requisito de una funcion transversal cita un paso de cada proceso que la usa; un paso citado es de un proceso
    dueño de la funcion; cada proceso incluido tiene requisitos propios."""
    if not _calificado(ctx):
        return []
    out = citas(ctx)
    duenios = {}
    for p in ctx["paquete"].get("procesos") or []:
        for r in p.get("funciones") or []:
            duenios.setdefault(r, set()).add(p["codigo"])
    con_requisitos = set()
    for it in ctx["items"] or []:
        if not isinstance(it, dict) or it.get("fuera_alcance") or it.get("estado") == "fuera_alcance":
            continue
        ident = (ctx["ids"] or {}).get(it.get("req_id")) or str(it.get("req_id") or "")
        funciones = [o.get("ref") for o in it.get("origenes") or [] if isinstance(o, dict) and o.get("tipo") == "manual" and o.get("ref") in duenios]
        procesos_pasos = {refs.partes(c)[0] for c in _citados_por_item(it, ctx)}
        propios = set().union(*(duenios[f] for f in funciones)) if funciones else set()
        con_requisitos |= procesos_pasos | propios
        if len(propios) >= 2 and not propios <= procesos_pasos:
            out.append(("transversal_sin_paso_de_proceso", ident))
        if propios and procesos_pasos - propios:
            out.append(("paso_de_otro_proceso", ident))
    out += [("proceso_sin_requisitos", c) for c in sorted(_incluidos(ctx) - con_requisitos)]
    return sorted(set(out))


def frs(ctx) -> list:
    return citas(ctx) if _calificado(ctx) else []


def hlra(ctx) -> list:
    """V4 del HLRA: cada proceso incluido aparece en el documento como «Proceso PRn»."""
    if not _calificado(ctx):
        return []
    visto = {pr for t in ctx["g"]._cadenas(ctx["doc"]) for pr in _RE_PROCESO_HLRA.findall(t)}
    return sorted(set(citas(ctx)) | {("proceso_no_reflejado", c) for c in sorted(_incluidos(ctx) - visto)})
