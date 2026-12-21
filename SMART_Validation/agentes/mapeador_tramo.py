"""Quitar un tramo del mapa de un proceso (Mapi, E1b): calculo, enganches, aplicacion y vista previa.

Todo es funcion pura sobre diccionarios JSON: sin base, sin red y sin modelo. Un tramo son los pasos que estan en algun
camino de `desde` a `hasta`. Los errores son codigos cerrados (ErrorTramo.razon), nunca texto del mapa."""
import copy

from . import mapeador_modelo as mm

MAX_TRAMO = 30


class ErrorTramo(Exception):
    def __init__(self, razon):
        super().__init__(razon)
        self.razon = razon


def _alcanza(adj, origen) -> set:
    visto, pila = set(), [origen]
    while pila:
        x = pila.pop()
        if x not in visto:
            visto.add(x)
            pila += adj.get(x, [])
    return visto


def calcular(mapa, desde, hasta, incluye_extremos=True) -> dict:
    ids = {p["id"] for p in mapa["pasos"]}
    if desde not in ids or hasta not in ids:
        raise ErrorTramo("paso_inexistente")
    ar = mm.aristas(mapa)
    sig, ant = {}, {}
    for d, h, _ in ar:
        sig.setdefault(d, []).append(h)
        ant.setdefault(h, []).append(d)
    if desde == hasta:
        en_camino = {desde}
    else:
        adelante = _alcanza(sig, desde)
        if hasta not in adelante:
            raise ErrorTramo("sin_camino")
        en_camino = adelante & _alcanza(ant, hasta)
    conjunto = en_camino if incluye_extremos else en_camino - {desde, hasta}
    if not conjunto:
        raise ErrorTramo("tramo_vacio")
    if len(conjunto) > MAX_TRAMO:
        raise ErrorTramo("tramo_demasiado_grande")
    pasos = [p["id"] for p in mapa["pasos"] if p["id"] in conjunto]
    entradas, salidas, vistos = [], [], set()
    for d, h, et in ar:
        if (d, h, et) in vistos:
            continue
        vistos.add((d, h, et))
        if d not in conjunto and h in conjunto:
            entradas.append({"desde": d, "hacia": h, "etiqueta": et})
        elif d in conjunto and h not in conjunto:
            salidas.append({"desde": d, "hacia": h, "etiqueta": et})
    finales = {p["id"] for p in mapa["pasos"] if p.get("fin")}
    return {"pasos": pasos, "entradas": entradas, "salidas": salidas,
            "contiene_inicio": mapa.get("inicio") in conjunto, "contiene_fin": bool(finales & conjunto),
            "contiene_ultimo_fin": bool(finales) and finales <= conjunto,
            "extremos": {"desde": desde, "hasta": hasta, "incluidos": bool(incluye_extremos)}}
