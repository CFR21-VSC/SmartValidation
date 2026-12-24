"""Redactor del RA, modulo hoja: cuando un control existente esta «citado y respaldado». Lo usan por igual el calculo del residual, el armado
del documento, la verificacion de lo que la persona edita, la del modelo y la autoverificacion (que no importa el calculo ni el armado, para
recalcular por su cuenta): una sola definicion, para que ninguna diverja. Regla del dueno: el residual baja SOLO por controles existentes
descritos en una fuente. Un control vale si (1) no esta vacio, (2) cita al menos un origen que existe en el paquete y (3) lo que dice figura en
esas fuentes (los URS que traza, los FRS que los trazan y los origenes vivos): ni «el sistema impide/bloquea/restringe» ni una sigla, numero o
dato entre marcas que ninguna de ellas traiga. Funciones puras; ninguna devuelve ni copia texto.
"""
from . import redactor_afirmaciones as af, redactor_base_almacen as alm, redactor_frs_modelo as fm, redactor_frs_urs as fu_urs, redactor_urs_modelo as um

TIPOS_ORIGEN = ("manual", "mapa", "ficha", "frs")


def origen_existe(o, paquete: dict) -> bool:
    """El origen existe de verdad en el paquete del proyecto."""
    if not isinstance(o, dict):
        return False
    tipo, ref = o.get("tipo"), o.get("ref")
    if tipo not in TIPOS_ORIGEN or not isinstance(ref, str) or not ref:
        return False
    if tipo == "manual":
        return ref in um._por_ref(paquete)
    if tipo == "mapa":
        return any(p.get("id") == ref for p in (paquete.get("mapa") or {}).get("pasos") or [])
    if tipo == "frs":
        return any(r.get("id") == ref for r in (paquete.get("frs") or {}).get("requisitos") or [])
    return fm._ficha_valor(paquete, ref) is not None


def origenes_vivos(item: dict, paquete: dict) -> list:
    return [o for o in (item or {}).get("origenes") or [] if origen_existe(o, paquete)]


def texto_del_origen(o: dict, paquete: dict) -> str:
    if o["tipo"] == "frs":
        return " ".join(str(r.get("texto") or "") for r in (paquete.get("frs") or {}).get("requisitos") or [] if r.get("id") == o["ref"])
    return fm._texto_del_origen(o, paquete)


def base(urs_ids: list, origenes: list, paquete: dict) -> str:
    """Lo que respalda un texto: los URS que cita, los FRS que los trazan y lo que dicen los origenes citados."""
    por_id = fu_urs.por_id(paquete["urs"])
    frs = [str(r.get("texto") or "") for r in (paquete.get("frs") or {}).get("requisitos") or [] if set(r.get("urs") or []) & set(urs_ids)]
    return " ".join([por_id[i]["texto"] for i in urs_ids if i in por_id] + frs + [texto_del_origen(o, paquete) for o in origenes])


def fuente_norma(urs_ids: list, origenes: list, paquete: dict) -> str:
    por_id = fu_urs.por_id(paquete["urs"])
    return um.fuente_norma([o for o in origenes if o["tipo"] != "frs"], paquete, fm._ficha_valor, " ".join(por_id[i]["texto"] for i in urs_ids if i in por_id))


def control_vigente(item: dict) -> str:
    """El control tal como vale hoy: lo propuesto con lo que la persona corrigio por encima."""
    v = alm.campos_vigentes_de(item).get("control")
    return v.strip() if isinstance(v, str) else ""


def motivo_control(item: dict, paquete: dict):
    """None si el control escrito esta citado y respaldado; si no, el motivo cerrado: `control_sin_fuente` (no hay control, no hay un origen que
    exista o la fuente no dice que el sistema lo haga), `termino_sin_fuente` (una sigla, numero o dato que ninguna fuente trae). Si las fuentes no
    se pueden leer, el control no esta respaldado: es un rechazo visible, nunca un respaldo."""
    try:
        texto, vivos = control_vigente(item), origenes_vivos(item, paquete)
        if not texto or not vivos:
            return "control_sin_fuente"
        urs = [u for u in alm.campos_vigentes_de(item).get("urs") or [] if isinstance(u, str)]
        fuentes = base(urs, vivos, paquete) + " " + fuente_norma(urs, vivos, paquete)
        if af.control_sin_fuente(texto, fuentes):
            return "control_sin_fuente"
        propio = str((paquete.get("sistema") or {}).get("nombre") or "")
        return "termino_sin_fuente" if af.terminos_sin_fuente(texto, fuentes, [propio]) else None
    except Exception:      # noqa: BLE001
        return "control_sin_fuente"


def control_citado(item: dict, paquete: dict) -> bool:
    """El control vigente esta citado y respaldado por sus fuentes (la unica definicion; ver `motivo_control`)."""
    return motivo_control(item, paquete) is None
