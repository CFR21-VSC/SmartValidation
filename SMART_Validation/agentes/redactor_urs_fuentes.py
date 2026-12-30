"""Redactor de URS: lectura de las fuentes y precondiciones. Funcion pura sobre datos ya leidos.

No llama al modelo ni escribe. Junta mapa confirmado, levantamientos de manuales y SOP (con la decision efectiva de la
persona), HLRA, VP, ficha y categoria GAMP en un `paquete` que consumen la particion en tandas y el contrato del modelo.
Los codigos de faltantes y avisos son cerrados: ningun mensaje repite texto de las fuentes.
"""
import hashlib
import json
import re
import unicodedata

from . import numeracion_secciones, lector_documentos, lector_levantamientos as lv, mapeador_almacen, mapeador_contrato, proyecto
from . import redactor_fuentes_procesos as fprocesos

FALTANTES = ("mapa_inexistente", "mapa_sin_cerrar", "sin_levantamiento_listo", "sin_items_usa",
             "categoria_sin_decidir", "hlra_faltante")            # bloquean
AVISOS = ("vp_faltante", "items_sin_decidir", "ficha_vacia", "funcion_del_mapa_sin_item", "item_clave_repetida",
          "proceso_sin_mapa", "proceso_mapa_sin_cerrar", "proceso_mapa_ilegible")   # solo se informan

TEXTO_MAX = 300
MAX_LIMITACIONES, MAX_GAPS, MAX_FUNCIONES_HLRA = 30, 60, 60
_RE_SIGLA = re.compile(r"(MAN|SOP)(?=[-_. ]|$)")
_RE_SUBSIGLA = re.compile(r"[-_. ]([A-Z]{2,6})(?=[-_. ])")
_RE_GAP = re.compile(r"GAP-\d{1,4}", re.ASCII)
_RE_DIGITO_GAMP = re.compile(r"[345]")
_CRITICIDAD = {"critica": "CRITICO", "critico": "CRITICO", "alta": "ALTO", "alto": "ALTO", "media": "MEDIO", "medio": "MEDIO"}
_FICHA_IA = ("incluye_ia", "decide_gxp", "cambia_con_uso", "desactivable", "detalle")
_FICHA_INSTALACION = ("planta", "area", "alojamiento", "alojamiento_detalle")
_COLS_ROLES, _COLS_INTERFACES = ("rol", "cantidad"), ("nombre", "sentido", "datos", "situacion")


def _norm(t) -> str:
    if not isinstance(t, str):
        return ""
    base = unicodedata.normalize("NFKD", t)
    return " ".join("".join(c for c in base if not unicodedata.combining(c)).casefold().split())


def _texto(v, maximo=TEXTO_MAX) -> str:
    """Texto de una celda ({"text": ...} o valor suelto), de una linea y acotado."""
    if isinstance(v, dict):
        v = v.get("text")
    if v is None or isinstance(v, (dict, list, bool)):
        return ""
    t = " ".join(str(v).split())
    return t[:maximo]


def sigla_de_codigo(codigo) -> str:
    """Origen del documento por el prefijo de su codigo: MAN, SOP-<tipo> (o SOP); cualquier otro sale como DOC."""
    if not isinstance(codigo, str):
        return "DOC"
    c = codigo.strip().upper()
    m = _RE_SIGLA.match(c)
    if m is None:
        return "DOC"
    if m.group(1) == "MAN":
        return "MAN"
    s = _RE_SUBSIGLA.match(c, m.end())
    return "SOP-" + s.group(1) if s else "SOP"


# ── HLRA, VP, ficha ──────────────────────────────────────────────────────────

def _secciones(doc) -> list:
    s = doc.get("secciones") if isinstance(doc, dict) else None
    return [x for x in s if isinstance(x, dict)] if isinstance(s, list) else []


_RE_ID_FUNCION = re.compile(r"(?:H\d{1,3}|FC-\d{2,3})")


def _refs_de_funciones(filas: list, i_id) -> list:
    """Ref de cada fila. Sin columna ID: H<posicion> (igual que siempre). Con columna ID: el id guardado si tiene forma valida y no
    se repite; si no, uno provisional H<n> que no choca con los demas."""
    if i_id is None:
        return [f"H{k + 1}" for k in range(len(filas))]
    ids = [_texto(f[i_id], 20).upper() if len(f) > i_id else "" for f in filas]
    validos = [i if _RE_ID_FUNCION.fullmatch(i) else "" for i in ids]
    repetidos = {i for i in validos if i and validos.count(i) > 1}
    usados = {i for i in validos if i and i not in repetidos}
    numero = max([int(i[1:]) for i in usados if i.startswith("H")] + [0])
    refs = []
    for i in validos:
        if i and i not in repetidos:
            refs.append(i)
            continue
        numero += 1
        while f"H{numero}" in usados:
            numero += 1
        usados.add(f"H{numero}")
        refs.append(f"H{numero}")
    return refs


def hlra_de_documento(hlra) -> dict:
    """{"funciones":[{ref, funcion, criticidad CRITICO|ALTO|MEDIO|None}], "gaps":[{id, titulo, severidad, norma, seccion}] (seccion: el numero que el renderer le da a la tarjeta en el HLRA, o None)}. El ref es el id de
    la columna ID (FC-NN) si el HLRA la tiene; si no, H1.. por posicion."""
    funciones, gaps = [], []
    numero = {id(s): n for s, n in numeracion_secciones.secciones_numeradas(_secciones(hlra), "HLRA") if isinstance(s, dict)}
    for s in _secciones(hlra):
        if s.get("tipo") == "tabla" and _norm(s.get("titulo")) == _norm("FUNCIONES CRÍTICAS GxP") and not funciones:
            cols = [_norm(c) for c in s.get("columnas") or [] if isinstance(c, str)]
            i_f = next((k for k, c in enumerate(cols) if c.startswith("funcion")), 0)
            i_c = next((k for k, c in enumerate(cols) if c.startswith("criticidad")), 2)
            i_id = cols.index("id") if "id" in cols else None
            filas = []
            for fila in s.get("filas") or []:
                if not isinstance(fila, list) or len(fila) <= max(i_f, i_c) or len(filas) >= MAX_FUNCIONES_HLRA:
                    continue
                if _texto(fila[i_f]):
                    filas.append(fila)
            for fila, ref in zip(filas, _refs_de_funciones(filas, i_id)):
                funciones.append({"ref": ref, "funcion": _texto(fila[i_f]), "criticidad": _CRITICIDAD.get(_norm(_texto(fila[i_c])))})
        elif s.get("tipo") == "tarjeta-gap" and len(gaps) < MAX_GAPS:
            gid = s.get("id")
            if isinstance(gid, str) and _RE_GAP.fullmatch(gid):
                gaps.append({"id": gid, "titulo": _texto(s.get("titulo")), "severidad": _texto(s.get("severidad"), 40),
                             "norma": _texto(s.get("norma")), "seccion": numero.get(id(s))})
    return {"funciones": funciones, "gaps": gaps}


def docs_aplicables_de_hlra(hlra):
    """{sigla: {"estado", "aplicacion"}} de la tabla «tabla-docs-aplicables» del HLRA (la sigla es la primera palabra de la columna
    «documento»), o None si el HLRA no la tiene."""
    for s in _secciones(hlra):
        if s.get("tipo") != "tabla-docs-aplicables":
            continue
        out = {}
        for f in s.get("filas") or []:
            if not isinstance(f, dict):
                continue
            partes = _texto(f.get("documento"), 80).split()
            if partes and partes[0].upper() not in out:
                out[partes[0].upper()] = {"estado": _texto(f.get("estado"), 40), "aplicacion": _texto(f.get("aplicacion"))}
        return out
    return None


def vp_de_documento(vp):
    """{"limitaciones":[str]} (exclusiones del alcance y notas del VP) o None si no hay VP."""
    if not isinstance(vp, dict):
        return None
    out = []
    for s in _secciones(vp):
        if s.get("tipo") == "lista-incluido-excluido":
            textos = s.get("excluido")
        elif s.get("tipo") in ("caja-nota", "caja-justificacion"):
            textos = s.get("parrafos")
        else:
            continue
        for t in textos if isinstance(textos, list) else []:
            t = _texto(t)
            if t and len(out) < MAX_LIMITACIONES:
                out.append(t)
    return {"limitaciones": out}


def ficha_para_redactor(datos) -> dict:
    """Solo roles, interfaces, bloque de IA e instalacion, sin nombres de personas ni campos vacios. {} si no hay nada."""
    if not isinstance(datos, dict):
        return {}
    areas = datos.get("areas") if isinstance(datos.get("areas"), dict) else {}
    listas = datos.get("listas") if isinstance(datos.get("listas"), dict) else {}

    def area(nombre, claves):
        a = areas.get(nombre) if isinstance(areas.get(nombre), dict) else {}
        out = {}
        for k in claves:
            d = a.get(k)
            v = d.get("valor") if isinstance(d, dict) else None
            if isinstance(v, str) and v.strip():
                out[k] = _texto(v, 500)
        return out

    def filas(nombre, cols):
        out = []
        for f in listas.get(nombre) if isinstance(listas.get(nombre), list) else []:
            d = f.get("datos") if isinstance(f, dict) and isinstance(f.get("datos"), dict) else {}
            fila = {}
            for c in cols:
                v = d.get(c)
                if isinstance(v, int) and not isinstance(v, bool):
                    fila[c] = v
                elif isinstance(v, str) and v.strip():
                    fila[c] = _texto(v)
            if fila:
                out.append(fila)
        return out

    res = {"instalacion": area("instalacion", _FICHA_INSTALACION), "ia": ia_declarada(area("ia", _FICHA_IA)),
           "roles_usuarios": filas("roles_usuarios", _COLS_ROLES), "interfaces": filas("interfaces", _COLS_INTERFACES)}
    return {k: v for k, v in res.items() if v}


def ia_declarada(vals: dict) -> dict:
    """El grupo de IA de la ficha tal como va a los redactores: {} cuando la ficha dice que el sistema NO incluye IA. Un «no» no fija
    ninguna condicion del sistema, y asi ningun documento escribe una frase sobre una funcion que no existe."""
    return {} if isinstance(vals, dict) and vals.get("incluye_ia") == "no" else vals


def declaracion_de_integridad(datos) -> dict:
    """Los dos datos de integridad de la ficha que estan respondidos (lista cerrada). Los usa el control de integridad del URS; no van en
    el mensaje al modelo. {} si no hay ninguno."""
    areas = datos.get("areas") if isinstance(datos, dict) and isinstance(datos.get("areas"), dict) else {}
    a = areas.get("identificacion") if isinstance(areas.get("identificacion"), dict) else {}
    out = {}
    for k in ("registros_electronicos", "firma_electronica"):
        d = a.get(k)
        v = d.get("valor") if isinstance(d, dict) else None
        if v in ("si", "no", "no_se"):
            out[k] = v
    return out


# ── levantamientos ───────────────────────────────────────────────────────────

def items_por_documento(db, project_id: str) -> list:
    """Un levantamiento 'listo' (el mas reciente) por documento no retirado, con sus items y la decision efectiva."""
    if not lv.tabla_disponible():
        return []
    salida = []
    for doc in lector_documentos.listar(db, project_id):
        if doc["retirado"]:
            continue
        lev = next((x for x in lv.listar(db, project_id, doc["id"]) if x["estado"] == "listo"), None)
        res = lv.cargar_resultado(db, project_id, lev["id"]) if lev else None
        if not res:
            continue
        decs, _ = lv.decisiones_efectivas(res, lv.decisiones(db, lev["id"]))
        items, por_id, vistas, repetidas = [], {}, {}, 0
        for it in lv.items_de(res):
            clave = it.get("clave")
            if not isinstance(clave, str) or not clave:
                continue
            d = decs.get(clave) or {}
            ref = f"{doc['id']}:{clave}"
            if clave in vistas:                  # misma clave dos veces: se queda la primera (la decision tambien es una sola)
                repetidas += 1
                por_id[it.get("id")] = vistas[clave]
                continue
            vistas[clave] = ref
            por_id[it.get("id")] = ref
            items.append({"ref": ref, "clave": clave, "tipo": it.get("tipo"), "modulo": it.get("modulo"),
                          "nombre": it.get("nombre"), "detalle": it.get("detalle"),
                          "citas": [{"pagina": c.get("pagina"), "cita": c.get("cita")} for c in it.get("citas") or []
                                    if isinstance(c, dict)],
                          "seccion": it.get("seccion") or "", "pagina": it.get("pagina"),
                          "decision": d.get("decision") or "sin_decidir", "motivo": d.get("motivo")})
        dep = res.get("depuracion") or {}
        decl = {}
        if dep.get("resultado") == "depurado":
            for tema, v in (dep.get("declaraciones") or {}).items():
                refs = [por_id[x] for x in (v.get("ids") if isinstance(v, dict) else None) or [] if x in por_id]
                if refs:
                    decl[tema] = refs
        salida.append({"documento_id": doc["id"], "codigo": doc["codigo"], "sigla": sigla_de_codigo(doc["codigo"]),
                       "titulo": doc["titulo"], "version": doc["version"], "levantamiento_id": lev["id"],
                       "items": items, "declaraciones": decl, **({"claves_repetidas": repetidas} if repetidas else {})})
    return salida


# ── reunir ───────────────────────────────────────────────────────────────────

def _gamp(cat: dict):
    v = cat.get("vigente")
    if cat.get("origen") is None or v is None:
        return None
    m = _RE_DIGITO_GAMP.search(str(v))
    return m.group(0) if m else str(v)


def _por_clave(documentos: list) -> dict:
    """«F:<clave>» -> ref del primer documento que tiene ese item «usa» de tipo funciones."""
    por_clave = {}
    for d in documentos:
        for i in d["items"]:
            if i["decision"] == "usa" and i["tipo"] == "funciones":
                por_clave.setdefault("F:" + i["clave"], i["ref"])
    return por_clave


def reunir(db, project_id: str, documentos_motor: dict, alcance=None) -> dict:
    """{"ok", "faltantes", "avisos", "paquete"}. `documentos_motor` es {TIPO: contrato} (lo arma el llamador). `alcance`
    ({"procesos": [codigos]}) solo cuenta con 2 o mas procesos activos; con uno solo el paquete es el de siempre."""
    faltantes, avisos = [], []
    docs_motor = documentos_motor if isinstance(documentos_motor, dict) else {}
    documentos = items_por_documento(db, project_id)
    multi = fprocesos.reunir_procesos(db, project_id, alcance, _por_clave(documentos))
    if multi["calificado"]:
        actual = None
        if multi["procesos"]:
            actual = {"rev": multi["rev"], "mapa": None}
        else:
            hay_mapa = any(n["motivo"] != "proceso_sin_mapa" for n in multi["no_incluidos"])
            faltantes.append("mapa_sin_cerrar" if hay_mapa else "mapa_inexistente")
    else:
        codigo_unico = fprocesos.proceso_unico(db, project_id)
        try:
            actual = None if codigo_unico is None else mapeador_almacen.leer_actual(db, project_id, proceso=codigo_unico)
        except ValueError:
            actual = None
        if actual is None:
            faltantes.append("mapa_inexistente")
        elif actual["mapa"].get("estado") != "cerrado":
            faltantes.append("mapa_sin_cerrar")
    usa = [i for d in documentos for i in d["items"] if i["decision"] == "usa"]
    if not documentos:
        faltantes.append("sin_levantamiento_listo")
    elif not usa:
        faltantes.append("sin_items_usa")
    cat = proyecto.categoria_vigente(db, project_id)
    gamp = _gamp(cat)
    if gamp is None:
        faltantes.append("categoria_sin_decidir")
    if not isinstance(docs_motor.get("HLRA"), dict):
        faltantes.append("hlra_faltante")
    vp = vp_de_documento(docs_motor.get("VP"))
    if vp is None:
        avisos.append("vp_faltante")
    if any(d.get("claves_repetidas") for d in documentos):
        avisos.append("item_clave_repetida")
    sin_decidir = sum(1 for d in documentos for i in d["items"] if i["decision"] == "sin_decidir")
    if sin_decidir:
        avisos.append("items_sin_decidir")
    from ficha import almacen as ficha_almacen   # import local: ficha importa de agentes (evita ciclo al cargar)
    actual_ficha = ficha_almacen.leer_actual(db, project_id)
    ficha = ficha_para_redactor(actual_ficha["datos"] if actual_ficha else None)
    if not ficha:
        avisos.append("ficha_vacia")
    integridad = declaracion_de_integridad(actual_ficha["datos"] if actual_ficha else None)
    if integridad:
        ficha = {**ficha, "integridad": integridad}
    if faltantes:
        return {"ok": False, "faltantes": faltantes, "avisos": avisos, "paquete": None}

    if multi["calificado"]:
        for a in multi["avisos"]:
            if a not in avisos:
                avisos.append(a)
        paquete = {"mapa": {"rev": multi["rev"], "pasos": multi["pasos"]}, "documentos": documentos,
                   "hlra": hlra_de_documento(docs_motor["HLRA"]), "vp": vp, "ficha": ficha, "gamp": gamp,
                   "sin_decidir": sin_decidir, "calificado": True, "procesos": multi["procesos"],
                   "procesos_no_incluidos": multi["no_incluidos"]}
        return {"ok": True, "faltantes": [], "avisos": avisos, "paquete": paquete}

    # funciones del mapa: «F:<clave>» -> ref del primer documento que tiene ese item «usa» de tipo funciones
    por_clave = _por_clave(documentos)
    conocidas = [{"id": k, "nombre": None, "pagina": None} for k in por_clave]
    contrato = mapeador_contrato.para_agentes(actual["mapa"], actual["rev"], conocidas)
    pasos, huerfana = [], False
    for p in contrato["pasos"]:
        refs = [por_clave[f] for f in p["funciones"] if f in por_clave]
        huerfana = huerfana or len(refs) != len(p["funciones"])
        pasos.append({"id": p["id"], "orden": p["orden"], "proceso": p["proceso"], "quien": p["quien"], "donde": p["donde"],
                      "fuera_sistema": p["fuera_sistema"], "dato": p["dato"], "dato_accion": p["dato_accion"],
                      "decision": p["decision"], "siguientes": p["siguientes"], "es_inicio": p["es_inicio"],
                      "es_fin": p["es_fin"], "funciones": refs})
    if huerfana:
        avisos.append("funcion_del_mapa_sin_item")
    paquete = {"mapa": {"rev": actual["rev"], "pasos": pasos}, "documentos": documentos,
               "hlra": hlra_de_documento(docs_motor["HLRA"]), "vp": vp, "ficha": ficha, "gamp": gamp,
               "sin_decidir": sin_decidir}
    if codigo_unico != "PR1":            # un solo proceso activo que no es PR1: el registro de fuentes graba ese y su revision
        paquete["proceso_unico"] = {"codigo": codigo_unico, "rev": actual["rev"]}
    return {"ok": True, "faltantes": [], "avisos": avisos, "paquete": paquete}


def huella_paquete(paquete: dict) -> str:
    """sha256 hex del JSON canonico del paquete."""
    return hashlib.sha256(json.dumps(paquete, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")).hexdigest()
