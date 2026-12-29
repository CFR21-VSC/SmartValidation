"""Perfil de URS: envuelve las funciones del redactor de URS sin editarlas (asi no cambia ninguna huella de versiones.json).

Adapta los requisitos planos de hoy a items canonicos (`campos`: tipo y criticidad propuestos, criticidad del HLRA, tema y nota;
`confirmado`: tipo y criticidad que fijo la persona) y de vuelta. Nada de este modulo toca la base ni la red.
"""
from . import redactor_urs_documento as doc, redactor_urs_fuentes as fu, redactor_urs_modelo as mod, redactor_urs_tandas as ta
from . import redactor_afirmaciones as af, redactor_urs_autoverificar as autov, redactor_urs_integridad as integ
from .redactor_base_perfil import CampoConfirmar, ErrorPerfil, Perfil, aplica_por_categoria

TIPO = "URS"
_REQUISITOS = ("funcional", "no_funcional")      # un punto abierto no tiene tipo ni criticidad: no es un requisito
CAMPOS_ITEM = (CampoConfirmar("tipo", "Tipo", "opcion", ("M", "D"), clases=_REQUISITOS, mensaje="El tipo no es válido."),
               CampoConfirmar("criticidad", "Criticidad", "opcion", ("CRITICO", "ALTO", "MEDIO"), clases=_REQUISITOS,
                              mensaje="La criticidad no es válida."))
# Los textos de siempre del redactor de URS, que hablan de «requisitos» (los de la base hablan de «elementos»).
MENSAJES = {"faltan_confirmaciones": "Falta decidir o confirmar el tipo y la criticidad de algunos requisitos.",
            "total_distinto": "La cantidad de requisitos cambió respecto de lo que viste. Revisá la propuesta y volvé a intentar.",
            "sin_requisitos": "No hay ningún requisito aceptado para guardar.",
            "documento_invalido": "No se pudo armar el documento con los requisitos aceptados."}
_CLAVES_CAMPOS = ("tipo_propuesto", "criticidad_propuesta", "criticidad_hlra", "tema", "nota_ref")


# ── Adaptacion plano <-> canonico ───────────────────────────────────────────

def a_item(req: dict) -> dict:
    """Requisito plano (lo que devuelve modelo.verificar) -> item canonico sin id."""
    if req.get("clase") == af.CLASE_PUNTO:
        return {"tanda": req.get("tanda"), "clase": af.CLASE_PUNTO, "grupo": req["grupo"], "texto": req["texto"],
                "origenes": [dict(o) for o in req["origenes"]], "campos": {}}
    return {"tanda": req.get("tanda"), "clase": req["clase"], "grupo": req["grupo"], "texto": req["texto"],
            "origenes": [dict(o) for o in req["origenes"]],
            "campos": {"tipo_propuesto": req["tipo_propuesto"], "criticidad_propuesta": req["criticidad_propuesta"],
                       "criticidad_hlra": req.get("criticidad_hlra"), "tema": req.get("tema") or "ninguno",
                       "nota_ref": req.get("nota_ref") or "", "hlra_ref": req.get("hlra_ref") or "",
                       "carencia": bool(req.get("carencia"))}}


def a_plano(item: dict) -> dict:
    """Item canonico del almacen -> la fila plana que conoce el redactor de URS (claves de hoy)."""
    c, conf = item.get("campos") or {}, item.get("confirmado") or {}
    return {"id": item["id"], "tanda": item["tanda"], "orden": item["orden"], "clase": item["clase"], "grupo": item["grupo"],
            "texto": item["texto"], "texto_original": item.get("texto_original", item["texto"]), "editado": bool(item.get("editado")),
            "origenes": item["origenes"], "tipo_propuesto": c.get("tipo_propuesto"),
            "criticidad_propuesta": c.get("criticidad_propuesta"), "criticidad_hlra": c.get("criticidad_hlra"),
            "criticidad_origen": "hlra" if c.get("criticidad_hlra") else "agente", "tema": c.get("tema") or "ninguno",
            "nota_ref": c.get("nota_ref") or "", "carencia": bool(c.get("carencia")), "estado": item["estado"], "tipo_confirmado": conf.get("tipo"),
            "criticidad_confirmada": conf.get("criticidad"), "decidido_por": item.get("decidido_por"),
            "decidido_en": item.get("decidido_en"), "urs_id": item.get("doc_id")}


# ── Funciones del contrato ──────────────────────────────────────────────────

def verificar(texto, tanda, paquete) -> dict:
    v = mod.verificar(texto, tanda, paquete)
    return {"forma_ok": v["forma_ok"], "items": [a_item(r) for r in v["requisitos"]], "documento": {}, "descartados": v["descartados"]}


def redactar_tanda(tanda, paquete, proveedor, *, modelo, tope_usd, reloj=None) -> dict:
    kw = {} if reloj is None else {"reloj": reloj}
    res = mod.redactar_tanda(tanda, paquete, proveedor, modelo=modelo, tope_usd=tope_usd, **kw)
    return {"resultado": res["resultado"], "items": [a_item(r) for r in res["requisitos"]], "documento": {},
            "descartados": res["descartados"], "uso": res["uso"], "error": res["error"]}


def enriquecer(items: list, paquete: dict) -> list:
    """La criticidad propuesta sale del HLRA cuando el requisito apunta a una funcion que la trae; si no, la del modelo."""
    salida = []
    for it in items:
        c = it["campos"]
        if it["clase"] == af.CLASE_PUNTO:
            salida.append(it)
            continue
        crit, origen = doc.criticidad_sugerida({"hlra_ref": c.get("hlra_ref"), "criticidad_propuesta": c["criticidad_propuesta"]},
                                               paquete["hlra"])
        salida.append({**it, "campos": {**c, "criticidad_propuesta": crit, "criticidad_hlra": crit if origen == "hlra" else None}})
    return salida


def campos_de_item(item: dict) -> dict:
    c = item.get("campos") if isinstance(item, dict) else None
    if isinstance(item, dict) and item.get("clase") == af.CLASE_PUNTO:
        if c not in (None, {}):
            raise ErrorPerfil("campos")
        return {}
    if (not isinstance(c, dict) or c.get("tipo_propuesto") not in ("M", "D")
            or c.get("criticidad_propuesta") not in ("CRITICO", "ALTO", "MEDIO")
            or c.get("criticidad_hlra") not in (None, "CRITICO", "ALTO", "MEDIO")
            or not isinstance(c.get("tema"), str) or not isinstance(c.get("nota_ref"), str)):
        raise ErrorPerfil("campos")
    return {**{k: c[k] for k in _CLAVES_CAMPOS}, "carencia": bool(c.get("carencia"))}


def fila_publica(item: dict, paquete) -> dict:
    fila = a_plano(item)
    if paquete is not None:
        try:
            fila["fuente"] = doc.columna_fuente(item["origenes"], paquete, fila["tema"], fila["carencia"])
        except Exception:
            fila["fuente"] = ""
    return fila


def armar(items: list, paquete: dict, *, inventario: dict, base, meta: dict, confirmaciones=None) -> dict:
    puntos = af.deduplicar_puntos([{"texto": f["texto"], "origenes": f["origenes"]} for f in items if f["clase"] == af.CLASE_PUNTO and f["estado"] != "fuera_alcance"])
    items = [f for f in items if f["clase"] != af.CLASE_PUNTO]
    reqs = [{"req_id": f["id"], "clase": f["clase"], "grupo": f["grupo"], "texto": f["texto"], "origenes": f["origenes"],
             "tipo": (f.get("confirmado") or {}).get("tipo"), "criticidad": (f.get("confirmado") or {}).get("criticidad"),
             "tema": (f.get("campos") or {}).get("tema") or "ninguno", "nota_ref": (f.get("campos") or {}).get("nota_ref") or "",
             "carencia": bool((f.get("campos") or {}).get("carencia")), "fuera_alcance": f["estado"] == "fuera_alcance"} for f in items]
    r = doc.armar(reqs, paquete, inventario=inventario, base=base, meta=meta, puntos=puntos)
    return {"documento": r["documento"], "ids": r["ids"]}


def cobertura(items: list, paquete: dict) -> dict:
    """Funciones «usa» y pasos del mapa que ningun requisito (no descartado) cita."""
    citados = {o["ref"] for f in items if f["estado"] != "descartado" for o in f["origenes"]}
    funciones = [{"ref": i["ref"], "nombre": i["nombre"]} for d in paquete["documentos"] for i in d["items"]
                 if i["decision"] == "usa" and i["tipo"] == "funciones" and i["ref"] not in citados]
    pasos = [{"id": p["id"], "proceso": p["proceso"]} for p in paquete["mapa"]["pasos"]
             if not p.get("fuera_sistema") and p["id"] not in citados]
    return {"funciones_sin_requisito": funciones[:200], "pasos_sin_requisito": pasos[:200],
            "total_funciones": len(funciones), "total_pasos": len(pasos)}


def base_de(S, db, pid, modo):
    """(base, codigo_de_error). base = {"rev", "existentes"} del URS actual (modo agregar) o None (modo nuevo)."""
    row, err = S._doc_resolve(db, pid, "URS", None)
    if err:
        return None, "urs_ambiguo"
    if modo == "nuevo":
        return None, ("urs_existente" if row is not None else None)
    if row is None:
        return None, "sin_urs_base"
    return {"rev": int(row["rev"]), "existentes": doc.existentes_de(S._doc_content(row))}, None


def meta_de(documentos, pid, usuario, datos_proyecto, ahora):
    """Portada de un URS nuevo (vive en redactor_urs_guardar; se importa al usarla porque ese modulo importa este perfil)."""
    from . import redactor_urs_guardar
    return redactor_urs_guardar.meta_de(documentos, pid, usuario, datos_proyecto, ahora)


PERFIL = Perfil(
    tipo=TIPO, agente=mod.AGENTE, documento="URS", modos=("nuevo", "agregar"),
    decisiones=("aceptar", "editar", "descartar", "fuera_alcance", "pendiente"),
    documentos_arriba=("HLRA", "VP"), frenan_al_guardar=(), documentos_vecinos=(),
    razon_cambio="urs_cambio", mensajes=MENSAJES, razon_aprobado="urs_aprobado", campos_item=CAMPOS_ITEM, largos={"funcional": (mod.TEXTO_MIN, mod.TEXTO_MAX), "no_funcional": (mod.TEXTO_MIN, mod.TEXTO_MAX),
                                     af.CLASE_PUNTO: (af.PUNTO_MIN, mod.TEXTO_MAX)}, confirmar_sueltos=("tipo", "criticidad"), meta_de=meta_de,
    campos_documento=lambda paquete=None: (), aplica=lambda gamp, hlra=None: aplica_por_categoria("URS", gamp),
    fuentes=fu.reunir, base_de=base_de, tandas=ta.particionar, verificar_particion=ta.verificar_particion,
    texto_sistema=mod.texto_sistema, esquema_salida=mod.esquema_salida, mensaje_usuario=mod.mensaje_usuario, estimar=mod.estimar,
    verificar=verificar, redactar_tanda=redactar_tanda, verificar_texto_editado=mod.verificar_texto_editado,
    repetidos=mod.descartar_repetidos, enriquecer=enriquecer, campos_de_item=campos_de_item, fila_publica=fila_publica,
    armar=armar, autoverificacion=autov.DECLARACION, cobertura=cobertura, avisos_de_paquete=integ.avisos, avisos_cruzados=lambda meta: [], versiones_vigentes=mod.versiones_vigentes)
