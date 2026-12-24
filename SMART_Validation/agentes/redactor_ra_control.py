"""Redactor del RA, modulo hoja: cuando un control existente esta «citado y respaldado». Lo usan por igual el calculo del residual, el armado
del documento, la verificacion de lo que la persona edita, la del modelo y la autoverificacion (que no importa el calculo ni el armado, para
recalcular por su cuenta): una sola definicion, para que ninguna diverja. Regla del dueno: el residual baja SOLO por controles existentes
descritos en una fuente. Una lista de roles o permisos sin la accion que el sistema impide, exige, registra o detecta no es un control
(`solo_enumera_roles`). Un control vale si (1) no esta vacio, (2) cita al menos un origen que existe en el paquete y (3) lo que dice figura en
esas fuentes (los URS que traza, los FRS que los trazan y los origenes vivos): ni «el sistema impide/bloquea/restringe» ni una sigla, numero o
dato entre marcas que ninguna de ellas traiga. Funciones puras; ninguna devuelve ni copia texto.
"""
import re

from . import redactor_afirmaciones as af, redactor_base_almacen as alm, redactor_frs_modelo as fm, redactor_frs_urs as fu_urs, redactor_urs_modelo as um

TIPOS_ORIGEN = ("manual", "mapa", "ficha", "frs")


# sobre el texto normalizado (sin acentos, en minuscula): una accion del sistema, y las palabras de una enumeracion de roles o permisos
_RE_ACCION = re.compile(r"\b(?:impid|imped|bloque(?!s?\b)|exig|valid(?!ad[oa]s?\b)|registr(?!os?\b)|alert|restring|restrinj|restric|rechaz|verific|"
                        r"detect|avis|notific|requier|requer|oblig|solicit|inhabilit|deshabilit|prohib|auditoria|audit trail|autentic|"
                        r"compar(?!t)|calcul|genera(?!l)|cierr|expir|confirm|guarda|contrasen)\w*|\bcontrol(?:a|an)\b|"
                        r"\bno\s+(?:se\s+)?(?:puede|permite|admite)n?\b|\bsolo\b[^.;]{0,80}\b(?:pued|permit)\w*")
_PALABRAS_DE_ROL = (r"(?:rol|roles|perfil|perfiles|permisos?|supervisor\w*|jef[ea]s?|jefatura|analistas?|operador\w*|administrador\w*|"
                    r"responsables?|gerentes?|tecnic[oa]s?|auditor|auditores|auditora|usuarios?)")
# «tiene los roles…», «define cuatro perfiles», «los roles X y Y tienen permisos…», «roles: …»
_RE_DECLARA_ROLES = re.compile(r"\b(?:tiene|tienen|define|definen|cuenta con|hay|existen|dispone de|maneja|gestiona|contempla|establece|preve|con)\b"
                               r"[^.;]{0,60}?\b(?:roles|perfiles|permisos)\b|\b(?:roles|perfiles)\b[^.;:]{0,40}:|\bpermisos?\s+(?:diferenciad|segregad|"
                               r"restringid|distint|por\s+rol|segun)")


def _solo_nombra_roles(t: str, roles: list) -> bool:
    """El texto entero es una enumeracion: «solo el Supervisor y el Jefe de Calidad»."""
    rol = r"(?:" + "|".join([re.escape(r) for r in roles if r] + [_PALABRAS_DE_ROL]) + r")\b(?:\s+(?:de|del)\s+(?:(?:el|la|los|las)\s+)?\w+)?"
    uno = r"(?:(?:el|la|los|las|un|una)\s+)?" + rol
    return re.fullmatch(r"\s*(?:(?:solo|unicamente|solamente)\s+)?" + uno + r"(?:\s*(?:,|\by\b|\bo\b)\s*(?:y\s+|o\s+)?" + uno + r")*\s*\.?\s*", t) is not None


def solo_enumera_roles(texto: str, paquete: dict) -> bool:
    """El texto es una lista de roles o permisos (genericos o de la ficha), sin ninguna accion del sistema. Una accion de una persona con su
    verbo («el Jefe revisa cada mes») no es una lista: se juzga con las demas reglas."""
    t = af.norm(texto)
    if _RE_ACCION.search(t):
        return False
    roles = [af.norm(r.get("rol")) for r in (paquete.get("ficha") or {}).get("roles_usuarios") or []
             if isinstance(r, dict) and isinstance(r.get("rol"), str)]
    return bool(_RE_DECLARA_ROLES.search(t)) or _solo_nombra_roles(t, roles)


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
    exista o la fuente no dice que el sistema lo haga), `termino_sin_fuente` (una sigla, numero o dato que ninguna fuente trae),
    `control_sin_accion` (solo enumera roles o permisos). Si las fuentes no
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
        if af.terminos_sin_fuente(texto, fuentes, [propio]):
            return "termino_sin_fuente"
        return "control_sin_accion" if solo_enumera_roles(texto, paquete) else None
    except Exception:      # noqa: BLE001
        return "control_sin_fuente"


def control_citado(item: dict, paquete: dict) -> bool:
    """El control vigente esta citado y respaldado por sus fuentes (la unica definicion; ver `motivo_control`)."""
    return motivo_control(item, paquete) is None
