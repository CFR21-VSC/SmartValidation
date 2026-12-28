"""Redactor de URS: arma el documento URS por codigo a partir de los requisitos ya decididos por la persona.

El modelo solo aporto el texto de cada requisito; aca se numera (desde nextId del pack), se escribe la columna Fuente desde los
origenes verificados, se eligen norma y punto de los no funcionales con una tabla fija, y se arman portada, alcance, leyenda,
exclusiones, resumen y `requirementsSummary` desde datos del proyecto. Con un URS existente (`base`) se conserva todo lo que
ya hay: ni se renumera ni se reutiliza un id, y nunca se agrega a una tabla marcada fuera de alcance.
Funcion pura: no lee base de datos ni llama al modelo. Ningun mensaje de error copia texto de los requisitos ni de las fuentes.
"""
import copy
import importlib.util
import json
import os
import re
import sys
import threading
import unicodedata

from . import nombres_documentos
from . import mapeador_refs as refs_mapa, numeracion_secciones, redactor_afirmaciones as af

CRITICIDAD_COLOR = {"CRITICO": "#C0392B", "ALTO": "#E67E22", "MEDIO": "#717D8A"}
CRITICIDAD_ROTULO = {"CRITICO": "CRÍTICO", "ALTO": "ALTO", "MEDIO": "MEDIO"}
ETIQUETA_NORMA = {"ar-anmat-4159-anexo6": "ANMAT Pto.{p}", "eu-gmp-anexo11-2011": "EU Annex 11 §{p}", "us-fda-21cfr11": "21 CFR {p}"}
AZUL, GRIS = "#1F3C56", "#717D8A"
MARCA_FUERA = "fuera-del-alcance"
FICHA_ROTULO = {"roles_usuarios": "roles", "interfaces": "interfaces", "ia": "IA", "instalacion": "instalación"}
TITULO_FUNCIONALES, TITULO_NO_FUNCIONALES = "REQUERIMIENTOS FUNCIONALES", "REQUERIMIENTOS NO FUNCIONALES"
TITULO_FUERA = "REQUISITOS FUERA DEL ALCANCE DE ESTA VERSIÓN"
TITULO_FUERA_AGREGADOS = "REQUISITOS FUERA DEL ALCANCE — AGREGADOS EN ESTA REVISIÓN"
TITULO_RESUMEN = "RESUMEN ESTADÍSTICO DE REQUERIMIENTOS"
MARCO_NORMATIVO = "ANMAT 4159/2023 Anexo 6 | 21 CFR Part 11 | EU GMP Annex 11 | GAMP 5"
NOTA_VP_MAX = 140
_COLUMNAS_REQ = ["URS-ID", "Fuente", "El sistema DEBERÁ...", "Tipo", "Criticidad"]
_RE_ID = re.compile(r"URS(?:-NF)?-\d{3,4}", re.ASCII)
_RE_NUM_ID = re.compile(r"(URS(?:-NF)?)-(\d{3,4})", re.ASCII)
_RE_SECCION = re.compile(r"^\s*(?:(?:§|secci[oó]n|cap[ií]tulo|apartado)\s*)?(\d{1,3}(?:\.\d{1,3}){0,4})\.?(?=\s|$|[:\-–—)])",
                         re.IGNORECASE)
_RE_PREFIJO_GRUPO = re.compile(r"^\s*\d+(?:\.\d+)*\s*[.)\-:]?\s+")
_RUTA_TEMAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_urs_temas.json")


class ErrorDocumento(ValueError):
    """`razon` es un codigo cerrado; el mensaje nunca repite texto de los requisitos ni de las fuentes."""

    def __init__(self, razon: str):
        super().__init__(razon)
        self.razon = razon


# ── Catalogo normativo y tabla tema -> punto ─────────────────────────────────

_MOTOR_LOCK = threading.Lock()
_NORMATIVA = None


def _cargar_normativa():
    """Modulo analytics-service/app/normativa.py (sin dependencias del resto del motor) cargado una sola vez. En el repo esta
    un nivel arriba de SMART_Validation/; en la imagen de deploy, en ROOT/analytics-service/."""
    global _NORMATIVA
    with _MOTOR_LOCK:
        if _NORMATIVA is not None:
            return _NORMATIVA
        raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for base in (os.path.join(raiz, "analytics-service"), os.path.join(os.path.dirname(raiz), "analytics-service")):
            ruta = os.path.join(base, "app", "normativa.py")
            if os.path.isfile(ruta):
                spec = importlib.util.spec_from_file_location("redactor_urs_normativa", ruta)
                mod = importlib.util.module_from_spec(spec)
                sys.modules["redactor_urs_normativa"] = mod
                try:
                    spec.loader.exec_module(mod)
                except Exception:
                    sys.modules.pop("redactor_urs_normativa", None)
                    raise ErrorDocumento("catalogo_no_disponible") from None
                _NORMATIVA = mod
                return mod
        raise ErrorDocumento("catalogo_no_disponible")


def normativa():
    return _cargar_normativa()


def _temas() -> dict:
    with open(_RUTA_TEMAS, encoding="utf-8") as f:
        return {k: v for k, v in json.load(f).items() if not k.startswith("_")}


def norma_y_punto(tema: str):
    """(id de norma, punto) del tema, o None si es «ninguno». Solo normas confirmadas y puntos que existen en el catalogo."""
    if tema == "ninguno":
        return None
    t = _temas().get(tema)
    if t is None:
        raise ErrorDocumento("tema_desconocido")
    try:
        norma = normativa().norma(t["norma"])
        ok = norma.get("estado") == "confirmada" and normativa().punto_existe(t["norma"], t["punto"])
    except (KeyError, OSError, ValueError):
        raise ErrorDocumento("catalogo_no_disponible") from None
    if not ok:
        raise ErrorDocumento("norma_no_confirmada")
    return t["norma"], t["punto"]


def grupo_de_tema(tema: str) -> str:
    t = _temas().get(tema)
    if t is None:
        raise ErrorDocumento("tema_desconocido")
    return t["grupo"]


def _cita_norma(tema: str):
    par = norma_y_punto(tema)
    if par is None:
        return None
    etiqueta = ETIQUETA_NORMA.get(par[0])
    if etiqueta is None:
        raise ErrorDocumento("norma_sin_etiqueta")
    return etiqueta.format(p=par[1])


# ── Criticidad y columna Fuente ──────────────────────────────────────────────

def criticidad_sugerida(req: dict, hlra: dict):
    """(valor, «hlra»|«modelo»): si el requisito apunta a una funcion del HLRA que trae criticidad, manda el HLRA."""
    ref = req.get("hlra_ref")
    if ref:
        for f in hlra.get("funciones") or []:
            if f.get("ref") == ref and f.get("criticidad") in CRITICIDAD_COLOR:
                return f["criticidad"], "hlra"
    return req["criticidad_propuesta"], "modelo"


def _item_por_ref(paquete: dict) -> dict:
    return {i["ref"]: (d, i) for d in paquete["documentos"] for i in d["items"]}


FRASE_CARENCIA = "Surge de una carencia documentada"


def columna_fuente(origenes: list, paquete: dict, tema: str = "ninguno", carencia: bool = False) -> str:
    """«MAN §4.2 (pág. 37)» o «MAN pág. 37» (sin seccion reconocible); «Mapa P7»; «Ficha: roles»; separados por « | ». En los no
    funcionales agrega la cita normativa que elige el codigo."""
    por_ref = _item_por_ref(paquete)
    partes = []
    for o in origenes:
        if o["tipo"] == "manual":
            if o["ref"] not in por_ref:
                raise ErrorDocumento("origen_inexistente")
            doc, it = por_ref[o["ref"]]
            m = _RE_SECCION.match(it.get("seccion") or "")
            pag = it.get("pagina")
            pag = pag if isinstance(pag, int) and not isinstance(pag, bool) else None
            if m:
                partes.append(f"{doc['sigla']} §{m.group(1)}" + (f" (pág. {pag})" if pag is not None else ""))
            else:
                partes.append(f"{doc['sigla']} pág. {pag}" if pag is not None else str(doc["sigla"]))
        elif o["tipo"] == "mapa":
            if not any(p["id"] == o["ref"] for p in paquete["mapa"]["pasos"]):
                raise ErrorDocumento("origen_inexistente")
            ref = refs_mapa.canonica(o["ref"])
            partes.append(refs_mapa.a_texto(ref, True) if paquete.get("calificado") and ref else f"Mapa {o['ref']}")
        elif o["tipo"] == "ficha":
            grupo = o["ref"].partition(".")[0]
            partes.append("Ficha: " + FICHA_ROTULO.get(grupo, grupo))
        else:
            raise ErrorDocumento("origen_inexistente")
    cita = _cita_norma(tema)
    if cita:
        partes.append(cita)
    if carencia:
        partes.append(FRASE_CARENCIA)
    unicos = []
    for p in partes:
        if p not in unicos:
            unicos.append(p)
    return " | ".join(unicos)


# ── Numeracion ───────────────────────────────────────────────────────────────

def _numero(nextid: str, prefijo: str) -> int:
    m = _RE_NUM_ID.fullmatch(nextid or "")
    if m is None or m.group(1) != prefijo:
        raise ErrorDocumento("inventario_invalido")
    return int(m.group(2))


def _grupo_de(r: dict) -> str:
    """El grupo con que sale en el documento: el del tema en los no funcionales, el del requisito en los funcionales."""
    return grupo_de_tema(r["tema"]) if r["clase"] == "no_funcional" else r["grupo"].strip()


def _orden_estable(requisitos: list) -> list:
    """Por clase (funcionales primero) y, dentro de cada una, por grupo (el mismo con que se arma la tabla) en orden de
    aparicion; conserva el orden de tanda. Asi los ids crecen de arriba hacia abajo en cada tabla."""
    primera = {}
    for r in requisitos:
        primera.setdefault((r["clase"], _grupo_de(r)), len(primera))
    return sorted(requisitos, key=lambda r: (r["clase"] != "funcional", primera[(r["clase"], _grupo_de(r))]))


def numerar(requisitos: list, inventario: dict, ocupados) -> dict:
    """{req_id: «URS-0NN» | «URS-NF-0NN»} desde nextId de a 1 en orden estable; nunca un id de `ocupados`."""
    ocupados = set(ocupados or ())
    ids, siguiente = {}, {}
    usadas = {r["clase"] for r in requisitos}
    for clase, prefijo in (("funcional", "URS"), ("no_funcional", "URS-NF")):
        if clase in usadas:
            siguiente[clase] = (prefijo, _numero((inventario.get(prefijo) or {}).get("nextId"), prefijo))
    for r in _orden_estable(requisitos):
        prefijo, n = siguiente[r["clase"]]
        while f"{prefijo}-{n:03d}" in ocupados:
            n += 1
        ids[r["req_id"]] = f"{prefijo}-{n:03d}"
        ocupados.add(ids[r["req_id"]])
        siguiente[r["clase"]] = (prefijo, n + 1)
    return ids


# ── Lectura del documento ────────────────────────────────────────────────────

def _txt(c) -> str:
    if isinstance(c, dict):
        c = c.get("text")
    return "" if c is None else str(c).strip()


def _norm(t) -> str:
    base = unicodedata.normalize("NFKD", str(t or "").casefold())
    return " ".join("".join(c for c in base if not unicodedata.combining(c)).split())


def _es_fuera(sec) -> bool:
    return isinstance(sec, dict) and sec.get("tipo") == "tabla" and _norm(sec.get("alcanceRequisitos")) == MARCA_FUERA


def _recorrer(doc: dict):
    """(seccion, fila, subheader_vigente, es_fuera) de cada fila con un id de requisito en col 0 de las tablas del URS."""
    for sec in doc.get("secciones") or []:
        if not isinstance(sec, dict) or sec.get("tipo") != "tabla":
            continue
        grupo = None
        for f in sec.get("filas") or []:
            if isinstance(f, dict) and "subheader" in f:
                grupo = str(f["subheader"])
            elif isinstance(f, list) and f and _RE_ID.fullmatch(_txt(f[0]).upper()):
                yield sec, f, grupo, _es_fuera(sec)


def existentes_de(doc) -> list:
    """[{id, grupo, texto}] de los requisitos que ya tiene un URS (los de tablas fuera de alcance incluidos), en orden de aparicion.
    El grupo es el subencabezado sin su numeracion; solo lectura: sirve para que el modelo no repita lo que ya esta."""
    if not isinstance(doc, dict):
        return []
    return [{"id": _txt(f[0]).upper(), "grupo": _RE_PREFIJO_GRUPO.sub("", g).strip() if g else "",
             "texto": _txt(f[2]) if len(f) > 2 else ""} for _s, f, g, _x in _recorrer(doc)]


def ids_del_documento(doc: dict) -> set:
    return {_txt(f[0]).upper() for _s, f, _g, _x in _recorrer(doc)}


def _criticidad_de_celda(c) -> str:
    t = _norm(_txt(c)).upper()
    return {"CRITICO": "CRITICO", "CRITICA": "CRITICO", "ALTO": "ALTO", "ALTA": "ALTO", "MEDIO": "MEDIO", "MEDIA": "MEDIO"}.get(t, "")


def resumen_de(documento: dict) -> dict:
    """Recuenta total, functional, nonFunctional, mandatory, desirable, critical, high, medium, functionalIds,
    nonFunctionalIds, identified, outOfScope y outOfScopeIds desde las tablas del documento (lo que cuenta es lo que esta)."""
    fun, nf, fuera = [], [], []
    m = d = cri = alt = med = 0
    for _s, f, _g, es_fuera in _recorrer(documento):
        ident = _txt(f[0]).upper()
        if es_fuera:
            fuera.append(ident)
            continue
        (nf if ident.startswith("URS-NF-") else fun).append(ident)
        tipo = _txt(f[3]).upper() if len(f) > 3 else ""
        m, d = m + (tipo == "M"), d + (tipo == "D")
        c = _criticidad_de_celda(f[4]) if len(f) > 4 else ""
        cri, alt, med = cri + (c == "CRITICO"), alt + (c == "ALTO"), med + (c == "MEDIO")
    total = len(fun) + len(nf)
    return {"total": total, "functional": len(fun), "nonFunctional": len(nf), "mandatory": m, "desirable": d, "critical": cri,
            "high": alt, "medium": med, "functionalIds": fun, "nonFunctionalIds": nf, "identified": total + len(fuera),
            "outOfScope": len(fuera), "outOfScopeIds": fuera}


# ── Filas y secciones ────────────────────────────────────────────────────────

def _fila(ident: str, fuente: str, texto: str, tipo: str, crit: str) -> list:
    nf = ident.startswith("URS-NF-")
    celda_id = {"text": ident, "bold": True, "color": AZUL}
    if nf:
        celda_id["fontSize"] = 8
    t = texto.strip()
    return [celda_id, {"text": fuente, "italics": True, "fontSize": 8}, t[:1].lower() + t[1:],
            {"text": tipo, "bold": True, "alignment": "center", "color": AZUL if tipo == "M" else GRIS},
            {"text": CRITICIDAD_ROTULO[crit], "bold": True, "alignment": "center", "color": CRITICIDAD_COLOR[crit]}]


def _validar(requisitos: list) -> None:
    claves = {"req_id", "clase", "grupo", "texto", "origenes", "tipo", "criticidad", "tema", "nota_ref", "fuera_alcance"}      # `carencia` es opcional
    vistos = set()
    for r in requisitos:
        if (not isinstance(r, dict) or not claves <= set(r) or not isinstance(r["req_id"], str) or r["req_id"] in vistos
                or r["clase"] not in ("funcional", "no_funcional") or r["tipo"] not in ("M", "D")
                or r["criticidad"] not in CRITICIDAD_COLOR or not isinstance(r["texto"], str) or not r["texto"].strip()
                or not isinstance(r["grupo"], str) or not r["grupo"].strip() or not isinstance(r["origenes"], list)
                or not r["origenes"] or not isinstance(r["fuera_alcance"], bool)
                or (r["clase"] == "no_funcional") == (r["tema"] == "ninguno")):
            raise ErrorDocumento("requisito_invalido")
        vistos.add(r["req_id"])


def _ref_gap(g: dict) -> str:
    """«HLRA §13 GAP-001»: el numero es la posicion real de la tarjeta en el HLRA; sin dato se cita solo el id (no se inventa)."""
    n = g.get("seccion")
    return f"HLRA §{n} {g['id']}" if isinstance(n, int) and not isinstance(n, bool) else f"HLRA {g['id']}"


def _nota(r: dict, paquete: dict) -> str:
    nota = r.get("nota_ref") or ""
    gap = next((g for g in paquete["hlra"]["gaps"] if g["id"] == nota), None) if re.fullmatch(r"GAP-\d{1,4}", nota) else None
    if gap:
        return f" (Ver {_ref_gap(gap)}.)"
    m = re.fullmatch(r"VP:([1-9]\d{0,2})", nota)
    lim = (paquete.get("vp") or {}).get("limitaciones") or []
    if m and int(m.group(1)) <= len(lim):
        return f" (Limitación declarada en el VP: {lim[int(m.group(1)) - 1][:NOTA_VP_MAX].rstrip(' .;:,')}.)"
    return ""


def _filas_con_grupos(requisitos: list, ids: dict, paquete: dict, prefijo_seccion: int):
    """[subheader, fila, ...] de un conjunto de requisitos, agrupados en orden de aparicion."""
    grupos, orden = {}, []
    for r in _orden_estable(requisitos):
        g = _grupo_de(r)
        if g not in grupos:
            grupos[g] = []
            orden.append(g)
        grupos[g].append(r)
    filas = []
    for n, g in enumerate(orden, 1):
        filas.append({"subheader": f"{prefijo_seccion}.{n} {g}"})
        for r in grupos[g]:
            filas.append(_fila(ids[r["req_id"]], columna_fuente(r["origenes"], paquete, r["tema"], bool(r.get("carencia"))),
                               r["texto"].strip() + _nota(r, paquete), r["tipo"], r["criticidad"]))
    return filas


def _filas_puntos(puntos: list, paquete: dict) -> list:
    return [[" ".join(p["texto"].split()), columna_fuente(p["origenes"], paquete)] for p in puntos]


def _tabla_puntos(filas: list) -> dict:
    """Los puntos abiertos: lo que las fuentes dicen distinto y el documento no resuelve. Una tabla comun (sin tipos de seccion nuevos)."""
    return {"tipo": "tabla", "titulo": af.TITULO_PUNTOS, "intro": af.INTRO_PUNTOS, "columnas": ["Punto abierto", "Fuentes"],
            "widths": [330, 125], "filas": filas}


def _agregar_puntos_a_base(doc: dict, puntos: list, paquete: dict) -> None:
    """Suma los puntos que la tabla aun no tiene (mismo texto normalizado = el mismo punto) y la crea si no existe."""
    filas = _filas_puntos(puntos, paquete)
    secs = doc.setdefault("secciones", [])
    tabla = next((s for s in secs if isinstance(s, dict) and s.get("tipo") == "tabla" and _norm(s.get("titulo")) == _norm(af.TITULO_PUNTOS)), None)
    if tabla is not None:
        tabla.setdefault("filas", [])
        ya = {_norm(_txt(f[0])) for f in tabla["filas"] if isinstance(f, list) and f}
        for f in filas:
            if _norm(f[0]) not in ya:
                ya.add(_norm(f[0]))
                tabla["filas"].append(f)
        return
    pos = next((k + 1 for k in range(len(secs) - 1, -1, -1) if isinstance(secs[k], dict) and secs[k].get("tipo") == "tabla"
                and (_es_fuera(secs[k]) or _norm(secs[k].get("titulo")) == _norm(TITULO_NO_FUNCIONALES))), len(secs))
    secs.insert(pos, _tabla_puntos(filas))


def _tabla_req(titulo: str, filas: list, widths: list, intro: str = None, marca: bool = False) -> dict:
    t = {"tipo": "tabla", "titulo": titulo}
    if marca:
        t["alcanceRequisitos"] = MARCA_FUERA
    if intro is not None:
        t["intro"] = intro
    t.update({"compact": True, "columnas": list(_COLUMNAS_REQ), "widths": widths, "filas": filas})
    return t


def _stack_resumen(res: dict, por_modulo: dict) -> list:
    def t(texto, **kw):
        return {"text": texto, "fontSize": 9, **kw}
    tipo = {"stack": [t(f"Mandatory (M): {res['mandatory']}", bold=True, margin=[0, 0, 0, 4]),
                      t(f"Desirable (D): {res['desirable']}", margin=[0, 0, 0, 4]),
                      t(f"Total funcionales: {res['functional']}", bold=True, margin=[0, 0, 0, 4]),
                      t(f"No funcionales: {res['nonFunctional']} (NF)", margin=[0, 0, 0, 8]),
                      {"canvas": [{"type": "line", "x1": 0, "y1": 0, "x2": 130, "y2": 0, "lineWidth": 0.5, "lineColor": "#D0D5DB"}]},
                      {"text": f"TOTAL: {res['total']} URS", "bold": True, "fontSize": 10, "color": AZUL, "margin": [0, 6, 0, 0]}]}
    crit = {"stack": [t(f"CRÍTICO: {res['critical']}", color="#C0392B", bold=True, margin=[0, 0, 0, 4]),
                      t(f"ALTO: {res['high']}", color="#E67E22", bold=True, margin=[0, 0, 0, 4]),
                      t(f"MEDIO: {res['medium']}", color=GRIS, bold=True)]}
    mods = {"stack": [t(f"{g}: {n}", margin=[0, 0, 0, 3]) for g, n in por_modulo.items()] or [t("—")]}
    return [tipo, crit, mods]


def _por_modulo(documento: dict) -> dict:
    out = {}
    for _s, _f, g, es_fuera in _recorrer(documento):
        if es_fuera:
            continue
        nombre = _RE_PREFIJO_GRUPO.sub("", g or "Sin grupo").strip() or "Sin grupo"
        out[nombre] = out.get(nombre, 0) + 1
    return out


def _unir_documentos_fuente(extras: dict, codigos: list) -> None:
    actual = [x.strip() for x in str(extras.get("Documentos fuente") or "").split("|") if x.strip()]
    for c in codigos:
        if not any(a.split(" v")[0] == c for a in actual):
            actual.append(c)
    extras["Documentos fuente"] = " | ".join(actual)


def _codigos_usados(requisitos: list, paquete: dict) -> list:
    """Codigos de los documentos que originaron al menos un requisito, en el orden del paquete."""
    por_ref = _item_por_ref(paquete)
    usados = {por_ref[o["ref"]][0]["codigo"] for r in requisitos for o in r["origenes"] if o["tipo"] == "manual" and o["ref"] in por_ref}
    return [d["codigo"] for d in paquete["documentos"] if d["codigo"] in usados]


def _refrescar(documento: dict, paquete: dict, codigos: list) -> dict:
    """Recalcula desde las tablas: requirementsSummary, el total de `extras`, los documentos fuente y el resumen estadistico."""
    res = resumen_de(documento)
    documento["requirementsSummary"] = res
    extras = documento.setdefault("document", {}).setdefault("extras", {})
    extras["Total de requerimientos"] = (f"{res['total']} requerimientos ({res['functional']} Funcionales + "
                                         f"{res['nonFunctional']} No Funcionales)"
                                         + (f"; {res['outOfScope']} fuera del alcance de esta versión" if res["outOfScope"] else ""))
    _unir_documentos_fuente(extras, codigos)
    for sec in documento.get("secciones") or []:
        if isinstance(sec, dict) and sec.get("tipo") == "tabla" and _norm(sec.get("titulo")) == _norm(TITULO_RESUMEN):
            sec["filas"] = [_stack_resumen(res, _por_modulo(documento))]
    return documento


def _tabla_de_requisitos(doc: dict, titulo: str, no_funcional: bool):
    """La tabla donde ya estan los requisitos de esa clase (por las filas con id URS / URS-NF, sin mirar el titulo y sin contar las
    marcadas fuera de alcance); si no tiene filas todavia, la de ese titulo."""
    por_titulo = None
    for s in doc.get("secciones") or []:
        if not isinstance(s, dict) or s.get("tipo") != "tabla" or _es_fuera(s):
            continue
        for f in s.get("filas") or []:
            if isinstance(f, list) and f and _RE_ID.fullmatch(_txt(f[0]).upper()) and _txt(f[0]).upper().startswith("URS-NF-") == no_funcional:
                return s
        if por_titulo is None and _norm(s.get("titulo")) == _norm(titulo):
            por_titulo = s
    return por_titulo


def _insertar_en_base(tabla: dict, requisitos: list, ids: dict, paquete: dict, prefijo_seccion: int) -> None:
    """Agrega las filas al final de su grupo (o un grupo nuevo al final de la tabla). No toca ninguna fila existente."""
    filas = tabla.setdefault("filas", [])
    grupos = {}
    for r in _orden_estable(requisitos):
        grupos.setdefault(_grupo_de(r), []).append(r)
    for g, rs in grupos.items():
        nuevas = [_fila(ids[r["req_id"]], columna_fuente(r["origenes"], paquete, r["tema"], bool(r.get("carencia"))), r["texto"].strip() + _nota(r, paquete),
                        r["tipo"], r["criticidad"]) for r in rs]
        inicio = next((k for k, f in enumerate(filas) if isinstance(f, dict) and "subheader" in f
                       and _norm(_RE_PREFIJO_GRUPO.sub("", str(f["subheader"]))) == _norm(g)), None)
        if inicio is None:
            menores = [int(m.group(1)) for f in filas if isinstance(f, dict) and "subheader" in f
                       for m in [re.match(r"\s*\d+\.(\d+)", str(f["subheader"]))] if m]
            filas.append({"subheader": f"{prefijo_seccion}.{max(menores, default=0) + 1} {g}"})
            filas.extend(nuevas)
        else:
            fin = next((k for k in range(inicio + 1, len(filas)) if isinstance(filas[k], dict) and "subheader" in filas[k]), len(filas))
            filas[fin:fin] = nuevas


def _prefijo_seccion(doc: dict, tabla: dict) -> int:
    """Numero que el renderer le da a la seccion de la tabla: de ahi cuelga el «N.M» de sus subencabezados."""
    n = numeracion_secciones.numero_de(doc, tabla)
    if n is None:
        raise ErrorDocumento("requisito_invalido")
    return n


# ── Secciones de texto (solo en un documento nuevo) ──────────────────────────

def _lista_texto(xs: list) -> str:
    return "; ".join(xs)


_SEC = "\x00SEC"       # marca del numero de seccion; _numerar_subtitulos la reemplaza por la posicion real


def _numerar_subtitulos(secs: list) -> None:
    """Reemplaza las marcas por el numero real de la seccion contenedora (misma regla que el renderer): el «N.M» de
    ALCANCE, de los subencabezados de cada tabla de requisitos y las referencias a la seccion de requerimientos funcionales."""
    nums = numeracion_secciones.secciones_numeradas(secs, "URS")
    n_func = next(n for sec, n in nums if isinstance(sec, dict) and sec.get("titulo") == TITULO_FUNCIONALES)
    for sec, n in nums:
        if not isinstance(sec, dict) or n is None:
            continue
        if sec.get("tipo") == "lista-incluido-excluido":
            for clave in ("subIncluido", "subExcluido"):
                if sec.get(clave):
                    sec[clave] = re.sub(r"^\s*\d+\.(\d+)", lambda m: f"{n}.{m.group(1)}", sec[clave])
        for f in sec.get("filas") or []:
            if isinstance(f, dict) and isinstance(f.get("subheader"), str):
                f["subheader"] = f["subheader"].replace(_SEC, str(n))
    _reemplazar(secs, "\x00FUNC", str(n_func))


def _reemplazar(x, marca: str, valor: str):
    if isinstance(x, list):
        for i, v in enumerate(x):
            x[i] = _reemplazar(v, marca, valor)
    elif isinstance(x, dict):
        for k, v in x.items():
            x[k] = _reemplazar(v, marca, valor)
    elif isinstance(x, str):
        return x.replace(marca, valor)
    return x


def _secciones_nuevas(requisitos: list, paquete: dict, ids: dict, meta: dict, nombre: str, puntos=()) -> list:
    en_alcance = [r for r in requisitos if not r["fuera_alcance"]]
    fuera = [r for r in requisitos if r["fuera_alcance"]]
    funcionales = [r for r in en_alcance if r["clase"] == "funcional"]
    nfs = [r for r in en_alcance if r["clase"] == "no_funcional"]
    modulos = []
    for r in _orden_estable([r for r in requisitos if r["clase"] == "funcional"]):
        g = r["grupo"].strip()
        if g not in modulos:
            modulos.append(g)
    codigos = [d["codigo"] for d in paquete["documentos"]]
    hl, ficha = paquete["hlra"], paquete.get("ficha") or {}

    excluidos = []
    for d in paquete["documentos"]:
        for i in d["items"]:
            if i["decision"] == "no_usa":
                excluidos.append(f"{i['nombre']} — {i['motivo']}" if i.get("motivo") else str(i["nombre"]))
    incluido = [f"Módulos del sistema: {_lista_texto(modulos)}." if modulos else "Funcionalidad descrita en la documentación del sistema."]
    if nfs:
        incluido.append("Requerimientos no funcionales: " + _lista_texto(list(dict.fromkeys(grupo_de_tema(r["tema"]) for r in nfs))) + ".")
    if ficha.get("roles_usuarios"):
        incluido.append("Roles de usuario: " + _lista_texto([x["rol"] for x in ficha["roles_usuarios"] if x.get("rol")]) + ".")

    definiciones = [
        ["Requerimiento (M)", "Mandatory — Obligatorio. El sistema DEBE cumplirlo sin excepción. Fallo = NC crítica o mayor."],
        ["Requerimiento (D)", "Desirable — Deseable. El sistema debería cumplirlo. Fallo = NC menor o desviación aceptable."],
        ["Criticidad CRÍTICA / ALTA / MEDIA", "Impacto que tiene sobre la calidad, la integridad de los datos o la seguridad del paciente que el requerimiento falle."],
        ["Trazabilidad", "Vinculación de cada requerimiento con su caso de prueba y con el resultado de la ejecución."]]
    definiciones += [[g, f"Módulo funcional del sistema; agrupa los requerimientos de su apartado de la sección \x00FUNC."] for g in modulos]

    roles = [[x.get("rol", "—"), (f"{x['cantidad']} usuarios" if x.get("cantidad") is not None else "—"),
              "Según la ficha del sistema"] for x in ficha.get("roles_usuarios") or []] or [["—", "No declarado en la ficha del sistema", "—"]]
    interfaces = ficha.get("interfaces") or []
    integraciones = ("Interfaces declaradas en la ficha del sistema: " + _lista_texto(
        [f"{x.get('nombre', '—')} ({x.get('sentido', 'sentido sin definir')})" for x in interfaces]) + "."
                     if interfaces else "No se declararon interfaces con otros sistemas en la ficha del sistema.")

    def lista_crit(c):
        nombres = [f["funcion"] for f in hl["funciones"] if f["criticidad"] == c]
        return _lista_texto(nombres) if nombres else "Ninguna función del HLRA con esta criticidad."
    leyenda_crit = [[{"text": t, "color": col, "bold": True, "fillColor": "#FFF8DC"}, {"text": lista_crit(c), "fillColor": "#FFF8DC"}]
                    for t, col, c in (("Criticidad CRÍTICA", "#C0392B", "CRITICO"), ("Criticidad ALTA", "#E67E22", "ALTO"),
                                      ("Criticidad MEDIA", GRIS, "MEDIO"))]

    exclusiones = [[g["titulo"], "Hallazgo del HLRA" + (f" ({g['severidad']})" if g.get("severidad") else "")
                    + (f"; norma: {g['norma']}" if g.get("norma") else "") + ". El control compensatorio figura en el HLRA.",
                    _ref_gap(g)] for g in hl["gaps"]] or [["Ninguna", "El HLRA no registra hallazgos que excluyan funcionalidad.", "HLRA"]]

    referencias = [[f"{d['codigo']}" + (f" v{d['version']}" if d.get("version") else ""), d.get("titulo") or "Documento fuente del sistema"]
                   for d in paquete["documentos"]]
    referencias += [["HLRA del paquete de validación", nombres_documentos.es("HLRA")]]
    if paquete.get("vp") is not None:
        referencias.append(["VP del paquete de validación", "Plan de Validación"])
    referencias += [["Disposición ANMAT 4159/2023, Anexo 6", "Sistemas informatizados"], ["ISPE GAMP 5 (2.ª edición)", "A Risk-Based Approach to Compliant GxP Computerized Systems"],
                    ["ICH Q9(R1)", "Quality Risk Management"], ["21 CFR Part 11", "Electronic Records; Electronic Signatures"],
                    ["EU GMP Annex 11", "Computerised Systems"]]

    secs = [
        {"tipo": "texto", "titulo": "PROPÓSITO", "bloques": [
            {"texto": f"El presente documento especifica los requerimientos de usuario (URS) de {nombre}. Define de forma verificable "
                      "y trazable qué debe hacer el sistema desde la perspectiva del usuario y sirve como base para el protocolo de "
                      "calificación operacional (POQ) y la matriz de requerimientos regulatorios (RRM)."},
            {"texto": "Los requerimientos se extrajeron de la documentación del sistema (manuales y procedimientos) y del mapa del "
                      "proceso confirmado por el responsable; no se inventan. Cada uno indica su fuente en la columna «Fuente»."}]},
        {"tipo": "lista-incluido-excluido", "titulo": "ALCANCE", "subIncluido": "2.1 Incluido", "incluido": incluido,
         "subExcluido": "2.2 Excluido", "excluido": excluidos or ["Sin exclusiones declaradas en el levantamiento de los documentos fuente."]},
        {"tipo": "tabla", "titulo": "RESPONSABILIDADES", "columnas": ["Rol", "Responsabilidad en este URS"], "widths": [160, 295], "filas": [
            ["Process Owner", "Validar que los requerimientos reflejan el uso real y esperado del sistema. Aprobar el URS antes de generar el POQ."],
            ["Validador", "Revisar el borrador, confirmar tipo y criticidad de cada requerimiento y asegurar su verificabilidad."],
            ["QA / Revisor Regulatorio", "Verificar la coherencia con el HLRA, el VP y el marco normativo aplicable."],
            ["Ejecutor de OQ", "Verificar cada requerimiento en la calificación operacional."]]},
        {"tipo": "tabla", "titulo": "DEFINICIONES", "columnas": ["Término", "Definición"], "widths": [125, 330], "filas": definiciones},
        {"tipo": "texto", "titulo": "CONTEXTO DEL SISTEMA", "contenido": "Descripción general del sistema bajo validación, sus usuarios e integraciones."},
        {"tipo": "subseccion", "titulo": "5.1 Descripción General",
         "intro": f"{nombre[:1].upper() + nombre[1:]} se valida bajo la categoría GAMP {paquete['gamp']}. Su funcionalidad se agrupa en: "
                  + (_lista_texto(modulos) if modulos else "los apartados de la sección \x00FUNC") + "."},
        {"tipo": "subseccion", "titulo": "5.2 Usuarios del Sistema"},
        {"tipo": "tabla", "columnas": ["Rol", "Perfil", "Acciones principales"], "widths": [110, 165, 180], "filas": roles},
        {"tipo": "subseccion", "titulo": "5.3 Integraciones con Otros Sistemas", "intro": integraciones},
        {"tipo": "tabla", "titulo": "LEYENDA DE LA TABLA DE REQUERIMIENTOS", "columnas": ["Campo", "Valores posibles", "Significado"],
         "widths": [85, 175, 195], "filas": [
             ["Tipo", "M = Mandatorio | D = Deseable", "Obligatoriedad del requerimiento"],
             ["Criticidad", "CRÍTICO | ALTO | MEDIO", "Impacto en seguridad/integridad GxP si el requerimiento falla"],
             ["Fuente", "MAN §X.X | SOP-USO §X.X | SOP-ADM §X.X | Mapa Pn | Ficha", "Sección exacta del documento fuente que respalda el requerimiento"]]},
        {"tipo": "tabla", "noHeader": True, "compact": True, "widths": [120, 335], "filas": leyenda_crit},
        _tabla_req(TITULO_FUNCIONALES, _filas_con_grupos(funcionales, ids, paquete, _SEC), [50, 80, 220, 30, 75],
                   intro="Todos los requerimientos listados a continuación fueron extraídos de la documentación del sistema "
                         f"({_lista_texto(codigos)}) y del mapa del proceso confirmado. La fuente exacta se indica en la columna 'Fuente'."),
        _tabla_req(TITULO_NO_FUNCIONALES, _filas_con_grupos(nfs, ids, paquete, _SEC), [55, 80, 215, 30, 75])]
    if fuera:
        secs.append(_tabla_req(TITULO_FUERA, [
            _fila(ids[r["req_id"]], columna_fuente(r["origenes"], paquete, r["tema"], bool(r.get("carencia"))), r["texto"].strip() + _nota(r, paquete), r["tipo"],
                  r["criticidad"]) for r in _orden_estable(fuera)], [50, 80, 220, 30, 75], marca=True,
            intro=f"Los siguientes {len(fuera)} requisitos se retiran del alcance de esta validación por decisión de quien revisó el URS. "
                  "Conservan su identificador y su texto."))
    if puntos:
        secs.append(_tabla_puntos(_filas_puntos(puntos, paquete)))
    secs += [
        {"tipo": "tabla", "titulo": "EXCLUSIONES EXPLÍCITAS", "intro": "Los siguientes elementos NO son requerimientos del sistema en la versión bajo validación:",
         "columnas": ["Funcionalidad excluida", "Justificación", "Referencia"], "widths": [165, 200, 90], "filas": exclusiones},
        {"tipo": "tabla", "titulo": "CRITERIOS DE ACEPTACIÓN DEL URS", "columnas": ["#", "Criterio", "Verificación"], "widths": [25, 290, 140], "filas": [
            ["1", "El 100% de los URS tipo Mandatory (M) con criticidad CRÍTICA tienen al menos 1 test case asociado en el POQ", "Matriz de trazabilidad URS"],
            ["2", "El 100% de los URS tipo Mandatory (M) con criticidad ALTA tienen al menos 1 test case asociado en el POQ", "Matriz de trazabilidad URS"],
            ["3", "Los URS tipo Desirable (D) tienen al menos 1 TC o una justificación documentada", "POQ / Sección de exclusiones"],
            ["4", "Cada URS tiene fuente documental citada verificable", "Columna 'Fuente' de este URS"],
            ["5", "100% de los URS con resultado PASA al finalizar la OQ → Sistema APROBADO para producción", "ROQ — Informe Final"]]},
        {"tipo": "tabla", "titulo": TITULO_RESUMEN, "columnas": ["Por tipo", "Por criticidad", "Por módulo"], "widths": [140, 120, 195], "filas": []},
        {"tipo": "tabla", "titulo": "REFERENCIAS", "columnas": ["Código / Referencia", "Título"], "widths": [180, 275], "filas": referencias}]
    _numerar_subtitulos(secs)
    return secs


def _documento_nuevo(paquete: dict, meta: dict, nombre: str) -> dict:
    pkg = {"code": "", "systemName": "", "systemVersion": "", "systemSubtitle": "", "client": "",
           "qmsLabel": "Sistema de Gestión de Calidad GxP", "year": None}
    pkg.update(meta.get("package") or {})
    return {
        "schemaVersion": "1.0", "type": "URS", "package": pkg,
        "document": {"code": meta["codigo"], "titleEs": "ESPECIFICACIÓN DE REQUERIMIENTOS DE USUARIO",
                     "titleEn": "USER REQUIREMENTS SPECIFICATION (URS)", "headerTitle": "Especificación de Requerimientos de Usuario (URS)",
                     "version": meta["version"], "issueDate": meta["fecha"], "status": "Borrador",
                     "processOwner": meta["proceso_owner"], "gampCategory": f"GAMP {paquete['gamp']}",
                     "normativeFramework": MARCO_NORMATIVO,
                     "extras": {"Total de requerimientos": "", "Documentos fuente": ""}},
        "controlCambios": [{"version": meta["version"], "fecha": meta["fecha"], "autor": meta["autor"],
                            "descripcion": "Versión inicial."}],
        "matrizAprobaciones": [{"rol": r, "nombre": "", "iniciales": "", "fecha": ""}
                               for r in ("Redactor (Validador)", "Revisor (Process Owner)", "Aprobador (Gerente QA)")],
        "trazabilidad": {"recibeDe": ["HLRA", "VP"], "alimentaA": ["RRM", "MTR", "POQ"]}}


def armar(requisitos: list, paquete: dict, *, inventario: dict, base, meta: dict, puntos=None) -> dict:
    """{"documento", "ids": {req_id: id}, "resumen"}. `requisitos`: {req_id, clase, grupo, texto, origenes, tipo M|D, criticidad,
    tema, nota_ref, fuera_alcance}, ya confirmados. `puntos`: [{texto, origenes}] que las fuentes dejan abiertos (tabla «PUNTOS ABIERTOS»;
    en un URS existente se suman a la que ya tenga, sin repetir). `meta`: {codigo, version, fecha, autor, proceso_owner} (y `package` opcional).
    No muta ninguna entrada."""
    requisitos = copy.deepcopy(requisitos)
    puntos = copy.deepcopy(list(puntos or []))
    _validar(requisitos)
    ocupados = ids_del_documento(base) if base is not None else set()
    for prefijo in ("URS", "URS-NF"):
        ocupados |= set((inventario.get(prefijo) or {}).get("existing") or [])
    ids = numerar(requisitos, inventario, ocupados)
    nombre = ((meta.get("package") or {}).get("systemName") or "el sistema")
    if base is None:
        doc = _documento_nuevo(paquete, meta, nombre)
        doc["secciones"] = _secciones_nuevas(requisitos, paquete, ids, meta, nombre, puntos)
        return _cierre(doc, paquete, ids, requisitos, puntos)
    doc = copy.deepcopy(base)
    en_alcance = [r for r in requisitos if not r["fuera_alcance"]]
    fuera = [r for r in requisitos if r["fuera_alcance"]]
    # 1) se ubican (o se crean al final) las tablas de requisitos; 2) se agrega la de fuera de alcance; 3) recien con la estructura
    # definitiva se numeran los subencabezados nuevos (agregar una tabla antes corre el numero de las que le siguen).
    destinos = []
    for clase, titulo in (("funcional", TITULO_FUNCIONALES), ("no_funcional", TITULO_NO_FUNCIONALES)):
        rs = [r for r in en_alcance if r["clase"] == clase]
        if not rs:
            continue
        tabla = _tabla_de_requisitos(doc, titulo, clase == "no_funcional")
        if tabla is None:
            tabla = _tabla_req(titulo, [], [50, 80, 220, 30, 75] if clase == "funcional" else [55, 80, 215, 30, 75])
            doc.setdefault("secciones", []).append(tabla)
        destinos.append((tabla, rs))
    if fuera:
        filas = [_fila(ids[r["req_id"]], columna_fuente(r["origenes"], paquete, r["tema"], bool(r.get("carencia"))), r["texto"].strip() + _nota(r, paquete),
                       r["tipo"], r["criticidad"]) for r in _orden_estable(fuera)]
        secs = doc.setdefault("secciones", [])
        pos = next((k + 1 for k in range(len(secs) - 1, -1, -1) if isinstance(secs[k], dict) and secs[k].get("tipo") == "tabla"
                    and (_es_fuera(secs[k]) or _norm(secs[k].get("titulo")) == _norm(TITULO_NO_FUNCIONALES))), len(secs))
        secs.insert(pos, _tabla_req(TITULO_FUERA_AGREGADOS, filas, [50, 80, 220, 30, 75], marca=True,
                                    intro=f"Los siguientes {len(fuera)} requisitos se agregan fuera del alcance de esta versión. "
                                          "Conservan su identificador y su texto."))
    if puntos:
        _agregar_puntos_a_base(doc, puntos, paquete)
    for tabla, rs in destinos:
        _insertar_en_base(tabla, rs, ids, paquete, _prefijo_seccion(doc, tabla))
    return _cierre(doc, paquete, ids, requisitos, puntos)


def _cierre(doc: dict, paquete: dict, ids: dict, requisitos: list, puntos=()) -> dict:
    _refrescar(doc, paquete, _codigos_usados(list(requisitos) + [{"origenes": p["origenes"]} for p in puntos], paquete))
    return {"documento": doc, "ids": ids, "resumen": doc["requirementsSummary"]}
