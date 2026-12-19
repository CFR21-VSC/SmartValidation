"""Redactor de URS: particion del paquete de fuentes en tandas, con la regla «un item, una tanda». Funcion pura.

Cada item «usa» y cada paso del mapa (dentro del sistema) cae en exactamente una tanda: asi no se duplican requisitos ni
gasto. Los items «no_usa», «incorrecto» y «sin_decidir» no se mandan al modelo (los «no_usa» los usa el armado del documento
para el alcance excluido).
"""
SIN_MODULO = "Sin módulo"                      # el mismo valor que lector_depuracion.SIN_MODULO
TANDA_MAX_CAR = 20000                          # caracteres de datos por tanda; un modulo mas grande se parte en partes
GRUPO_OTRAS = "Otras funciones"
GRUPO_MAPA = "Pasos del proceso sin función documentada"
GRUPO_NF = "Requisitos no funcionales"
_SOBRECARGA_ITEM = 120


def _largo_item(i: dict) -> int:
    return (len(i.get("nombre") or "") + len(i.get("detalle") or "") + _SOBRECARGA_ITEM
            + sum(len(c.get("cita") or "") for c in i.get("citas") or []))


def _items_usa(paquete: dict) -> list:
    return [i for d in paquete["documentos"] for i in d["items"] if i.get("decision") == "usa"]


def _declarados(paquete: dict) -> set:
    return {r for d in paquete["documentos"] for refs in (d.get("declaraciones") or {}).values() for r in refs}


def refs_de_tanda(tanda: dict) -> frozenset:
    return frozenset(tanda.get("items") or [])


def _existentes(existentes, grupo, nf=False) -> list:
    out = []
    for e in existentes or []:
        es_nf = str(e.get("id", "")).startswith("URS-NF-")
        if (nf and es_nf) or (not nf and not es_nf and e.get("grupo") == grupo):
            out.append({"id": e["id"], "texto": e.get("texto")})
    return out


def particionar(paquete: dict, existentes=None) -> list:
    """Tandas {"id","clase","grupo","items","pasos","existentes"}: funcionales (una por modulo, partida si es grande), la de
    pasos del mapa sin funcion documentada y una no funcional. `existentes` ({id, grupo, texto}): URS ya guardado, solo lectura."""
    declarados = _declarados(paquete)
    modulos, orden_modulos = {}, []                # grupo -> [item]
    nf_items = []
    for i in _items_usa(paquete):
        modulo = i.get("modulo") or SIN_MODULO
        if modulo == SIN_MODULO:
            if i["ref"] in declarados:
                nf_items.append(i)
                continue
            modulo = GRUPO_OTRAS
        if modulo not in modulos:
            modulos[modulo] = []
            orden_modulos.append(modulo)
        modulos[modulo].append(i)
    if GRUPO_OTRAS in orden_modulos:               # «Otras funciones» siempre al final de las funcionales
        orden_modulos.remove(GRUPO_OTRAS)
        orden_modulos.append(GRUPO_OTRAS)

    partes, donde = [], {}                         # partes: {"grupo","items"}; donde: ref -> indice de parte
    for grupo in orden_modulos:
        actual, largo = None, 0
        for i in modulos[grupo]:
            n = _largo_item(i)
            if actual is None or (actual["items"] and largo + n > TANDA_MAX_CAR):
                actual = {"grupo": grupo, "items": [], "pasos": []}
                partes.append(actual)
                largo = 0
            actual["items"].append(i["ref"])
            donde[i["ref"]] = len(partes) - 1
            largo += n

    pasos_mapa = []
    for p in paquete["mapa"]["pasos"]:
        if p.get("fuera_sistema"):
            continue
        k = donde.get(p["funciones"][0]) if p.get("funciones") else None
        if k is None:
            pasos_mapa.append(p["id"])
        else:
            partes[k]["pasos"].append(p["id"])

    tandas = [{"clase": "funcional", **x} for x in partes]
    if pasos_mapa:
        tandas.append({"clase": "mapa", "grupo": GRUPO_MAPA, "items": [], "pasos": pasos_mapa})
    if nf_items or paquete.get("ficha") or paquete["hlra"].get("gaps"):
        tandas.append({"clase": "no_funcional", "grupo": GRUPO_NF, "items": [i["ref"] for i in nf_items], "pasos": []})
    for n, t in enumerate(tandas, 1):
        t["id"] = f"T{n:02d}"
        t["existentes"] = _existentes(existentes, t["grupo"], nf=t["clase"] == "no_funcional")
    return [{k: t[k] for k in ("id", "clase", "grupo", "items", "pasos", "existentes")} for t in tandas]


def verificar_particion(tandas: list, paquete: dict) -> None:
    """ValueError («item_repetido», «paso_repetido» o «item_perdido»); nunca copia texto de las fuentes."""
    vistos = set()
    for t in tandas:
        for r in t.get("items") or []:
            if r in vistos:
                raise ValueError("item_repetido")
            vistos.add(r)
    pasos = set()
    for t in tandas:
        for p in t.get("pasos") or []:
            if p in pasos:
                raise ValueError("paso_repetido")
            pasos.add(p)
    if any(i["ref"] not in vistos for i in _items_usa(paquete)):
        raise ValueError("item_perdido")
