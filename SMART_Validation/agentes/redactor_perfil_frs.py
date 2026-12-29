"""Perfil de FRS: el modelo redacta requisitos sueltos (funcionales, de interfaz, de desempeno, de error) con el URS de origen que
cada uno traza; el codigo hereda tipo (M/D) y criticidad del URS, numera, arma el documento y calcula la cobertura. La persona decide
cada item (aceptar, editar o descartar) y eso confirma su trazado; el unico campo a confirmar es el destino de un URS sin funcion. Nada de este modulo toca la
base ni la red.

Item canonico: clase funcional|interfaz|desempeno|error; campos exactos {"urs_origen": [URS-...], "protocolo", "rotulo", "notificacion"}.
Un URS sin funcion del sistema es la clase sin_funcion ({"urs_origen": [URS], "destino"}): la persona confirma el destino. Un calculo o
una regla de decision es la clase regla (suma "entradas" y "resultado") y un URS cuya logica ninguna fuente describe, la clase
logica_no_documentada ({"urs_origen": [URS]}).
"""
from . import redactor_frs_documento as dfr, redactor_frs_fuentes as ff, redactor_frs_modelo as mod, redactor_frs_tandas as tn
from . import redactor_afirmaciones as af, redactor_base_modelo as bm
from . import redactor_frs_autoverificar as autov, redactor_urs_documento as udoc
from .redactor_base_perfil import CampoConfirmar, ErrorPerfil, Perfil, aplica_por_categoria

TIPO = "FRS"
MENSAJES = {"frs_existente": "El proyecto ya tiene un FRS: en esta versión no se vuelve a redactar.",
            "frs_ambiguo": "El proyecto tiene más de un FRS: no se puede elegir cuál usar."}


CAMPOS_ITEM = (CampoConfirmar("destino", "Destino", "opcion", tuple(mod.DESTINOS), clases=(mod.CLASE_SIN_FUNCION,),
                              mensaje="El destino no es válido."),)


def campos_de_item(item: dict) -> dict:
    c = item.get("campos") if isinstance(item, dict) else None
    if isinstance(item, dict) and item.get("clase") in af.CLASES_DE_PUNTO:      # un punto abierto o una contradiccion no traza a un URS ni lleva protocolo, rotulo ni notificacion
        if c not in (None, {}):
            raise ErrorPerfil("campos")
        return {}
    clase = item.get("clase") if isinstance(item, dict) else None
    if clase == mod.CLASE_SIN_FUNCION:
        ok = mod.campos_destino_ok(c)
    else:
        ok = mod.campos_logica_ok(c) if clase == mod.CLASE_LOGICA else mod.campos_ok(c, clase)
    if not ok:
        raise ErrorPerfil("campos")
    return dict(c)


def redactar_tanda(tanda, paquete, proveedor, *, modelo, tope_usd, reloj=None) -> dict:
    kw = {} if reloj is None else {"reloj": reloj}
    return bm.redactar_tanda_generico(PERFIL, tanda, paquete, proveedor, modelo=modelo, tope_usd=tope_usd, **kw)


def verificar(texto, tanda, paquete) -> dict:
    return mod.verificar(texto, tanda, paquete)


def columna_fuente(origenes: list, paquete: dict) -> str:
    """Armada por el codigo desde los origenes: «MAN-X-001 v1 §4.2 pág. 37», «Mapa de procesos», «Ficha: interfaces»."""
    por_ref = {i["ref"]: (d, i) for d in paquete.get("documentos") or [] for i in d["items"]}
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
        elif o["tipo"] == "pagina":
            pagina = tn.pagina_de(paquete, o["ref"])
            if pagina is not None:          # como las citas del URS: «MAN pág. 37»
                partes.append(f'{pagina["sigla"]} pág. {pagina["n"]}')
        elif o["tipo"] == "mapa":
            partes.append("Mapa de procesos")
        elif o["tipo"] == "ficha":
            grupo = o["ref"].partition(".")[0]
            partes.append("Ficha: " + udoc.FICHA_ROTULO.get(grupo, grupo))
    unicos = []
    for x in partes:
        if x not in unicos:
            unicos.append(x)
    return " | ".join(unicos)


def fila_publica(item: dict, paquete) -> dict:
    campos = mod.campos_vigentes(item)
    fila = {"id": item["id"], "tanda": item["tanda"], "orden": item["orden"], "clase": item["clase"], "grupo": item["grupo"],
            "texto": item["texto"], "texto_original": item.get("texto_original", item["texto"]), "editado": bool(item.get("editado")),
            "origenes": item["origenes"], "campos": campos, "confirmado": item.get("confirmado") or {}, "estado": item["estado"],
            "decidido_por": item.get("decidido_por"), "decidido_en": item.get("decidido_en"), "doc_id": item.get("doc_id")}
    fila["origenes_heredados"] = []
    if paquete is not None:
        heredado = {"refs": [], "piezas": [], "documentos": []}
        try:                         # las citas primarias del URS que traza: derivadas al leer (lo guardado no cambia)
            heredado = mod.origenes_heredados(item, paquete)
        except Exception:
            pass
        fila["origenes_heredados"] = heredado["refs"]
        try:
            fila["fuente"] = columna_fuente(list(item["origenes"]) + heredado["refs"], paquete)
        except Exception:
            try:
                fila["fuente"] = columna_fuente(item["origenes"], paquete)
            except Exception:
                fila["fuente"] = ""
        propias = fila["fuente"].split(" | ") if fila["fuente"] else []
        fila["fuente"] = " | ".join(propias + [x for x in heredado["piezas"] if x not in propias])      # lo que no se resuelve a un item queda como texto
        try:                         # la marca de carencia del URS de origen se hereda por codigo (no la pide al modelo ni cambia el paquete)
            por_id = dfr.fu_urs.por_id(paquete["urs"])
            if any(udoc.FRASE_CARENCIA in str((por_id.get(u) or {}).get("fuente") or "") for u in campos.get("urs_origen") or []):
                fila["fuente"] = (fila["fuente"] + " | " if fila["fuente"] else "") + udoc.FRASE_CARENCIA
        except Exception:
            pass
        try:
            heredado = dfr.heredar(campos.get("urs_origen") or [], paquete["urs"])
            campos["tipo_heredado"], campos["criticidad_heredada"] = heredado["tipo"], heredado["criticidad"]
        except Exception:
            pass
    return fila


def base_de(S, db, pid, modo):
    """(None, codigo): un proyecto que ya tiene FRS no lo vuelve a redactar en esta version."""
    row, err = S._doc_resolve(db, pid, "FRS", None)
    if err:
        return None, "frs_ambiguo"
    return None, ("frs_existente" if row is not None else None)


def cobertura(items: list, paquete: dict) -> dict:
    return dfr.cobertura_de(items, paquete, tope=200, aparte_puntos=True)       # la pantalla recibe a lo sumo 200 y el total real en `total_sin_frs`


def armar(items: list, paquete: dict, *, inventario=None, base=None, meta=None, confirmaciones=None) -> dict:
    puntos = af.deduplicar_puntos([{"texto": i["texto"], "origenes": i["origenes"]} for i in items if i.get("clase") == af.CLASE_PUNTO])
    items = [i for i in items if i.get("clase") not in af.CLASES_DE_PUNTO]       # la contradiccion no declarada no se publica: es un aviso
    return dfr.armar(items, paquete, inventario=inventario, base=base, meta=meta, confirmaciones=confirmaciones, puntos=puntos)


def particionar(paquete: dict, existentes=None) -> list:
    return tn.particionar(paquete, existentes, max_urs=tn.TANDA_MAX_URS)


def repesca(filas: list, paquete: dict, tandas: list) -> list:
    """Los URS en alcance que ninguna tanda cubrio (ni dejo como punto abierto) vuelven a pedirse en tandas propias."""
    sin = dfr.cobertura_de(filas, paquete, aparte_puntos=True)["urs_sin_frs"]
    return tn.repesca(sin, paquete, tandas, max_urs=tn.TANDA_MAX_URS)


def repesca_informada(filas: list, paquete: dict, tandas: list, progreso: list, ronda: int) -> list:
    """La repesca de la ronda `ronda` (hasta dos): solo lo que sigue sin cubrir. La ronda queda en la tanda, para que un trabajo
    reanudado no haga una de mas."""
    return [{**t, "ronda": ronda} for t in repesca(filas, paquete, tandas)]


PERFIL = Perfil(
    tipo=TIPO, agente=mod.AGENTE, documento="FRS", modos=("nuevo",),
    decisiones=("aceptar", "editar", "descartar", "pendiente"),
    documentos_arriba=("URS", "HLRA"), frenan_al_guardar=("URS",), documentos_vecinos=(),
    razon_cambio="documento_cambio", razon_aprobado="documento_aprobado",
    largos={**{c: mod.LARGO_POR_CLASE[c] for c in mod.CLASES}, **{c: (af.PUNTO_MIN, 300) for c in af.CLASES_DE_PUNTO}},
    texto_max=mod.LARGO_TEXTO_REGLA[1], mensajes=MENSAJES,
    campos_item=CAMPOS_ITEM, campos_documento=lambda paquete=None: (),
    campos_editables=mod.CAMPOS_EDITABLES, verificar_campos_editados=mod.verificar_campos_editados,
    aplica=lambda gamp, hlra=None: aplica_por_categoria("FRS", gamp),
    fuentes=ff.reunir, base_de=base_de, tandas=particionar, verificar_particion=tn.verificar_particion,
    texto_sistema=mod.texto_sistema, esquema_salida=mod.esquema_salida, texto_sistema_calificado=mod.texto_sistema_calificado,
    mensaje_usuario=mod.mensaje_usuario, estimar=mod.estimar,
    verificar=verificar, redactar_tanda=redactar_tanda, verificar_texto_editado=mod.verificar_texto_editado,
    repetidos=mod.repetidos, vincular=mod.vincular, fusionar=mod.fusionar_reglas, motivo_fusion=mod.MOTIVO_REGLA_UNIDA, anotar_tanda=mod.anotar_paginas, anotar_descartes=mod.anotar_descartes, segunda_busqueda=mod.segunda_busqueda, retirar=mod.logica_ya_en_regla,
    paquete_de_correccion=mod.paquete_de_correccion, repesca=repesca, rondas_repesca=2, repesca_informada=repesca_informada,
    campos_de_item=campos_de_item, fila_publica=fila_publica,
    armar=armar, autoverificacion=autov.DECLARACION, meta_de=dfr.meta_de, cobertura=cobertura, versiones_vigentes=mod.versiones_vigentes)
