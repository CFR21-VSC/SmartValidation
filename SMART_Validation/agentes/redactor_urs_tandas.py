"""Redactor de URS: particion del paquete de fuentes en tandas, con la regla «un item, una tanda». Funcion pura.

Cada item «usa» y cada paso del mapa (dentro del sistema) cae en exactamente una tanda: asi no se duplican requisitos ni
gasto. Los items «no_usa», «incorrecto» y «sin_decidir» no se mandan al modelo (los «no_usa» los usa el armado del documento
para el alcance excluido).
"""
SIN_MODULO = "Sin módulo"                      # el mismo valor que lector_depuracion.SIN_MODULO
TANDA_MAX_CAR = 20000                          # caracteres de datos por tanda; un modulo mas grande se parte en partes
GRUPO_OTRAS = "Otras funciones"
GRUPO_MAPA = "Pasos del proceso"
GRUPO_NF = "Requisitos no funcionales"
GRUPO_TRANSVERSALES = "Funciones transversales"
_SOBRECARGA_ITEM = 120


def _largo_item(i: dict) -> int:
    return (len(i.get("nombre") or "") + len(i.get("detalle") or "") + _SOBRECARGA_ITEM
            + sum(len(c.get("cita") or "") for c in i.get("citas") or []))


def _largo_paso(p: dict) -> int:
    return _SOBRECARGA_ITEM + sum(len(str(p.get(k) or "")) for k in ("proceso", "quien", "donde", "dato")) + len(
        str((p.get("decision") or {}).get("pregunta") or ""))


def _partir(elementos: list, largo) -> list:
    """Parte una lista en trozos de a lo sumo TANDA_MAX_CAR caracteres (al menos un elemento por trozo), sin cambiar el orden."""
    trozos, actual, suma = [], [], 0
    for e in elementos:
        n = largo(e)
        if actual and suma + n > TANDA_MAX_CAR:
            trozos.append(actual)
            actual, suma = [], 0
        actual.append(e)
        suma += n
    if actual:
        trozos.append(actual)
    return trozos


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


def _etiqueta(proceso: dict) -> str:
    return f"{proceso['area']} — {proceso['nombre']}" if proceso.get("area") else proceso["nombre"]


def _duenios(paquete: dict, usa: dict) -> dict:
    """ref de item «usa» -> [codigos de los procesos incluidos donde esa funcion esta asignada], en el orden del proyecto."""
    duenios = {}
    for p in paquete["procesos"]:
        for r in p.get("funciones") or []:
            if r in usa:
                duenios.setdefault(r, []).append(p["codigo"])
    return duenios


def grupo_de_modulo(modulo) -> str:
    """El grupo del URS al que va un item por su modulo: lo «sin modulo» es «Otras funciones»."""
    return GRUPO_OTRAS if (modulo or SIN_MODULO) == SIN_MODULO else modulo


def _por_modulo(items: list, declarados: set, nf_items: list, partes: list, donde: dict) -> None:
    """Agrega a `partes` las tandas por modulo de `items` (como siempre); lo «sin modulo» declarado va a `nf_items`."""
    modulos, orden_modulos = {}, []
    for i in items:
        modulo = i.get("modulo") or SIN_MODULO
        if modulo == SIN_MODULO:
            if i["ref"] in declarados:
                nf_items.append(i)
                continue
            modulo = grupo_de_modulo(modulo)
        if modulo not in modulos:
            modulos[modulo] = []
            orden_modulos.append(modulo)
        modulos[modulo].append(i)
    if GRUPO_OTRAS in orden_modulos:
        orden_modulos.remove(GRUPO_OTRAS)
        orden_modulos.append(GRUPO_OTRAS)
    for grupo in orden_modulos:
        _trocear(modulos[grupo], {"grupo": grupo}, partes, donde)


def _trocear(items: list, base: dict, partes: list, donde: dict) -> None:
    """Parte `items` en tandas de a lo sumo TANDA_MAX_CAR caracteres, cada una con las claves de `base`."""
    actual, largo = None, 0
    for i in items:
        n = _largo_item(i)
        if actual is None or (actual["items"] and largo + n > TANDA_MAX_CAR):
            actual = {**base, "items": [], "pasos": []}
            partes.append(actual)
            largo = 0
        actual["items"].append(i["ref"])
        donde[i["ref"]] = len(partes) - 1
        largo += n


def _particionar_procesos(paquete: dict, existentes) -> list:
    """Con 2 o mas procesos: tandas por proceso (funciones propias), una de funciones transversales (las que estan en 2 o mas
    procesos, una sola vez) y el resto como siempre por modulo; los pasos de cada proceso van con su funcion o, si no, en su mapa."""
    declarados = _declarados(paquete)
    usa = {i["ref"]: i for i in _items_usa(paquete)}
    duenios = _duenios(paquete, usa)
    nf_items = [i for i in usa.values() if (i.get("modulo") or SIN_MODULO) == SIN_MODULO and i["ref"] in declarados]
    nf_refs = {i["ref"] for i in nf_items}
    partes, donde = [], {}
    por_proceso = {}                                  # codigo -> (indices de sus partes)
    for p in paquete["procesos"]:
        propios = [i for r, i in usa.items() if duenios.get(r) == [p["codigo"]] and r not in nf_refs]
        desde = len(partes)
        _trocear(propios, {"grupo": _etiqueta(p), "proceso": p["codigo"]}, partes, donde)
        por_proceso[p["codigo"]] = range(desde, len(partes))
    compartidos = [i for r, i in usa.items() if len(duenios.get(r, ())) >= 2 and r not in nf_refs]
    desde = len(partes)
    _trocear(compartidos, {"grupo": GRUPO_TRANSVERSALES, "proceso": None}, partes, donde)
    for k in range(desde, len(partes)):
        cods = {c for r in partes[k]["items"] for c in duenios[r]}
        partes[k]["procesos"] = [p["codigo"] for p in paquete["procesos"] if p["codigo"] in cods]
    sueltos = [i for r, i in usa.items() if r not in duenios and r not in nf_refs]
    desde = len(partes)
    _por_modulo(sueltos, declarados, [], partes, donde)
    for x in partes[desde:]:
        x["proceso"] = None
    pasos_mapa = {p["codigo"]: [] for p in paquete["procesos"]}
    for p in paquete["mapa"]["pasos"]:
        if p.get("fuera_sistema"):
            continue
        k = donde.get(p["funciones"][0]) if p.get("funciones") else None
        if k is not None and partes[k].get("proceso") not in (None, p["proceso_codigo"]):
            k = None                                  # su funcion es de otro proceso: el paso queda en el mapa de su proceso
        if k is None:
            pasos_mapa[p["proceso_codigo"]].append(p["id"])
        else:
            partes[k]["pasos"].append(p["id"])
    por_id = {p["id"]: p for p in paquete["mapa"]["pasos"]}
    tandas = []
    orden_partes = [k for p in paquete["procesos"] for k in por_proceso[p["codigo"]]]
    for p in paquete["procesos"]:
        tandas += [{"clase": "funcional", **partes[k]} for k in por_proceso[p["codigo"]]]
        for trozo in _partir(pasos_mapa[p["codigo"]], lambda pid: _largo_paso(por_id[pid])):
            tandas.append({"clase": "mapa", "grupo": _etiqueta(p), "proceso": p["codigo"], "items": [], "pasos": trozo})
    tandas += [{"clase": "funcional", **x} for k, x in enumerate(partes) if k not in set(orden_partes)]
    if nf_items or set(paquete.get("ficha") or {}) - {"integridad"} or paquete["hlra"].get("gaps"):
        for trozo in _partir(nf_items, _largo_item) or [[]]:
            tandas.append({"clase": "no_funcional", "grupo": GRUPO_NF, "proceso": None, "items": [i["ref"] for i in trozo], "pasos": []})
    for n, t in enumerate(tandas, 1):
        t["id"] = f"T{n:02d}"
        t["existentes"] = _existentes(existentes, t["grupo"], nf=t["clase"] == "no_funcional")
    return [{k: t[k] for k in ("id", "clase", "grupo", "proceso", "items", "pasos", "existentes") + (("procesos",) if "procesos" in t else ())}
            for t in tandas]


def particionar(paquete: dict, existentes=None) -> list:
    """Tandas {"id","clase","grupo","items","pasos","existentes"}: funcionales (una por modulo, partida si es grande), la de
    pasos del mapa sin funcion documentada y una no funcional. `existentes` ({id, grupo, texto}): URS ya guardado, solo lectura.
    Con varios procesos (paquete calificado) las tandas son por proceso y llevan ademas `proceso` (codigo o None)."""
    if paquete.get("calificado"):
        return _particionar_procesos(paquete, existentes)
    declarados = _declarados(paquete)
    modulos, orden_modulos = {}, []                # grupo -> [item]
    nf_items = []
    for i in _items_usa(paquete):
        modulo = i.get("modulo") or SIN_MODULO
        if modulo == SIN_MODULO:
            if i["ref"] in declarados:
                nf_items.append(i)
                continue
            modulo = grupo_de_modulo(modulo)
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
    por_id = {p["id"]: p for p in paquete["mapa"]["pasos"]}
    for trozo in _partir(pasos_mapa, lambda pid: _largo_paso(por_id[pid])):
        tandas.append({"clase": "mapa", "grupo": GRUPO_MAPA, "items": [], "pasos": trozo})
    if nf_items or set(paquete.get("ficha") or {}) - {"integridad"} or paquete["hlra"].get("gaps"):
        for trozo in _partir(nf_items, _largo_item) or [[]]:
            tandas.append({"clase": "no_funcional", "grupo": GRUPO_NF, "items": [i["ref"] for i in trozo], "pasos": []})
    for n, t in enumerate(tandas, 1):
        t["id"] = f"T{n:02d}"
        t["existentes"] = _existentes(existentes, t["grupo"], nf=t["clase"] == "no_funcional")
    return [{k: t[k] for k in ("id", "clase", "grupo", "items", "pasos", "existentes")} for t in tandas]


def verificar_particion(tandas: list, paquete: dict) -> None:
    """ValueError («item_repetido», «paso_repetido», «item_perdido» o «paso_perdido»); nunca copia texto de las fuentes."""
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
    if any(not p.get("fuera_sistema") and p["id"] not in pasos for p in paquete["mapa"]["pasos"]):
        raise ValueError("paso_perdido")
    if paquete.get("calificado"):
        duenios = _duenios(paquete, {i["ref"]: i for i in _items_usa(paquete)})
        for t in tandas:
            if t.get("proceso") is not None and any(len(duenios.get(r, ())) >= 2 for r in t.get("items") or []):
                raise ValueError("funcion_repetida_entre_procesos")
