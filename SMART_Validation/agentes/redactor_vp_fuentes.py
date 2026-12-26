"""Redactor del Plan de Validacion (VP): lectura de las fuentes y precondiciones. Funcion pura sobre datos ya leidos.

El HLRA guardado es obligatorio y manda: categoria GAMP, IRO, funciones, brechas, alcance y estado de cada documento salen de el. URS, FRS
y RA son opcionales, igual que el mapa del proceso, la ficha y la descripcion. Todo lo que el modelo puede citar queda en
`paquete["unidades"]` como {"tipo", "ref", "texto"}. Los codigos de faltantes y avisos son cerrados: ningun mensaje repite texto de las
fuentes.
"""
import re

from . import proyecto, redactor_fuentes_procesos as fprocesos, redactor_hlra_documento as hdoc, redactor_hlra_fuentes as fh
from . import redactor_frs_documento as fdoc, redactor_frs_fuentes as ff, redactor_frs_urs as fu_urs, redactor_urs_fuentes as fu

FALTANTES = ("hlra_faltante", "hlra_ambiguo", "hlra_sin_categoria", "hlra_sin_tabla_documentos", "categoria_sin_decidir",
             "categoria_fuera_de_matriz", "gamp_distinto_del_hlra", "vp_existente")                                  # bloquean
AVISOS = ("urs_faltante", "frs_faltante", "ra_faltante", "mapa_faltante", "ficha_vacia", "descripcion_faltante",
          "proceso_mapa_sin_cerrar", "proceso_sin_mapa", "proceso_mapa_ilegible")                                  # solo informan
GAMP_CON_MATRIZ = fh.GAMP_CON_MATRIZ
TIPOS_UNIDAD = ("hlra", "urs", "frs", "ra", "mapa", "ficha", "descripcion")
MAX_UNIDADES = {"urs": 150, "frs": 100, "ra": 80, "mapa": 80}
LARGO_UNIDAD = 500
_RE_GAMP = re.compile(r"GAMP\s*([345])\b", re.IGNORECASE)
_RE_SANEAR = re.compile(r"[^A-Za-z0-9._\-]")
_RE_ID_RA = re.compile(r"RA-\d{3,4}", re.ASCII)
_RE_CALCULO = re.compile(r"=\s*(\d{1,3})\s*$")


def _t(v, largo=LARGO_UNIDAD) -> str:
    return fu._texto(v, largo)


def _secciones(doc) -> list:
    s = doc.get("secciones") if isinstance(doc, dict) else None
    return [x for x in s if isinstance(x, dict)] if isinstance(s, list) else []


def _seccion(doc, tipo=None, titulo=None):
    for s in _secciones(doc):
        if (tipo is None or s.get("tipo") == tipo) and (titulo is None or fu._norm(s.get("titulo")) == fu._norm(titulo)):
            return s
    return {}


def _ambiguo(docs_motor: dict, tipo: str) -> bool:
    pre = tipo.lower()
    return any(isinstance(k, str) and k != tipo and (k.lower() == pre or k.lower().startswith(pre + "-")) for k in docs_motor)


def estados_de_documentos(hlra, gamp: str) -> list:
    """[{"sigla", "estado", "aplicacion", "titulo"}] en el orden de la matriz del HLRA: el estado sale de la tabla del HLRA guardado y,
    para una sigla que no figure, de la matriz por categoria. None si el HLRA no tiene la tabla."""
    tabla = fu.docs_aplicables_de_hlra(hlra)
    if not tabla:
        return None
    m = hdoc.matriz()
    base = m["estados"].get(gamp) or {}
    salida = []
    for d in m["documentos"]:
        sigla = d["sigla"]
        leido = tabla.get(sigla) or {}
        estado = leido.get("estado") or base.get(sigla) or ("Obligatorio" if sigla not in ("IPQ", "RPQ") else base.get("PPQ", "Obligatorio"))
        salida.append({"sigla": sigla, "estado": estado, "aplicacion": leido.get("aplicacion") or "", "titulo": d["titulo"]})
    return salida


def _iro(hlra) -> dict:
    s = _seccion(hlra, "box-resultado-rai")
    calculo = _t(s.get("calculo"), 40)
    m = _RE_CALCULO.search(calculo)
    return {"calculo": calculo, "indice": m.group(1) if m else "", "nivel": _t(s.get("nivel"), 12)}


def leer_hlra(hlra) -> dict:
    """Lo que el VP toma del HLRA guardado."""
    d = hlra.get("document") if isinstance(hlra.get("document"), dict) else {}
    paq = hlra.get("package") if isinstance(hlra.get("package"), dict) else {}
    leido = fu.hlra_de_documento(hlra)
    alcance = _seccion(hlra, "lista-incluido-excluido")
    procesos = [[_t(f[0]), _t(f[1])] for f in _seccion(hlra, "tabla", "PROCESOS GxP IMPACTADOS").get("filas") or []
                if isinstance(f, list) and len(f) >= 2 and _t(f[0]) not in ("", "—")]
    estrategia = []
    for b in _seccion(hlra, "texto", "ESTRATEGIA DE VALIDACIÓN").get("bloques") or []:
        estrategia += [_t(x) for x in (b.get("bullets") or []) if _t(x)] if isinstance(b, dict) else []
    detalle = {s.get("id"): s for s in _secciones(hlra) if s.get("tipo") == "tarjeta-gap"}
    gaps = [{"id": g["id"], "titulo": g["titulo"], "severidad": g["severidad"], "descripcion": _t((detalle.get(g["id"]) or {}).get("descripcion")),
             "control": _t((detalle.get(g["id"]) or {}).get("control"))} for g in leido["gaps"]]
    m = _RE_GAMP.search(_t(d.get("gampCategory"), 120))
    return {"codigo": _t(d.get("code"), 80), "version": _t(d.get("version"), 20), "gamp": m.group(1) if m else "",
            "categoria": _t(d.get("gampCategory"), 120), "marco": _t(d.get("normativeFramework"), 300),
            "package": {k: _t(paq.get(k), 200) for k in ("code", "systemName", "systemVersion", "client", "vendor", "qmsLabel", "normativeFramework")},
            "iro": _iro(hlra), "funciones": leido["funciones"], "gaps": gaps,
            "incluido": [_t(x) for x in alcance.get("incluido") or [] if _t(x)],
            "excluido": [_t(x) for x in alcance.get("excluido") or [] if _t(x)], "procesos": procesos, "estrategia": estrategia}


def _unidades_hlra(h: dict) -> list:
    u = [{"ref": "GAMP", "texto": f"Categoría {h['categoria']}"}]
    iro = h["iro"]
    if iro["indice"]:
        u.append({"ref": "IRO", "texto": f"IRO {iro['indice']}, nivel {iro['nivel']}: {iro['calculo']}"})
    u += [{"ref": f"INC-{k}", "texto": x} for k, x in enumerate(h["incluido"], 1)]
    u += [{"ref": f"EXC-{k}", "texto": x} for k, x in enumerate(h["excluido"], 1)]
    u += [{"ref": f"PROC-{k}", "texto": f"{p}: {f}"} for k, (p, f) in enumerate(h["procesos"], 1)]
    u += [{"ref": f["ref"], "texto": f"Función crítica: {f['funcion']}" + (f" (criticidad {f['criticidad']})" if f.get("criticidad") else "")}
          for f in h["funciones"]]
    u += [{"ref": g["id"], "texto": f"Brecha {g['severidad']}: {g['titulo']}. {g['descripcion']} Control: {g['control']}"} for g in h["gaps"]]
    u += [{"ref": f"EST-{k}", "texto": x} for k, x in enumerate(h["estrategia"], 1)]
    return [{"tipo": "hlra", "ref": x["ref"], "texto": _t(x["texto"], 700)} for x in u]


def _unidades_ra(ra) -> list:
    out = []
    for s in _secciones(ra):
        if s.get("tipo") != "tabla-fmea":
            continue
        for f in s.get("filas") or []:
            if not isinstance(f, dict) or not _RE_ID_RA.fullmatch(_t(f.get("id"), 20)):
                continue
            prioridad = _t(f.get("prioridadResidual"), 30) or _t(f.get("prioridad"), 30)
            texto = _t(f.get("peligro"), 300) + (f" (prioridad {prioridad})" if prioridad else "")
            out.append({"tipo": "ra", "ref": _t(f["id"], 20), "texto": texto})
    return out


def _pasos_del_mapa(db, project_id: str, avisos: list) -> list:
    if len(fprocesos.procesos_activos(db, project_id)) >= 2:
        multi = fprocesos.reunir_procesos(db, project_id, None, {})
        avisos += [a for a in multi["avisos"] if a in AVISOS and a not in avisos]
        return multi["pasos"]
    mapa = ff._mapa(db, project_id)
    return mapa["pasos"] if mapa else []


def _unidades_mapa(pasos: list) -> list:
    out = []
    for p in pasos:
        d = p.get("decision") if isinstance(p.get("decision"), dict) else {}
        partes = [_t(p.get(k), 200) for k in ("proceso", "quien", "donde", "dato")] + [_t(d.get("pregunta"), 200)]
        texto = ". ".join(x for x in partes if x)
        if isinstance(p.get("id"), str) and texto:
            out.append({"tipo": "mapa", "ref": p["id"], "texto": texto})
    return out


def _unidades_ficha(ficha: dict) -> list:
    out = []
    for grupo, v in ficha.items():
        filas = [v] if isinstance(v, dict) else [x for x in v if isinstance(x, dict)]
        texto = "; ".join(f"{k}: {x}" for fila in filas for k, x in fila.items() if str(x).strip())
        if texto:
            out.append({"tipo": "ficha", "ref": grupo, "texto": _t(texto, 700)})
    return out


def codigo_de(codigo_hlra: str, project_id: str) -> str:
    """«VP-» + el sufijo del codigo del HLRA (HLRA-P1 -> VP-P1); sin un codigo utilizable, el id del proyecto saneado."""
    m = re.fullmatch(r"HLRA-([A-Za-z0-9._\-]{1,70})", codigo_hlra or "")
    return "VP-" + (m.group(1) if m else _RE_SANEAR.sub("-", project_id)[:70])


def reunir(db, project_id: str, documentos_motor: dict, alcance=None) -> dict:
    """{"ok", "faltantes", "avisos", "paquete"}. `documentos_motor` es {TIPO: contrato} (lo arma el llamador)."""
    faltantes, avisos = [], []
    docs = documentos_motor if isinstance(documentos_motor, dict) else {}
    hlra_doc = docs.get("HLRA") if isinstance(docs.get("HLRA"), dict) else None
    gamp = fu._gamp(proyecto.categoria_vigente(db, project_id))
    if gamp is None:
        faltantes.append("categoria_sin_decidir")
    elif gamp not in GAMP_CON_MATRIZ:
        faltantes.append("categoria_fuera_de_matriz")
    hlra, estados = None, None
    if hlra_doc is None:
        faltantes.append("hlra_faltante")
    else:
        if _ambiguo(docs, "HLRA"):
            faltantes.append("hlra_ambiguo")
        hlra = leer_hlra(hlra_doc)
        if not hlra["gamp"]:
            faltantes.append("hlra_sin_categoria")
        else:
            if gamp in GAMP_CON_MATRIZ and hlra["gamp"] != gamp:
                faltantes.append("gamp_distinto_del_hlra")      # el plan no puede contradecir al HLRA guardado
            estados = estados_de_documentos(hlra_doc, hlra["gamp"])
            if estados is None:
                faltantes.append("hlra_sin_tabla_documentos")
    if isinstance(docs.get("VP"), dict):
        faltantes.append("vp_existente")

    unidades = []
    urs = fu_urs.urs_de_documento(docs.get("URS")) if isinstance(docs.get("URS"), dict) else None
    if urs and urs["requisitos"]:
        unidades += [{"tipo": "urs", "ref": r["id"], "texto": _t(r["texto"])} for r in urs["requisitos"]][:MAX_UNIDADES["urs"]]
    else:
        avisos.append("urs_faltante")
    frs = fdoc.frs_de_documento(docs.get("FRS")) if isinstance(docs.get("FRS"), dict) else None
    if frs and frs["requisitos"]:
        unidades += [{"tipo": "frs", "ref": r["id"], "texto": _t(r["texto"])} for r in frs["requisitos"]][:MAX_UNIDADES["frs"]]
    else:
        avisos.append("frs_faltante")
    riesgos = _unidades_ra(docs.get("RA"))
    if riesgos:
        unidades += riesgos[:MAX_UNIDADES["ra"]]
    else:
        avisos.append("ra_faltante")
    mapa = _unidades_mapa(_pasos_del_mapa(db, project_id, avisos))
    if mapa:
        unidades += mapa[:MAX_UNIDADES["mapa"]]
    else:
        avisos.append("mapa_faltante")
    from ficha import almacen as ficha_almacen   # import local: ficha importa de agentes (evita ciclo al cargar)
    actual_ficha = ficha_almacen.leer_actual(db, project_id)
    datos_ficha = actual_ficha["datos"] if actual_ficha else None
    ficha = _unidades_ficha(fh.ficha_para_hlra(datos_ficha))
    if ficha:
        unidades += ficha
    else:
        avisos.append("ficha_vacia")
    descripcion = proyecto.leer_descripcion(db, project_id)
    descripcion = " ".join(descripcion.split()) if isinstance(descripcion, str) else ""
    if descripcion:
        unidades.append({"tipo": "descripcion", "ref": "D", "texto": descripcion})
    else:
        avisos.append("descripcion_faltante")
    if faltantes:
        return {"ok": False, "faltantes": faltantes, "avisos": avisos, "paquete": None}

    datos = fh._datos_proyecto(db, project_id)
    paq = hlra["package"]
    sistema = {"nombre": paq["systemName"] or fh.nombre_sistema(datos, datos_ficha),
               "version": paq["systemVersion"], "cliente": paq["client"] or datos.get("cliente", ""), "proveedor": paq["vendor"],
               "codigo": codigo_de(hlra["codigo"], project_id),
               "dueno_proceso": fh._ficha_valor(datos_ficha, "responsables", "dueno_proceso")}      # no viaja al modelo
    paquete = {"sistema": sistema, "gamp": hlra["gamp"], "hlra": hlra, "documentos_hlra": estados,
               "unidades": _unidades_hlra(hlra) + unidades}
    return {"ok": True, "faltantes": [], "avisos": avisos, "paquete": paquete}
