"""Redactor del RA, modulo hoja: cuando un control existente esta «citado y respaldado». Lo usan por igual el calculo del residual, el armado
del documento, la verificacion de lo que la persona edita, la del modelo y la autoverificacion (que no importa el calculo ni el armado, para
recalcular por su cuenta): una sola definicion, para que ninguna diverja. Regla del dueno: el residual baja SOLO por controles existentes
descritos en una fuente. Una lista de roles o permisos sin la accion que el sistema impide, exige, registra o detecta no es un control
(`solo_enumera_roles`). Un control vale si (1) no esta vacio, (2) cita al menos un origen que existe en el paquete y (3) lo que dice figura en
esas fuentes (los URS que traza, los FRS que los trazan y los origenes vivos): ni «el sistema impide/bloquea/restringe» ni una sigla, numero o
dato entre marcas que ninguna de ellas traiga. Funciones puras; ninguna devuelve ni copia texto.
"""
import hashlib
import json
import re

from . import redactor_afirmaciones as af, redactor_base_almacen as alm, redactor_frs_modelo as fm, redactor_frs_urs as fu_urs, redactor_urs_modelo as um
from . import redactor_ra_cobertura as cob, redactor_ra_tandas as tr

TIPOS_ORIGEN = ("manual", "mapa", "ficha", "frs")
TIPOS_CITA = TIPOS_ORIGEN + ("urs", "gap")        # las del peligro: ademas el propio requisito y una brecha o punto abierto
CITAS_MAX, CITAS_FILA_MAX = 3, 6                  # lo que devuelve el modelo por riesgo y el tope de la union al fusionar


# lo que la lectura de coherencia puede anotar en una fila (codigos cerrados)
AVISOS_COHERENCIA = ("inicial_d_corregido", "inicial_p_descontado", "requisito_quitado", "requisito_ajeno", "fundamento_reescrito",
                     "fundamento_desactualizado")


def huella_redaccion(campos: dict, origenes) -> str:
    """Lo que el fundamento de una fila da por cierto: S, P, D, residual, control y fuentes. Sirve para saber si cambio despues de redactada."""
    pares = lambda lista: sorted([str(o.get("tipo")), str(o.get("ref"))] for o in lista or [])       # noqa: E731
    base = [[campos.get(k + "_propuesta") for k in ("S", "P", "D", "Pres", "Dres")], campos.get("control") or "", pares(origenes),
            pares(campos.get("origen_peligro"))]
    return hashlib.sha256(json.dumps(base, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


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


# Que dimension del residual puede bajar un control, por sus verbos (texto normalizado). Un verbo que no esta aca no baja nada.
# Preventivo (baja P): impide o restringe que ocurra. «rechaza» solo conjugado: un estado «rechazado» o el sustantivo «rechazo» no son una accion.
_VERBOS_PREVENTIVOS = (r"\b(?:impid|imped|bloque(?!s?\b)|exig|oblig|valid(?!ad[oa]s?\b|ez\b)|restring|restrinj|restric|prohib|inhabilit|deshabilit|"
                       r"requier|requer(?!imiento)|autentic)\w*|\brechaz(?:a|an|ara|aran)\b|"
                       r"\bno\s+(?:se\s+)?(?:puede|permite|admite|deja|habilita|acepta|avanza)n?\b(?!\s+(?:\w+\s+)?(?:registro|rastro|traza|constancia)\b)|"
                       r"\bno\s+es\s+posible\b|\bsolo\b[^.;]{0,80}\b(?:pued|permit|acced)\w*|\bcomo\s+maximo\b|"
                       r"\bunicos?\s+(?:tipos?|valores|formatos?|estados?)\b")
# Condicion que restringe («solo cuando», «hasta que»): no cuenta en una clausula que solo avisa o que fija un criterio de calculo.
_RE_CONDICION = re.compile(r"\b(?:solo\s+(?:cuando|si)|recien\s+cuando|hasta\s+que|una\s+vez\s+(?:aprobad|completad|firmad|verificad)\w*)")
_RE_NO_RESTRINGE = re.compile(r"\b(?:consider|toma|acepta|avis|alert|notific|report)\w*")
_RE_CRITERIO = re.compile(r"\b(?:consider\w*|toma\w*)\s+(?:como\s+)?(?:valid|conform)\w*")
# Criterios del dueno (2026-12-25). El cierre automatico de sesion y el vencimiento de la contrasena son controles preventivos que bajan P UN
# solo paso. Firmar con usuario y contrasena no la baja: en esa clausula el «exige / requiere / autentica» no cuenta (un bloqueo si).
_SESION_O_CLAVE = (r"\bsesion\w*\b[^.;]{0,40}\b(?:cierr|cerr|expir|bloque)\w*|\b(?:cierr|cerr|expir|bloque)\w*\b[^.;]{0,30}\bsesion\w*|"
                   r"\b(?:contrasen|clave)\w*\b[^.;]{0,40}\b(?:venc|caduc|expir)\w*|\b(?:venc|caduc|expir)\w*\b[^.;]{0,30}\b(?:contrasen|clave)\w*")
_RE_SESION_O_CLAVE = re.compile(_SESION_O_CLAVE)
_RE_FIRMA, _RE_CREDENCIAL = re.compile(r"\bfirm\w*"), re.compile(r"\b(?:contrasen\w*|claves?)\b")
_RE_PEDIR_CREDENCIAL = re.compile(r"\b(?:exig|requier|requer|oblig|solicit|autentic|valid)\w*")
# Detectivo (baja D): lo detecta o deja rastro. Un bloqueo solo NO baja D (se contaria dos veces); «registrador» es un aparato o un rol.
_VERBOS_DETECTIVOS = (r"\b(?:detect|alert|avis|notific|registr(?!os?\b|ad[oa]s?\b|ador(?:a|es|as)?\b)|concili|revis|verific|compar(?!t))\w*|"
                      r"\bquedan?\s+(?:registrad|numerad|guardad)\w+|\breport(?:a|an|ara|aran)\b|"
                      r"\bdejan?\b[^.;]{0,30}\b(?:registro|rastro|traza|constancia)\b|\baudit\s+trail\b|\b(?:registro|pista|rastro)\s+de\s+auditoria\b|"
                      r"\b(?:conserv|guard)(?:a|an|ara|aran)\b[^.;]{0,60}\b(?:original|anterior|previ)\w*|"
                      r"\b(?:original|anterior)\w*\b[^.;]{0,30}\bse\s+(?:conserva|guarda)n?\b|"
                      r"\bsegund[oa]\s+(?:persona|usuario|analista|operador|tecnico|firma)\b[^.;]{0,60}\b(?:confirm|revis|verific|control)\w*|"
                      r"\b(?:marca|marcan|senala|senalan|resalta|resaltan)\b[^.;]{0,80}\b(?:muestr|list)\w*")
# Deteccion automatica (la unica que llega a D = 1): el sistema avisa en el momento. Frenar sin avisar no detecta.
_VERBOS_AUTOMATICOS = (r"\b(?:alert(?:a|an|ara|aran)|avis(?:a|an|ara|aran)|notific(?:a|an|ara|aran))\b|"
                       r"\b(?:gener|emit|muestr|envi)\w*\b[^.;]{0,30}\b(?:aviso|alerta|notificacion|mensaje de error)\b")
_RE_PREVENTIVO, _RE_DETECTIVO, _RE_AUTOMATICO = re.compile(_VERBOS_PREVENTIVOS), re.compile(_VERBOS_DETECTIVOS), re.compile(_VERBOS_AUTOMATICOS)
# «no avisa», «sin registro»: lo negado no cuenta («no permite / no se puede / no deja» es preventivo y se conserva; «no deja rastro» no)
_RE_NEGADO = re.compile(r"\b(?:no|sin|ni|nunca)\s+(?:se\s+)?(?!(?:puede|permite|admite|habilita|acepta|avanza)n?\b|"
                        r"dejan?\b(?![^.;]{0,30}\b(?:registro|rastro|traza|constancia)\b)|es\s+posible\b|se\b)\w+")
# lo que hace una persona no es un aviso del sistema: «el analista avisa», «aviso manual»
_RE_LO_HACE_UNA_PERSONA = re.compile(r"(?<!\bal )(?<!\ba )(?<!\bdel )\b" + _PALABRAS_DE_ROL + r"\b(?:\s+(?:de|del)\s+\w+)?\s+(?:(?!(?:y|o|e)\b)\w+\s+)?"
                                     r"(?:alert|avis|notific|bloque|rechaz|gener|emit|envi)\w*|\b(?:aviso|alerta|notificacion)\s+manual\w*|\bmanualmente\b")


def _alcance_preventivo(t: str) -> int:
    """Cuanto puede bajar P lo que dice el texto: 0 nada, 1 un paso (sesion o contrasena que vence), 2 lo que impida."""
    alcance = 0
    for c in re.split(r"[.;]", t):
        if _RE_SESION_O_CLAVE.search(c):
            alcance = 1
            continue
        if _RE_FIRMA.search(c) and _RE_CREDENCIAL.search(c):
            c = _RE_PEDIR_CREDENCIAL.sub(" ", c)
        if _RE_PREVENTIVO.search(_RE_CRITERIO.sub(" ", c)) or (_RE_CONDICION.search(c) and not _RE_NO_RESTRINGE.search(c)):
            return 2
    return alcance


def tipos_de_control(texto) -> tuple:
    """(preventivo, detectivo, deteccion automatica) segun los verbos del control. En la duda, False: esa dimension no baja."""
    t = _RE_NEGADO.sub(" ", af.norm(texto))
    return (_alcance_preventivo(t) > 0, bool(_RE_DETECTIVO.search(t)),
            bool(_RE_AUTOMATICO.search(_RE_LO_HACE_UNA_PERSONA.sub(" ", t))))


def huella_control(control) -> str:
    return hashlib.sha256(af.norm(control).encode("utf-8")).hexdigest()[:16]


def deteccion_leida(campos, control) -> bool:
    """La segunda lectura sostuvo que ESTE control (el mismo texto) revela la falla: alcanza para que la deteccion residual baje a 2 aunque
    su verbo no este en la lista. Si despues la consolidacion lo senalo como circular, ya no vale."""
    lectura = (campos or {}).get("lectura")
    return (isinstance(lectura, dict) and lectura.get("detecta") is True and lectura.get("control") == huella_control(control)
            and not any(a.get("c") == "circular" for a in campos.get("consolidacion") or []))


def residual_indebido(control: str, valores: dict, citado: bool, mitigacion: bool, leida: bool = False) -> dict:
    """{"Pres"|"Dres": valor al que tiene que volver} de las bajas que nada permite. `valores`: P, D, Pres y Dres. Sin control citado ni
    mitigacion aceptada no baja nada; con mitigacion aceptada pueden bajar las dos; con solo el control, P pide un verbo preventivo y D uno
    detectivo o una segunda lectura positiva (`leida`, ver `deteccion_leida`). D residual 1 (bajando) pide ademas un control citado con
    deteccion automatica."""
    entero = {k: v for k, v in valores.items() if isinstance(v, int) and not isinstance(v, bool)}
    baja = {r: entero[i] for i, r in (("P", "Pres"), ("D", "Dres")) if i in entero and r in entero and entero[r] < entero[i]}
    if not citado and not mitigacion:
        return baja
    preventivo, detectivo, automatico = tipos_de_control(control) if citado else (False, False, False)
    out = {}
    if "Pres" in baja and not mitigacion:
        if not preventivo:
            out["Pres"] = baja["Pres"]
        elif _alcance_preventivo(_RE_NEGADO.sub(" ", af.norm(control))) == 1 and entero["P"] - entero["Pres"] > 1:
            out["Pres"] = entero["P"] - 1
    if "Dres" in baja:
        if not (detectivo or mitigacion or automatico or (leida and citado)):
            out["Dres"] = baja["Dres"]
        elif entero["Dres"] == 1 and not automatico:
            out["Dres"] = 2
    return out


# ── control circular ─────────────────────────────────────────────────────
# Lo que el peligro dice que no pasa: «no (se) registra», «sin avisar», «deja de», «falla el bloqueo», «omite la».
_RE_FUNCION_QUE_FALLA = re.compile(r"\bno\s+(?:se\s+)?(?:(?:lo|la|le|los|las)\s+)?(?!se\b|puede|permite|admite)(\w{4,})|\bsin\s+(\w+(?:ar|er|ir))\b|"
                                   r"\bdejan?\s+de\s+(\w{4,})|\b(?:falla|fallan|omite|omiten)\s+(?:en\s+)?(?:el|la)\s+(\w{4,})")
_RAICES_GENERICAS = frozenset(("siste", "softw", "aplic", "autom", "cada", "tambi", "momen", "como"))


def _raices(t: str) -> set:
    return {w[:5] for w in um._palabras_de_contenido(um._norm(t)) if len(w) > 2} - _RAICES_GENERICAS


# palabras que casi cualquier requisito y control comparten: no dicen de que funcion se trata
_GENERICAS_DE_FUNCION = _RAICES_GENERICAS | frozenset(("debe", "deber", "permi", "usuar", "podra"))
# mecanismo de revision: si el requisito no lo pide, el control es otra cosa aunque nombre lo mismo
_RE_REVISION = re.compile(r"\b(?:revis|verific|concili|compar(?!t)|segund[oa]\s+(?:persona|usuario|analista|operador|tecnico|firma))\w*")
SOLAPE_CON_EL_REQUISITO = 0.5      # raices del control que ya estan en el requisito trazado


def _repite_al_requisito(peligro: str, control: str, requisito: str) -> bool:
    """El control dice lo mismo que un requisito del que trata el riesgo: al menos dos palabras y la mitad de las suyas estan en el."""
    c, r, t = af.norm(control), af.norm(requisito), af.norm(peligro)
    propias = _raices(c) - _GENERICAS_DE_FUNCION
    del_requisito = _raices(r) - _GENERICAS_DE_FUNCION
    comunes = propias & del_requisito
    if len(comunes) < 2 or len(comunes) < SOLAPE_CON_EL_REQUISITO * len(propias) or not del_requisito & _raices(t):
        return False
    return not (_RE_REVISION.search(c) and not _RE_REVISION.search(r))


# La restriccion que falla: el control prohibe («no deja X sin Y») o reserva («solo el rol R puede X») y el peligro es justamente que eso ocurre.
_RE_PROHIBE = re.compile(r"\bno\s+(?:se\s+)?(?:puede|permite|deja|admite|habilita|acepta)n?\s+(?:[a-z]+\s+){0,2}?([a-z]{3,}(?:ar|er|ir))(?:se|lo|la|los|las)?\b")
_RE_RESERVA = re.compile(r"\b(?:solo|unicamente|solamente)\b[^.;]{0,80}?\bpued(?:e|en)\s+([a-z]{3,}(?:ar|er|ir))\b")
_RE_SIN_HABILITACION = re.compile(r"\bsin\s+(?:el\s+|tener\s+)?(?:rol|permiso|perfil|autorizacion|privilegio)\b|\bno\s+autorizad\w+")


def _incumple_la_restriccion(peligro, control) -> bool:
    """El peligro describe que ocurre lo que el control prohibe o reserva: si el control falla, es esa misma falla. Un control que ademas
    detecta o deja rastro no entra (esa parte no falla con la restriccion). En la duda, False."""
    p, c = af.norm(peligro), af.norm(control)
    if _RE_DETECTIVO.search(_RE_NEGADO.sub(" ", c)):
        return False
    m = _RE_PROHIBE.search(c)
    if m:
        ocurre = r"(?<!\bno )(?<!\bno se )\b(?:permit|dej|acept|admit|habilit|pued)\w*\s+(?:\w+\s+){0,2}?" + re.escape(m.group(1)[:-2])
        if (re.search(ocurre, p) and (not re.search(r"\bsin\b", c[m.end():]) or re.search(r"\bsin\b", p))
                and len(_raices(c) & _raices(p) - _GENERICAS_DE_FUNCION) >= 2):
            return True
    m = _RE_RESERVA.search(c)
    return bool(m and _RE_SIN_HABILITACION.search(p) and len((_raices(c[m.end():]) & _raices(p)) - _GENERICAS_DE_FUNCION) >= 2)


def es_circular(peligro, control, requisitos=()) -> bool:
    """El control es la misma funcion que el requisito que el riesgo traza (`requisitos`: sus textos), o la que el peligro niega con las mismas
    palabras. Conservador: en la duda, False."""
    if any(_repite_al_requisito(peligro, control, r) for r in requisitos):
        return True
    return _niega_al_control(peligro, control) or _incumple_la_restriccion(peligro, control)


def _niega_al_control(peligro, control) -> bool:
    """El peligro niega lo que el control hace: repite lo que el peligro niega, no suma ninguna otra accion que impida o detecte y habla casi
    de lo mismo."""
    p, c = af.norm(peligro), _RE_NEGADO.sub(" ", af.norm(control))
    falla = {next(g for g in m.groups() if g)[:4] for m in _RE_FUNCION_QUE_FALLA.finditer(p)}
    if not falla or not falla & {w[:4] for w in re.findall(r"\w+", c)}:
        return False
    acciones = {m.group(0).split()[-1][:4] for rx in (_RE_PREVENTIVO, _RE_DETECTIVO) for m in rx.finditer(c) if "audit" not in m.group(0)}
    if acciones - falla:
        return False
    propias = _raices(c)
    comunes = propias & _raices(p)
    return len(comunes) >= 2 and len(comunes) >= 0.6 * len(propias)


def textos_de_urs(ids, paquete: dict) -> list:
    """Los textos de los requisitos que un riesgo traza."""
    por_id = fu_urs.por_id(paquete["urs"])
    return [str(por_id[i].get("texto") or "") for i in ids or [] if isinstance(i, str) and i in por_id]


def recorte(peligro, control: str, valores: dict, citado: bool, mitigacion: bool, requisitos=(), leida: bool = False) -> tuple:
    """({"Pres"|"Dres": valor al que tiene que volver}, motivo): «sin_control», «control_circular», «tipo_de_control» o "" si no hay nada."""
    todas = residual_indebido("", valores, False, False)          # todas las bajas
    if not citado and not mitigacion:
        return todas, "sin_control" if todas else ""
    if todas and not mitigacion and es_circular(peligro, control, requisitos):
        return todas, "control_circular"
    out = residual_indebido(control, valores, citado, mitigacion, leida)
    return out, "tipo_de_control" if out else ""


# ── exclusiones que no se sostienen ──────────────────────────────────────

_RE_AL_IRA = re.compile(r"\bira\b")
# lo unico que se deja para el IRA: copias de seguridad e infraestructura
_RE_INFRAESTRUCTURA = re.compile(r"\brespald\w*|\bcopias? de seguridad\b|\bbackups?\b|\brestaur\w*|\brecuperacion ante\b|\binfraestructura\b|"
                                 r"\bservidor\w*|\bhardware\b|\bsistema operativo\b|\b(?:la|de|en) red\b|\bconectividad\b|\benergia electrica\b|"
                                 r"\balmacenamiento en (?:disco|la nube)\b|\bantivirus\b|\bvirtualiza\w*|\bestacion(?:es)? de trabajo\b|"
                                 r"\balojar (?:el sistema|la aplicacion|la plataforma)\b|\bplc\b")
_RE_ROLES = re.compile(r"\broles\b|\bpor rol\b|\bcada rol\b|\bsegun (?:su|el) (?:rol|perfil)\b|\bperfiles? de (?:usuario|acceso)\b|"
                       r"\bpermisos?\b|\bprivilegios?\b|\bsegregacion de funciones\b")


def exclusion_indebida(motivo, requisito, grupo=None) -> bool:
    """Una exclusion que no se sostiene sobre ese requisito: es de roles o permisos, pide un registro de auditoria, o dice que se evalua en el
    IRA sin ser de copia de seguridad ni de infraestructura. (Que el requisito ya tenga un riesgo lo mira quien tiene los riesgos.)"""
    t = af.norm(f"{requisito or ''} . {grupo or ''}")
    if _RE_ROLES.search(af.norm(requisito)) or cob.pide_auditoria(requisito):
        return True
    return bool(_RE_AL_IRA.search(af.norm(motivo))) and not _RE_INFRAESTRUCTURA.search(t)


def derivada_al_ira(motivo, requisito, grupo=None) -> bool:
    """La exclusion se deriva al IRA y la derivacion se sostiene (copia de seguridad o infraestructura)."""
    return bool(_RE_AL_IRA.search(af.norm(motivo))) and not exclusion_indebida(motivo, requisito, grupo)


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


def cita_existe(o, paquete: dict) -> bool:
    """La cita del peligro existe en el paquete: un origen, un URS o una brecha o punto abierto."""
    if not isinstance(o, dict) or not isinstance(o.get("ref"), str):
        return False
    if o.get("tipo") == "urs":
        return o["ref"] in fu_urs.por_id(paquete["urs"])
    if o.get("tipo") == "gap":
        return any(g["id"] == o["ref"] for g in tr.brechas(paquete))
    return origen_existe(o, paquete)


def texto_de_cita(o: dict, paquete: dict) -> str:
    """Todo lo que la fuente citada dice (para saber si sostiene el peligro). Una cita que no existe no dice nada."""
    if not cita_existe(o, paquete):
        return ""
    if o["tipo"] == "urs":
        r = fu_urs.por_id(paquete["urs"])[o["ref"]]
        return f"{r.get('texto') or ''} {r.get('grupo') or ''}"
    if o["tipo"] == "gap":
        return " ".join(str(g["titulo"] or "") for g in tr.brechas(paquete) if g["id"] == o["ref"])
    nombre = str(um._por_ref(paquete)[o["ref"]][1].get("nombre") or "") if o["tipo"] == "manual" else ""
    return f"{nombre} {texto_del_origen(o, paquete)}"


def origenes_de(item: dict) -> list:
    """Las fuentes del control de la fila. Si el control se habia retirado (`control_considerado`) y la persona volvio a escribirlo, las
    fuentes que tenia."""
    item = item or {}
    propios = list(item.get("origenes") or [])
    considerados = (item.get("campos") or {}).get("control_considerado")
    if propios or not considerados or not control_vigente(item):
        return propios
    todos = [o for e in considerados for o in e.get("origenes") or []]
    return [o for n, o in enumerate(todos) if o not in todos[:n]]


def origenes_vivos(item: dict, paquete: dict) -> list:
    return [o for o in origenes_de(item) if origen_existe(o, paquete)]


def texto_del_origen(o: dict, paquete: dict) -> str:
    if o["tipo"] == "frs":
        return " ".join(str(r.get("texto") or "") for r in (paquete.get("frs") or {}).get("requisitos") or [] if r.get("id") == o["ref"])
    return fm._texto_del_origen(o, paquete)


def texto_de_reglas(origenes: list, paquete: dict) -> str:
    """Las reglas colgadas de los FRS que los origenes citan (texto, entradas y resultado, como van en el mensaje). Solo respaldan cifras."""
    citados = {o["ref"] for o in origenes or [] if o.get("tipo") == "frs"}
    if not citados:
        return ""
    colgadas = tr.reglas_por_frs(paquete)[0]
    return " ".join(str(x.get(k) or "") for fid in sorted(citados) for x in colgadas.get(fid) or [] for k in ("texto", "entradas", "resultado"))


def cifras_en_reglas(faltan: list, texto, fuentes: str, origenes: list, paquete: dict, claves, permitidos) -> list:
    """De `faltan` [(clase, clave)] saca los numeros que dan las reglas de los FRS citados. Siglas y datos entre marcas quedan como estaban."""
    reglas = texto_de_reglas(origenes, paquete)
    if not faltan or not reglas:
        return faltan
    con = set(claves(texto, f"{fuentes} {reglas}", permitidos))
    return [x for x in faltan if x[0] != "numero" or x in con]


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
        faltan = af.claves_sin_fuente(texto, fuentes, [propio])
        if cifras_en_reglas(faltan, texto, fuentes, vivos, paquete, af.claves_sin_fuente, [propio]):
            return "termino_sin_fuente"
        return "control_sin_accion" if solo_enumera_roles(texto, paquete) else None
    except Exception:      # noqa: BLE001
        return "control_sin_fuente"


def control_citado(item: dict, paquete: dict) -> bool:
    """El control vigente esta citado y respaldado por sus fuentes (la unica definicion; ver `motivo_control`)."""
    return motivo_control(item, paquete) is None
