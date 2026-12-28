"""Perfil de HLRA: una sola tanda; el modelo propone alcance, procesos, funciones criticas, brechas, factores y S, P, D; la persona
confirma lo que depende de su juicio (S, P, D, criticidad de cada funcion, juicio de la tabla de documentos) y el codigo arma el
documento exacto que leen el renderer, el validador y el motor. Nada de este modulo toca la base ni la red.

Item canonico por clase (campos propuestos por el modelo; `confirmado` lo fija la persona):
  funcion:  campos {"impacto", "criticidad_propuesta" CRITICO|ALTO|MEDIO, "verif_oq" Sí|No}; confirmado {"criticidad"}
  proceso:  campos {"funcion_sistema", "criticidad_propuesta" alta|media|baja}; confirmado {"criticidad_proceso" Alta|Media|Baja}
  brecha:   campos {"titulo", "control", "impacto", "severidad" (propuesta), "tema", "contradiccion"}; confirmado {"severidad"}
  alcance_incluido / alcance_excluido / estrategia (una vineta por item) / conclusion (un parrafo): campos {}
La severidad de cada brecha y la criticidad de cada proceso y de cada funcion las fija la persona: sin ellas el guardado no sigue.
"""
from datetime import datetime, timezone

from . import nombres_documentos
from . import redactor_base_modelo as bm, redactor_hlra_documento as doc, redactor_hlra_fuentes as fh, redactor_hlra_modelo as mod
from . import redactor_hlra_autoverificar as autov, redactor_urs_documento as udoc, redactor_verif_hlra as vh
from .redactor_base_perfil import CampoConfirmar, Derivado, ErrorPerfil, Perfil, aplica_por_categoria

TIPO = "HLRA"
CRITICIDADES = ("CRITICO", "ALTO", "MEDIO")
CAMPOS_ITEM = (CampoConfirmar("criticidad", "Criticidad", "opcion", CRITICIDADES, clases=("funcion",)),
               CampoConfirmar("criticidad_proceso", "Criticidad del proceso", "opcion", doc.CRITICIDADES_PROCESO, clases=("proceso",)),
               CampoConfirmar("severidad", "Severidad de la brecha", "opcion", mod.SEVERIDADES, clases=("brecha",)))
FICHA_ROTULO = {"identificacion": "identificación", "proveedor": "proveedor", "instalacion": "instalación", "ia": "IA",
                "mantenimiento": "estado de validación", "roles_usuarios": "roles", "interfaces": "interfaces", "procesos": "procesos"}
AVISOS_CRUZADOS_TEXTO = {"vp_desactualizado": "Revisá si el VP sigue vigente: es anterior a este HLRA."}
_CLAVES = {"funcion": ("impacto", "criticidad_propuesta", "verif_oq"), "proceso": ("funcion_sistema", "criticidad_propuesta"),
           "brecha": ("titulo", "control", "impacto", "severidad", "tema", "contradiccion"), "alcance_incluido": (), "alcance_excluido": (),
           "estrategia": (), "conclusion": ()}


def campos_de_item(item: dict) -> dict:
    c = item.get("campos") if isinstance(item, dict) else None
    clase = item.get("clase") if isinstance(item, dict) else None
    claves = _CLAVES.get(clase)
    if claves is None or not isinstance(c, dict) or set(c) != set(claves):
        raise ErrorPerfil("campos")
    ok = True
    if clase == "funcion":
        ok = c["criticidad_propuesta"] in CRITICIDADES and c["verif_oq"] in ("Sí", "No") and isinstance(c["impacto"], str)
    elif clase == "proceso":
        ok = c["criticidad_propuesta"] in mod.CRIT_PROCESO and isinstance(c["funcion_sistema"], str)
    elif clase == "brecha":
        ok = (c["severidad"] in mod.SEVERIDADES and c["tema"] in mod.TEMAS and isinstance(c["contradiccion"], bool)
              and all(isinstance(c[k], str) for k in ("titulo", "control", "impacto")))
    if not ok:
        raise ErrorPerfil("campos")
    return dict(c)


def redactar_tanda(tanda, paquete, proveedor, *, modelo, tope_usd, reloj=None) -> dict:
    kw = {} if reloj is None else {"reloj": reloj}
    return bm.redactar_tanda_generico(PERFIL, tanda, paquete, proveedor, modelo=modelo, tope_usd=tope_usd, **kw)


def verificar(texto, tanda, paquete) -> dict:
    return mod.verificar(texto, tanda, paquete)


def columna_fuente(origenes: list, paquete: dict) -> str:
    """Armada por el codigo desde los origenes: «MAN-X-001 v1 §4.2 pág. 37», «Ficha: instalación», «Descripción del sistema»."""
    por_ref = {i["ref"]: (d, i) for d in paquete["documentos"] for i in d["items"]}
    partes = []
    for o in origenes:
        if o["tipo"] == "manual" and o["ref"] in por_ref:
            d, it = por_ref[o["ref"]]
            m = udoc._RE_SECCION.match(it.get("seccion") or "")
            pag = it.get("pagina")
            texto = str(d["codigo"]) + (f" v{d['version']}" if d.get("version") else "")
            texto += f" §{m.group(1)}" if m else ""
            texto += f" pág. {pag}" if isinstance(pag, int) and not isinstance(pag, bool) else ""
            partes.append(texto)
        elif o["tipo"] == "ficha":
            grupo = o["ref"].partition(".")[0]
            partes.append("Ficha: " + FICHA_ROTULO.get(grupo, udoc.FICHA_ROTULO.get(grupo, grupo)))
        elif o["tipo"] == "descripcion":
            partes.append("Descripción del sistema")
        elif o["tipo"] == "proceso":
            partes.append(f"Proceso {o['ref']}")
    unicos = []
    for x in partes:
        if x not in unicos:
            unicos.append(x)
    return " | ".join(unicos)


def _confirmado_publico(item: dict) -> dict:
    """Lo que la persona confirmo. Las claves con guion bajo son de la segunda lectura (veredicto y pregunta): viajan aparte."""
    return {k: v for k, v in (item.get("confirmado") or {}).items() if not str(k).startswith("_")}


def _confirmada_por(item: dict) -> str:
    """«Confirmada por <usuario>, <fecha>» en la columna Fuente de una brecha inferida que la persona confirmo (respondio que no esta resuelta)."""
    p = (item.get("confirmado") or {}).get("_pregunta")
    if item.get("clase") != "brecha" or not isinstance(p, dict) or p.get("resp") != "no" or not isinstance(p.get("por"), str):
        return ""
    try:
        fecha = datetime.fromtimestamp(float(p["en"]), timezone.utc).strftime("%Y-%m-%d")
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return ""
    return f"Confirmada por {p['por']}, {fecha}"


def fila_publica(item: dict, paquete) -> dict:
    fila = {"id": item["id"], "tanda": item["tanda"], "orden": item["orden"], "clase": item["clase"], "grupo": item["grupo"],
            "texto": item["texto"], "texto_original": item.get("texto_original", item["texto"]), "editado": bool(item.get("editado")),
            "origenes": item["origenes"], "campos": item["campos"], "confirmado": _confirmado_publico(item), "estado": item["estado"],
            "decidido_por": item.get("decidido_por"), "decidido_en": item.get("decidido_en"), "doc_id": item.get("doc_id")}
    if paquete is not None:
        try:
            fila["fuente"] = columna_fuente(item["origenes"], paquete)
        except Exception:
            fila["fuente"] = ""
    marca = _confirmada_por(item)
    if marca and paquete is not None:
        fila["fuente"] = (fila["fuente"] + " | " if fila["fuente"] else "") + marca
    verif, pregunta = _verif_publica(item, paquete), _pregunta_publica(item)
    if verif is not None:
        fila["verif"] = verif
    if pregunta is not None:
        fila["pregunta"] = pregunta
    if isinstance(item.get("derivado"), dict):      # la conclusion: la arma el codigo, o la edito la persona y puede haber quedado desactualizada
        fila["derivado"] = {"editada": bool(item["derivado"].get("editada")), "desactualizada": bool(item["derivado"].get("desactualizada"))}
    cascada = ((item.get("confirmado") or {}).get("_verif") or {}).get("cascada_de")
    if isinstance(cascada, str) and item.get("estado") == "descartado":
        fila["cascada_de"] = cascada      # se descarto junto con otro item: la pantalla dice de cual y su salida es la de ese item
    return fila


def _verif_publica(item: dict, paquete):
    """El veredicto de la segunda lectura tal como lo muestra la pantalla, o None si el item no se verifico. Los desplazamientos de los
    fragmentos valen para el texto tal como lo vio el verificador (`texto_visto`): si la persona edito el texto despues, el veredicto
    queda `desactualizado` y no se resalta nada. Las fuentes candidatas las calcula el servidor y solo para lo que espera una decision."""
    v = (item.get("confirmado") or {}).get("_verif")
    if not isinstance(v, dict) or not v.get("v"):
        return None
    visto = vh.texto_visto(item)
    vigente = v.get("th") == vh.hash_texto(visto)
    d = v.get("d") if isinstance(v.get("d"), dict) else None
    salida = {"v": v["v"], "m": v.get("m", "ninguno"), "c": v.get("c"), "desactualizado": not vigente,
              "texto_visto": visto if vigente else None, "fragmentos": [list(x) for x in v.get("f") or []] if vigente else [],
              "fuera": bool(v.get("fuera")), "cascada_de": v.get("cascada_de"),
              "d": None if d is None else {"salida": d.get("salida"), "por": d.get("por"), "en": d.get("en")},
              "abierto": v["v"] in ("parcial", "no_sostenido") and d is None and item.get("estado") != "descartado", "candidatas": []}
    if paquete is not None and v["v"] == "parcial" and d is None and vigente and item.get("estado") == "propuesto":
        salida["candidatas"] = vh.candidatas(item, paquete)
    return salida


def _pregunta_publica(item: dict):
    """La pregunta de una brecha que dedujo el modelo y las fuentes no declaran: abierta hasta que la persona responde (si, no, no_se)."""
    p = (item.get("confirmado") or {}).get("_pregunta")
    if not isinstance(p, dict) or not p.get("inf"):
        return None
    resp = p.get("resp") if p.get("resp") in ("si", "no", "no_se") else None
    return {"resp": resp, "abierta": resp is None, "por": p.get("por") if resp else None, "en": p.get("en") if resp else None}


def campos_documento(paquete=None) -> tuple:
    """S, P, D y los cinco factores de contexto siempre; el juicio de la tabla de documentos segun la categoria GAMP (PPQ en 3, DS en 4).
    Con el paquete vacio (el registro lo pide asi) solo vienen los fijos."""
    gamp = (paquete or {}).get("gamp") if isinstance(paquete, dict) else None
    campos = [CampoConfirmar("S", "Severidad (S)", "entero", minimo=1, maximo=5), CampoConfirmar("P", "Probabilidad (P)", "entero", minimo=1, maximo=3),
              CampoConfirmar("D", "Detectabilidad (D)", "entero", minimo=1, maximo=3)]
    piso = mod.PISO_PROVEEDOR_GAMP.get(gamp)           # el piso de un nivel lo fija el codigo: la lista que ve y valida el servidor ya no trae los de abajo
    for factor, nombre in doc.CAMPO_CONTEXTO.items():
        if factor == "Proveedor" and piso:       # una confirmacion Baja guardada antes del piso vuelve a pedirse, y la pantalla dice por que
            campos.append(CampoConfirmar(nombre, f"Factor de contexto: Proveedor (en GAMP {gamp}, a medida: mínimo {piso})", "opcion",
                                         mod.NIVELES[mod.NIVELES.index(piso):],
                                         mensaje=f"El proveedor de un desarrollo a medida en GAMP {gamp} es {piso} o Alta como mínimo (piso regulatorio): elegí uno de esos niveles."))
        else:
            campos.append(CampoConfirmar(nombre, f"Factor de contexto: {factor}", "opcion", mod.NIVELES))
    if gamp == "3":          # en 4 y 5 el PPQ (con IPQ y RPQ) es obligatorio sin pregunta: lo fija la matriz
        campos.append(CampoConfirmar("juicio_ppq", "Protocolo, informe y reporte de PQ", "opcion", doc.ESTADOS_JUICIO))
    if gamp == "4":
        campos.append(CampoConfirmar("juicio_ds", f"{nombres_documentos.es('DS')} (DS)", "opcion", doc.ESTADOS_JUICIO))
    return tuple(campos)


def base_de(S, db, pid, modo):
    """(None, codigo_de_error): un proyecto que ya tiene HLRA no lo vuelve a redactar en esta version (cambiaria los ids que otros
    documentos ya referencian)."""
    row, err = S._doc_resolve(db, pid, "HLRA", None)
    if err:
        return None, "hlra_ambiguo"
    return None, ("hlra_existente" if row is not None else None)


def cobertura(items: list, paquete: dict) -> dict:
    """Informa, no bloquea: items «usa» que ninguna funcion critica cita, documentos sin ninguna cita y funciones sin verificacion en OQ."""
    vivos = [f for f in items if f["estado"] != "descartado"]
    citados = {o["ref"] for f in vivos for o in f["origenes"] if o["tipo"] == "manual"}
    citados_por_funcion = {o["ref"] for f in vivos if f["clase"] == "funcion" for o in f["origenes"] if o["tipo"] == "manual"}
    usa = [i["ref"] for d in paquete["documentos"] for i in d["items"] if i["decision"] == "usa"]
    sin_funcion = [{"ref": r} for r in usa if r not in citados_por_funcion]
    sin_cita = [{"codigo": d["codigo"], "sigla": d["sigla"]} for d in paquete["documentos"] if not any(i["ref"] in citados for i in d["items"])]
    sin_oq = sum(1 for f in vivos if f["clase"] == "funcion"
                 and (f.get("confirmado") or {}).get("criticidad", f["campos"]["criticidad_propuesta"]) != "CRITICO")
    return {"items_usa_sin_funcion_critica": sin_funcion[:200], "total_items_usa": len(usa), "documentos_sin_cita": sin_cita,
            "funciones_sin_verif_oq": sin_oq}


def armar(items: list, paquete: dict, *, inventario=None, base=None, meta=None, confirmaciones=None, propuesta=None) -> dict:
    return doc.armar(items, paquete, inventario=inventario, base=base, meta=meta, confirmaciones=confirmaciones, propuesta=propuesta)


def avisos_cruzados(meta: dict) -> list:
    """«vp_desactualizado» si el VP existe y es anterior al HLRA guardado (el VP se redactó con otro HLRA)."""
    hlra, vp = (meta or {}).get("HLRA"), (meta or {}).get("VP")
    if not isinstance(hlra, dict) or not isinstance(vp, dict) or hlra.get("ambiguo") or vp.get("ambiguo"):
        return []
    try:
        return ["vp_desactualizado"] if float(vp["actualizado_en"]) < float(hlra["actualizado_en"]) else []
    except (KeyError, TypeError, ValueError):
        return []


PERFIL = Perfil(
    tipo=TIPO, agente=mod.AGENTE, documento="HLRA", modos=("nuevo",),
    decisiones=("aceptar", "editar", "descartar", "pendiente"),
    documentos_arriba=(), frenan_al_guardar=(), documentos_vecinos=("VP",),
    razon_cambio="documento_cambio", razon_aprobado="documento_aprobado", campos_item=CAMPOS_ITEM, texto_max=mod.LARGO_CONCLUSION[1], largos=mod.LARGO_POR_CLASE,
    aplica=lambda gamp, hlra=None: aplica_por_categoria("HLRA", gamp),
    campos_documento=campos_documento, usa_propuesta_doc=True, avisos_cruzados=avisos_cruzados,
    fuentes=fh.reunir, base_de=base_de, tandas=mod.tandas, verificar_particion=mod.verificar_particion,
    texto_sistema=mod.texto_sistema, esquema_salida=mod.esquema_salida, texto_sistema_calificado=mod.texto_sistema_calificado,
    esquema_calificado=lambda: mod.esquema_salida(True), mensaje_usuario=mod.mensaje_usuario, estimar=mod.estimar,
    verificar=verificar, redactar_tanda=redactar_tanda, verificar_texto_editado=mod.verificar_texto_editado,
    repetidos=mod.repetidos, campos_de_item=campos_de_item, fila_publica=fila_publica,
    armar=armar, autoverificacion=autov.DECLARACION, verificacion=vh.VERIFICACION, derivado=Derivado("conclusion", doc.armar_conclusion, doc.huella_conclusion), meta_de=doc.meta_de, cobertura=cobertura, versiones_vigentes=mod.versiones_vigentes)
