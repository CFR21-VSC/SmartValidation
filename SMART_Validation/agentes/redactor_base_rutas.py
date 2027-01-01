"""Rutas comunes de los redactores para SyncHandler, como mezcla de metodos (mismo molde que mapeador_rutas).

server.py solo engancha: la clase en la mezcla de `SyncHandler`, `vincular(sys.modules[__name__])`, las expresiones regulares (`_RE_RED_*`,
las mismas `RE_*` de aca) y el despacho (un bloque `.match(path)` por ruta). La logica vive aca; las funciones del servidor (permisos,
auditoria, topes) se buscan en el modulo vinculado en cada llamada, nunca por copia.

Rutas `/api/projects/{P}/redactor/{TIPO}/...` con TIPO de la lista cerrada de la propia expresion regular y ademas registrado y habilitado.
El tipo de un trabajo sale del trabajo, nunca de la ruta: si no coinciden, 409 `tipo_no_coincide`.  Las rutas viejas `redactor-urs/...` ya no existen (404).

Orden de las puertas en cada ruta, antes de leer el cuerpo: permiso en el servidor, interruptor del tipo, trabajo (404 / tipo_no_coincide) y
perfil registrado. Permisos: leer = ver_ficha; todo lo que cambia o gasta = usar_ia + ver_proyecto + editar_ficha; guardar ademas
escribir_documentos. Redactar exige consentimiento vigente del proyecto y agentes encendidos. Nunca se registra ni audita texto libre
(items, citas, salida del modelo): solo ids, codigos y conteos. Los errores llevan un codigo cerrado.
"""
import json
import re
import threading
import time
from urllib.parse import parse_qs, urlparse

from . import config, lector_lecturas as llec, proyecto, redactor_base_almacen as alm, redactor_perfiles
from . import codigo_documento, redactor_fuentes_procesos as fprocesos
from . import redactor_base_bloqueo as bq, redactor_base_guardar as gu, redactor_base_revisiones as revs, redactor_urs_fuentes as fu
from . import redactor_ira_guardar as ira
from .lector_levantar_trabajo import transaccion_proyecto
from .redactor_base_modelo import descartes_pendientes, redondear_arriba
from .redactor_base_trabajo import Trabajador
from . import verificador_items as vi

_ID = r"([^/]+)"
_TIPO = r"(URS|FRS|DS|RA|HLRA|IRA|VP)"
_P = r"^/api/projects/" + _ID + r"/redactor/"
_PT = _P + _TIPO + r"/"
RE_ESTADO = re.compile(_P + r"estado$")
RE_PRECOND = re.compile(_PT + r"precondiciones$")
RE_ESTIMAR = re.compile(_PT + r"estimar$")
RE_TRABAJOS = re.compile(_PT + r"trabajos$")
RE_UNO = re.compile(_PT + r"trabajos/" + _ID + r"$")
RE_PROPUESTA = re.compile(_PT + r"trabajos/" + _ID + r"/propuesta$")
RE_CANCELAR = re.compile(_PT + r"trabajos/" + _ID + r"/cancelar$")
RE_REANUDAR = re.compile(_PT + r"trabajos/" + _ID + r"/reanudar$")
RE_REVISION = re.compile(_PT + r"trabajos/" + _ID + r"/revision$")
RE_CONFIRMACIONES = re.compile(_PT + r"trabajos/" + _ID + r"/confirmaciones$")
RE_GUARDAR = re.compile(_PT + r"trabajos/" + _ID + r"/guardar$")
RE_CITAS = re.compile(_PT + r"citas-frs$")
RE_VERIFICACION = re.compile(_PT + r"trabajos/" + _ID + r"/verificacion/(estimar|pendientes|decidir)$")

_S = None
_trabajador = None
_cerrojo = threading.Lock()
_RE_TANDA = re.compile(r"T\d{2,3}", re.ASCII)
_RE_ENTERO = re.compile(r"[0-9]{1,7}", re.ASCII)
MAX_TOTAL_GUARDAR = 10 ** 6
MAX_IDS_REVISION = 50
MSG_APAGADO_URS = "El redactor de URS todavía no está habilitado en este servidor."
MSG_INTERNO = "Error interno del redactor de {doc}."
MSG_INTERNO_GENERAL = "Error interno de los redactores."
MSG_NO_ENCONTRADO = {"ok": False, "reason": "trabajo_no_encontrado", "error": "Trabajo no encontrado"}
MSG_LIMITE = "Demasiadas solicitudes. Esperá un momento antes de volver a intentar."
MSG_CUPO = "Se alcanzó el tope de tandas del redactor de {doc} del período. Avisale al administrador del sistema."
# Los mensajes llevan {doc}: para URS dan el texto de siempre.
MENSAJES_ERROR = {
    "reinicio": "El servidor se reinició mientras se redactaba. Lo ya redactado está guardado: se puede continuar.",
    "contrato": "El modelo no devolvió una respuesta con el formato pedido en una de las tandas.",
    "sin_proveedor": "El servicio de IA no está disponible.",
    "interno": "Hubo un error interno. Lo ya redactado está guardado.",
    "tope_mal_configurado": "El tope de gasto está mal configurado.",
    "modelo_mal_configurado": "El modelo del redactor de {doc} está mal configurado en el servidor. Avisale a quien administra el servidor.",
    "maximo": "Se llegó al costo máximo que se había confirmado. Lo ya redactado está guardado: se puede continuar confirmando un máximo nuevo.",
    "tope_proyecto": "El proyecto llegó al tope de gasto de los agentes.",
    "tope_tanda": "Una tanda costaba más de lo previsto y no se pidió. Lo ya redactado está guardado.",
    "colgado": "La redacción dejó de dar señales y se cortó. Lo ya redactado está guardado: se puede continuar.",
    "sin_consentimiento": "Falta el consentimiento vigente del proyecto para enviar datos al proveedor de IA.",
    "apagado": "El redactor de {doc} quedó apagado en este servidor mientras se redactaba.",
    "urs_cambio": "El URS cambió mientras se redactaba. Hay que empezar un trabajo nuevo sobre la versión actual.",
    "documento_cambio": "El {doc} cambió mientras se redactaba. Hay que empezar un trabajo nuevo sobre la versión actual.",
    "fuentes_cambiaron": "Las fuentes (mapa, levantamientos, HLRA, VP o ficha) cambiaron mientras se redactaba. Hay que empezar de nuevo.",
}
MENSAJES_GUARDAR = {
    "trabajo_no_encontrado": "Trabajo no encontrado.",
    "en_marcha": "El trabajo todavía está en marcha.",
    "no_listo": "Solo se guarda un trabajo que terminó de redactarse.",
    "ya_guardado": "El {doc} de este trabajo ya se guardó.",
    "faltan_confirmaciones": "Falta decidir o confirmar algunos datos de la propuesta.",
    "total_distinto": "La cantidad de elementos cambió respecto de lo que viste. Revisá la propuesta y volvé a intentar.",
    "urs_cambio": "El URS cambió desde que empezó el trabajo. Hay que empezar un trabajo nuevo sobre la versión actual.",
    "documento_cambio": "El {doc} cambió desde que empezó el trabajo. Hay que empezar un trabajo nuevo sobre la versión actual.",
    "urs_aprobado": "El URS está aprobado y no se puede modificar.",
    "documento_aprobado": "El {doc} está aprobado y no se puede modificar.",
    "desactualizado": "Un documento del que parte este {doc} cambió desde que empezó el trabajo. Hay que empezar un trabajo nuevo.",
    "fuentes_cambiaron": MENSAJES_ERROR["fuentes_cambiaron"],
    "bloqueos_de_coherencia": "El motor de análisis encontró problemas de coherencia con este {doc}. No se guardó nada.",
    "motor_no_disponible": "El motor de análisis no está disponible: no se guardó nada. Probá de nuevo en un momento.",
    "sin_requisitos": "No hay ningún elemento aceptado para guardar.",
    "documento_invalido": "No se pudo armar el documento con lo aceptado.",
    "autoverificacion": "El sistema encontró una inconsistencia en el {doc} armado y no lo guardó. Nada se escribió.",
    "firmas_sin_dato": "No se pudo confirmar con Omega si el {doc} está aprobado. No se guardó; probá de nuevo en unos minutos.",
    "error_escritura": "No se pudo guardar el {doc}.",
    "citas_cambiaron": "Las citas desactualizadas del {doc} ya no son las que viste. Volvé a comprobar antes de decidir.",
}
MENSAJES_VERIFICACION = {
    "verificacion_apagada": "La segunda lectura no está habilitada en este servidor.",
    "sin_verificacion": "Este trabajo no tiene segunda lectura.",
    "no_listo": "La segunda lectura se pide cuando el trabajo ya terminó de redactarse.",
    "nada_que_verificar": "No hay ítems pendientes de segunda lectura.",
    "no_continuable": "Este trabajo ya no se puede verificar.",
    "ya_guardado": "El {doc} de este trabajo ya se guardó.",
    "en_marcha": "El trabajo todavía está en marcha.",
}
SALIDAS_DECIDIR = ("confirmar_fuente", "guardar_igual", "quitar", "recuperar", "responder_si", "responder_no", "responder_no_se")
MENSAJES_BASE = {
    "urs_existente": "El proyecto ya tiene un URS: se le pueden agregar requisitos (modo agregar).",
    "sin_urs_base": "El proyecto no tiene un URS al que agregar.",
    "urs_ambiguo": "El proyecto tiene más de un URS: no se puede elegir cuál usar.",
    "hlra_existente": "El proyecto ya tiene un HLRA: en esta versión no se vuelve a redactar.",
    "hlra_ambiguo": "El proyecto tiene más de un HLRA: no se puede elegir cuál usar.",
    "vp_existente": "El proyecto ya tiene un VP: en esta versión no se vuelve a redactar.",
    "vp_ambiguo": "El proyecto tiene más de un VP: no se puede elegir cuál usar.",
}
_MENSAJE_BASE_GENERICO = "El proyecto no está en condiciones de redactar este documento."
_MENSAJE_PROVEEDOR = "El servicio de IA no pudo completar una tanda."
MSG_PRECONDICIONES = "Faltan datos del proyecto para redactar el {doc}."
_ETIQUETAS = {"urs": "redactor_urs"}

_RE_ID_FRS = re.compile(r"FRS(?:-IF)?-\d{2,4}")
MAX_CITAS = 500
_REV_ATTEMPTS: dict = {}
_GUARDADO_ATTEMPTS: dict = {}
_CACHE_FUENTES: dict = {}
_CACHE_FUENTES_S, _CACHE_FUENTES_MAX = 5.0, 8


def _msg(tabla: dict, codigo, tipo: str, defecto=None, perfil=None):
    """El texto del codigo con {doc} = el tipo. Un perfil puede pisarlo con sus `mensajes`; los de los otros tipos no cambian."""
    propios = getattr(perfil, "mensajes", None) or {}
    texto = propios.get(codigo, tabla.get(codigo, defecto))
    return None if texto is None else texto.format(doc=tipo)


def limites_tandas(S) -> dict:
    c = S.config
    return {"usuario_dia": c.REDACTOR_URS_TANDAS_DIA_USUARIO, "sistema_dia": c.REDACTOR_URS_TANDAS_DIA, "sistema_mes": c.REDACTOR_URS_TANDAS_MES}


def tomar_cupo(S, usuario, n: int):
    """Descuenta `n` tandas de los contadores propios de los redactores (compartidos por todos los tipos; no son los de generacion
    de documentos). None = paso; si no, la clave del contador agotado (o 'error' si no se pudo contar)."""
    hoy, mes = S._budget_periods()
    lim = limites_tandas(S)
    return S._budget_take([(f"redactor_urs:user:{usuario}", hoy, lim["usuario_dia"]), ("redactor_urs", hoy, lim["sistema_dia"]),
                           ("redactor_urs", mes, lim["sistema_mes"])], n=max(1, int(n)))


def devolver_cupo(S, db, usuario, n: int) -> None:
    """Devuelve lo que tomo `tomar_cupo` cuando el trabajo no llego a crearse. Nunca deja un contador en negativo."""
    hoy, mes = S._budget_periods()
    n = max(1, int(n))
    for clave, periodo in ((f"redactor_urs:user:{usuario}", hoy), ("redactor_urs", hoy), ("redactor_urs", mes)):
        try:
            db.execute("UPDATE usage_counters SET n = CASE WHEN n >= ? THEN n - ? ELSE 0 END WHERE period = ? AND counter_key = ?",
                       (n, n, periodo, clave))
        except Exception as e:
            print(f"[REDACTOR] no se pudo devolver el cupo ({type(e).__name__})")


def respuesta_sin_cupo(clave, tipo="URS"):
    if clave == "error":
        return 503, {"ok": False, "reason": "contador_no_disponible", "error": "No se pudo contar el uso de tandas. Probá de nuevo en un momento."}
    return 429, {"ok": False, "reason": "tope_generaciones", "error": MSG_CUPO.format(doc=tipo)}


def leer_fuentes(S, db, pid, tipo="URS", alcance=None) -> dict:
    """Las fuentes del perfil sobre los documentos del proyecto que lee el motor. `alcance` ({"procesos": [...]}) solo se pasa al
    perfil cuando hay uno: sin el, la llamada es la de siempre."""
    perfil = redactor_perfiles.perfil_de(tipo)
    if alcance:
        return perfil.fuentes(db, pid, S._docs_for_engine(db, pid), alcance)
    return perfil.fuentes(db, pid, S._docs_for_engine(db, pid))


def fuentes_en_cache(S, db, pid, tipo="URS", alcance=None) -> dict:
    """leer_fuentes con una memoria de unos segundos, solo para lo que se muestra (propuesta, cobertura y estado). Lo que decide algo
    (crear, reanudar, verificar un texto, guardar) siempre lee de nuevo."""
    ahora = time.monotonic()
    clave = (pid, tipo, json.dumps(alcance or {}, sort_keys=True))
    with _cerrojo:
        hit = _CACHE_FUENTES.get(clave)
        if hit is not None and ahora - hit[0] < _CACHE_FUENTES_S:
            return hit[1]
    res = leer_fuentes(S, db, pid, tipo, alcance)
    with _cerrojo:
        if len(_CACHE_FUENTES) >= _CACHE_FUENTES_MAX:
            _CACHE_FUENTES.pop(min(_CACHE_FUENTES, key=lambda k: _CACHE_FUENTES[k][0]), None)
        _CACHE_FUENTES[clave] = (ahora, res)
    return res


def vincular(modulo_servidor) -> None:
    global _S
    _S = modulo_servidor
    fprocesos.vincular(lambda: modulo_servidor.config._IS_PROD)
    redactor_perfiles.cargar_por_defecto()


def leer_documento(S, db, pid, tipo, con_contenido=False):
    """Lo que `documents` tiene hoy de un documento del proyecto (no el resumen del motor): None si no existe, {"ambiguo": True} si hay
    mas de uno, si no {"rev", "estado" (draft|approved), "actualizado_en"} (y "contenido" si se pide)."""
    fila, err = S._doc_resolve(db, pid, tipo, None)
    if err:
        return {"ambiguo": True}
    if fila is None:
        return None
    salida = {"rev": int(fila["rev"]), "estado": fila["status"], "actualizado_en": float(fila["updated_at"] or 0)}
    if con_contenido:
        contenido = S._doc_content(fila)
        if not isinstance(contenido, dict):
            return {"ambiguo": True}
        salida["contenido"] = contenido
    return salida


def trabajador(S) -> Trabajador:
    global _trabajador
    with _cerrojo:
        if _trabajador is None:
            _trabajador = Trabajador(
                S._get_db, S._release_db, lambda: S._ag_proveedor.crear_proveedor(S._get_api_key(), S.config._IS_PROD),
                lambda db, usuario, accion, pid, texto: S._auditar(db, usuario, accion, pid, None, texto, None),
                lambda db, pid, tipo, alcance=None: leer_fuentes(S, db, pid, tipo, alcance),
                lambda db, pid: bool(S._ag_proyecto.estado_consentimiento(db, pid)["vigente"]),
                tipo_habilitado=lambda tipo: habilitado(S, tipo),
                verificacion_habilitada=lambda tipo: _verificacion_del_tipo(S, tipo),
                tomar_lugar=lambda: S._lector_modelo_tomar(llec.max_simultaneas() or llec.MAX_SIMULTANEAS_DEFECTO),
                soltar_lugar=S._lector_modelo_soltar)
        return _trabajador


def habilitado(S, tipo="URS") -> bool:
    """Interruptor del tipo (REDACTORES_HABILITADOS manda; REDACTOR_URS_HABILITADO solo si no hay lista) y tablas creadas."""
    return bool(config.redactor_habilitado(S.config._IS_PROD, tipo) and alm.tabla_disponible())


def _verificacion_del_tipo(S, tipo) -> bool:
    try:
        return habilitada_verificacion(S, redactor_perfiles.perfil_de(tipo))
    except KeyError:
        return False


def habilitada_verificacion(S, perfil) -> bool:
    """Segunda lectura de los items: el tipo tiene que declararla (perfil.verificacion), estar habilitado y el interruptor del verificador
    tiene que estar encendido para su agente (VERIFICADOR_HABILITADO + VERIFICADOR_AGENTES; apagado en produccion por defecto).
    Falla cerrada: cualquier duda apaga."""
    v = getattr(perfil, "verificacion", None)
    if v is None:
        return False
    try:
        return bool(habilitado(S, perfil.tipo) and config.verificador_agente_habilitado(S.config._IS_PROD, v.agente))
    except Exception:
        return False


def activo(S, tipo="URS") -> bool:
    """Lo que ve la interfaz: agentes encendidos + interruptor + tablas. El IRA se arma por codigo: no depende de los agentes."""
    return bool((tipo == "IRA" or S._agentes_encendidos()) and habilitado(S, tipo))


def al_arrancar(db, S) -> None:
    """Recupera lo que quedo a medias por un reinicio: pasa a parcial (sin relanzarse solo) y deja un evento por cada uno."""
    if not alm.tabla_disponible():
        return
    try:
        for tid, pid in alm.recuperar_al_arrancar(db):
            t = alm.obtener(db, pid, tid)
            agente = "redactor_" + str((t or {}).get("tipo", "URS")).lower()
            S._auditar(db, "sistema", f"{agente}_recuperado", pid, None,
                       f"Trabajo {tid} quedó a medias por un reinicio del servidor: pasó a parcial (o a cancelado si ya se había pedido).", None)
    except Exception as e:
        print(f"[REDACTOR] No se pudieron recuperar los trabajos a medias: {type(e).__name__}")


def _mensaje_error(codigo, tipo="URS"):
    return None if not codigo else (_msg(MENSAJES_ERROR, codigo, tipo) or _MENSAJE_PROVEEDOR)


def coherencia_de(progreso: list):
    """La ultima lectura de coherencia con los conteos de todas las corridas; sin ids de fila (la pantalla solo muestra resultado y conteos)."""
    corridas = [p for p in progreso if p.get("tanda") == "COHERENCIA"]
    if not corridas:
        return None
    return {**{k: v for k, v in corridas[-1].items() if k not in ("leidas", "corregidas")},
            **{k: sum(p.get(k, 0) for p in corridas) for k in ("reescritos", "corregidos")}}


def resumen(t: dict) -> dict:
    """Estado y avance de un trabajo, sin texto de items ni de las fuentes."""
    tipo = t.get("tipo", "URS")
    activo_ = t["estado"] in alm.ACTIVOS
    guardado = t["guardado_en"] is not None
    prog = [{"tanda": p.get("tanda"), "resultado": p.get("resultado"), "requisitos": p.get("requisitos", 0),
             "descartados": p.get("descartados") or {}, "costo_usd": p.get("costo_usd", 0.0), "error": p.get("error"),
             "sin_aceptados": bool(p.get("sin_aceptados"))}
            for p in t["progreso"] if p.get("tanda") not in ("VERIF", "RESIDUAL", "CONSOLIDA", "COHERENCIA")]      # VERIF en `verificacion`; RESIDUAL, en cada fila; las dos ultimas, aparte
    sin_rehacer: dict = {}
    pendientes = descartes_pendientes(t["progreso"], t.get("plan") or [])
    for motivos in pendientes.values():
        for m in motivos:
            sin_rehacer[m] = sin_rehacer.get(m, 0) + 1          # conteo de requisitos por codigo
    por_cifra = sorted(u for u, motivos in pendientes.items() if "cifra_sin_origen" in motivos)
    consolidacion = next((p for p in reversed(t["progreso"]) if p.get("tanda") == "CONSOLIDA"), None)
    coherencia = coherencia_de(t["progreso"])
    return {**({"riesgos_sin_rehacer": sin_rehacer} if sin_rehacer else {}),
            **({"urs_sin_rehacer_por_cifra": por_cifra} if por_cifra else {}),
            **({"coherencia": coherencia} if coherencia else {}),
            **({"consolidacion": consolidacion} if consolidacion else {}),
            "id": t["id"], "tipo": tipo, "modo": t["modo"], "estado": t["estado"],
            "cancelando": bool(t["cancelar"]) and t["estado"] == "en_curso",
            "tandas_total": t["tandas_total"], "tandas_hechas": t["tandas_hechas"], "gastado_usd": t["gastado_usd"],
            "estimado_usd": t["estimado_usd"], "maximo_usd": t["techo_usd"], "base_rev": t["base_rev"],
            "error": None if not t["error_codigo"] else {"codigo": t["error_codigo"], "mensaje": _mensaje_error(t["error_codigo"], tipo)},
            "progreso": prog, "descartados": t["descartados"], "creado_por": t["creado_por"], "creado_en": t["creado_en"],
            "actualizado_en": t["actualizado_en"], "terminado_en": t["terminado_en"], "reanudado_por": t["reanudado_por"],
            "guardado": guardado, "guardado_rev": t["guardado_rev"],
            # la pasada en marcha no tiene tandas por redactar y el trabajo hace la segunda lectura: se detiene, no se cancela (la pantalla lo lee de aca)
            "solo_verifica": bool(activo_ and (t.get("versiones") or {}).get("verificador") and t["tandas_total"] > 0
                                  and t["tandas_hechas"] >= t["tandas_total"]),
            "puede": {"cancelar": activo_, "continuar": t["estado"] in alm.CONTINUABLES and not guardado,
                      "revisar": t["estado"] in ("listo", "parcial", "tope", "error", "cancelado") and not guardado,
                      "guardar": t["estado"] == "listo" and not guardado}}


def _armables(ver, pendientes: list, paquete) -> list:
    """Las entradas de `ver.items` que entran en un lote de la segunda lectura (lo demas queda sin verificar, a la vista, con su causa)."""
    out = []
    for e in ver.items(pendientes, paquete):
        try:
            vi.armar_lote([{"id": "i01", "texto": e["texto"], "fuentes": e["fuentes"]}])
            out.append(e)
        except ValueError:
            pass
    return out


def seccion_verificacion(S, perfil, t: dict, filas: list, paquete=None) -> dict | None:
    """Lo que la pantalla necesita saber de la segunda lectura de un trabajo: los conteos por veredicto, cuantos items quedan por verificar
    y si se puede pedir. None si el trabajo no la hizo ni la hace (sin `versiones.verificador`: la pantalla es la de siempre)."""
    ver = getattr(perfil, "verificacion", None)
    if ver is None or not (t.get("versiones") or {}).get("verificador"):
        return None
    pendientes = alm.filas_por_verificar(filas, ver.clases)
    por_verificar = len(pendientes)
    # el boton solo se ofrece si hay algo que se pueda armar en un lote (con las fuentes vigentes); sin ellas, el pedido lo explica
    hay_armable = bool(por_verificar) and (paquete is None or bool(_armables(ver, pendientes, paquete)))
    ultima = next((p for p in reversed(t["progreso"]) if p.get("tanda") == "VERIF"), None)
    habilitada = habilitada_verificacion(S, perfil)
    return {**alm.resumen_verificacion(filas), "activa": True, "habilitada": habilitada, "por_verificar": por_verificar,
            "puede_verificar": bool(habilitada and hay_armable and t["estado"] == "listo" and t["guardado_en"] is None),
            "ultima": None if ultima is None else {"resultado": ultima.get("resultado"), "lotes": ultima.get("lotes", 0),
                                                   "costo_usd": ultima.get("costo_usd", 0.0), "causas": ultima.get("causas") or {}}}


def _listo_sin_guardar(db, pid, tipo, clave):
    """El trabajo terminado de esta misma entrada que todavia se puede reutilizar: solo si no se guardo. Uno ya guardado cumplio su
    ciclo (si su documento se quito, se redacta con un trabajo nuevo); queda en la base tal cual, con su gasto."""
    t = alm.buscar_por_clave(db, pid, tipo, clave, ("listo",))
    return t if t is not None and t["guardado_en"] is None else None


def _numero(valor) -> bool:
    return not isinstance(valor, bool) and isinstance(valor, (int, float)) and valor == valor and valor >= 0


def _campos_publicos(perfil, paquete=None) -> dict:
    """Los campos que la pantalla pide confirmar; las opciones vivas (ids de otros documentos) salen del paquete si se lo conoce."""
    try:
        doc = [c.publico(paquete) for c in perfil.campos_documento(paquete if paquete is not None else {})]
    except Exception:
        doc = []
    largos = {c: [r[0], r[1]] for c, r in (perfil.largos or {}).items()}
    return {"campos_item": [c.publico(paquete) for c in perfil.campos_item], "campos_documento": doc, "largos": largos}


def _sumar_verificacion(perfil, paquete, est: dict, versiones: dict, saldo):
    """Con la segunda lectura encendida, el estimado y el maximo que confirma la persona incluyen lo que cuesta (un solo numero), y el
    trabajo anota `versiones.verificador`: esa clave es la que hace que el trabajador verifique, y entra en la clave del trabajo. Con la
    segunda lectura apagada esto no corre y el estimado es el de siempre."""
    v = perfil.verificacion.estimar(paquete, config.modelo_de(vi.AGENTE), saldo)
    estimado = round(est["estimado_usd"] + v["estimado_usd"], 4)
    techo = redondear_arriba(est["techo_usd"] + v["techo_usd"])
    maximo = techo if saldo is None else round(min(techo, saldo), 4)
    nuevo = {**est, "estimado_usd": estimado, "techo_usd": techo, "maximo_usd": maximo,
             "verificacion": {"incluida": True, "estimado_usd": v["estimado_usd"], "lotes": v["lotes"]}}
    return nuevo, {**versiones, "verificador": vi.versiones_vigentes()}


def _pide_paquete_para_pendientes(perfil) -> bool:
    """Los pendientes a nivel documento pueden depender del paquete (p. ej. de la categoria): solo entonces se lee."""
    try:
        return bool(perfil.campos_documento({}))
    except Exception:
        return True


class RedactorRutas:
    # ── comunes ────────────────────────────────────────────────────────────────────────────────────────────────
    def _red_lectura(self, db, user, pid) -> bool:
        """Leer = ver_ficha. Falla cerrada: la primera negativa responde."""
        return self._exigir(db, user, "ver_ficha", pid)

    def _red_escritura(self, db, user, pid) -> bool:
        """Todo lo que cambia o gasta = usar_ia + ver_proyecto + editar_ficha."""
        return (self._exigir(db, user, "usar_ia") and self._exigir(db, user, "ver_proyecto", pid)
                and self._exigir(db, user, "editar_ficha", pid))

    def _red_apagado(self, tipo, cuerpo=False):
        if cuerpo:
            self._descartar_cuerpo()
        if tipo == "URS":
            return self._send_json(503, {"ok": False, "reason": "redactor_urs_no_habilitado", "error": MSG_APAGADO_URS})
        return self._send_json(503, {"ok": False, "reason": "redactor_no_habilitado",
                                     "error": f"El redactor de {tipo} todavía no está habilitado en este servidor."})

    def _red_sin_perfil(self, tipo, cuerpo=False):
        if cuerpo:
            self._descartar_cuerpo()
        return self._send_json(404, {"ok": False, "reason": "tipo_no_disponible", "error": "Ese documento todavía no se puede redactar."})

    def _red_perfil(self, tipo, cuerpo=False):
        """El perfil registrado del tipo, o None (ya respondio 404 `tipo_no_disponible`)."""
        try:
            return redactor_perfiles.perfil_de(tipo)
        except KeyError:
            self._red_sin_perfil(tipo, cuerpo)
            return None

    def _red_error_interno(self, db, e, donde, tipo=None):
        """500 con el documento del tipo; sin tipo (el estado de todos los documentos) el mensaje no nombra ninguno."""
        _S._db_rollback_quiet(db)
        print(f"[REDACTOR] Error {donde}: {type(e).__name__}")     # nunca el mensaje: podria traer texto de las fuentes
        return self._send_json(500, {"ok": False, "error": MSG_INTERNO_GENERAL if tipo is None else MSG_INTERNO.format(doc=tipo)})

    def _red_auditar(self, db, user, pid, accion, detalle) -> bool:
        S = _S
        ip = self._get_client_ip()
        if not (S._auditar(db, user, accion, pid, None, detalle, ip) or S._auditar(db, user, accion, pid, None, detalle, ip)):
            print(f"[REDACTOR] auditoria pendiente accion={accion} project_id={pid}")
            return True
        return False

    def _red_trabajo(self, db, pid, tid, tipo, cuerpo=False):
        """El trabajo del proyecto: 404 si no existe, 409 `tipo_no_coincide` si es de otro tipo que el de la ruta. None = ya respondio."""
        t = alm.obtener(db, pid, tid) if isinstance(tid, str) else None
        if t is None:
            if cuerpo:
                self._descartar_cuerpo()
            self._send_json(404, MSG_NO_ENCONTRADO)
            return None
        if t["tipo"] != tipo:
            if cuerpo:
                self._descartar_cuerpo()
            self._send_json(409, {"ok": False, "reason": "tipo_no_coincide", "error": "El trabajo no es de este tipo de documento."})
            return None
        return t

    def _red_bloqueado(self, db, pid, tipo, perfil, fresh=False, cuerpo=False) -> bool:
        """Proyecto cerrado o documento firmado: responde 409 (503 si no se pudo saber) con un codigo propio, antes de gastar. True = ya respondio."""
        codigo = bq.de(_S, db, pid, perfil.documento, fresh=fresh)
        if codigo is None:
            return False
        if cuerpo:
            self._descartar_cuerpo()
        self._send_json(bq.ESTADO_HTTP[codigo], {"ok": False, "reason": codigo, "error": bq.mensaje(codigo, tipo)})
        return True

    def _red_cuerpo(self, obligatorias, opcionales=(), vacio_ok=False):
        """Cuerpo JSON objeto con claves exactas (sin repetidas); None si ya se respondio."""
        S = _S
        self._respondido = False
        if vacio_ok and (self.headers.get("Content-Length") or "0").strip() == "0":
            return {}
        data = self._read_json_body(max_bytes=S._AGENTES_MAX_BODY, api_errors=True, claves_unicas=True,
                                    mensaje_413=f"El cuerpo supera el tamaño máximo de {S._AGENTES_MAX_BODY // 1024} KB.")
        if data is None:
            if not self._respondido:
                self._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El cuerpo debe ser un objeto JSON."})
            return None
        if not isinstance(data, dict) or not set(obligatorias) <= set(data) <= set(obligatorias) | set(opcionales):
            self._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El pedido no tiene los campos esperados."})
            return None
        return data

    def _red_puerta_gasto(self, db, user, pid, tipo):
        """Permiso, interruptor, agentes encendidos, limite por minuto y usuario. Devuelve el usuario o None (ya respondio)."""
        S = _S
        if not self._red_escritura(db, user, pid):
            return None
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            self._descartar_cuerpo()
            self._send_json(401, {"ok": False, "error": "No autenticado"})
            return None
        if not habilitado(S, tipo):
            self._red_apagado(tipo, True)
            return None
        if not S._agentes_encendidos():
            self._descartar_cuerpo()
            self._send_json(503, {"ok": False, "reason": "agentes_apagados", "error": "La generación está deshabilitada en este servidor."})
            return None
        if not S._rate_limit(S._AI_ATTEMPTS, self._get_client_ip(), S._LECTOR_IA_POR_MIN):
            self._descartar_cuerpo()
            self._send_json(429, {"ok": False, "reason": "limite", "error": MSG_LIMITE})
            return None
        return usuario

    def _red_consentimiento(self, db, pid) -> bool:
        if not _S._ag_proyecto.estado_consentimiento(db, pid)["vigente"]:     # falla cerrada: sin version vigente no sale nada
            self._send_json(403, {"ok": False, "reason": "sin_consentimiento",
                                  "error": "Falta el consentimiento de este proyecto para enviar datos al proveedor de IA."})
            return False
        return True

    @staticmethod
    def _red_saldo(db, pid):
        tope = llec.tope_usd()
        g = alm.gasto_proyecto_total(db, pid)
        return tope, (None if tope is None else max(0.0, round(tope - g["gastado_usd"] - g["reservado_usd"], 6)))

    def _red_calcular(self, db, pid, tipo, modo, alcance=None):
        """Fuentes, plan, estimado y clave del trabajo. Devuelve un dict o None si ya respondio (con un codigo cerrado)."""
        S = _S
        perfil = redactor_perfiles.perfil_de(tipo)
        modelo = config.modelo_de(perfil.agente)
        if modelo not in config.MODELOS:      # configuracion del servidor, no un dato de la persona: 503 con codigo cerrado
            self._send_json(503, {"ok": False, "reason": "modelo_mal_configurado",
                                  "error": _msg(MENSAJES_ERROR, "modelo_mal_configurado", tipo)})
            return None
        tope, saldo = self._red_saldo(db, pid)
        if tope is None:
            self._send_json(503, {"ok": False, "reason": "tope_mal_configurado",
                                  "error": "El tope de gasto está mal configurado. Avisale a quien administra el servidor."})
            return None
        res = leer_fuentes(S, db, pid, tipo, alcance)
        if not res["ok"]:
            self._send_json(409, {"ok": False, "reason": "faltan_precondiciones", "faltantes": res["faltantes"], "avisos": res["avisos"],
                                  "detalle": res.get("detalle") or {}, "error": MSG_PRECONDICIONES.format(doc=tipo)})
            return None
        paquete = res["paquete"]
        base, error = perfil.base_de(S, db, pid, modo)
        if error:
            self._send_json(409, {"ok": False, "reason": error, "error": MENSAJES_BASE.get(error, _MENSAJE_BASE_GENERICO)})
            return None
        tandas = perfil.tandas(paquete, base["existentes"] if base else None)
        try:
            perfil.verificar_particion(tandas, paquete)
        except ValueError:
            print("[REDACTOR] la particion en tandas no cumple un item, una tanda")
            self._send_json(500, {"ok": False, "reason": "particion_invalida", "error": MSG_INTERNO.format(doc=tipo)})
            return None
        est = perfil.estimar(paquete, tandas, modelo, saldo)
        versiones = perfil.versiones_vigentes()
        if habilitada_verificacion(S, perfil):
            est, versiones = _sumar_verificacion(perfil, paquete, est, versiones, saldo)
        huella = fu.huella_paquete(paquete)
        base_rev = None if base is None else base["rev"]
        revisiones = revs.a_guardar(revs.revisiones_de(db, pid, tuple(perfil.documentos_arriba), lambda d, p, t: leer_documento(S, d, p, t)))
        clave = llec.clave(perfil.agente, huella, versiones, modelo, f"{config.ESFUERZO_POR_AGENTE[perfil.agente]}/{modo}/{base_rev}")
        return {"paquete": paquete, "avisos": res["avisos"], "tandas": tandas, "est": est, "tope": tope, "saldo": saldo, "modelo": modelo,
                "versiones": versiones, "huella": huella, "base": base, "base_rev": base_rev, "clave": clave, "modo": modo,
                "revisiones": revisiones, "alcance": alcance or {}}

    def _red_alcance(self, db, pid, data):
        """El alcance de procesos del pedido ({} = todos; los incluibles los decide el servidor). None si ya respondio 400."""
        alcance, error = fprocesos.validar_alcance(db, pid, data.get("procesos"))
        if error:
            self._send_json(400, {"ok": False, "reason": error, "campo": "procesos", "error": "Los procesos elegidos no son válidos."})
            return None
        return alcance

    @staticmethod
    def _red_modo(perfil, valor):
        return valor if isinstance(valor, str) and valor in perfil.modos else None

    # ── lectura ────────────────────────────────────────────────────────────────────────────────────────────────
    def _red_estado(self, pid, user):
        """GET .../redactor/estado -- por cada documento que se puede redactar: si aplica segun GAMP, si esta listo, su trabajo y su estado.
        No gasta ni trae texto de las fuentes."""
        S = _S
        db = S._get_db()
        if not self._red_lectura(db, user, pid):
            return
        try:
            tipos = redactor_perfiles.registrados()
            con_ira = habilitado(S, "IRA")       # se arma por codigo: no tiene perfil registrado
            if not (con_ira or any(habilitado(S, t) for t in tipos)):
                return self._send_json(503, {"ok": False, "reason": "redactor_no_habilitado",
                                             "error": "Los redactores todavía no están habilitados en este servidor."})
            cons = bool(S._ag_proyecto.estado_consentimiento(db, pid)["vigente"])
            gamp = fu._gamp(proyecto.categoria_vigente(db, pid))
            docs = []
            cierre = bq.del_proyecto(S, db, pid)       # una sola vez para todos los tipos
            existentes = [t for t in tipos if db.execute("SELECT 1 FROM documents WHERE project_id = ? AND UPPER(doc_type) = ? LIMIT 1",
                                                         (pid, redactor_perfiles.perfil_de(t).documento)).fetchone()]
            try:
                firmas = S._firma_estados(pid, [redactor_perfiles.perfil_de(t).documento for t in existentes] + (["IRA"] if con_ira else []))
            except Exception:
                firmas = {"disponible": False, "documentos": {}}
            for tipo in tipos:
                perfil = redactor_perfiles.perfil_de(tipo)
                hab = habilitado(S, tipo)
                bloqueo = (cierre or bq.del_documento(S, db, pid, perfil.documento)) if hab else None
                el = {"tipo": tipo, "habilitado": hab, "aplica": perfil.aplica(gamp, None), "listo": False, "faltantes": [], "avisos": [],
                      "detalle": {}, "trabajo": None, "documento": None, "desactualizado": [], "consentimiento": {"vigente": cons}, "bloqueo": bloqueo}
                if hab:
                    if bloqueo is None:      # bloqueado: no se calcula lo que solo sirve para redactar (lo ya propuesto se puede seguir viendo)
                        res = fuentes_en_cache(S, db, pid, tipo)
                        el["listo"], el["faltantes"], el["avisos"] = bool(res["ok"]), list(res["faltantes"]), list(res["avisos"])
                        el["detalle"] = res.get("detalle") or {}
                    ult = alm.listar(db, pid, 1, tipo=tipo)
                    if ult:
                        el["trabajo"] = {"id": ult[0]["id"], "estado": ult[0]["estado"], "guardado": ult[0]["guardado_en"] is not None}
                    if ult and ult[0]["guardado_en"] is None and perfil.frenan_al_guardar:
                        leidas = (alm.obtener(db, pid, ult[0]["id"]) or {}).get("revisiones") or {}
                        el["desactualizado"] = [c["documento"] for c in revs.desactualizados(
                            {k: leidas.get(k) for k in perfil.frenan_al_guardar},
                            revs.revisiones_de(db, pid, tuple(perfil.frenan_al_guardar), lambda d_, p_, t_: leer_documento(S, d_, p_, t_)))]
                    el["arriba"] = {k: (None if v is None else ({"ambiguo": True} if v.get("ambiguo") else {"rev": v["rev"], "estado": v["estado"]}))
                                    for k, v in revs.revisiones_de(db, pid, tuple(perfil.documentos_arriba),
                                                                    lambda d_, p_, t_: leer_documento(S, d_, p_, t_)).items()}
                    d = leer_documento(S, db, pid, perfil.documento)
                    if d is not None:
                        el["documento"] = {"rev": None, "estado": "ambiguo"} if d.get("ambiguo") else {"rev": d["rev"], "estado": d["estado"]}
                        if not d.get("ambiguo"):
                            f = (firmas["documentos"].get(perfil.documento) or {}).get("estado") if firmas.get("disponible") else None
                            el["documento"]["firma"] = f if f in ("no_enviado", "en_revision", "en_aprobacion", "aprobado") else None
                el["avisos_cruzados"] = []
                if hab and perfil.avisos_cruzados is not None:
                    try:
                        meta = revs.revisiones_de(db, pid, (perfil.documento,) + tuple(perfil.documentos_vecinos),
                                                  lambda d_, p_, t_: leer_documento(S, d_, p_, t_))
                        el["avisos_cruzados"] = [c for c in perfil.avisos_cruzados(meta) if isinstance(c, str)]
                    except Exception:
                        pass
                docs.append(el)
            if con_ira:
                docs.append(ira.elemento_estado(S, db, pid, cons, cierre, firmas))
            return self._send_json(200, {"ok": True, "documentos": docs})
        except Exception as e:
            return self._red_error_interno(db, e, "al leer el estado")

    def _red_precondiciones(self, pid, tipo, user):
        """GET .../redactor/{TIPO}/precondiciones -- lo que falta (codigos cerrados), avisos, consentimiento y documento actual. No gasta."""
        S = _S
        db = S._get_db()
        if not self._red_lectura(db, user, pid):
            return
        if not habilitado(S, tipo):
            return self._red_apagado(tipo)
        perfil = self._red_perfil(tipo)
        if perfil is None or self._red_bloqueado(db, pid, tipo, perfil):
            return
        try:
            res = leer_fuentes(S, db, pid, tipo)
            sin_decidir = sum(1 for d in fu.items_por_documento(db, pid) for i in d["items"] if i["decision"] == "sin_decidir")
            row, err = S._doc_resolve(db, pid, perfil.documento, None)
            cons = S._ag_proyecto.estado_consentimiento(db, pid)
            documento = {"existe": row is not None or bool(err), "rev": None if row is None else int(row["rev"]), "ambiguo": bool(err)}
            salida = {
                "ok": True, "tipo": tipo, "habilitado": True, "agentes_encendidos": bool(S._agentes_encendidos()), "listo": bool(res["ok"]),
                "faltantes": res["faltantes"], "avisos": res["avisos"], "detalle": res.get("detalle") or {}, "sin_decidir": sin_decidir,
                "documento": documento,
                "consentimiento": {"vigente": bool(cons["vigente"]), "puede_darlo": S.autorizado(db, user, "editar_datos_proyecto", pid)},
                "puede_redactar": S.autorizado(db, user, "usar_ia") and S.autorizado(db, user, "editar_ficha", pid),
                "modelo": config.modelo_de(perfil.agente), "modos": list(perfil.modos), "decisiones": list(perfil.decisiones),
                **_campos_publicos(perfil, res["paquete"] if res["ok"] else None)}
            if tipo == "URS":
                salida["urs"] = documento
            return self._send_json(200, salida)
        except Exception as e:
            return self._red_error_interno(db, e, "al leer las precondiciones", tipo)

    def _red_trabajos_get(self, pid, tipo, user):
        S = _S
        db = S._get_db()
        if not self._red_lectura(db, user, pid):
            return
        if not habilitado(S, tipo):
            return self._red_apagado(tipo)
        if self._red_perfil(tipo) is None:
            return
        try:
            return self._send_json(200, {"ok": True, "trabajos": [resumen(t) for t in alm.listar(db, pid, tipo=tipo)]})
        except Exception as e:
            return self._red_error_interno(db, e, "al listar los trabajos", tipo)

    def _red_paquete_vigente(self, S, db, pid, t):
        """El paquete de fuentes actual si sigue siendo el del trabajo (con memoria corta: solo para lo que se muestra)."""
        res = fuentes_en_cache(S, db, pid, t["tipo"], t.get("alcance"))
        if res["ok"] and fu.huella_paquete(res["paquete"]) == t["huella_fuentes"]:
            return res["paquete"]
        return None

    def _red_uno(self, pid, tipo, tid, user):
        S = _S
        db = S._get_db()
        if not self._red_lectura(db, user, pid):
            return
        if not habilitado(S, tipo):
            return self._red_apagado(tipo)
        try:
            t = self._red_trabajo(db, pid, tid, tipo)
            if t is None:
                return
            perfil = self._red_perfil(tipo)
            if perfil is None:
                return
            paquete = self._red_paquete_vigente(S, db, pid, t) if _pide_paquete_para_pendientes(perfil) else None
            self._send_json(200, {"ok": True, "trabajo": resumen(t), "pendientes": alm.pendientes_de_confirmar(db, perfil, tid, paquete=paquete)})
        except Exception as e:
            return self._red_error_interno(db, e, "al leer el trabajo", tipo)

    def _red_propuesta(self, pid, tipo, tid, user):
        """GET .../trabajos/{id}/propuesta[?tanda=T01&desde=0&limite=100] -- filas agrupadas, conteos y cobertura. El filtro es por
        tanda (el nombre de un grupo es texto del manual y no viaja en la URL)."""
        S = _S
        db = S._get_db()
        if not self._red_lectura(db, user, pid):
            return
        if not habilitado(S, tipo):
            return self._red_apagado(tipo)
        try:
            t = self._red_trabajo(db, pid, tid, tipo)
            if t is None:
                return
            perfil = self._red_perfil(tipo)
            if perfil is None:
                return
            q = parse_qs(urlparse(self.path).query, keep_blank_values=True)
            if set(q) - {"tanda", "desde", "limite"} or any(len(v) != 1 for v in q.values()):
                return self._send_json(400, {"ok": False, "reason": "filtros", "campo": "filtros", "error": "Los filtros no son válidos."})
            tanda = q["tanda"][0] if "tanda" in q else None
            ok = tanda is None or _RE_TANDA.fullmatch(tanda)
            nums = {}
            for k, defecto, tope in (("desde", 0, 10 ** 7), ("limite", alm.LIMITE_DEFECTO, alm.LIMITE_MAX)):
                v = q[k][0] if k in q else None
                if v is None:
                    nums[k] = defecto
                elif _RE_ENTERO.fullmatch(v) and 0 <= int(v) <= tope and not (k == "limite" and int(v) == 0):
                    nums[k] = int(v)
                else:
                    ok = False
            if not ok:
                return self._send_json(400, {"ok": False, "reason": "filtros", "campo": "filtros", "error": "Los filtros no son válidos."})
            res = fuentes_en_cache(S, db, pid, tipo, t.get("alcance"))
            paquete = res["paquete"] if res["ok"] and fu.huella_paquete(res["paquete"]) == t["huella_fuentes"] else None
            p = alm.propuesta(db, perfil, pid, tid, tanda=tanda, desde=nums["desde"], limite=nums["limite"], paquete=paquete)
            todas = alm.filas_de(db, tid)
            cobertura = perfil.cobertura(todas, paquete) if paquete is not None else None
            al_ira = [a for x in t["progreso"] for a in x.get("al_ira") or []]
            if cobertura is not None and al_ira:        # descartados por ser solo de infraestructura: se muestran para llevarlos al IRA
                cobertura = {**cobertura, "pendientes_ira": al_ira}
            p["filas"] = [perfil.fila_publica(f, paquete) for f in p["filas"]]
            extra = {}
            sec = seccion_verificacion(S, perfil, t, todas, paquete) if getattr(perfil, "verificacion", None) is not None else None
            if sec is not None:
                extra["verificacion"] = sec
                extra["descartados_2l"] = [perfil.fila_publica(f, paquete) for f in todas
                                           if f["estado"] == "descartado" and (f["confirmado"].get("_verif") or {}).get("fuera")
                                           or (f["confirmado"].get("_pregunta") or {}).get("resp") == "no_se"]
            return self._send_json(200, {"ok": True, "trabajo": resumen(t), "fuentes_vigentes": paquete is not None, "cobertura": cobertura,
                                         **p, **extra, **_campos_publicos(perfil, paquete)})
        except Exception as e:
            return self._red_error_interno(db, e, "al leer la propuesta", tipo)

    # ── estimar y crear ─────────────────────────────────────────────────────────────────────────────────────────
    def _red_estimar(self, pid, tipo, user):
        """POST .../estimar {modo} -- plan por tandas, estimado y maximo calculados por el servidor, saldo del proyecto y si ya hay un
        trabajo de esta misma entrada. No gasta."""
        S = _S
        db = S._get_db()
        usuario = self._red_puerta_gasto(db, user, pid, tipo)
        if usuario is None:
            return
        perfil = self._red_perfil(tipo, True)
        if perfil is None or self._red_bloqueado(db, pid, tipo, perfil, cuerpo=True):
            return
        data = self._red_cuerpo(("modo",), ("procesos",))
        if data is None:
            return
        modo = self._red_modo(perfil, data["modo"])
        if modo is None:
            return self._send_json(400, {"ok": False, "campo": "modo", "error": "El modo no es válido."})
        try:
            alcance = self._red_alcance(db, pid, data)
            if alcance is None:
                return
            c = self._red_calcular(db, pid, tipo, modo, alcance) if alcance else self._red_calcular(db, pid, tipo, modo)
            if c is None:
                return
            hay = {k: (None if (x := alm.buscar_por_clave(db, pid, tipo, c["clave"], e)) is None else x["id"]) for k, e in
                   (("en_marcha", alm.ACTIVOS), ("continuable", alm.CONTINUABLES))}
            listo = _listo_sin_guardar(db, pid, tipo, c["clave"])
            hay["listo"] = None if listo is None else listo["id"]
            otro = [t for t in alm.listar(db, pid, 5, tipo=tipo) if t["estado"] in alm.ACTIVOS]
            cons = S._ag_proyecto.estado_consentimiento(db, pid)
            est = c["est"]
            base = None if c["base"] is None else {"rev": c["base"]["rev"], "requisitos": len(c["base"]["existentes"])}
            salida = {
                "ok": True, "tipo": tipo, "modo": modo, "tandas": est["tandas"], "estimado_usd": est["estimado_usd"],
                "techo_teorico_usd": est["techo_usd"], "maximo_usd": est["maximo_usd"], "tope_usd": c["tope"], "saldo_usd": c["saldo"],
                "modelo": c["modelo"], "alcanza": c["saldo"] is not None and c["saldo"] >= est["estimado_usd"], "avisos": c["avisos"],
                "plan": [{"id": t["id"], "clase": t["clase"], "items": len(t["items"]), "pasos": len(t["pasos"]), "existentes": len(t["existentes"])}
                         for t in c["tandas"]],
                "documento": base, "existente": hay, "hay_otro_en_marcha": bool(otro), "consentimiento": {"vigente": bool(cons["vigente"])}}
            if tipo == "URS":
                salida["urs"] = base
            if est.get("verificacion"):
                salida["verificacion"] = est["verificacion"]      # solo con la segunda lectura encendida: apagada, la respuesta es la de siempre
            return self._send_json(200, salida)
        except Exception as e:
            return self._red_error_interno(db, e, "al estimar", tipo)

    def _red_trabajos_post(self, pid, tipo, user):
        """POST .../trabajos {modo, confirmo_maximo_usd} -- deja el trabajo en cola y responde enseguida (202). La persona confirma el
        maximo que mostro el servidor; si cambio, 409 estimado_cambio."""
        S = _S
        db = S._get_db()
        usuario = self._red_puerta_gasto(db, user, pid, tipo)
        if usuario is None:
            return
        perfil = self._red_perfil(tipo, True)
        if perfil is None or self._red_bloqueado(db, pid, tipo, perfil, fresh=True, cuerpo=True):
            return
        data = self._red_cuerpo(("modo", "confirmo_maximo_usd"), ("procesos",))
        if data is None:
            return
        modo, confirmo = self._red_modo(perfil, data["modo"]), data["confirmo_maximo_usd"]
        if modo is None:
            return self._send_json(400, {"ok": False, "campo": "modo", "error": "El modo no es válido."})
        if not _numero(confirmo):
            return self._send_json(400, {"ok": False, "campo": "confirmo_maximo_usd", "error": "Falta confirmar el máximo."})
        try:
            if not self._red_consentimiento(db, pid):
                return
            alcance = self._red_alcance(db, pid, data)
            if alcance is None:
                return
            c = self._red_calcular(db, pid, tipo, modo, alcance) if alcance else self._red_calcular(db, pid, tipo, modo)
            if c is None:
                return
            listo = _listo_sin_guardar(db, pid, tipo, c["clave"])
            if listo is not None:
                return self._send_json(200, {"ok": True, "reutilizado": True, "trabajo": resumen(listo)})
            for estados, razon, msg in ((alm.ACTIVOS, "trabajo_en_curso", "Ya hay un trabajo de redacción en marcha para este proyecto."),
                                        (alm.CONTINUABLES, "hay_parcial", "Ya hay un trabajo a medias con estas mismas fuentes: se puede "
                                                                          "continuar sin volver a pagar lo redactado.")):
                otro = alm.buscar_por_clave(db, pid, tipo, c["clave"], estados)
                if otro is not None:
                    return self._send_json(409, {"ok": False, "reason": razon, "error": msg, "trabajo_id": otro["id"]})
            est = c["est"]
            if abs(float(confirmo) - est["maximo_usd"]) > 0.00051:
                return self._send_json(409, {"ok": False, "reason": "estimado_cambio", "estimado": est,
                                             "error": "El costo máximo cambió desde que lo viste. Revisalo y confirmá de nuevo."})
            if c["saldo"] is None or c["saldo"] < est["estimado_usd"]:
                return self._send_json(409, {"ok": False, "reason": "saldo_insuficiente", "saldo_usd": c["saldo"], "estimado": est,
                                             "error": "Al proyecto no le queda tope de gasto para este trabajo. Avisale a quien administra el servidor."})
            n_tandas = max(1, len(c["tandas"]))
            sin_cupo = tomar_cupo(S, usuario, n_tandas)      # antes de crear: si el trabajo no se crea, se devuelve
            if sin_cupo is not None:
                return self._send_json(*respuesta_sin_cupo(sin_cupo, tipo))
            try:
                tid = transaccion_proyecto(db, pid, lambda d: alm.crear(
                    d, pid, tipo=tipo, clave=c["clave"], huella_fuentes=c["huella"], modo=modo, base_rev=c["base_rev"], modelo=c["modelo"],
                    versiones=c["versiones"], plan=c["tandas"], estimado_usd=est["estimado_usd"], techo_usd=est["maximo_usd"],
                    usuario=usuario, revisiones=c.get("revisiones"), alcance=c.get("alcance")))
            except BaseException as e:
                devolver_cupo(S, db, usuario, n_tandas)
                if isinstance(e, llec.ErrorLectura):
                    return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
                if isinstance(e, alm.ErrorRedactor):
                    return self._send_json(e.estado, {"ok": False, "reason": e.razon, "error": e.mensaje, **e.extra})
                raise
            pend = self._red_auditar(db, user, pid, f"{perfil.agente}_inicio",
                                     f"Trabajo {tid} en cola: modo {modo}, {len(c['tandas'])} tandas, estimado USD {est['estimado_usd']}, "
                                     f"máximo USD {est['maximo_usd']}.")
            trabajador(S).despertar()
            resp = {"ok": True, "trabajo": resumen(alm.obtener(db, pid, tid))}
            if pend:
                resp["auditoria_pendiente"] = True
            return self._send_json(202, resp)
        except Exception as e:
            return self._red_error_interno(db, e, "al crear el trabajo", tipo)

    # ── cancelar, reanudar ──────────────────────────────────────────────────────────────────────────────────────
    def _red_limite_edicion(self, tabla=None, maximo=None) -> bool:
        """Limite por minuto de lo que no gasta pero escribe (decisiones, cancelar; el guardado trae el suyo). False si ya respondio 429."""
        if _S._rate_limit(_REV_ATTEMPTS if tabla is None else tabla, self._get_client_ip(),
                          _S.config.REDACTOR_URS_REVISIONES_POR_MIN if maximo is None else maximo):
            return True
        self._descartar_cuerpo()
        self._send_json(429, {"ok": False, "reason": "limite", "error": MSG_LIMITE})
        return False

    def _red_cancelar(self, pid, tipo, tid, user):
        S = _S
        db = S._get_db()
        if not self._red_escritura(db, user, pid):
            return
        if not habilitado(S, tipo):
            return self._red_apagado(tipo, True)
        if not self._red_limite_edicion():
            return
        self._descartar_cuerpo()
        try:
            t = self._red_trabajo(db, pid, tid, tipo)
            if t is None:
                return
            perfil = self._red_perfil(tipo)
            if perfil is None:
                return
            r = alm.pedir_cancelacion(db, pid, tid)
            if r is None:
                return self._send_json(409, {"ok": False, "reason": "no_activo", "error": "Este trabajo ya no está en marcha.",
                                             "trabajo": resumen(alm.obtener(db, pid, tid))})
            self._red_auditar(db, user, pid, f"{perfil.agente}_cancelar", f"Trabajo {tid}: cancelación pedida ({r}).")
            return self._send_json(200, {"ok": True, "resultado": r, "trabajo": resumen(alm.obtener(db, pid, tid))})
        except Exception as e:
            return self._red_error_interno(db, e, "al cancelar", tipo)

    def _red_reanudar(self, pid, tipo, tid, user):
        """POST .../trabajos/{id}/reanudar {confirmo_maximo_usd?} -- continua desde la primera tanda sin redactar. Lo que falta se
        estima de nuevo: sin maximo (o con uno distinto) responde 409 con el estimado; con el maximo confirmado vuelve a la cola."""
        S = _S
        db = S._get_db()
        usuario = self._red_puerta_gasto(db, user, pid, tipo)
        if usuario is None:
            return
        data = self._red_cuerpo((), ("confirmo_maximo_usd",), vacio_ok=True)
        if data is None:
            return
        confirmo = data.get("confirmo_maximo_usd")
        if confirmo is not None and not _numero(confirmo):
            return self._send_json(400, {"ok": False, "campo": "confirmo_maximo_usd", "error": "Falta confirmar el máximo."})
        try:
            t = self._red_trabajo(db, pid, tid, tipo)
            if t is None:
                return
            perfil = self._red_perfil(tipo)
            if perfil is None:
                return
            if self._red_bloqueado(db, pid, tipo, perfil, fresh=True):
                return
            if not self._red_consentimiento(db, pid):      # antes que cualquier otra puerta: sin consentimiento no se gasta
                return
            if t["estado"] not in alm.CONTINUABLES or t["guardado_en"] is not None:
                return self._send_json(409, {"ok": False, "reason": "no_continuable", "error": "Este trabajo no se puede continuar.",
                                             "trabajo": resumen(t)})
            if t["modo"] == "agregar":
                base, err = perfil.base_de(S, db, pid, "agregar")
                if err or base is None or base["rev"] != t["base_rev"]:
                    return self._send_json(409, {"ok": False, "reason": perfil.razon_cambio,
                                                 "error": _msg(MENSAJES_ERROR, perfil.razon_cambio, tipo)})
            tope, saldo = self._red_saldo(db, pid)
            if tope is None:
                return self._send_json(503, {"ok": False, "reason": "tope_mal_configurado",
                                             "error": MENSAJES_ERROR["tope_mal_configurado"]})
            res = leer_fuentes(S, db, pid, tipo, t.get("alcance"))
            if not res["ok"] or fu.huella_paquete(res["paquete"]) != t["huella_fuentes"]:
                return self._send_json(409, {"ok": False, "reason": "fuentes_cambiaron", "error": MENSAJES_ERROR["fuentes_cambiaron"]})
            hechas = {p["tanda"] for p in t["progreso"] if p.get("resultado") == "redactado"}
            faltan = [x for x in t["plan"] if x["id"] not in hechas]
            est = perfil.estimar(res["paquete"], faltan, t["modelo"], saldo)
            if (t.get("versiones") or {}).get("verificador") and habilitada_verificacion(S, perfil):      # lo que falta incluye su segunda lectura
                est = _sumar_verificacion(perfil, res["paquete"], est, {}, saldo)[0]
            if confirmo is None:
                return self._send_json(409, {"ok": False, "reason": "falta_confirmar", "estimado": est, "saldo_usd": saldo,
                                             "error": "Confirmá el costo máximo de lo que falta redactar para continuar."})
            if abs(float(confirmo) - est["maximo_usd"]) > 0.00051:
                return self._send_json(409, {"ok": False, "reason": "estimado_cambio", "estimado": est, "saldo_usd": saldo,
                                             "error": "El costo máximo cambió desde que lo viste. Revisalo y confirmá de nuevo."})
            if saldo is None or saldo < est["estimado_usd"]:
                return self._send_json(409, {"ok": False, "reason": "saldo_insuficiente", "saldo_usd": saldo, "estimado": est,
                                             "error": "Al proyecto no le queda tope de gasto para terminar este trabajo. Avisale a quien administra el servidor."})
            n_tandas = max(1, len(faltan))
            sin_cupo = tomar_cupo(S, usuario, n_tandas)
            if sin_cupo is not None:
                return self._send_json(*respuesta_sin_cupo(sin_cupo, tipo))
            try:
                cambio = transaccion_proyecto(db, pid, lambda d: alm.reencolar(d, pid, tid, usuario, redondear_arriba(t["gastado_usd"] + est["maximo_usd"])))
            except BaseException as e:
                devolver_cupo(S, db, usuario, n_tandas)
                if isinstance(e, alm.ErrorRedactor):
                    return self._send_json(e.estado, {"ok": False, "reason": e.razon, "error": e.mensaje, **e.extra})
                if isinstance(e, llec.ErrorLectura):
                    return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
                raise
            if not cambio:
                devolver_cupo(S, db, usuario, n_tandas)
                return self._send_json(409, {"ok": False, "reason": "no_continuable", "error": "Este trabajo no se puede continuar.",
                                             "trabajo": resumen(alm.obtener(db, pid, tid))})
            self._red_auditar(db, user, pid, f"{perfil.agente}_reanudar",
                              f"Trabajo {tid} reanudado: {len(faltan)} tandas por redactar, máximo USD {est['maximo_usd']}.")
            trabajador(S).despertar()
            return self._send_json(202, {"ok": True, "trabajo": resumen(alm.obtener(db, pid, tid))})
        except Exception as e:
            return self._red_error_interno(db, e, "al reanudar", tipo)

    # ── segunda lectura ─────────────────────────────────────────────────────────────────────────────────────────
    def _red_verif_estado(self, t, perfil, tipo) -> bool:
        """El trabajo tiene que poder verificarse ahora: de un tipo que la declara, con la segunda lectura anotada al crearse, terminado
        y sin guardar. True = ya respondio 409."""
        codigo = None
        if getattr(perfil, "verificacion", None) is None or not (t.get("versiones") or {}).get("verificador"):
            codigo = "sin_verificacion"
        elif t["guardado_en"] is not None:
            codigo = "ya_guardado"
        elif t["estado"] in alm.ACTIVOS:
            codigo = "en_marcha"
        elif t["estado"] != "listo":
            codigo = "no_listo"
        if codigo is None:
            return False
        self._send_json(409, {"ok": False, "reason": codigo, "error": _msg(MENSAJES_VERIFICACION, codigo, tipo)})
        return True

    def _red_verif_calculo(self, db, pid, tipo, t, perfil):
        """Lo que cuesta verificar lo pendiente: {items, lotes, estimado_usd, maximo_usd, saldo_usd, alcanza, modelo} con las fuentes de ahora
        (que tienen que ser las del trabajo). None si ya respondio. Una sola cuenta con la reserva por lote del trabajador."""
        ver = perfil.verificacion
        res = leer_fuentes(_S, db, pid, tipo, t.get("alcance"))
        if not res["ok"]:
            self._send_json(409, {"ok": False, "reason": "faltan_precondiciones", "faltantes": res["faltantes"],
                                  "error": "Faltan datos del proyecto para verificar."})
            return None
        if fu.huella_paquete(res["paquete"]) != t["huella_fuentes"]:
            self._send_json(409, {"ok": False, "reason": "fuentes_cambiaron", "error": MENSAJES_ERROR["fuentes_cambiaron"]})
            return None
        tope, saldo = self._red_saldo(db, pid)
        if tope is None:
            self._send_json(503, {"ok": False, "reason": "tope_mal_configurado", "error": MENSAJES_ERROR["tope_mal_configurado"]})
            return None
        modelo = config.modelo_de(vi.AGENTE)
        pendientes = alm.filas_por_verificar(alm.filas_de(db, t["id"]), ver.clases)
        armables = _armables(ver, pendientes, res["paquete"])        # lo que no se puede armar queda sin verificar, a la vista, con su causa
        if not armables:
            self._send_json(409, {"ok": False, "reason": "nada_que_verificar", "error": MENSAJES_VERIFICACION["nada_que_verificar"]})
            return None
        estimado = techo = 0.0
        lotes = 0
        for k in range(0, len(armables), vi.LOTE_MAX):
            trozo = armables[k:k + vi.LOTE_MAX]
            mensaje = vi.armar_lote([{"id": f"i{j:02d}", "texto": e["texto"], "fuentes": e["fuentes"]} for j, e in enumerate(trozo, 1)])["mensaje"]
            c = llec.costos(vi.AGENTE, modelo, len(mensaje))
            estimado, techo, lotes = estimado + c["estimado_usd"], techo + c["techo_usd"], lotes + 1
        estimado, techo = round(estimado, 4), redondear_arriba(techo)
        maximo = techo if saldo is None else round(min(techo, saldo), 4)
        return {"items": len(armables), "lotes": lotes, "estimado_usd": estimado, "maximo_usd": maximo, "saldo_usd": saldo,
                "alcanza": saldo is not None and saldo >= estimado, "modelo": modelo}

    def _red_verificacion(self, pid, tipo, tid, accion, user):
        """POST .../trabajos/{id}/verificacion/{estimar|pendientes|decidir} -- la segunda lectura de los items del trabajo.
        `estimar` (cuerpo vacio): cuanto costaria verificar lo pendiente; no gasta. `pendientes` {confirmo_maximo_usd}: lo vuelve a la cola
        con el maximo confirmado (202). `decidir` {id, salida, origen?}: la salida de la persona ante un hallazgo (una sola vez por item)."""
        if accion == "decidir":
            return self._red_verif_decidir(pid, tipo, tid, user)
        S = _S
        db = S._get_db()
        gasta = accion == "pendientes"
        if gasta:
            usuario = self._red_puerta_gasto(db, user, pid, tipo)
            if usuario is None:
                return
        else:
            if not self._red_escritura(db, user, pid):
                return
            usuario = user.get("u") if isinstance(user, dict) else None
            if not isinstance(usuario, str) or not usuario:
                self._descartar_cuerpo()
                return self._send_json(401, {"ok": False, "error": "No autenticado"})
            if not habilitado(S, tipo):
                return self._red_apagado(tipo, True)
            if not self._red_limite_edicion():
                return
        perfil = self._red_perfil(tipo, True)
        if perfil is None:
            return
        if not habilitada_verificacion(S, perfil):
            self._descartar_cuerpo()
            return self._send_json(503, {"ok": False, "reason": "verificacion_apagada", "error": MENSAJES_VERIFICACION["verificacion_apagada"]})
        data = self._red_cuerpo(("confirmo_maximo_usd",) if gasta else (), vacio_ok=not gasta)
        if data is None:
            return
        confirmo = data.get("confirmo_maximo_usd")
        if gasta and not _numero(confirmo):
            return self._send_json(400, {"ok": False, "campo": "confirmo_maximo_usd", "error": "Falta confirmar el máximo."})
        try:
            t = self._red_trabajo(db, pid, tid, tipo)
            if t is None or self._red_bloqueado(db, pid, tipo, perfil, fresh=True) or self._red_verif_estado(t, perfil, tipo):
                return
            if gasta and not self._red_consentimiento(db, pid):      # sin consentimiento no sale nada al proveedor
                return
            c = self._red_verif_calculo(db, pid, tipo, t, perfil)
            if c is None:
                return
            if not gasta:
                return self._send_json(200, {"ok": True, **c})
            if abs(float(confirmo) - c["maximo_usd"]) > 0.00051:
                return self._send_json(409, {"ok": False, "reason": "estimado_cambio", "estimado": c,
                                             "error": "El costo máximo cambió desde que lo viste. Revisalo y confirmá de nuevo."})
            if not c["alcanza"]:
                return self._send_json(409, {"ok": False, "reason": "saldo_insuficiente", "saldo_usd": c["saldo_usd"], "estimado": c,
                                             "error": "Al proyecto no le queda tope de gasto para esta segunda lectura. Avisale a quien administra el servidor."})
            try:
                cambio = transaccion_proyecto(db, pid, lambda d: alm.reencolar(d, pid, tid, usuario, redondear_arriba(t["gastado_usd"] + c["maximo_usd"]),
                                                                              desde=("listo",)))
            except BaseException as e:
                if isinstance(e, alm.ErrorRedactor):
                    return self._send_json(e.estado, {"ok": False, "reason": e.razon, "error": e.mensaje, **e.extra})
                if isinstance(e, llec.ErrorLectura):
                    return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
                raise
            if not cambio:      # otro pedido ya lo tomo: se gasta una sola vez
                return self._send_json(409, {"ok": False, "reason": "no_continuable", "error": _msg(MENSAJES_VERIFICACION, "no_continuable", tipo),
                                             "trabajo": resumen(alm.obtener(db, pid, tid))})
            self._red_auditar(db, user, pid, f"{perfil.agente}_verificar",
                              f"Trabajo {tid}: segunda lectura pedida para {c['items']} ítem(s), máximo USD {c['maximo_usd']}.")
            trabajador(S).despertar()
            return self._send_json(202, {"ok": True, "trabajo": resumen(alm.obtener(db, pid, tid))})
        except Exception as e:
            return self._red_error_interno(db, e, "al verificar", tipo)

    def _red_verif_decidir(self, pid, tipo, tid, user):
        S = _S
        db = S._get_db()
        if not self._red_escritura(db, user, pid):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            self._descartar_cuerpo()
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not habilitado(S, tipo):
            return self._red_apagado(tipo, True)
        if not self._red_limite_edicion():
            return
        perfil = self._red_perfil(tipo, True)
        if perfil is None:
            return
        data = self._red_cuerpo(("id", "salida"), ("origen",))
        if data is None:
            return
        fila_id, salida, origen = data["id"], data["salida"], data.get("origen")
        if not isinstance(fila_id, str) or alm.RE_ID.fullmatch(fila_id) is None:
            return self._send_json(400, {"ok": False, "campo": "id", "error": "El ítem elegido no es válido."})
        if not isinstance(salida, str) or salida not in SALIDAS_DECIDIR:
            return self._send_json(400, {"ok": False, "campo": "salida", "error": "La salida no es válida."})
        if (salida == "confirmar_fuente") != ("origen" in data) or (origen is not None and (
                not isinstance(origen, dict) or set(origen) != {"tipo", "ref"} or not all(isinstance(v, str) and 0 < len(v) <= 200 for v in origen.values()))):
            return self._send_json(400, {"ok": False, "campo": "origen", "error": "La fuente elegida no es válida."})
        try:
            t = self._red_trabajo(db, pid, tid, tipo)
            if t is None or self._red_bloqueado(db, pid, tipo, perfil, fresh=True):
                return
            if getattr(perfil, "verificacion", None) is None or not (t.get("versiones") or {}).get("verificador"):
                return self._send_json(409, {"ok": False, "reason": "sin_verificacion", "error": _msg(MENSAJES_VERIFICACION, "sin_verificacion", tipo)})
            paquete = None
            if salida == "confirmar_fuente":      # los candidatos los calcula el servidor con las fuentes del trabajo
                res = leer_fuentes(S, db, pid, tipo, t.get("alcance"))
                if not res["ok"] or fu.huella_paquete(res["paquete"]) != t["huella_fuentes"]:
                    return self._send_json(409, {"ok": False, "reason": "fuentes_cambiaron", "error": MENSAJES_ERROR["fuentes_cambiaron"]})
                paquete = res["paquete"]
            with gu._cerrojo_de(pid):
                t = self._red_trabajo(db, pid, tid, tipo)
                if t is None:
                    return
                antes = next((f for f in alm.filas_de(db, tid) if f["id"] == fila_id), None)
                if antes is None:
                    return self._send_json(404, {"ok": False, "reason": "requisito_no_encontrado", "error": "El ítem no existe."})
                if salida == "recuperar":
                    r = alm.recuperar(db, pid, tid, fila_id, usuario)
                elif salida.startswith("responder_"):
                    r = alm.responder_pregunta(db, perfil, pid, tid, fila_id, salida[len("responder_"):], usuario)
                else:
                    r = alm.decidir_verificacion(db, perfil, pid, tid, fila_id, salida, usuario, origen=origen, paquete=paquete)
                if r is None:
                    return self._send_json(404, {"ok": False, "reason": "requisito_no_encontrado", "error": "El ítem no existe."})
                v = (antes["confirmado"].get("_verif") or {})
                codigos = f"veredicto {v.get('v', 'ninguno')}/{v.get('m', 'ninguno')} " if v else "pregunta "
                self._red_auditar(db, user, pid, f"{perfil.agente}_verif_decision", f"Trabajo {tid}: ítem {fila_id} {codigos}salida {salida}.")
                t = alm.obtener(db, pid, tid)
                filas = alm.filas_de(db, tid)
                paq = self._red_paquete_vigente(S, db, pid, t) if _pide_paquete_para_pendientes(perfil) else None
                return self._send_json(200, {"ok": True, "resultado": r, "verificacion": seccion_verificacion(S, perfil, t, filas, self._red_paquete_vigente(S, db, pid, t)),
                                             "pendientes": alm.pendientes_de_confirmar(db, perfil, tid, paquete=paq), "trabajo": resumen(t)})
        except alm.ErrorRedactor as e:
            cuerpo = ({"ok": False, "campo": e.extra.get("campo", e.razon), "reason": e.razon, "error": e.mensaje} if e.estado == 400
                      else {"ok": False, "reason": e.razon, "error": e.mensaje, **e.extra})
            return self._send_json(e.estado, cuerpo)
        except Exception as e:
            return self._red_error_interno(db, e, "al decidir la segunda lectura", tipo)

    # ── revision ────────────────────────────────────────────────────────────────────────────────────────────────
    def _red_revision(self, pid, tipo, tid, user):
        """POST .../trabajos/{id}/revision {ids[<=50], decision, texto?, confirmar?} -- decisiones de la persona. Los campos de item
        exigidos por el perfil se confirman en el servidor; el texto editado pasa por la misma verificacion de forma y cifras. Los
        perfiles que lo declaran (URS) aceptan ademas esos campos sueltos en el cuerpo (alias de `confirmar`)."""
        S = _S
        db = S._get_db()
        if not self._red_escritura(db, user, pid):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            self._descartar_cuerpo()
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not habilitado(S, tipo):
            return self._red_apagado(tipo, True)
        if not self._red_limite_edicion():
            return
        try:
            t = self._red_trabajo(db, pid, tid, tipo, cuerpo=True)
            if t is None:
                return
            perfil = self._red_perfil(tipo, True)
            if perfil is None:
                return
            data = self._red_cuerpo(("ids", "decision"), ("texto", "confirmar", "campos") + tuple(perfil.confirmar_sueltos))
            if data is None:
                return
            ids = data["ids"]
            if (not isinstance(ids, list) or not 1 <= len(ids) <= MAX_IDS_REVISION
                    or any(not isinstance(i, str) or alm.RE_ID.fullmatch(i) is None for i in ids) or len(set(ids)) != len(ids)):
                return self._send_json(400, {"ok": False, "campo": "ids", "error": "Los requisitos elegidos no son válidos."})
            if not isinstance(data["decision"], str) or data["decision"] not in perfil.decisiones:
                return self._send_json(400, {"ok": False, "campo": "decision", "error": "La decisión no es válida."})
            datos = {k: data[k] for k in ("decision", "texto", "confirmar", "campos") if k in data}
            por_nombre = {c.nombre: c for c in perfil.campos_item}
            paquete_rev = None
            if (datos.get("confirmar") or any(data.get(k) is not None for k in perfil.confirmar_sueltos)) \
                    and any(c.dinamico for c in perfil.campos_item):
                # las opciones vivas (ids de otros documentos) se resuelven con las fuentes de ahora, que tienen que ser las del trabajo
                res = leer_fuentes(S, db, pid, tipo, t.get("alcance"))
                if not res["ok"]:
                    return self._send_json(409, {"ok": False, "reason": "faltan_precondiciones", "faltantes": res["faltantes"],
                                                 "error": "Faltan datos del proyecto para confirmar."})
                if fu.huella_paquete(res["paquete"]) != t["huella_fuentes"]:
                    return self._send_json(409, {"ok": False, "reason": "fuentes_cambiaron", "error": MENSAJES_ERROR["fuentes_cambiaron"]})
                paquete_rev = res["paquete"]
            for k in perfil.confirmar_sueltos:
                if data.get(k) is None:
                    continue
                if not por_nombre[k].valido(data[k], paquete_rev):
                    return self._send_json(400, {"ok": False, "campo": k, "reason": k, "error": por_nombre[k].mensaje
                                                 or f"El valor de «{por_nombre[k].rotulo}» no es válido."})
                datos.setdefault("confirmar", {})
                if not isinstance(datos["confirmar"], dict):
                    return self._send_json(400, {"ok": False, "campo": "confirmacion", "reason": "confirmacion",
                                                 "error": "La confirmación no es válida."})
                datos["confirmar"][k] = data[k]
            with gu._cerrojo_de(pid):       # el mismo cerrojo del guardado: una decision no se cuela entre su lectura y su escritura
                t = self._red_trabajo(db, pid, tid, tipo)
                if t is None:
                    return
                if t["guardado_en"] is not None:
                    return self._send_json(409, {"ok": False, "reason": "ya_guardado", "error": _msg(MENSAJES_GUARDAR, "ya_guardado", tipo)})
                if t["estado"] in alm.ACTIVOS:
                    return self._send_json(409, {"ok": False, "reason": "en_marcha", "error": "El trabajo todavía está en marcha."})
                filas = {f["id"]: f for f in alm.filas_de(db, tid)}
                if any(i not in filas for i in ids):
                    return self._send_json(404, {"ok": False, "reason": "requisito_no_encontrado", "error": "Algún requisito no existe."})
                if datos["decision"] == "editar" and len(ids) == 1:
                    error = self._red_verificar_texto(db, pid, t, perfil, filas[ids[0]], datos.get("texto"), datos.get("campos"))
                    if error is not None:
                        return self._send_json(error[0], error[1])
                n = alm.decidir(db, perfil, pid, tid, ids, datos, usuario, paquete=paquete_rev)
                self._red_auditar(db, user, pid, f"{perfil.agente}_revision", f"Trabajo {tid}: decisión {datos['decision']} sobre {n} requisito(s).")
                paquete = self._red_paquete_vigente(S, db, pid, t) if _pide_paquete_para_pendientes(perfil) else None
                return self._send_json(200, {"ok": True, "tocadas": n, "pendientes": alm.pendientes_de_confirmar(db, perfil, tid, paquete=paquete),
                                             "trabajo": resumen(alm.obtener(db, pid, tid))})
        except alm.ErrorRedactor as e:
            cuerpo = ({"ok": False, "campo": e.extra.get("campo", e.razon), "reason": e.razon, "error": e.mensaje} if e.estado == 400
                      else {"ok": False, "reason": e.razon, "error": e.mensaje, **e.extra})
            return self._send_json(e.estado, cuerpo)
        except Exception as e:
            return self._red_error_interno(db, e, "al decidir", tipo)

    def _red_verificar_texto(self, db, pid, t, perfil, fila, texto, campos=None):
        """(estado, cuerpo) si el texto editado (o los datos corregidos del item, si el perfil los admite) no valen; None si valen. Contra
        las fuentes vigentes: sin ellas no se puede verificar."""
        res = leer_fuentes(_S, db, pid, t["tipo"], t.get("alcance"))
        if not res["ok"]:
            return 409, {"ok": False, "reason": "faltan_precondiciones", "faltantes": res["faltantes"],
                         "error": "Faltan datos del proyecto para verificar el texto."}
        tanda = next((x for x in t["plan"] if x["id"] == fila["tanda"]), None)
        der = getattr(perfil, "derivado", None)
        if der is not None and fila.get("clase") == der.clase:     # el texto que arma el codigo (con sus conteos) es base admitida de lo que edite la persona
            try:
                fila = {**fila, "texto_calculado": der.calcular(alm.filas_de(db, t["id"]), res["paquete"])["texto"]}
            except Exception:
                pass
        try:
            motivo = perfil.verificar_texto_editado(" ".join(texto.split()) if isinstance(texto, str) else texto, fila, tanda, res["paquete"])
        except (KeyError, StopIteration, TypeError):
            return 409, {"ok": False, "reason": "fuentes_cambiaron", "error": MENSAJES_ERROR["fuentes_cambiaron"]}
        if motivo is not None:
            return 400, {"ok": False, "campo": "texto", "reason": motivo,
                         "error": "El texto no cumple la forma pedida o trae cifras que no están en la fuente."}
        if campos is not None:
            try:
                motivo = (perfil.verificar_campos_editados(alm._verificar_campos_editados(perfil, campos), fila, tanda, res["paquete"])
                          if perfil.campos_editables else "forma")
            except alm.ErrorRedactor:
                motivo = "forma"
            except (KeyError, StopIteration, TypeError):
                return 409, {"ok": False, "reason": "fuentes_cambiaron", "error": MENSAJES_ERROR["fuentes_cambiaron"]}
            if motivo is not None:
                return 400, {"ok": False, "campo": "campos", "reason": motivo,
                             "error": "Los datos corregidos no cumplen la forma pedida o no están en la fuente."}
        return None

    def _red_confirmaciones(self, pid, tipo, tid, user):
        """POST .../trabajos/{id}/confirmaciones {valores: {campo: valor}} -- lo que la persona fija a nivel documento. Solo nombres de la
        lista cerrada del perfil (para la categoria GAMP del proyecto) y valores de su rango; si no, 400 `campo`."""
        S = _S
        db = S._get_db()
        if not self._red_escritura(db, user, pid):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            self._descartar_cuerpo()
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not habilitado(S, tipo):
            return self._red_apagado(tipo, True)
        if not self._red_limite_edicion():
            return
        try:
            t = self._red_trabajo(db, pid, tid, tipo, cuerpo=True)
            if t is None:
                return
            perfil = self._red_perfil(tipo, True)
            if perfil is None:
                return
            data = self._red_cuerpo(("valores",))
            if data is None:
                return
            if not isinstance(data["valores"], dict):
                return self._send_json(400, {"ok": False, "campo": "valores", "error": "Las confirmaciones no son válidas."})
            res = leer_fuentes(S, db, pid, tipo, t.get("alcance"))
            if not res["ok"]:
                return self._send_json(409, {"ok": False, "reason": "faltan_precondiciones", "faltantes": res["faltantes"],
                                             "error": "Faltan datos del proyecto para confirmar."})
            if fu.huella_paquete(res["paquete"]) != t["huella_fuentes"]:
                return self._send_json(409, {"ok": False, "reason": "fuentes_cambiaron", "error": MENSAJES_ERROR["fuentes_cambiaron"]})
            with gu._cerrojo_de(pid):
                nuevas = alm.confirmar_documento(db, perfil, pid, tid, data["valores"], usuario, paquete=res["paquete"])
                if nuevas is None:
                    return self._send_json(404, MSG_NO_ENCONTRADO)
                self._red_auditar(db, user, pid, f"{perfil.agente}_confirmaciones",
                                  f"Trabajo {tid}: {len(data['valores'])} confirmación(es) del documento.")
                return self._send_json(200, {"ok": True, "confirmaciones": nuevas,
                                             "pendientes": alm.pendientes_de_confirmar(db, perfil, tid, paquete=res["paquete"]),
                                             "trabajo": resumen(alm.obtener(db, pid, tid))})
        except alm.ErrorRedactor as e:
            cuerpo = ({"ok": False, "campo": e.extra.get("campo", e.razon), "reason": e.razon, "error": e.mensaje} if e.estado == 400
                      else {"ok": False, "reason": e.razon, "error": e.mensaje, **e.extra})
            return self._send_json(e.estado, cuerpo)
        except Exception as e:
            return self._red_error_interno(db, e, "al confirmar", tipo)

    def _red_citas(self, pid, tipo, user):
        """POST .../redactor/{TIPO}/citas-frs {ids} -- «Guardar igual» sobre las citas desactualizadas de un documento ya guardado: `ids` es la
        lista exacta que la persona vio. Deja la decision en el documento (mismos permisos que guardar; lo cerrado o firmado no se escribe)
        y despues la audita."""
        S = _S
        db = S._get_db()
        if not (self._red_escritura(db, user, pid) and self._exigir(db, user, "escribir_documentos", pid)):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            self._descartar_cuerpo()
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not habilitado(S, tipo):
            return self._red_apagado(tipo, True)
        if not self._red_limite_edicion(_GUARDADO_ATTEMPTS, S.config.REDACTOR_URS_GUARDADOS_POR_MIN):
            return
        data = self._red_cuerpo(("ids",))
        if data is None:
            return
        ids = data["ids"]
        if not isinstance(ids, list) or not 0 < len(ids) <= MAX_CITAS or not all(isinstance(i, str) and _RE_ID_FRS.fullmatch(i) for i in ids):
            return self._send_json(400, {"ok": False, "campo": "ids", "error": "La lista de citas no tiene la forma esperada."})
        try:
            perfil = self._red_perfil(tipo)
            if perfil is None:
                return
            if perfil.citas is None:
                return self._send_json(404, MSG_NO_ENCONTRADO)

            def rechazo(status, reason, **extra):
                return self._send_json(status, {"ok": False, "reason": reason, **extra,
                                                "error": _msg(MENSAJES_GUARDAR, reason, tipo, MENSAJES_GUARDAR["error_escritura"], perfil)})
            cierre = bq.del_proyecto(S, db, pid, fresh=True)
            if cierre is not None:
                return self._send_json(bq.ESTADO_HTTP[cierre], {"ok": False, "reason": cierre, "error": bq.mensaje(cierre, tipo)})
            with gu._cerrojo_de(pid):
                actual = leer_documento(S, db, pid, perfil.documento, True)
                if actual is None or actual.get("ambiguo"):
                    return rechazo(409, "documento_cambio")
                frs = S._docs_for_engine(db, pid).get("FRS")
                lista = perfil.citas.pendientes(actual["contenido"], perfil.citas.requisitos_de(frs))
                if not lista or sorted(ids) != sorted(i for i, _huella in lista):
                    return rechazo(409, "citas_cambiaron")
                nuevo = perfil.citas.asentar(actual["contenido"], lista, time.strftime("%Y-%m-%d", time.gmtime()))
                ip = self._get_client_ip()
                r = S._doc_write(db, pid, perfil.documento, nuevo, code=None, expected_rev=actual["rev"], username=usuario, ip=ip, source="api")
                if not r.get("ok"):
                    razon = {"conflict": "documento_cambio", "aprobado": "documento_aprobado",
                             "firmas_sin_dato": "firmas_sin_dato"}.get(r.get("reason"), "error_escritura")
                    estado = r.get("status")
                    return rechazo(estado if isinstance(estado, int) and 400 <= estado < 600 else 500, razon)
                self._red_auditar(db, user, pid, f"{perfil.agente}_citas_aceptadas",
                                  f"La persona decidio guardar el {perfil.tipo} igual, con {len(lista)} cita(s) desactualizada(s) (rev {int(r['rev'])}).")
            return self._send_json(200, {"ok": True, "aceptadas": len(lista), "rev": int(r["rev"])})
        except Exception as e:
            return self._red_error_interno(db, e, "al registrar la decisión", tipo)

    # ── guardar ─────────────────────────────────────────────────────────────────────────────────────────────────
    def _red_guardar(self, pid, tipo, tid, user):
        """POST .../trabajos/{id}/guardar {confirmo_total} -- arma el documento, lo pasa por el motor y lo escribe como borrador. Permisos:
        los del redactor mas escribir_documentos. No necesita consentimiento (no sale nada al proveedor) pero si el interruptor."""
        S = _S
        db = S._get_db()
        if not (self._red_escritura(db, user, pid) and self._exigir(db, user, "escribir_documentos", pid)):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            self._descartar_cuerpo()
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not habilitado(S, tipo):
            return self._red_apagado(tipo, True)
        if not self._red_limite_edicion(_GUARDADO_ATTEMPTS, _S.config.REDACTOR_URS_GUARDADOS_POR_MIN):
            return
        data = self._red_cuerpo(("confirmo_total",), ("autoverificacion_aceptada", "corregir"))
        if data is None:
            return
        total = data["confirmo_total"]
        if isinstance(total, bool) or not isinstance(total, int) or not 0 <= total <= MAX_TOTAL_GUARDAR:
            return self._send_json(400, {"ok": False, "campo": "confirmo_total", "error": "Falta la cantidad de requisitos que viste."})
        aceptados, corregir = (gu.normalizar_hallazgos(data.get(k)) for k in ("autoverificacion_aceptada", "corregir"))
        for campo, valor in (("autoverificacion_aceptada", aceptados), ("corregir", corregir)):
            if valor is None:
                return self._send_json(400, {"ok": False, "campo": campo, "error": "La lista de hallazgos no tiene la forma esperada."})
        ip = self._get_client_ip()
        try:
            trabajo = self._red_trabajo(db, pid, tid, tipo)
            if trabajo is None:
                return
            perfil = self._red_perfil(tipo)
            if perfil is None:
                return
            cierre = bq.del_proyecto(S, db, pid, fresh=True)      # proyecto cerrado (o sin saber): no se escribe; el documento firmado lo frena la escritura
            if cierre is not None:
                return self._send_json(bq.ESTADO_HTTP[cierre], {"ok": False, "reason": cierre, "error": bq.mensaje(cierre, tipo)})
            def datos_proyecto(d, p):
                f = d.execute("SELECT system_name, cliente FROM projects WHERE id = ?", (p,)).fetchone()
                return {"system_name": f["system_name"], "cliente": f["cliente"],
                        "codigo_sistema": codigo_documento.codigo_sistema_de_ficha(d, p)} if f else {}

            r = gu.guardar(
                db, perfil, pid, tid, usuario, ip, confirmo_total=total, leer_documentos=S._docs_for_engine,
                leer_fuentes=lambda d, p: leer_fuentes(S, d, p, tipo, trabajo.get("alcance")),
                leer_documento=lambda d, p, tp, con=False: leer_documento(S, d, p, tp, con_contenido=con),
                calcular_pack=lambda p, docs, para: S._llamar_motor("POST", "/coherence-pack",
                                                                    {"projectId": p, "documents": docs, "generatingFor": para}),
                analizar=S._call_analytics_analyze, diferencias=S._diff_new_issues,
                escribir=lambda d, p, tp, payload, expected_rev=None: S._doc_write(
                    d, p, tp, payload, code=None, expected_rev=expected_rev, username=usuario, ip=ip, source="api",
                    requested_status="draft"),
                auditar=lambda d, u, accion, p, texto: self._red_auditar(d, user, p, accion, texto),
                datos_proyecto=datos_proyecto, meta_de=perfil.meta_de, aceptados=aceptados, corregir=corregir)
            if not r["ok"]:
                cuerpo = {k: v for k, v in r.items() if k != "status"}
                cuerpo["error"] = _msg(MENSAJES_GUARDAR, r["reason"], tipo, MENSAJES_GUARDAR["error_escritura"], perfil)
                return self._send_json(r["status"], cuerpo)
            return self._send_json(200, {**r, "trabajo": resumen(alm.obtener(db, pid, tid))})
        except Exception as e:
            return self._red_error_interno(db, e, "al guardar", tipo)
