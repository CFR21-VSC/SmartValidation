"""Perfil de HLRA: una sola tanda; el modelo propone alcance, procesos, funciones criticas, brechas, factores y S, P, D; la persona
confirma lo que depende de su juicio (S, P, D, criticidad de cada funcion, juicio de la tabla de documentos) y el codigo arma el
documento exacto que leen el renderer, el validador y el motor. Nada de este modulo toca la base ni la red.

Item canonico por clase (campos propuestos por el modelo; `confirmado` lo fija la persona):
  funcion:  campos {"impacto", "criticidad_propuesta" CRITICO|ALTO|MEDIO, "verif_oq" Sí|No}; confirmado {"criticidad"}
  proceso:  campos {"funcion_sistema", "criticidad_propuesta" alta|media|baja}
  brecha:   campos {"titulo", "control", "impacto", "severidad", "tema", "contradiccion"}
  alcance_incluido / alcance_excluido: campos {}
"""
from . import redactor_base_modelo as bm, redactor_hlra_documento as doc, redactor_hlra_fuentes as fh, redactor_hlra_modelo as mod
from .redactor_base_perfil import CampoConfirmar, ErrorPerfil, Perfil, aplica_por_categoria

TIPO = "HLRA"
CRITICIDADES = ("CRITICO", "ALTO", "MEDIO")
CAMPOS_ITEM = (CampoConfirmar("criticidad", "Criticidad", "opcion", CRITICIDADES, clases=("funcion",)),)
_CLAVES = {"funcion": ("impacto", "criticidad_propuesta", "verif_oq"), "proceso": ("funcion_sistema", "criticidad_propuesta"),
           "brecha": ("titulo", "control", "impacto", "severidad", "tema", "contradiccion"), "alcance_incluido": (), "alcance_excluido": ()}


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


def fila_publica(item: dict, paquete) -> dict:
    return {"id": item["id"], "tanda": item["tanda"], "orden": item["orden"], "clase": item["clase"], "grupo": item["grupo"],
            "texto": item["texto"], "texto_original": item.get("texto_original", item["texto"]), "editado": bool(item.get("editado")),
            "origenes": item["origenes"], "campos": item["campos"], "confirmado": item.get("confirmado") or {}, "estado": item["estado"],
            "decidido_por": item.get("decidido_por"), "decidido_en": item.get("decidido_en"), "doc_id": item.get("doc_id")}


def armar(items: list, paquete: dict, *, inventario=None, base=None, meta=None, confirmaciones=None, propuesta=None) -> dict:
    return doc.armar(items, paquete, inventario=inventario, base=base, meta=meta, confirmaciones=confirmaciones, propuesta=propuesta)


def _no_hecho(*_a, **_k):
    raise NotImplementedError


PERFIL = Perfil(
    tipo=TIPO, agente=mod.AGENTE, documento="HLRA", modos=("nuevo",), una_tanda=True,
    decisiones=("aceptar", "editar", "descartar", "pendiente"),
    documentos_arriba=(), frenan_al_guardar=(), documentos_vecinos=("VP",),
    razon_cambio="documento_cambio", razon_aprobado="documento_aprobado", campos_item=CAMPOS_ITEM,
    aplica=lambda gamp, hlra=None: aplica_por_categoria("HLRA", gamp),
    fuentes=fh.reunir, base_de=_no_hecho, tandas=mod.tandas, verificar_particion=mod.verificar_particion,
    texto_sistema=mod.texto_sistema, esquema_salida=mod.esquema_salida, mensaje_usuario=mod.mensaje_usuario, estimar=mod.estimar,
    verificar=verificar, redactar_tanda=redactar_tanda, verificar_texto_editado=mod.verificar_texto_editado,
    repetidos=mod.repetidos, campos_de_item=campos_de_item, fila_publica=fila_publica,
    armar=armar, meta_de=doc.meta_de, cobertura=_no_hecho, versiones_vigentes=mod.versiones_vigentes)
