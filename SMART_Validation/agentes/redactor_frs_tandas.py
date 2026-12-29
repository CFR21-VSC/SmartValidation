"""Redactor de FRS: particion del URS guardado en tandas, con la regla «un URS, una tanda». Funcion pura.

Cada URS en alcance (funcional o no funcional) cae en exactamente una tanda: las funcionales van por grupo del URS y las no funcionales
por el suyo, en tandas propias, para que cada URS no funcional quede cubierto por un FRS con id (una fila de desempeño o de errores
sin id no cuenta como cobertura). Los URS fuera de alcance o sin dato no se mandan al modelo. El contexto documental de cada tanda
(items del levantamiento, pasos del mapa, interfaces de la ficha, funciones criticas del HLRA) solo ayuda a redactar: el origen valido
de un requisito es siempre un URS de su tanda.
"""
import re

from . import mapeador_refs as refs, redactor_frs_raices as rz, redactor_frs_urs as fu_urs, redactor_urs_fuentes as fu, redactor_urs_modelo as um, redactor_urs_tandas as ta

CONTEXTO_MAX_CAR = 12000
TIPOS_NF = ("requisitos_sistema", "respaldo_restauracion", "accesos_roles")      # items del levantamiento que alimentan las tandas no funcionales
SOBRECARGA = 120
TANDA_MAX_URS = 15      # tope de URS por tanda del FRS (ademas del de caracteres): con tandas largas el modelo deja requisitos sin redactar.
                        # Lo aplica el perfil del FRS; el RA usa estas mismas funciones sin tope
PAGINAS_MAX_CAR = 30000     # texto de paginas del manual por tanda (solo el FRS)
PAGINA_MAX_CAR = 6000       # y por pagina: lo que pasa se corta por el final, con la marca
MARCA_RECORTE = "[…]"
# Segunda busqueda de logica: cuantos URS por tanda, cuantas tandas por documento y cuantas raices tiene que compartir una pagina con el URS.
LOGICA_MAX_URS, LOGICA_MAX_TANDAS, LOGICA_AFINIDAD_MINIMA = 15, 2, 2
MODO_LOGICA = "logica"
# El ref de una pagina en el mensaje: «SIGLA:pN» («MAN:p37»); si hay varios manuales con la misma sigla, del segundo en adelante «SIGLA~2:pN».
_RE_REF_PAGINA = re.compile(r"(?P<pre>[A-Za-z0-9._\-]{1,40}(?:~\d{1,3})?):p(?P<n>\d{1,5})", re.ASCII)


def _largo(r: dict) -> int:
    return len(r.get("texto") or "") + len(r.get("fuente") or "") + SOBRECARGA


def _grupo(r: dict) -> str:
    return r["grupo"] or (ta.GRUPO_NF if r["clase"] == "no_funcional" else ta.GRUPO_OTRAS)


def _partir(requisitos: list, max_urs=None) -> list:
    """Trozos de a lo sumo TANDA_MAX_CAR caracteres (al menos un requisito por trozo) y, con `max_urs`, de a lo sumo esa cantidad de
    requisitos, sin cambiar el orden."""
    trozos, actual, suma = [], [], 0
    for r in requisitos:
        n = _largo(r)
        if actual and (suma + n > ta.TANDA_MAX_CAR or (max_urs and len(actual) >= max_urs)):
            trozos.append(actual)
            actual, suma = [], 0
        actual.append(r)
        suma += n
    if actual:
        trozos.append(actual)
    return trozos


def particionar(paquete: dict, existentes=None, max_urs=None) -> list:
    """Tandas {"id","clase","grupo","items","pasos","existentes"}: funcionales primero (grupos en el orden del URS) y despues las no
    funcionales. `items` son ids de URS en alcance. Esta version no agrega a un FRS existente: `existentes` siempre sale vacio.
    Si el tope `max_urs` llega a partir un grupo, cada tanda lleva ademas `tope_urs`, para que su contexto se calcule sobre la misma
    particion; si no, las tandas salen iguales que sin tope."""
    tandas, con_tope = [], False
    for clase in ("funcional", "no_funcional"):
        grupos, orden = {}, []
        for r in paquete["urs"]["requisitos"]:
            if r["clase"] != clase:
                continue
            g = _grupo(r)
            if g not in grupos:
                grupos[g] = []
                orden.append(g)
            grupos[g].append(r)
        for g in orden:
            con_tope = con_tope or bool(max_urs and len(grupos[g]) > max_urs)
            for trozo in _partir(grupos[g], max_urs):
                tandas.append({"clase": clase, "grupo": g, "items": [r["id"] for r in trozo], "pasos": []})
    for n, t in enumerate(tandas, 1):
        t["id"] = f"T{n:02d}"
        t["existentes"] = []
    tope = {"tope_urs": max_urs} if con_tope else {}
    return [{**{k: t[k] for k in ("id", "clase", "grupo", "items", "pasos", "existentes")}, **tope} for t in tandas]


def repesca(urs_sin_frs: list, paquete: dict, tandas: list, max_urs=None) -> list:
    """Tandas «R01», «R02»... solo con los URS en alcance que quedaron sin FRS tras todas las tandas del plan (y que no son un punto
    abierto): mismas reglas de agrupacion y de tamano que la particion. Funcion pura; sin URS sin cubrir devuelve []."""
    ids = {u["id"] for u in urs_sin_frs}
    if not ids:
        return []
    tandas_r = []
    for clase in ("funcional", "no_funcional"):
        grupos, orden = {}, []
        for r in paquete["urs"]["requisitos"]:
            if r["clase"] != clase or r["id"] not in ids:
                continue
            g = _grupo(r)
            if g not in grupos:
                grupos[g] = []
                orden.append(g)
            grupos[g].append(r)
        for g in orden:
            for trozo in _partir(grupos[g], max_urs):
                tandas_r.append({"clase": clase, "grupo": g, "items": [r["id"] for r in trozo], "pasos": [], "existentes": []})
    usados = {t["id"] for t in tandas}
    out = []
    for t in tandas_r:
        n = 1
        while f"R{n:02d}" in usados:
            n += 1
        t["id"] = f"R{n:02d}"
        usados.add(t["id"])
        out.append({k: t[k] for k in ("id", "clase", "grupo", "items", "pasos", "existentes")})
    return out


def grupo_de_urs(requisito: dict) -> str:
    return _grupo(requisito)


def urs_de_tanda(tanda: dict, paquete: dict) -> list:
    """Los requisitos del URS de la tanda, en el orden de la tanda."""
    por_id = fu_urs.por_id(paquete["urs"])
    return [por_id[i] for i in tanda.get("items") or [] if i in por_id]


def _palabras(texto) -> set:
    """Palabras de 4 o mas letras (sin acentos ni mayusculas) para comparar una interfaz con el texto de los URS."""
    return {w for w in re.findall(r"[a-z0-9]{4,}", fu._norm(texto))}


def _reparto_interfaces(paquete: dict, tandas: list) -> dict:
    """{ref_de_interfaz: id_de_tanda}: cada interfaz va a la tanda cuyos URS (texto o fuente) mas la nombran; empate: la primera.
    Si ningun URS la nombra, va a la tanda funcional cuyos URS mas comparten palabras con el nombre y los datos de la interfaz
    (empate o ninguna: la primera tanda funcional), para que la ficha nunca quede fuera del redactor sin aviso. Una interfaz sin nombre
    no va a ninguna."""
    reparto = {}
    funcionales = [t for t in tandas if t.get("clase") == "funcional"] or tandas
    for i in (paquete.get("ficha") or {}).get("interfaces") or []:
        nombre = fu._norm(i.get("nombre"))
        if not nombre:
            continue
        mejor, cuenta = None, 0
        for t in tandas:
            n = sum(1 for r in urs_de_tanda(t, paquete) if nombre in fu._norm((r.get("texto") or "") + " " + (r.get("fuente") or "")))
            if n > cuenta:
                mejor, cuenta = t["id"], n
        if mejor is None and funcionales:
            claves = _palabras(f"{i.get('nombre') or ''} {i.get('datos') or ''}")
            mejor = funcionales[0]["id"]
            for t in funcionales:
                n = sum(len(claves & _palabras((r.get("texto") or "") + " " + (r.get("fuente") or ""))) for r in urs_de_tanda(t, paquete))
                if n > cuenta:
                    mejor, cuenta = t["id"], n
        if mejor is not None:
            reparto[i["ref"]] = mejor
    return reparto


def _citados_por_los_urs(reqs: list, documentos: list) -> list:
    """Los refs que citan los URS de la tanda, alternando entre URS: la primera cita de cada uno antes que la segunda de cualquiera, para que
    con el tope ningun URS se quede con todo el lugar."""
    colas = [fu_urs.items_de_fuente(r.get("fuente"), documentos) for r in reqs]
    turnos = max((len(c) for c in colas), default=0)
    return list(dict.fromkeys(c[n] for n in range(turnos) for c in colas if n < len(c)))


def _prefijos_de_pagina(documentos: list) -> list:
    """[(prefijo_del_ref, documento)] en el orden del paquete; sin espacios y sin repetir."""
    vistas, salida = {}, []
    for d in documentos:
        sigla = re.sub(r"[^A-Za-z0-9._\-]", "", str(d.get("sigla") or ""))[:40] or "DOC"
        vistas[sigla] = vistas.get(sigla, 0) + 1
        salida.append((sigla if vistas[sigla] == 1 else f"{sigla}~{vistas[sigla]}", d))
    return salida


def _pagina(prefijo: str, documento: dict, n: int):
    """La pagina `n` de un documento del paquete tal como va al modelo (saneada como los items y con el tope por pagina), o None."""
    crudo = next((p.get("texto") for p in documento.get("paginas") or [] if p.get("n") == n), None)
    texto = um._sanear(crudo)
    if not texto:
        return None
    recortada = len(texto) > PAGINA_MAX_CAR
    if recortada:
        texto = texto[:PAGINA_MAX_CAR - len(MARCA_RECORTE)] + MARCA_RECORTE
    return {"ref": f"{prefijo}:p{n}", "texto": texto, "recortada": recortada, "n": n, "sigla": str(documento.get("sigla") or ""),
            "documento_id": documento.get("documento_id")}


def pagina_de(paquete: dict, ref):
    """La pagina de un ref del mensaje, o None si el paquete no la tiene."""
    m = _RE_REF_PAGINA.fullmatch(ref if isinstance(ref, str) else "")
    if m is None:
        return None
    documento = next((d for pre, d in _prefijos_de_pagina(paquete.get("documentos") or []) if pre == m.group("pre")), None)
    pagina = _pagina(m.group("pre"), documento, int(m.group("n"))) if documento is not None else None
    return pagina if pagina is not None and pagina["ref"] == ref else None


def _paginas_citadas(reqs: list, documentos: list) -> tuple:
    """([refs], sin_lugar, recortadas): las paginas que citan los URS de la tanda (por sigla y numero de la cita), alternando entre URS (la
    primera de cada uno antes que la segunda de cualquiera), sin repetir y hasta el tope de la tanda."""
    prefijos = _prefijos_de_pagina(documentos)
    colas = []
    for r in reqs:
        cola = []
        for pieza in (x.strip() for x in str(r.get("fuente") or "").split(" | ")):
            if pieza.startswith(("Mapa ", "Ficha: ")):
                continue
            sigla, _mios, _sec, pag = fu_urs.leer_pieza_manual(pieza, documentos)
            if pag is None:
                continue
            cola += [(pre, d, int(pag)) for pre, d in prefijos if str(d.get("sigla")) == sigla]
        colas.append(cola)
    refs_, vistas, suma, sin_lugar, recortadas = [], set(), 0, 0, 0
    for k in range(max((len(c) for c in colas), default=0)):
        for cola in colas:
            if k >= len(cola):
                continue
            pre, d, n = cola[k]
            if (pre, n) in vistas:
                continue
            vistas.add((pre, n))
            pagina = _pagina(pre, d, n)
            if pagina is None:
                continue
            if suma + len(pagina["texto"]) > PAGINAS_MAX_CAR:
                sin_lugar += 1
                continue
            suma += len(pagina["texto"])
            recortadas += pagina["recortada"]
            refs_.append(pagina["ref"])
    return refs_, sin_lugar, recortadas


def contexto_de_tanda(tanda: dict, paquete: dict, por_citas: bool = False) -> dict:
    """{"items": [refs «usa»], "pasos": [ids], "interfaces": [refs], "roles": bool, "hlra": [refs], "citados_recortados": n}.
    Con `por_citas` (lo pide el FRS), en una tanda funcional van primero los items que citan sus URS y, si sobra lugar, los de su modulo,
    con «sin modulo» en «Otras funciones», y ademas «paginas» (refs de las paginas del manual que citan los URS, en cualquier tanda),
    «paginas_sin_lugar» y «paginas_recortadas». Sin ella (el RA), solo el modulo tal cual. Una tanda de logica lleva solo sus paginas."""
    if tanda.get("modo") == MODO_LOGICA:
        paginas = [p for p in (pagina_de(paquete, r) for r in tanda.get("paginas_logica") or []) if p is not None]
        return {"items": [], "pasos": [], "interfaces": [], "roles": False, "hlra": [], "citados_recortados": 0,
                "paginas": [p["ref"] for p in paginas], "paginas_sin_lugar": 0, "paginas_recortadas": sum(p["recortada"] for p in paginas)}
    reqs = urs_de_tanda(tanda, paquete)
    grupo = fu._norm(tanda.get("grupo"))
    documentos = paquete.get("documentos") or []
    usa = {i["ref"]: i for d in documentos for i in d["items"] if i.get("decision") == "usa"}
    nf = tanda.get("clase") == "no_funcional"
    modulo = ta.grupo_de_modulo if por_citas else (lambda m: m)
    citas = _citados_por_los_urs(reqs, documentos) if por_citas and not nf else []
    items, suma, recortados = [], 0, 0
    for ref in citas:
        n = ta._largo_item(usa[ref])
        if suma + n > CONTEXTO_MAX_CAR:
            recortados += 1
            continue
        items.append(ref)
        suma += n
    ya = set(citas)
    for i in usa.values():
        if i["ref"] in ya or not ((i.get("tipo") in TIPOS_NF) if nf else fu._norm(modulo(i.get("modulo"))) == grupo):
            continue
        n = ta._largo_item(i)
        if suma + n > CONTEXTO_MAX_CAR:
            break
        items.append(i["ref"])
        suma += n
    en_mapa = {p["id"] for p in (paquete.get("mapa") or {}).get("pasos") or [] if not p.get("fuera_sistema")}
    citados = [p for r in reqs for p in r.get("mapa") or []]
    if paquete.get("calificado"):         # los pasos del paquete llevan el proceso («PR2.P7»); el URS cita el PR1 sin prefijo
        citados = [c for c in (refs.canonica(p) for p in citados) if c]
    pasos = [p for p in dict.fromkeys(citados) if p in en_mapa]
    reparto = _reparto_interfaces(paquete, particionar(paquete, max_urs=tanda.get("tope_urs")))
    interfaces = [i["ref"] for i in (paquete.get("ficha") or {}).get("interfaces") or [] if reparto.get(i["ref"]) == tanda.get("id")]
    criticas = [f["ref"] for f in (paquete.get("hlra") or {}).get("funciones") or [] if f.get("criticidad") == "CRITICO"]
    salida = {"items": items, "pasos": pasos, "interfaces": interfaces, "roles": bool((paquete.get("ficha") or {}).get("roles_usuarios")),
              "hlra": criticas, "citados_recortados": recortados}
    if por_citas:
        salida["paginas"], salida["paginas_sin_lugar"], salida["paginas_recortadas"] = _paginas_citadas(reqs, documentos)
    return salida


def consultadas_por_urs(paquete: dict, plan: list, hechas=None) -> dict:
    """{urs: [refs]} de las paginas que recibio cada URS en las tandas del plan (con `hechas`, solo las que respondieron), en orden."""
    salida = {}
    for t in plan:
        if hechas is not None and t.get("id") not in hechas:
            continue
        paginas = contexto_de_tanda(t, paquete, por_citas=True)["paginas"]
        for u in t.get("items") or []:
            salida[u] = list(dict.fromkeys([*salida.get(u, []), *paginas]))
    return salida


def _indice_de_paginas(paquete: dict) -> list:
    """[(pagina tal como iria al modelo, sus raices)] de todo el texto conservado, en el orden de los documentos y de las paginas."""
    salida = []
    for prefijo, d in _prefijos_de_pagina(paquete.get("documentos") or []):
        for n in sorted({p.get("n") for p in d.get("paginas") or [] if isinstance(p.get("n"), int)}):
            pagina = _pagina(prefijo, d, n)
            if pagina is not None:
                salida.append((pagina, rz.raices(pagina["texto"])))
    return salida


def candidatas_de_logica(ids: list, paquete: dict, consultadas: dict) -> dict:
    """{urs: [paginas]} no consultadas para ese URS y afines a su texto, de la mas afin a la menos (empate: el orden del manual). Sin el URS
    que no tiene ninguna. Determinista."""
    indice, por_id, salida = _indice_de_paginas(paquete), fu_urs.por_id(paquete["urs"]), {}
    if not indice:
        return salida
    for u in ids:
        if u not in por_id:
            continue
        propias, vistas = rz.raices(por_id[u].get("texto")), set(consultadas.get(u) or [])
        afines = [(-len(propias & raices), k, pagina) for k, (pagina, raices) in enumerate(indice)
                  if pagina["ref"] not in vistas and len(propias & raices) >= LOGICA_AFINIDAD_MINIMA]
        if afines:
            salida[u] = [pagina for _n, _k, pagina in sorted(afines, key=lambda x: x[:2])]
    return salida


def _repartir(colas: list) -> list:
    """Refs hasta el tope de la tanda, alternando entre URS: la mejor de cada uno antes que la segunda de cualquiera."""
    refs_, suma = [], 0
    for k in range(max((len(c) for c in colas), default=0)):
        for cola in colas:
            if k >= len(cola) or cola[k]["ref"] in refs_ or suma + len(cola[k]["texto"]) > PAGINAS_MAX_CAR:
                continue
            refs_.append(cola[k]["ref"])
            suma += len(cola[k]["texto"])
    return refs_


def tandas_de_logica(ids: list, paquete: dict, consultadas: dict) -> list:
    """Las tandas «B01», «B02» de la segunda busqueda: los URS de `ids` (en ese orden) que tienen paginas candidatas, de a
    LOGICA_MAX_URS. Cada tanda guarda sus paginas y lo que cada URS ya habia consultado, para que quede igual si el trabajo se reanuda."""
    candidatas, por_id = candidatas_de_logica(ids, paquete, consultadas), fu_urs.por_id(paquete["urs"])
    con = [u for u in ids if u in candidatas]
    salida = []
    for k in range(LOGICA_MAX_TANDAS):
        trozo = con[k * LOGICA_MAX_URS:(k + 1) * LOGICA_MAX_URS]
        if not trozo:
            break
        clase = "funcional" if any(por_id[u]["clase"] == "funcional" for u in trozo) else "no_funcional"
        salida.append({"id": f"B{k + 1:02d}", "clase": clase, "grupo": "Lógica a confirmar", "items": trozo, "pasos": [], "existentes": [],
                       "modo": MODO_LOGICA, "paginas_logica": _repartir([candidatas[u] for u in trozo]),
                       "consultadas": {u: list(consultadas.get(u) or []) for u in trozo}})
    return salida


def interfaces_sin_tanda(paquete: dict) -> list:
    """[{"ref","nombre"}] de las interfaces de la ficha que ninguna tanda recibio (ningun URS las nombra)."""
    reparto = _reparto_interfaces(paquete, particionar(paquete))
    return [{"ref": i["ref"], "nombre": i["nombre"]} for i in (paquete.get("ficha") or {}).get("interfaces") or [] if i["ref"] not in reparto]


def verificar_particion(tandas: list, paquete: dict) -> None:
    """ValueError («item_repetido», «item_perdido», «item_ajeno» o «clase_mezclada»); nunca copia texto de las fuentes."""
    por_id = fu_urs.por_id(paquete["urs"])
    vistos = set()
    for t in tandas:
        for i in t.get("items") or []:
            if i in vistos:
                raise ValueError("item_repetido")
            vistos.add(i)
            if i not in por_id:
                raise ValueError("item_ajeno")
            if por_id[i]["clase"] != t.get("clase"):
                raise ValueError("clase_mezclada")
    if any(i not in vistos for i in por_id):
        raise ValueError("item_perdido")
