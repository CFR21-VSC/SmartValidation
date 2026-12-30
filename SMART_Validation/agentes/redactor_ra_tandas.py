"""Redactor del RA: tandas «un URS, una tanda» (a lo sumo TANDA_MAX_URS requisitos, como el FRS), contexto por las citas de los requisitos de
cada tanda y cobertura que cuenta riesgo o exclusion. Funciones puras.

La particion y su verificacion son las del FRS (se reexportan, no se copian). Un URS en alcance queda cubierto si lo cita un riesgo vivo
o una exclusion viva con motivo escrito: un marcador sin editar («Requisito sin riesgo propuesto...») no cubre. Lo no cubierto se repesca.
Nada de este modulo copia texto de las fuentes a un mensaje de error.
"""
import hashlib
import json
import re

from . import redactor_base_modelo as bm, redactor_frs_tandas as frs_ta, redactor_urs_fuentes as fu, redactor_urs_modelo as um
from . import redactor_urs_tandas as urs_ta

urs_de_tanda = frs_ta.urs_de_tanda

CONTEXTO_MAX_CAR = frs_ta.CONTEXTO_MAX_CAR      # 12000
TANDA_MAX_URS = frs_ta.TANDA_MAX_URS            # 15: con tandas largas el modelo deja requisitos sin tratar
TOPE_SIN_RIESGO = 200
GRUPO_SIN_REQUISITO = "Fuentes sin requisito"     # la tanda final: fuentes, pasos y brechas que no entran en la de ningun requisito
TEXTO_MARCADOR = "Requisito sin riesgo propuesto: escribí el motivo de la exclusión o descartá este ítem."


def sin_ira(paquete: dict) -> dict:
    """El paquete sin los requisitos que el FRS mando a infraestructura (`urs_al_ira`): se evaluan en el IRA, no se piden al modelo."""
    fuera = set(paquete.get("urs_al_ira") or [])
    if not fuera:
        return paquete
    urs = paquete["urs"]
    return {**paquete, "urs": {**urs, "requisitos": [r for r in urs.get("requisitos") or [] if r["id"] not in fuera]}}


def verificar_particion(tandas: list, paquete: dict) -> None:
    frs_ta.verificar_particion(tandas, sin_ira(paquete))


def reglas_por_frs(paquete: dict, urs_ids=None) -> tuple:
    """({FRS-id: [reglas]}, reglas sin donde colgar) de las reglas de `urs_ids` (None: todos). La regla de un URS va bajo cada requisito
    funcional del FRS que lo traza; si ninguno es funcional, bajo el primero que lo trace (el de interfaz); si ninguno lo traza, se cuenta."""
    frs = paquete.get("frs") or {}
    colgadas, sin_lugar = {}, 0
    for regla in frs.get("reglas") or []:
        suyos = [u for u in regla["urs"] if urs_ids is None or u in urs_ids]
        colgada = False
        for u in suyos:
            trazan = [r for r in frs.get("requisitos") or [] if u in (r.get("urs") or [])]
            for r in [r for r in trazan if r.get("clase") != "interfaz"] or trazan[:1]:
                colgada = True
                lista = colgadas.setdefault(r["id"], [])
                if regla not in lista:
                    lista.append(regla)
        sin_lugar += bool(suyos) and not colgada
    return colgadas, sin_lugar


def brechas(paquete: dict) -> list:
    """[{"id", "titulo"}] de lo que el RA tiene que tratar: las brechas del HLRA y los puntos abiertos del URS («PA-001» por su posicion)."""
    puntos = (paquete.get("urs") or {}).get("puntos_abiertos") or []
    return [{"id": g["id"], "titulo": g.get("titulo")} for g in (paquete.get("hlra") or {}).get("gaps") or []] + \
           [{"id": f"PA-{n:03d}", "titulo": p.get("texto")} for n, p in enumerate(puntos, 1)]


def raices(texto) -> frozenset:
    """Las palabras de contenido de un texto, recortadas a su raiz: para comparar de que trata, nunca para mostrar."""
    return frozenset(w[:5] for w in um._palabras_de_contenido(um._norm(str(texto or ""))) if len(w) > 2)


# palabras de cualquier brecha o punto abierto («el manual y el procedimiento difieren»): no dicen de que trata
_DE_CUALQUIER_BRECHA = raices("manual procedimiento sistema documento documentado define establece indica fija fuentes difieren distinto "
                              "punto abierto mientras siempre permite exige pide debe usuario cada")


def _tema(texto) -> frozenset:
    return raices(texto) - _DE_CUALQUIER_BRECHA


def _mismo_punto(gap: str, punto: str):
    """(solape, palabras en comun) si la brecha y el punto abierto dicen lo mismo, o None. Cifras distintas: nunca, ni sin una palabra de tema
    en comun. Alcanza con: dos o mas palabras que son el 60 % del texto mas corto; o un tercio, si son tres de tema, o dos con las mismas
    cifras."""
    a, b = raices(gap), raices(punto)
    na, nb = um.cifras_de(gap), um.cifras_de(punto)
    de_tema = len((a & b) - _DE_CUALQUIER_BRECHA)
    if not de_tema or (na and nb and na != nb):
        return None
    comunes = len(a & b)
    solape = comunes / min(len(a), len(b))
    if comunes >= 2 and solape >= 0.6:
        return solape, comunes
    return (solape, comunes) if de_tema / min(len(a), len(b)) >= 1 / 3 and (de_tema >= 3 or (de_tema >= 2 and na and na == nb)) else None


def pares_de_brechas(paquete: dict) -> dict:
    """{PA-id: GAP-id}: la brecha del HLRA y el punto abierto del URS que dicen lo mismo (uno a uno, el de mayor solape). En la duda no se
    emparejan y cada uno se trata por separado."""
    todas = brechas(paquete)
    candidatos = []
    for g in [x for x in todas if not x["id"].startswith("PA-")]:
        for p in [x for x in todas if x["id"].startswith("PA-")]:
            igual = _mismo_punto(str(g["titulo"] or ""), str(p["titulo"] or ""))
            if igual:
                candidatos.append((-igual[0], -igual[1], p["id"], g["id"]))
    pares = {}
    for _s, _c, pa, gap in sorted(candidatos):
        if pa not in pares and gap not in pares.values():
            pares[pa] = gap
    return pares


PALABRAS_PARA_RELACIONAR = 2
URS_POR_BRECHA = 3


def _urs_de_cada_brecha(paquete: dict) -> dict:
    """{id de brecha o punto: [URS]}: el requisito que mas palabras comparte con ella (el primero de la lista) y, si toca varios, hasta dos mas
    casi igual de cercanos. Lista vacia: ningun requisito se le parece. La brecha y su punto abierto van juntos."""
    titulos = {g["id"]: str(g["titulo"] or "") for g in brechas(paquete)}
    pares = pares_de_brechas(paquete)
    temas = {}
    for i, titulo in titulos.items():
        temas.setdefault(pares.get(i, i), set()).update(_tema(titulo))
    propios = [(r["id"], raices(f"{r.get('texto') or ''} {r.get('grupo') or ''}")) for r in paquete["urs"].get("requisitos") or []]
    cercanos = {}
    for clave, tema in temas.items():
        orden = sorted(((len(tema & palabras), n, u) for n, (u, palabras) in enumerate(propios)), key=lambda x: (-x[0], x[1]))
        mejor = orden[0][0] if orden else 0
        cercanos[clave] = [] if not mejor else [orden[0][2]] + [u for n, _o, u in orden[1:URS_POR_BRECHA]
                                                              if n >= PALABRAS_PARA_RELACIONAR and n >= 0.6 * mejor]
    return {i: cercanos[pares.get(i, i)] for i in titulos}


def items_citados(tanda: dict, paquete: dict) -> list:
    """Los refs de los items del manual que citan los requisitos de la tanda (alternando entre requisitos, como en el FRS)."""
    return frs_ta._citados_por_los_urs(urs_de_tanda(tanda, paquete), paquete.get("documentos") or [])


def _base(tanda: dict, paquete: dict) -> dict:
    """El contexto del FRS por citas, con los items citados primero tambien en las tandas no funcionales; tope CONTEXTO_MAX_CAR."""
    base = frs_ta.contexto_de_tanda(tanda, paquete, por_citas=True)
    usa = {i["ref"]: i for d in paquete.get("documentos") or [] for i in d["items"] if i.get("decision") == "usa"}
    items, suma = [], 0
    for ref in dict.fromkeys([*items_citados(tanda, paquete), *base["items"]]):
        largo = urs_ta._largo_item(usa[ref])
        if suma + largo <= CONTEXTO_MAX_CAR:
            items.append(ref)
            suma += largo
    return {**base, "items": items}


def citados_sin_lugar(tanda: dict, paquete: dict, mostrados: list) -> list:
    """Items que citan los requisitos de la tanda, que no entraron bajo el tope y que la tanda no muestra."""
    paquete = sin_ira(paquete)
    entran = set(_base(tanda, paquete)["items"]) | set(mostrados)
    return [r for r in items_citados(tanda, paquete) if r not in entran]


_ULTIMO = (None, None)        # (huella de las fuentes, reparto): se pide varias veces por tanda con el mismo paquete


def _sueltos(paquete: dict) -> dict:
    global _ULTIMO
    huella = hashlib.sha256(json.dumps([paquete.get(k) for k in ("urs", "documentos", "mapa", "ficha", "hlra", "calificado", "urs_al_ira")],
                                       sort_keys=True, default=str).encode()).hexdigest()
    anterior = _ULTIMO
    if anterior[0] == huella:
        return anterior[1]
    resultado = _repartir(paquete)
    _ULTIMO = (huella, resultado)
    return resultado


def _repartir(paquete: dict) -> dict:
    """Nada de las fuentes queda fuera en silencio. Todo item en uso y todo paso del mapa que ninguna tanda muestra por cita o por modulo va a la tanda cuyos
    URS mas palabras comparten con el; si no se relaciona con ninguna, o en las que se relaciona no hay lugar, a las tandas finales (se abren las
    que hagan falta). Lo que solo ya pasa el tope queda en `sin_lugar`. Cada brecha y punto abierto va con un solo requisito.
    {"items": {ref: tanda}, "pasos": {id: tanda}, "por_id": {tanda: tanda}, "brechas": {id: [URS]}, "extras": [...], "sin_lugar": [ids]}."""
    paquete = sin_ira(paquete)
    tandas = frs_ta.particionar(paquete, max_urs=TANDA_MAX_URS)
    items = {i["ref"]: i for d in paquete.get("documentos") or [] for i in d["items"] if i.get("decision") == "usa"}
    pasos = {p["id"]: p for p in (paquete.get("mapa") or {}).get("pasos") or []}
    vistos_items, vistos_pasos, ocupado = set(), set(), {}
    for t in tandas:
        base = _base(t, paquete)
        vistos_items.update(base["items"])
        vistos_pasos.update(base["pasos"])
        ocupado[t["id"]] = sum(urs_ta._largo_item(items[r]) for r in base["items"]) + sum(urs_ta._largo_paso(pasos[p]) for p in base["pasos"])
    propias = {t["id"]: raices(" ".join(r.get("texto") or "" for r in urs_de_tanda(t, paquete))) for t in tandas}
    reparto = {"items": {}, "pasos": {}}
    pendientes = [("items", ref, f"{i.get('nombre') or ''}. {i.get('detalle') or ''}", urs_ta._largo_item(i))
                  for ref, i in items.items() if ref not in vistos_items]
    pendientes += [("pasos", pid, " ".join(str(p.get(k) or "") for k in ("proceso", "quien", "donde", "dato")), urs_ta._largo_paso(p))
                   for pid, p in pasos.items() if pid not in vistos_pasos]
    finales, sin_lugar = [], []
    for clase, ref, texto, largo in pendientes:
        palabras = raices(texto)
        for n, tid in sorted(((len(palabras & p), tid) for tid, p in propias.items()), key=lambda x: (-x[0], x[1])):
            if n >= PALABRAS_PARA_RELACIONAR and ocupado[tid] + largo <= CONTEXTO_MAX_CAR:
                reparto[clase][ref] = tid
                ocupado[tid] += largo
                break
        else:
            if largo > CONTEXTO_MAX_CAR:
                sin_lugar.append(ref)
                continue
            if not finales or finales[-1]["largo"] + largo > CONTEXTO_MAX_CAR:
                finales.append({"items": [], "pasos": [], "largo": 0})
            finales[-1][clase].append(ref)
            finales[-1]["largo"] += largo
    cercanos = _urs_de_cada_brecha(paquete)
    huerfanas = [i for i, urs in cercanos.items() if not urs]
    if huerfanas and not finales:
        finales.append({"items": [], "pasos": [], "largo": 0})
    extras = {}
    for n, f in enumerate(finales, len(tandas) + 1):
        extras[f"T{n:02d}"] = {"items": f["items"], "pasos": f["pasos"], "gaps": huerfanas if n == len(tandas) + 1 else []}
    return {**reparto, "por_id": {t["id"]: t for t in tandas}, "brechas": cercanos, "extras": extras if tandas else {}, "sin_lugar": sin_lugar}


def particionar(paquete: dict, existentes=None) -> list:
    """Las tandas del FRS («un URS, una tanda», con su tope de requisitos) y, si hace falta, las tandas finales sin requisito propio (`items` vacio)."""
    finales = [{"id": tid, "clase": "funcional", "grupo": GRUPO_SIN_REQUISITO, "items": [], "pasos": [], "existentes": []}
               for tid in _sueltos(paquete)["extras"]]
    return frs_ta.particionar(sin_ira(paquete), max_urs=TANDA_MAX_URS) + finales


def es_final(tanda: dict) -> bool:
    return not tanda.get("items") and tanda.get("grupo") == GRUPO_SIN_REQUISITO


def contexto_de_tanda(tanda: dict, paquete: dict) -> dict:
    """{"items", "pasos", "interfaces", "roles", "frs": [FRS-id que trazan URS de la tanda], "funciones": [ref], "gaps": [GAP-id],
    "relacionados": [URS de otras tandas que un riesgo de esta puede citar]}. Los items son los que citan los requisitos de la tanda y despues
    los de su modulo; los pasos, interfaces y roles, los del FRS; a todo se le suma lo que
    el reparto le suma (tope CONTEXTO_MAX_CAR en items y pasos sumados); las funciones del HLRA son las que el grupo o los URS de la tanda
    nombran; cada brecha aparece solo con el requisito mas cercano."""
    reparto = _sueltos(paquete)
    paquete = sin_ira(paquete)
    if es_final(tanda):
        suyo = reparto["extras"].get(tanda.get("id")) or {"items": [], "pasos": [], "gaps": []}
        return {"items": list(suyo["items"]), "pasos": list(suyo["pasos"]), "interfaces": [], "roles": False, "frs": [], "funciones": [],
                "gaps": list(suyo["gaps"]), "relacionados": [r["id"] for r in paquete["urs"].get("requisitos") or []]}
    base = _base(tanda, paquete)
    items = set(tanda.get("items") or [])
    frs = [r["id"] for r in (paquete.get("frs") or {}).get("requisitos") or [] if items & set(r.get("urs") or [])]
    texto = fu._norm(" ".join([tanda.get("grupo") or ""] + [(r.get("texto") or "") for r in urs_de_tanda(tanda, paquete)]))
    hlra = paquete.get("hlra") or {}
    funciones = [f["ref"] for f in hlra.get("funciones") or [] if fu._norm(f.get("funcion")) and fu._norm(f.get("funcion")) in texto]
    gaps = [i for i, urs in reparto["brechas"].items() if urs and urs[0] in items]
    relacionados = [u for i in gaps for u in reparto["brechas"][i] if u not in items]
    sumar = {}
    for clase in ("items", "pasos"):       # por los URS y no por el id: una repesca tiene otro id
        extra = [ref for ref, tid in reparto[clase].items() if items & set(reparto["por_id"][tid]["items"])]
        sumar[clase] = base[clase] + [r for r in extra if r not in base[clase]]
    return {"items": sumar["items"], "pasos": sumar["pasos"], "interfaces": base["interfaces"], "roles": base["roles"],
            "frs": list(dict.fromkeys(frs)), "funciones": list(dict.fromkeys(funciones)), "gaps": gaps,
            "relacionados": list(dict.fromkeys(relacionados))}


def _urs_de_fila(fila: dict) -> list:
    u = (fila.get("campos") or {}).get("urs")
    return [x for x in u if isinstance(x, str)] if isinstance(u, list) else []


def _exclusion_escrita(fila: dict) -> bool:
    """Una exclusion cubre si tiene un motivo que no es el marcador; un marcador solo cuenta si la persona lo edito."""
    texto = fila.get("texto")
    if not isinstance(texto, str) or not texto.strip() or texto.strip() == TEXTO_MARCADOR:
        return False
    if (fila.get("campos") or {}).get("marcador"):
        return bool(fila.get("editado")) or fila.get("estado") == "editado"
    return True


def cubiertos(filas: list) -> set:
    """URS citados por un riesgo vivo o por una exclusion viva y escrita (estado distinto de «descartado»)."""
    out = set()
    for f in filas or []:
        if not isinstance(f, dict) or f.get("estado") == "descartado":
            continue
        if f.get("clase") == "riesgo" or (f.get("clase") == "exclusion" and _exclusion_escrita(f)):
            out.update(_urs_de_fila(f))
    return out


def _sin_cubrir(filas: list, paquete: dict) -> list:
    hechos = cubiertos(filas)
    return [r for r in sin_ira(paquete)["urs"].get("requisitos") or [] if r["id"] not in hechos]


# una brecha de copia de seguridad se evalua en el IRA: una exclusion que lo dice la trata (la usa tambien la autoverificacion)
RE_COPIA = re.compile(r"\bcopias? de seguridad\b|\bbackups?\b|\b(?:el|los|del) respaldos?\b|\brespaldos? (?:de (?:los )?(?:datos|registros|archivos)|"
                      r"de (?:la )?(?:base|informacion)|automatic\w*|periodic\w*|diari\w*|nocturn\w*|sin funcion|y (?:la )?restauracion)")


def _brechas_y_funciones_sin_riesgo(filas: list, paquete: dict) -> tuple:
    """([{id, titulo}] de brechas y puntos abiertos, [{id, titulo}] de funciones del HLRA) que ningun riesgo vivo trata. Una funcion queda
    tratada si un riesgo la nombra por su id o si su nombre esta en el grupo o en los URS de un riesgo (como en el contexto de tanda)."""
    urs = {r["id"]: r.get("texto") or "" for r in paquete["urs"].get("requisitos") or []}
    vivas = [f for f in filas or [] if isinstance(f, dict) and f.get("estado") != "descartado"]
    riesgos = [(f, {**(f.get("campos") or {}), **((f.get("confirmado") or {}).get("campos") or {})}) for f in vivas if f.get("clase") == "riesgo"]
    pares = pares_de_brechas(paquete)
    tratadas = {pares.get(c.get("gap"), c.get("gap")) for _f, c in riesgos}
    al_ira = any(re.search(r"\bira\b", fu._norm(f.get("texto"))) and RE_COPIA.search(fu._norm(
        " ".join([str(f.get("texto"))] + [urs.get(u, "") for u in _urs_de_fila(f)])))
        for f in vivas if f.get("clase") == "exclusion" and _exclusion_escrita(f))
    sin_brecha = [{"id": g["id"], "titulo": g.get("titulo") or ""} for g in brechas(paquete)
                  if g["id"] not in pares and g["id"] not in tratadas and not (al_ira and RE_COPIA.search(fu._norm(g.get("titulo"))))]
    nombradas = {c.get("fc") for _f, c in riesgos}
    textos = fu._norm(" | ".join([str(f.get("grupo") or "") for f, _c in riesgos] + [urs.get(u, "") for _f, c in riesgos for u in c.get("urs") or []]))
    sin_funcion = [{"id": f["ref"], "titulo": f.get("funcion") or ""} for f in (paquete.get("hlra") or {}).get("funciones") or []
                   if f["ref"] not in nombradas and not (fu._norm(f.get("funcion")) and fu._norm(f.get("funcion")) in textos)]
    return sin_brecha, sin_funcion


def _titulos_de_fuentes(refs: list, paquete: dict) -> dict:
    nombres = {i["ref"]: i.get("nombre") for d in paquete.get("documentos") or [] for i in d["items"]}
    nombres.update({p["id"]: p.get("proceso") for p in (paquete.get("mapa") or {}).get("pasos") or []})
    return {r: str(nombres[r]) for r in refs if nombres.get(r)}


def cobertura(filas: list, paquete: dict) -> dict:
    """Lo que quedo sin riesgo, solo con ids y titulos del paquete (listas de a lo sumo 200, con su total): requisitos, brechas y puntos
    abiertos, funciones del HLRA y fuentes que ninguna tanda mostro. Ademas "exclusiones" (vivas y escritas) y "marcadores_sin_motivo"."""
    sin = _sin_cubrir(filas, paquete)
    vivas = [f for f in filas or [] if isinstance(f, dict) and f.get("clase") == "exclusion" and f.get("estado") != "descartado"]
    perdidas = _sueltos(paquete)["sin_lugar"]
    sin_brecha, sin_funcion = _brechas_y_funciones_sin_riesgo(filas, paquete)
    al_ira = list(paquete.get("urs_al_ira") or [])
    return {**({"urs_al_ira": al_ira[:TOPE_SIN_RIESGO], "total_urs_al_ira": len(al_ira)} if al_ira else {}),
            "brechas_sin_riesgo": sin_brecha[:TOPE_SIN_RIESGO], "total_brechas_sin_riesgo": len(sin_brecha),
            "funciones_sin_riesgo": sin_funcion[:TOPE_SIN_RIESGO], "total_funciones_sin_riesgo": len(sin_funcion),
            "titulos_sin_tanda": _titulos_de_fuentes(perdidas[:TOPE_SIN_RIESGO], paquete),
            "urs_sin_riesgo": [{"id": r["id"]} for r in sin[:TOPE_SIN_RIESGO]], "total_sin_riesgo": len(sin),
            "fuentes_sin_tanda": perdidas[:TOPE_SIN_RIESGO], "total_fuentes_sin_tanda": len(perdidas),
            "exclusiones": sum(1 for f in vivas if _exclusion_escrita(f)),
            "marcadores_sin_motivo": sum(1 for f in vivas if not _exclusion_escrita(f))}


def repesca(filas: list, paquete: dict, tandas: list) -> list:
    """Tandas «R01»... solo con los URS en alcance que ni un riesgo ni una exclusion escrita cubren (mismas reglas que el FRS)."""
    return frs_ta.repesca([{"id": r["id"]} for r in _sin_cubrir(filas, paquete)], sin_ira(paquete), tandas, max_urs=TANDA_MAX_URS)


def repesca_informada(filas: list, paquete: dict, tandas: list, progreso: list, ronda: int) -> list:
    """Tandas de repesca de la ronda `ronda` (1 o 2): lo no cubierto y, solo en la primera, lo cubierto que perdio un riesgo propio por
    descarte (se reintenta una vez). Cada tanda lleva el motivo (codigos) de cada requisito y deja los marcadores para el final."""
    pendientes = bm.descartes_pendientes(progreso, tandas)
    hechos = cubiertos(filas)
    pedir = [r["id"] for r in _sin_cubrir(filas, paquete)]
    if ronda == 1:
        pedir += [u for u in pendientes if u in hechos]
    salida = frs_ta.repesca([{"id": u} for u in pedir], sin_ira(paquete), tandas, max_urs=TANDA_MAX_URS)
    orden, cifras = {t.get("id"): t.get("items") or [] for t in tandas or []}, {}
    for p in progreso or []:          # como `descartes_pendientes`: cada tanda que vuelve a pedir un requisito reemplaza lo que habia de el
        if p.get("resultado") != "redactado":
            continue
        for u in orden.get(p.get("tanda"), []):
            cifras.pop(u, None)
        cifras.update(p.get("urs_cifras") or {})
    for t in salida:
        t["cifras"] = {u: list(cifras[u]) for u in t["items"] if u in cifras}
        t.update({"ronda": ronda, "sin_marcadores": True, "motivos": {u: list(pendientes[u]) for u in t["items"] if u in pendientes},
                  "cubiertos": [u for u in t["items"] if u in hechos]})
    return salida


def marcadores(filas: list, paquete: dict, tandas: list, hechas) -> list:
    """Marcadores de lo que se repesco (tandas informadas ya redactadas) y sigue sin cubrir, uno por requisito y solo si no tiene ya uno
    (descartado o no). Cada uno va en la ultima tanda que lo pidio."""
    ultima = {u: t for t in tandas if t.get("sin_marcadores") and t["id"] in hechas for u in t["items"]}
    hechos = cubiertos(filas)
    con_marcador = {u for f in filas or [] if (f.get("campos") or {}).get("marcador") for u in _urs_de_fila(f)}
    return [{"tanda": t["id"], "clase": "exclusion", "grupo": t["grupo"], "texto": TEXTO_MARCADOR, "origenes": [],
             "campos": {"urs": [u], "marcador": True}}
            for r in sin_ira(paquete)["urs"].get("requisitos") or [] for u in [r["id"]]
            for t in [ultima.get(u)] if t is not None and u not in hechos and u not in con_marcador]
