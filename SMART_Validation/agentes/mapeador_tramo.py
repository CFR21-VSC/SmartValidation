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


def _claves(tramo) -> list:
    """Una eleccion por origen y etiqueta (un paso que entra al tramo por dos conexiones es una sola entrada a enganchar)."""
    vistos, out = set(), []
    for e in tramo["entradas"]:
        k = (e["desde"], e["etiqueta"])
        if k not in vistos:
            vistos.add(k)
            out.append(k)
    return out


def proponer(mapa, tramo) -> dict:
    """Destinos posibles para reenganchar lo que entraba al tramo: los destinos distintos de sus salidas. Con uno solo se
    propone para todas las entradas; con varios la persona elige por entrada; sin salidas la unica opcion es «sin destino»."""
    candidatos = sorted({s["hacia"] for s in tramo["salidas"]}, key=lambda i: mm._num_id(i))
    unico = len(candidatos) == 1
    if unico or not candidatos:
        destino = candidatos[0] if unico else None
        propuestos = [{"desde": d, "etiqueta": et, "hacia": destino} for d, et in _claves(tramo)]
    else:
        propuestos = []
    return {"candidatos": candidatos, "unico": unico, "propuestos": propuestos}


def _candidatos_inicio(mapa, tramo) -> list:
    return [p["id"] for p in mapa["pasos"] if p["id"] not in tramo["pasos"]]


def _candidatos_fin(mapa, tramo) -> list:
    con_salida = {d for d, h, _ in mm.aristas(mapa) if h not in tramo["pasos"]}      # lo que iba al tramo se va con el
    return [p["id"] for p in mapa["pasos"] if p["id"] not in tramo["pasos"] and not p["decision"] and p["id"] not in con_salida]


def _requiere(mapa, tramo) -> dict:
    todo = len(tramo["pasos"]) == len(mapa["pasos"])
    return {"inicio": tramo["contiene_inicio"] and not todo, "fin": tramo["contiene_ultimo_fin"] and not todo,
            "candidatos_inicio": _candidatos_inicio(mapa, tramo), "candidatos_fin": _candidatos_fin(mapa, tramo)}


def _limpiar_referencias(nuevo, retirados) -> None:
    """La pregunta abierta y las sugerencias que apuntan a un paso retirado dejan de tener sentido y se quitan."""
    ab = nuevo.get("pregunta_abierta")
    if isinstance(ab, dict) and ab.get("sobre_paso") in retirados:
        nuevo["pregunta_abierta"] = None

    def apunta(sug) -> bool:
        if sug.get("paso") in retirados:
            return True
        op = sug.get("op") or {}
        if any(isinstance(op.get(k), str) and op[k] in retirados for k in ("paso", "paso_b", "despues_de", "hasta")):
            return True
        return any(isinstance(x, dict) and x.get("destino") in retirados for x in (op.get("salidas") or []))
    if isinstance(nuevo.get("sugerencias"), list):
        nuevo["sugerencias"] = [s for s in nuevo["sugerencias"] if not apunta(s)]


def _aplicar(mapa, tramo, enganches, nuevo_inicio, nuevo_fin, rev_base, estricto):
    """Nucleo comun de `quitar` (estricto) y `vista_previa` (tolerante: lo que falta se completa «sin destino»)."""
    prop = proponer(mapa, tramo)
    candidatos = set(prop["candidatos"])
    claves = _claves(tramo)
    elegidos = {}
    for e in enganches or []:
        k = (e.get("desde"), e.get("etiqueta"))
        if k not in claves or k in elegidos:
            raise ErrorTramo("enganche_invalido")
        hacia = e.get("hacia")
        if hacia is not None and hacia not in candidatos:
            raise ErrorTramo("enganche_invalido")
        elegidos[k] = hacia
    faltan = [k for k in claves if k not in elegidos]
    if faltan and estricto:
        raise ErrorTramo("enganche_faltante")
    for k in faltan:
        elegidos[k] = None
    retirados = set(tramo["pasos"])
    req = _requiere(mapa, tramo)
    if req["inicio"] and estricto and nuevo_inicio not in req["candidatos_inicio"]:
        raise ErrorTramo("inicio_requerido")
    if req["fin"] and estricto and (nuevo_fin not in req["candidatos_fin"]
                                    or any(k[0] == nuevo_fin and v is not None for k, v in elegidos.items())):
        raise ErrorTramo("fin_requerido")           # el nuevo final no puede quedar con una conexion de salida
    nuevo = copy.deepcopy(mapa)
    for pid in tramo["pasos"]:
        mm.retirar(nuevo, mm.buscar(nuevo, pid), motivo="quitado", rev_base=rev_base)
    tocados, reabrir, omitidos = set(), set(), 0
    # entradas: lo que llegaba al tramo se reengancha (o queda sin destino) segun la eleccion explicita
    for (x, et), hacia in elegidos.items():
        px = mm.buscar(nuevo, x)
        if et is None:
            nuevo["conexiones"] = [c for c in nuevo["conexiones"] if not (c["desde"] == x and c["hasta"] in retirados)]
            if hacia is None:
                reabrir.add(x)
                continue
            ya = any(c["desde"] == x and c["hasta"] == hacia for c in nuevo["conexiones"])
            lleno = sum(c["desde"] == x for c in nuevo["conexiones"]) >= mm.MAX_SALIDAS_SIMPLES
            if x == hacia or ya or lleno or px["decision"] or px["fin"]:
                omitidos += 1
                continue
            nuevo["conexiones"].append({"desde": x, "hasta": hacia, "o": mm.origen("persona", None, "edición directa")})
        else:
            for s in (px["decision"] or {}).get("salidas", []):
                if s["etiqueta"] == et and s["destino"] in retirados:
                    if hacia is None or hacia == x:
                        s["destino"] = None
                        reabrir.add(x)
                        omitidos += 1 if hacia == x else 0
                    else:
                        s["destino"] = hacia
        tocados.add(x)
    nuevo["pasos"] = [p for p in nuevo["pasos"] if p["id"] not in retirados]
    nuevo["conexiones"] = [c for c in nuevo["conexiones"] if c["desde"] not in retirados and c["hasta"] not in retirados]
    for p in nuevo["pasos"]:
        for s in (p["decision"] or {}).get("salidas", []):
            if s["destino"] in retirados:
                s["destino"] = None
                reabrir.add(p["id"])
    if not nuevo["pasos"]:
        nuevo["inicio"] = None
    elif nuevo.get("inicio") in retirados:
        nuevo["inicio"] = nuevo_inicio if nuevo_inicio in req["candidatos_inicio"] else None
        if nuevo["inicio"]:
            reabrir.add(nuevo["inicio"])
    if nuevo["pasos"] and req["fin"] and nuevo_fin in req["candidatos_fin"] and not any(
            k[0] == nuevo_fin and v is not None for k, v in elegidos.items()):
        mm.buscar(nuevo, nuevo_fin)["fin"] = True
        reabrir.add(nuevo_fin)
    mm._reabrir(nuevo, reabrir)
    nuevo["sig_id"] = max(int(mapa["sig_id"]), mm.sig_id_seguro(nuevo))
    _limpiar_referencias(nuevo, retirados)
    if set(mm.incoherencias(nuevo)) - set(mm.incoherencias(mapa)):
        raise ErrorTramo("mapa_incoherente")
    antes_ids = {h["id"] for h in mm.huecos(mapa)}
    huecos = mm.huecos(nuevo)
    reabiertos = sorted((i for i in reabrir if (mm.buscar(mapa, i) or {}).get("estado") == "confirmado"
                         and (mm.buscar(nuevo, i) or {}).get("estado") != "confirmado"), key=mm._num_id)
    info = {"retirados": list(tramo["pasos"]), "omitidos": omitidos, "reabiertos": reabiertos,
            "huecos_nuevos": [h["id"] for h in huecos if h["id"] not in antes_ids], "sin_enganche": sum(1 for v in elegidos.values() if v is None),
            "completa": not faltan}
    return nuevo, info, huecos


def quitar(mapa, tramo, *, enganches, nuevo_inicio=None, nuevo_fin=None, rev_base: int, usuario: str, ahora: float):
    """Devuelve (mapa_nuevo, info). Exige una decision explicita por cada entrada; nada se engancha por omision."""
    nuevo, info, _ = _aplicar(mapa, tramo, enganches, nuevo_inicio, nuevo_fin, rev_base, True)
    return nuevo, info


def vista_previa(mapa, tramo, *, enganches=None, nuevo_inicio=None, nuevo_fin=None) -> dict:
    """Como quedaria el mapa, sin escribir nada. Lo que la persona todavia no eligio se muestra «sin destino»."""
    nuevo, info, huecos = _aplicar(mapa, tramo, enganches, nuevo_inicio, nuevo_fin, 0, False)
    hs = mm.huecos(mapa)
    return {"antes": {"pasos": len(mapa["pasos"]), "huecos": sum(1 for h in hs if h["bloqueante"])},
            "despues": {"pasos": len(nuevo["pasos"]), "huecos": huecos, "nuevos": info["huecos_nuevos"], "completa": info["completa"]},
            "requiere": _requiere(mapa, tramo), "enganches": proponer(mapa, tramo)}
