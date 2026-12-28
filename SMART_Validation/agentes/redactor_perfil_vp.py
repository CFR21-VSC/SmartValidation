"""Perfil del Plan de Validacion (VP): una sola tanda; el modelo escribe proposito, alcance y justificacion de la estrategia citando
fuentes; el codigo decide documentos, fases, definiciones, severidades y criterios; los nombres y las fechas los completa la persona
(campos editables de las filas de responsabilidades y cronograma) y lo que falte queda pendiente a la vista. Nada de este modulo toca la
base ni la red.

Item canonico por clase:
  proposito / alcance_incluido / alcance_excluido / estrategia: campos {}
  responsable: campos {"rol", "nombre"};  cronograma: campos {"etapa", "documentos", "fecha"}
"""
from . import redactor_base_modelo as bm, redactor_vp_autoverificar as autov, redactor_vp_documento as doc, redactor_vp_fuentes as fv
from . import redactor_vp_modelo as mod
from .redactor_base_perfil import CampoConfirmar, ErrorPerfil, Perfil, aplica_por_categoria

TIPO = "VP"
FUENTE_FIJA = "Fila fija del plan (la pone el sistema)"
_CLAVES = {**{c: () for c in mod.CLASES_MODELO}, "responsable": ("rol", "nombre"), "cronograma": ("etapa", "documentos", "fecha")}
_ROTULO_HLRA = {"GAMP": "categoría GAMP", "IRO": "IRO"}
_ROTULO_PREFIJO = {"INC": "alcance incluido", "EXC": "alcance excluido", "PROC": "proceso", "EST": "estrategia"}


def campos_de_item(item: dict) -> dict:
    c = item.get("campos") if isinstance(item, dict) else None
    claves = _CLAVES.get(item.get("clase") if isinstance(item, dict) else None)
    if claves is None or not isinstance(c, dict) or set(c) != set(claves) or not all(isinstance(v, str) for v in c.values()):
        raise ErrorPerfil("campos")
    return dict(c)


def redactar_tanda(tanda, paquete, proveedor, *, modelo, tope_usd, reloj=None) -> dict:
    kw = {} if reloj is None else {"reloj": reloj}
    return bm.redactar_tanda_generico(PERFIL, tanda, paquete, proveedor, modelo=modelo, tope_usd=tope_usd, **kw)


def _rotulo(o: dict) -> str:
    tipo, ref = o.get("tipo"), str(o.get("ref"))
    if tipo == "hlra":
        if ref in _ROTULO_HLRA:
            return "HLRA: " + _ROTULO_HLRA[ref]
        prefijo, _, n = ref.partition("-")
        return f"HLRA: {_ROTULO_PREFIJO[prefijo]} {n}" if prefijo in _ROTULO_PREFIJO else "HLRA: " + ref
    if tipo == "mapa":
        return "Mapa " + ref
    if tipo == "ficha":
        return "Ficha: " + ref.replace("_", " ")
    if tipo == "descripcion":
        return "Descripción del sistema"
    return ref


def columna_fuente(origenes: list) -> str:
    return " | ".join(dict.fromkeys(_rotulo(o) for o in origenes if isinstance(o, dict)))


def fila_publica(item: dict, paquete) -> dict:
    confirmado = {k: v for k, v in (item.get("confirmado") or {}).items() if not str(k).startswith("_")}
    fila = {"id": item["id"], "tanda": item["tanda"], "orden": item["orden"], "clase": item["clase"], "grupo": item["grupo"],
            "texto": item["texto"], "texto_original": item.get("texto_original", item["texto"]), "editado": bool(item.get("editado")),
            "origenes": item["origenes"], "campos": doc.campos_de(item), "confirmado": confirmado, "estado": item["estado"],
            "decidido_por": item.get("decidido_por"), "decidido_en": item.get("decidido_en"), "doc_id": item.get("doc_id")}
    if paquete is not None:
        # las filas de responsabilidades y de cronograma las pone el código desde el catálogo: no citan fuentes y no es que les falten
        fila["fuente"] = columna_fuente(item["origenes"]) or (FUENTE_FIJA if item["clase"] in mod.EDITABLES_POR_CLASE else "")
    return fila


def campos_documento(paquete=None) -> tuple:
    return (CampoConfirmar("tipo_validacion", "Tipo de validación", "opcion", tuple(mod.catalogo()["tipos_validacion"])),)


def base_de(S, db, pid, modo):
    """(None, codigo_de_error): un proyecto que ya tiene VP no lo vuelve a redactar en esta version."""
    row, err = S._doc_resolve(db, pid, "VP", None)
    if err:
        return None, "vp_ambiguo"
    return None, ("vp_existente" if row is not None else None)


def cobertura(items: list, paquete: dict) -> dict:
    """Informa, no bloquea: los documentos que el plan lleva y los que no, segun el HLRA, y las filas sin nombre o sin fecha."""
    vivos = [f for f in items if f["estado"] != "descartado"]
    return {"documentos_vp": [d["sigla"] for d in doc.aplican(paquete)],
            "no_aplican": [d["sigla"] for d in paquete["documentos_hlra"] if d not in doc.aplican(paquete)],
            "sin_nombre": sum(1 for f in vivos if f["clase"] == "responsable" and not doc.campos_de(f)["nombre"]),
            "sin_fecha": sum(1 for f in vivos if f["clase"] == "cronograma" and not doc.campos_de(f)["fecha"])}


PERFIL = Perfil(
    tipo=TIPO, agente=mod.AGENTE, documento="VP", modos=("nuevo",),
    decisiones=("aceptar", "editar", "descartar", "pendiente"),
    documentos_arriba=("HLRA", "URS", "FRS", "RA"), frenan_al_guardar=("HLRA",),
    razon_cambio="documento_cambio", razon_aprobado="documento_aprobado", texto_max=mod.LARGO_PARRAFO[1], largos=mod.LARGO_POR_CLASE,
    campos_editables=mod.CAMPOS_EDITABLES, verificar_campos_editados=mod.verificar_campos_editados,
    aplica=lambda gamp, hlra=None: aplica_por_categoria("VP", gamp),
    campos_documento=campos_documento, fuentes=fv.reunir, base_de=base_de, tandas=mod.tandas,
    verificar_particion=mod.verificar_particion, texto_sistema=mod.texto_sistema, esquema_salida=mod.esquema_salida,
    mensaje_usuario=mod.mensaje_usuario, estimar=mod.estimar, verificar=mod.verificar, redactar_tanda=redactar_tanda,
    verificar_texto_editado=mod.verificar_texto_editado, repetidos=mod.repetidos, campos_de_item=campos_de_item,
    fila_publica=fila_publica, armar=doc.armar, autoverificacion=autov.DECLARACION, meta_de=doc.meta_de, cobertura=cobertura,
    versiones_vigentes=mod.versiones_vigentes)
