"""Perfil de RA: el modelo propone, por tanda de URS, riesgos funcionales (peligro, control existente solo con fuente, mitigacion aparte,
S/P/D y residuales con fundamento) y exclusiones de URS sin riesgo con su motivo; la persona confirma S, P, D, la probabilidad y la
deteccion residual de cada riesgo y si acepta la mitigacion propuesta; el codigo calcula niveles y residuales, aplica los pisos de severidad,
numera y arma el documento. Nada de este modulo toca la base ni la red.

Item canonico: clase riesgo|exclusion; `campos` exactos de un riesgo {"urs", "control", "mitigacion", "S_propuesta", ..., "respaldo_residual",
"fundamento", "gap", "fc"} o de una exclusion {"urs", "marcador"}. Lo que la persona confirma (S, P, D, Pres, Dres, mitigacion) vive en `confirmado`.
"""
import dataclasses

from . import redactor_base_almacen as alm, redactor_base_modelo as bm, redactor_frs_urs as fu_urs, redactor_perfil_frs as pfrs
from . import redactor_ra_infra as infra, redactor_ra_autoverificar as autov, redactor_ra_calculo as ca, redactor_ra_documento as doc, redactor_ra_fuentes as fr
from . import redactor_ra_citas as citas, redactor_ra_coherencia as coherencia, redactor_ra_rehacer as rehacer, redactor_ra_consolidar as consolidar, redactor_ra_modelo as mod, redactor_ra_pisos as pisos, redactor_ra_residual as residual, redactor_ra_tandas as tr
from .redactor_base_perfil import CampoConfirmar, ErrorPerfil, Perfil, aplica_por_categoria

TIPO = "RA"
MENSAJES = {"ra_existente": "El proyecto ya tiene un RA: en esta versión no se vuelve a redactar.",
            "ra_ambiguo": "El proyecto tiene más de un RA: no se puede elegir cuál usar."}
CAMPOS_ITEM = (CampoConfirmar("S", "Severidad (S)", "entero", minimo=1, maximo=5, clases=("riesgo",)),
               CampoConfirmar("P", "Probabilidad (P)", "entero", minimo=1, maximo=3, clases=("riesgo",)),
               CampoConfirmar("D", "Detectabilidad (D)", "entero", minimo=1, maximo=3, clases=("riesgo",)),
               CampoConfirmar("Pres", "Probabilidad residual", "entero", minimo=1, maximo=3, clases=("riesgo",)),
               CampoConfirmar("Dres", "Detección residual", "entero", minimo=1, maximo=3, clases=("riesgo",)),
               CampoConfirmar("mitigacion", "Mitigación propuesta", "opcion", ("aceptada", "rechazada"), clases=("riesgo",), exige_campo="mitigacion"))


def campos_de_item(item: dict) -> dict:
    c = item.get("campos") if isinstance(item, dict) else None
    if not mod.campos_ok(c):
        raise ErrorPerfil("campos")
    return dict(c)


def apartar_vinculos(verificado: dict, pares=None) -> dict:
    """Los riesgos con brecha salen de `items` como vinculos: la base los pasa por `vincular`, que puede sumarlos a una fila de otra tanda."""
    con = [i for i in verificado.get("items") or [] if i["clase"] == "riesgo" and i["campos"].get("gap")]
    if not con:
        return verificado
    return {**verificado, "items": [i for i in verificado["items"] if not any(i is c for c in con)],
            "vinculos": [{"item": i, "pares": pares or {}} for i in con]}


def redactar_tanda(tanda, paquete, proveedor, *, modelo, tope_usd, reloj=None) -> dict:
    kw = {} if reloj is None else {"reloj": reloj}
    visto, al_ira, cifras = {}, [], {}

    def verificar_y_anotar(texto, t, p):       # la base no conoce los requisitos de lo descartado: se anotan aca (ids y codigos)
        v = verificar(texto, t, p)
        visto.clear()
        visto.update(v.get("urs_descartados") or {})
        al_ira[:] = v.get("al_ira") or []
        cifras.clear()
        cifras.update(v.get("urs_cifras") or {})
        return apartar_vinculos(v, tr.pares_de_brechas(p))
    perfil = dataclasses.replace(PERFIL, verificar=verificar_y_anotar)
    res = bm.redactar_tanda_generico(perfil, tanda, paquete, proveedor, modelo=modelo, tope_usd=tope_usd, **kw)
    if res["resultado"] != "redactado":
        return res
    return {**res, **({"urs_descartados": dict(visto)} if visto else {}), **({"urs_cifras": dict(cifras)} if cifras else {}),
            **({"al_ira": list(al_ira)} if al_ira else {})}


def verificar(texto, tanda, paquete) -> dict:
    return mod.verificar(texto, tanda, paquete)


def columna_fuente(origenes: list, paquete: dict) -> str:
    """Armada por el codigo desde los origenes: «MAN-X-001 v1 §4.2 pág. 37», «Mapa de procesos», «Ficha: interfaces», «FRS-001»."""
    base = pfrs.columna_fuente([o for o in origenes if o.get("tipo") != "frs"], paquete)
    frs = [o["ref"] for o in origenes if o.get("tipo") == "frs" and isinstance(o.get("ref"), str)]
    return " | ".join([x for x in [base] + list(dict.fromkeys(frs)) if x])


def fila_publica(item: dict, paquete) -> dict:
    campos = alm.campos_vigentes_de(item)
    fila = {"id": item["id"], "tanda": item["tanda"], "orden": item["orden"], "clase": item["clase"], "grupo": item["grupo"],
            "texto": item["texto"], "texto_original": item.get("texto_original", item["texto"]), "editado": bool(item.get("editado")),
            "origenes": item["origenes"], "campos": campos, "confirmado": item.get("confirmado") or {}, "estado": item["estado"],
            "decidido_por": item.get("decidido_por"), "decidido_en": item.get("decidido_en"), "doc_id": item.get("doc_id"),
            "origenes_heredados": []}
    if paquete is None:
        return fila
    heredado = {"refs": [], "piezas": []}
    try:
        heredado = mod.origenes_heredados(item, paquete)
    except Exception:       # noqa: BLE001
        pass
    fila["origenes_heredados"] = heredado["refs"]
    try:
        propias = columna_fuente((ca.ctl.origenes_de(item) if item.get("clase") == "riesgo" else list(item["origenes"])) + heredado["refs"], paquete)
    except Exception:       # noqa: BLE001
        try:
            propias = columna_fuente(item["origenes"], paquete)
        except Exception:   # noqa: BLE001
            propias = ""
    partes = propias.split(" | ") if propias else []
    if item.get("clase") == "riesgo" and campos.get("control_considerado"):
        fila["control_considerado"] = []
        for e in campos["control_considerado"]:
            try:
                fuente = columna_fuente(e["origenes"], paquete)
            except Exception:   # noqa: BLE001
                fuente = ""
            fila["control_considerado"].append({"control": e["control"], "motivo": e["motivo"], "fuente": fuente})
    fila["fuente"] = " | ".join(partes + [x for x in heredado["piezas"] if x not in partes])
    if item.get("clase") == "riesgo":
        try:       # se mira al mostrar, con los requisitos que la fila traza ahora: una union o la coherencia pueden cambiarlos
            if infra.cuelga_solo_de_delimitacion(campos.get("urs"), paquete):
                fila["aviso_alcance"] = "cuelga_solo_de_delimitacion"
        except Exception:   # noqa: BLE001
            pass
        try:
            fila["calculado"] = ca.calcular(item, paquete)
        except Exception:   # noqa: BLE001
            fila["calculado"] = None
        try:
            fila["piso"] = pisos.piso_de({**item, "campos": campos}, paquete)
        except Exception:   # noqa: BLE001
            fila["piso"] = None
        fila["S_sugerida"] = ca.S_sugerida(item, paquete)
        try:
            fila["origen"] = doc.columna_origen(campos.get("origen_peligro"), paquete)
        except Exception:   # noqa: BLE001
            fila["origen"] = ""
    return fila


def base_de(S, db, pid, modo):
    """(None, codigo): un proyecto que ya tiene RA no lo vuelve a redactar en esta version."""
    row, err = S._doc_resolve(db, pid, "RA", None)
    if err:
        return None, "ra_ambiguo"
    return None, ("ra_existente" if row is not None else None)


def armar(items: list, paquete: dict, *, inventario=None, base=None, meta=None, confirmaciones=None) -> dict:
    return doc.armar(items, paquete, inventario=inventario, base=base, meta=meta, confirmaciones=confirmaciones)


PERFIL = Perfil(
    tipo=TIPO, agente=mod.AGENTE, documento="RA", modos=("nuevo",),
    decisiones=("aceptar", "editar", "descartar", "pendiente"),
    documentos_arriba=("URS", "FRS", "HLRA"), frenan_al_guardar=("URS", "FRS", "HLRA"), documentos_vecinos=(),
    razon_cambio="documento_cambio", razon_aprobado="documento_aprobado",
    largos={"riesgo": mod.LARGO_PELIGRO, "exclusion": mod.LARGO_MOTIVO}, texto_max=300, mensajes=MENSAJES,
    campos_item=CAMPOS_ITEM, campos_documento=lambda paquete=None: (),
    campos_editables=mod.CAMPOS_EDITABLES, verificar_campos_editados=mod.verificar_campos_editados,
    aplica=lambda gamp, hlra=None: aplica_por_categoria("RA", gamp),
    fuentes=fr.reunir, base_de=base_de, tandas=tr.particionar, verificar_particion=tr.verificar_particion,
    texto_sistema=mod.texto_sistema, esquema_salida=mod.esquema_salida, texto_sistema_calificado=mod.texto_sistema_calificado,
    mensaje_usuario=mod.mensaje_usuario, estimar=mod.estimar,
    verificar=verificar, redactar_tanda=redactar_tanda, verificar_texto_editado=mod.verificar_texto_editado,
    repetidos=mod.repetidos, vincular=mod.vincular, repesca=tr.repesca, rondas_repesca=2, repesca_informada=tr.repesca_informada, marcadores=tr.marcadores, campos_de_item=campos_de_item, fila_publica=fila_publica,
    armar=armar, autoverificacion=autov.DECLARACION, residual=residual, consolidacion=consolidar, rehacer=rehacer, coherencia=coherencia, meta_de=doc.meta_de, cobertura=tr.cobertura, versiones_vigentes=mod.versiones_vigentes, citas=citas)
