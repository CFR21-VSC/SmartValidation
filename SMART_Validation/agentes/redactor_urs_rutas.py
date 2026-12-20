"""Rutas del redactor de URS para SyncHandler, como mezcla de metodos (mismo molde que mapeador_rutas).

server.py solo engancha: `SyncHandler(..., RedactorUrsRutas, ...)`, `vincular(sys.modules[__name__])`, las expresiones regulares
(`_RE_RUR_*`, las mismas `RE_*` de aca) y el despacho (un bloque `.match(path)` por ruta). La logica vive aca; las funciones del servidor (permisos, auditoria, topes) se buscan en el modulo
vinculado en cada llamada, nunca por copia.

Permisos: leer = ver_ficha; todo lo que cambia o gasta = usar_ia + ver_proyecto + editar_ficha (como el lector). Cada ruta decide
el permiso antes de leer el cuerpo. Redactar exige consentimiento vigente del proyecto y agentes encendidos. Nunca se registra ni
audita texto libre (requisitos, citas, salida del modelo): solo ids, codigos y conteos. Los errores llevan un codigo cerrado.
Guardar el URS (`guardar`): ademas escribir_documentos y el interruptor encendido; no necesita consentimiento (no se envia nada al
proveedor). El armado, el freno del motor y la escritura estan en redactor_urs_guardar (las funciones del servidor se inyectan).
"""
import re
import threading
import time
from urllib.parse import parse_qs, urlparse

from . import config, lector_lecturas as llec, redactor_urs_almacen as alm, redactor_urs_documento as doc
from . import redactor_urs_fuentes as fu, redactor_urs_guardar as gu, redactor_urs_modelo as mod, redactor_urs_tandas as ta
from .redactor_urs_trabajo import Trabajador
from .lector_levantar_trabajo import transaccion_proyecto

_ID = r"([^/]+)"
_P = r"^/api/projects/" + _ID + r"/redactor-urs/"
RE_PRECOND = re.compile(_P + r"precondiciones$")
RE_ESTIMAR = re.compile(_P + r"estimar$")
RE_TRABAJOS = re.compile(_P + r"trabajos$")
RE_UNO = re.compile(_P + r"trabajos/" + _ID + r"$")
RE_PROPUESTA = re.compile(_P + r"trabajos/" + _ID + r"/propuesta$")
RE_CANCELAR = re.compile(_P + r"trabajos/" + _ID + r"/cancelar$")
RE_REANUDAR = re.compile(_P + r"trabajos/" + _ID + r"/reanudar$")
RE_REVISION = re.compile(_P + r"trabajos/" + _ID + r"/revision$")
RE_GUARDAR = re.compile(_P + r"trabajos/" + _ID + r"/guardar$")

_S = None
_trabajador = None
_cerrojo = threading.Lock()
_RE_TANDA = re.compile(r"T\d{2,3}", re.ASCII)
_RE_ENTERO = re.compile(r"[0-9]{1,7}", re.ASCII)
MAX_TOTAL_GUARDAR = 10 ** 6
MAX_IDS_REVISION = 50
MSG_APAGADO = "El redactor de URS todavía no está habilitado en este servidor."
MSG_INTERNO = "Error interno del redactor de URS."
MSG_NO_ENCONTRADO = {"ok": False, "reason": "trabajo_no_encontrado", "error": "Trabajo no encontrado"}
MSG_LIMITE = "Demasiadas solicitudes. Esperá un momento antes de volver a intentar."
MSG_CUPO = "Se alcanzó el tope de tandas del redactor de URS del período. Avisale al administrador del sistema."
MENSAJES_ERROR = {
    "reinicio": "El servidor se reinició mientras se redactaba. Lo ya redactado está guardado: se puede continuar.",
    "contrato": "El modelo no devolvió una respuesta con el formato pedido en una de las tandas.",
    "sin_proveedor": "El servicio de IA no está disponible.",
    "interno": "Hubo un error interno. Lo ya redactado está guardado.",
    "tope_mal_configurado": "El tope de gasto está mal configurado.",
    "modelo_mal_configurado": "El modelo del redactor de URS está mal configurado en el servidor. Avisale a quien administra el servidor.",
    "maximo": "Se llegó al costo máximo que se había confirmado. Lo ya redactado está guardado: se puede continuar confirmando un máximo nuevo.",
    "tope_proyecto": "El proyecto llegó al tope de gasto de los agentes.",
    "tope_tanda": "Una tanda costaba más de lo previsto y no se pidió. Lo ya redactado está guardado.",
    "colgado": "La redacción dejó de dar señales y se cortó. Lo ya redactado está guardado: se puede continuar.",
    "sin_consentimiento": "Falta el consentimiento vigente del proyecto para enviar datos al proveedor de IA.",
    "urs_cambio": "El URS cambió mientras se redactaba. Hay que empezar un trabajo nuevo sobre la versión actual.",
    "fuentes_cambiaron": "Las fuentes (mapa, levantamientos, HLRA, VP o ficha) cambiaron mientras se redactaba. Hay que empezar de nuevo.",
}
MENSAJES_GUARDAR = {
    "trabajo_no_encontrado": "Trabajo no encontrado.",
    "en_marcha": "El trabajo todavía está en marcha.",
    "no_listo": "Solo se guarda un trabajo que terminó de redactarse.",
    "ya_guardado": "El URS de este trabajo ya se guardó.",
    "faltan_confirmaciones": "Falta decidir o confirmar el tipo y la criticidad de algunos requisitos.",
    "total_distinto": "La cantidad de requisitos cambió respecto de lo que viste. Revisá la propuesta y volvé a intentar.",
    "urs_cambio": "El URS cambió desde que empezó el trabajo. Hay que empezar un trabajo nuevo sobre la versión actual.",
    "urs_aprobado": "El URS está aprobado y no se puede modificar.",
    "fuentes_cambiaron": MENSAJES_ERROR["fuentes_cambiaron"],
    "bloqueos_de_coherencia": "El motor de análisis encontró problemas de coherencia con este URS. No se guardó nada.",
    "motor_no_disponible": "El motor de análisis no está disponible: no se guardó nada. Probá de nuevo en un momento.",
    "sin_requisitos": "No hay ningún requisito aceptado para guardar.",
    "documento_invalido": "No se pudo armar el documento con los requisitos aceptados.",
    "firmas_sin_dato": "No se pudo confirmar con Omega si el URS está aprobado. No se guardó; probá de nuevo en unos minutos.",
    "error_escritura": "No se pudo guardar el URS.",
}
_MENSAJE_PROVEEDOR = "El servicio de IA no pudo completar una tanda."


_REV_ATTEMPTS: dict = {}
_GUARDADO_ATTEMPTS: dict = {}
_CACHE_FUENTES: dict = {}
_CACHE_FUENTES_S, _CACHE_FUENTES_MAX = 5.0, 8


def limites_tandas(S) -> dict:
    c = S.config
    return {"usuario_dia": c.REDACTOR_URS_TANDAS_DIA_USUARIO, "sistema_dia": c.REDACTOR_URS_TANDAS_DIA, "sistema_mes": c.REDACTOR_URS_TANDAS_MES}


def tomar_cupo(S, usuario, n: int):
    """Descuenta `n` tandas de los contadores propios del redactor (no de los de generacion de documentos). None = pasó; si no, la
    clave del contador agotado (o 'error' si no se pudo contar)."""
    hoy, mes = S._budget_periods()
    lim = limites_tandas(S)
    return S._budget_take([(f"redactor_urs:user:{usuario}", hoy, lim["usuario_dia"]), ("redactor_urs", hoy, lim["sistema_dia"]),
                           ("redactor_urs", mes, lim["sistema_mes"])], n=max(1, int(n)))


def devolver_cupo(S, db, usuario, n: int) -> None:
    """Devuelve lo que tomó `tomar_cupo` cuando el trabajo no llegó a crearse. Nunca deja un contador en negativo."""
    hoy, mes = S._budget_periods()
    n = max(1, int(n))
    for clave, periodo in ((f"redactor_urs:user:{usuario}", hoy), ("redactor_urs", hoy), ("redactor_urs", mes)):
        try:
            db.execute("UPDATE usage_counters SET n = CASE WHEN n >= ? THEN n - ? ELSE 0 END WHERE period = ? AND counter_key = ?",
                       (n, n, periodo, clave))
        except Exception as e:
            print(f"[REDACTOR-URS] no se pudo devolver el cupo ({type(e).__name__})")


def respuesta_sin_cupo(clave):
    if clave == "error":
        return 503, {"ok": False, "reason": "contador_no_disponible", "error": "No se pudo contar el uso de tandas. Probá de nuevo en un momento."}
    return 429, {"ok": False, "reason": "tope_generaciones", "error": MSG_CUPO}


def fuentes_en_cache(S, db, pid) -> dict:
    """leer_fuentes con una memoria de unos segundos, solo para lo que se muestra (propuesta y cobertura). Lo que decide algo
    (crear, reanudar, verificar un texto, guardar) siempre lee de nuevo."""
    ahora = time.monotonic()
    with _cerrojo:
        hit = _CACHE_FUENTES.get(pid)
        if hit is not None and ahora - hit[0] < _CACHE_FUENTES_S:
            return hit[1]
    res = leer_fuentes(S, db, pid)
    with _cerrojo:
        if len(_CACHE_FUENTES) >= _CACHE_FUENTES_MAX:
            _CACHE_FUENTES.pop(min(_CACHE_FUENTES, key=lambda k: _CACHE_FUENTES[k][0]), None)
        _CACHE_FUENTES[pid] = (ahora, res)
    return res


def vincular(modulo_servidor) -> None:
    global _S
    _S = modulo_servidor


def leer_fuentes(S, db, pid) -> dict:
    """reunir() sobre los documentos del proyecto que lee el motor (HLRA y VP)."""
    return fu.reunir(db, pid, S._docs_for_engine(db, pid))


def trabajador(S) -> Trabajador:
    global _trabajador
    with _cerrojo:
        if _trabajador is None:
            _trabajador = Trabajador(
                S._get_db, S._release_db, lambda: S._ag_proveedor.crear_proveedor(S._get_api_key(), S.config._IS_PROD),
                lambda db, usuario, accion, pid, texto: S._auditar(db, usuario, accion, pid, None, texto, None),
                lambda db, pid: leer_fuentes(S, db, pid),
                lambda db, pid: bool(S._ag_proyecto.estado_consentimiento(db, pid)["vigente"]),
                tomar_lugar=lambda: S._lector_modelo_tomar(llec.max_simultaneas() or llec.MAX_SIMULTANEAS_DEFECTO),
                soltar_lugar=S._lector_modelo_soltar)
        return _trabajador


def habilitado(S) -> bool:
    """Interruptor REDACTOR_URS_HABILITADO (apagado por defecto en produccion) y tablas creadas."""
    return bool(config.redactor_urs_habilitado(S.config._IS_PROD) and alm.tabla_disponible())


def activo(S) -> bool:
    """Lo que ve la interfaz: agentes encendidos + interruptor + tablas."""
    return bool(S._agentes_encendidos() and habilitado(S))


def al_arrancar(db, S) -> None:
    """Recupera lo que quedo a medias por un reinicio: pasa a parcial (sin relanzarse solo) y deja un evento por cada uno."""
    if not alm.tabla_disponible():
        return
    try:
        for tid, pid in alm.recuperar_al_arrancar(db):
            S._auditar(db, "sistema", "redactor_urs_recuperado", pid, None,
                       f"Trabajo {tid} quedó a medias por un reinicio del servidor: pasó a parcial (o a cancelado si ya se había pedido).", None)
    except Exception as e:
        print(f"[REDACTOR-URS] No se pudieron recuperar los trabajos a medias: {type(e).__name__}")


def _mensaje_error(codigo):
    return None if not codigo else MENSAJES_ERROR.get(codigo, _MENSAJE_PROVEEDOR)


def resumen(t: dict) -> dict:
    """Estado y avance de un trabajo, sin texto de requisitos ni de las fuentes."""
    activo_ = t["estado"] in alm.ACTIVOS
    guardado = t["guardado_en"] is not None
    prog = [{"tanda": p.get("tanda"), "resultado": p.get("resultado"), "requisitos": p.get("requisitos", 0),
             "descartados": p.get("descartados") or {}, "costo_usd": p.get("costo_usd", 0.0), "error": p.get("error")}
            for p in t["progreso"]]
    return {"id": t["id"], "modo": t["modo"], "estado": t["estado"], "cancelando": bool(t["cancelar"]) and t["estado"] == "en_curso",
            "tandas_total": t["tandas_total"], "tandas_hechas": t["tandas_hechas"], "gastado_usd": t["gastado_usd"],
            "estimado_usd": t["estimado_usd"], "maximo_usd": t["techo_usd"], "base_rev": t["base_rev"],
            "error": None if not t["error_codigo"] else {"codigo": t["error_codigo"], "mensaje": _mensaje_error(t["error_codigo"])},
            "progreso": prog, "descartados": t["descartados"], "creado_por": t["creado_por"], "creado_en": t["creado_en"],
            "actualizado_en": t["actualizado_en"], "terminado_en": t["terminado_en"], "reanudado_por": t["reanudado_por"],
            "guardado": guardado, "guardado_rev": t["guardado_rev"],
            "puede": {"cancelar": activo_, "continuar": t["estado"] in alm.CONTINUABLES and not guardado,
                      "revisar": t["estado"] in ("listo", "parcial", "tope", "error", "cancelado") and not guardado,
                      "guardar": t["estado"] == "listo" and not guardado}}


def _numero(valor) -> bool:
    return not isinstance(valor, bool) and isinstance(valor, (int, float)) and valor == valor and valor >= 0


class RedactorUrsRutas:
    # ── comunes ────────────────────────────────────────────────────────────────────────────────────────────────
    def _rur_lectura(self, db, user, pid) -> bool:
        """Leer = ver_ficha. Falla cerrada: la primera negativa responde."""
        return self._exigir(db, user, "ver_ficha", pid)

    def _rur_escritura(self, db, user, pid) -> bool:
        """Todo lo que cambia o gasta = usar_ia + ver_proyecto + editar_ficha."""
        return (self._exigir(db, user, "usar_ia") and self._exigir(db, user, "ver_proyecto", pid)
                and self._exigir(db, user, "editar_ficha", pid))

    def _rur_apagado(self, cuerpo=False):
        if cuerpo:
            self._descartar_cuerpo()
        return self._send_json(503, {"ok": False, "reason": "redactor_urs_no_habilitado", "error": MSG_APAGADO})

    def _rur_error_interno(self, db, e, donde):
        _S._db_rollback_quiet(db)
        print(f"[REDACTOR-URS] Error {donde}: {type(e).__name__}")     # nunca el mensaje: podria traer texto de las fuentes
        return self._send_json(500, {"ok": False, "error": MSG_INTERNO})

    def _rur_auditar(self, db, user, pid, accion, detalle) -> bool:
        S = _S
        ip = self._get_client_ip()
        if not (S._auditar(db, user, accion, pid, None, detalle, ip) or S._auditar(db, user, accion, pid, None, detalle, ip)):
            print(f"[REDACTOR-URS] auditoria pendiente accion={accion} project_id={pid}")
            return True
        return False

    def _rur_trabajo(self, db, pid, tid):
        t = alm.obtener(db, pid, tid) if isinstance(tid, str) else None
        if t is None:
            self._send_json(404, MSG_NO_ENCONTRADO)
        return t

    def _rur_cuerpo(self, obligatorias, opcionales=(), vacio_ok=False):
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

    def _rur_puerta_gasto(self, db, user, pid):
        """Permiso, interruptor, agentes encendidos, limite por minuto y usuario. Devuelve el usuario o None (ya respondio)."""
        S = _S
        if not self._rur_escritura(db, user, pid):
            return None
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            self._descartar_cuerpo()
            self._send_json(401, {"ok": False, "error": "No autenticado"})
            return None
        if not habilitado(S):
            self._rur_apagado(True)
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

    def _rur_consentimiento(self, db, pid) -> bool:
        if not _S._ag_proyecto.estado_consentimiento(db, pid)["vigente"]:     # falla cerrada: sin version vigente no sale nada
            self._send_json(403, {"ok": False, "reason": "sin_consentimiento",
                                  "error": "Falta el consentimiento de este proyecto para enviar datos al proveedor de IA."})
            return False
        return True

    @staticmethod
    def _rur_saldo(db, pid):
        tope = llec.tope_usd()
        g = alm.gasto_proyecto_total(db, pid)
        return tope, (None if tope is None else max(0.0, round(tope - g["gastado_usd"] - g["reservado_usd"], 6)))

    @staticmethod
    def _rur_urs_base(S, db, pid, modo):
        """(base, codigo_de_error). base = {"rev", "existentes"} del URS actual (modo agregar) o None (modo nuevo)."""
        row, err = S._doc_resolve(db, pid, "URS", None)
        if err:
            return None, "urs_ambiguo"
        if modo == "nuevo":
            return None, ("urs_existente" if row is not None else None)
        if row is None:
            return None, "sin_urs_base"
        contenido = S._doc_content(row)
        return {"rev": int(row["rev"]), "existentes": doc.existentes_de(contenido)}, None

    def _rur_calcular(self, db, pid, modo):
        """Fuentes, plan, estimado y clave del trabajo. Devuelve un dict o None si ya respondio (con un codigo cerrado)."""
        S = _S
        modelo = config.modelo_de(mod.AGENTE)
        if modelo not in config.MODELOS:      # configuracion del servidor, no un dato de la persona: 503 con codigo cerrado
            self._send_json(503, {"ok": False, "reason": "modelo_mal_configurado", "error": MENSAJES_ERROR["modelo_mal_configurado"]})
            return None
        tope, saldo = self._rur_saldo(db, pid)
        if tope is None:
            self._send_json(503, {"ok": False, "reason": "tope_mal_configurado",
                                  "error": "El tope de gasto está mal configurado. Avisale a quien administra el servidor."})
            return None
        res = leer_fuentes(S, db, pid)
        if not res["ok"]:
            self._send_json(409, {"ok": False, "reason": "faltan_precondiciones", "faltantes": res["faltantes"], "avisos": res["avisos"],
                                  "error": "Faltan datos del proyecto para redactar el URS."})
            return None
        paquete = res["paquete"]
        base, error = self._rur_urs_base(S, db, pid, modo)
        if error:
            msg = {"urs_existente": "El proyecto ya tiene un URS: se le pueden agregar requisitos (modo agregar).",
                   "sin_urs_base": "El proyecto no tiene un URS al que agregar.",
                   "urs_ambiguo": "El proyecto tiene más de un URS: no se puede elegir cuál usar."}[error]
            self._send_json(409, {"ok": False, "reason": error, "error": msg})
            return None
        tandas = ta.particionar(paquete, base["existentes"] if base else None)
        try:
            ta.verificar_particion(tandas, paquete)
        except ValueError:
            print("[REDACTOR-URS] la particion en tandas no cumple un item, una tanda")
            self._send_json(500, {"ok": False, "reason": "particion_invalida", "error": MSG_INTERNO})
            return None
        est = mod.estimar(paquete, tandas, modelo, saldo)
        versiones = mod.versiones_vigentes()
        huella = fu.huella_paquete(paquete)
        base_rev = None if base is None else base["rev"]
        clave = llec.clave("redactor_urs", huella, versiones, modelo, f"{config.ESFUERZO_POR_AGENTE[mod.AGENTE]}/{modo}/{base_rev}")
        return {"paquete": paquete, "avisos": res["avisos"], "tandas": tandas, "est": est, "tope": tope, "saldo": saldo, "modelo": modelo,
                "versiones": versiones, "huella": huella, "base": base, "base_rev": base_rev, "clave": clave, "modo": modo}

    @staticmethod
    def _rur_modo(valor):
        return valor if isinstance(valor, str) and valor in alm.MODOS else None

    # ── lectura ────────────────────────────────────────────────────────────────────────────────────────────────
    def _rur_precondiciones(self, pid, user):
        """GET .../redactor-urs/precondiciones -- lo que falta (codigos cerrados), avisos, consentimiento y URS actual. No gasta."""
        S = _S
        db = S._get_db()
        if not self._rur_lectura(db, user, pid):
            return
        if not habilitado(S):
            return self._rur_apagado()
        try:
            res = leer_fuentes(S, db, pid)
            sin_decidir = sum(1 for d in fu.items_por_documento(db, pid) for i in d["items"] if i["decision"] == "sin_decidir")
            row, err = S._doc_resolve(db, pid, "URS", None)
            cons = S._ag_proyecto.estado_consentimiento(db, pid)
            return self._send_json(200, {
                "ok": True, "habilitado": True, "agentes_encendidos": bool(S._agentes_encendidos()), "listo": bool(res["ok"]),
                "faltantes": res["faltantes"], "avisos": res["avisos"], "sin_decidir": sin_decidir,
                "urs": {"existe": row is not None or bool(err), "rev": None if row is None else int(row["rev"]), "ambiguo": bool(err)},
                "consentimiento": {"vigente": bool(cons["vigente"]), "puede_darlo": S.autorizado(db, user, "editar_datos_proyecto", pid)},
                "puede_redactar": S.autorizado(db, user, "usar_ia") and S.autorizado(db, user, "editar_ficha", pid),
                "modelo": config.modelo_de(mod.AGENTE)})
        except Exception as e:
            return self._rur_error_interno(db, e, "al leer las precondiciones")

    def _rur_trabajos_get(self, pid, user):
        S = _S
        db = S._get_db()
        if not self._rur_lectura(db, user, pid):
            return
        if not habilitado(S):
            return self._rur_apagado()
        try:
            return self._send_json(200, {"ok": True, "trabajos": [resumen(t) for t in alm.listar(db, pid)]})
        except Exception as e:
            return self._rur_error_interno(db, e, "al listar los trabajos")

    def _rur_uno(self, pid, tid, user):
        S = _S
        db = S._get_db()
        if not self._rur_lectura(db, user, pid):
            return
        if not habilitado(S):
            return self._rur_apagado()
        try:
            t = self._rur_trabajo(db, pid, tid)
            if t is not None:
                self._send_json(200, {"ok": True, "trabajo": resumen(t), "pendientes": alm.pendientes_de_confirmar(db, tid)})
        except Exception as e:
            return self._rur_error_interno(db, e, "al leer el trabajo")

    @staticmethod
    def _rur_cobertura(paquete, filas) -> dict:
        """Funciones «usa» y pasos del mapa que ningun requisito (no descartado) cita."""
        citados = {o["ref"] for f in filas if f["estado"] != "descartado" for o in f["origenes"]}
        funciones = [{"ref": i["ref"], "nombre": i["nombre"]} for d in paquete["documentos"] for i in d["items"]
                     if i["decision"] == "usa" and i["tipo"] == "funciones" and i["ref"] not in citados]
        pasos = [{"id": p["id"], "proceso": p["proceso"]} for p in paquete["mapa"]["pasos"]
                 if not p.get("fuera_sistema") and p["id"] not in citados]
        return {"funciones_sin_requisito": funciones[:200], "pasos_sin_requisito": pasos[:200],
                "total_funciones": len(funciones), "total_pasos": len(pasos)}

    def _rur_propuesta(self, pid, tid, user):
        """GET .../trabajos/{id}/propuesta[?tanda=T01&desde=0&limite=100] -- filas agrupadas, conteos y cobertura. El filtro es por
        tanda (el nombre de un grupo es texto del manual y no viaja en la URL)."""
        S = _S
        db = S._get_db()
        if not self._rur_lectura(db, user, pid):
            return
        if not habilitado(S):
            return self._rur_apagado()
        try:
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
            t = self._rur_trabajo(db, pid, tid)
            if t is None:
                return
            p = alm.propuesta(db, pid, tid, tanda=tanda, desde=nums["desde"], limite=nums["limite"])
            cobertura, fuentes_ok = None, False
            res = fuentes_en_cache(S, db, pid)
            if res["ok"] and fu.huella_paquete(res["paquete"]) == t["huella_fuentes"]:
                fuentes_ok = True
                paquete = res["paquete"]
                cobertura = self._rur_cobertura(paquete, alm.filas_de(db, tid))
                for f in p["filas"]:
                    try:
                        f["fuente"] = doc.columna_fuente(f["origenes"], paquete, f["tema"])
                    except Exception:
                        f["fuente"] = ""
            return self._send_json(200, {"ok": True, "trabajo": resumen(t), "fuentes_vigentes": fuentes_ok, "cobertura": cobertura, **p})
        except Exception as e:
            return self._rur_error_interno(db, e, "al leer la propuesta")

    # ── estimar y crear ─────────────────────────────────────────────────────────────────────────────────────────
    def _rur_estimar(self, pid, user):
        """POST .../redactor-urs/estimar {modo} -- plan por tandas, estimado y maximo calculados por el servidor, saldo del
        proyecto y si ya hay un trabajo de esta misma entrada. No gasta."""
        S = _S
        db = S._get_db()
        usuario = self._rur_puerta_gasto(db, user, pid)
        if usuario is None:
            return
        data = self._rur_cuerpo(("modo",))
        if data is None:
            return
        modo = self._rur_modo(data["modo"])
        if modo is None:
            return self._send_json(400, {"ok": False, "campo": "modo", "error": "El modo no es válido."})
        try:
            c = self._rur_calcular(db, pid, modo)
            if c is None:
                return
            hay = {k: (None if (x := alm.buscar_por_clave(db, pid, c["clave"], e)) is None else x["id"]) for k, e in
                   (("en_marcha", alm.ACTIVOS), ("continuable", alm.CONTINUABLES), ("listo", ("listo",)))}
            otro = [t for t in alm.listar(db, pid, 5) if t["estado"] in alm.ACTIVOS]
            cons = S._ag_proyecto.estado_consentimiento(db, pid)
            est = c["est"]
            return self._send_json(200, {
                "ok": True, "modo": modo, "tandas": est["tandas"], "estimado_usd": est["estimado_usd"], "techo_teorico_usd": est["techo_usd"],
                "maximo_usd": est["maximo_usd"], "tope_usd": c["tope"], "saldo_usd": c["saldo"], "modelo": c["modelo"],
                "alcanza": c["saldo"] is not None and c["saldo"] >= est["estimado_usd"], "avisos": c["avisos"],
                "plan": [{"id": t["id"], "clase": t["clase"], "items": len(t["items"]), "pasos": len(t["pasos"]), "existentes": len(t["existentes"])}
                         for t in c["tandas"]],
                "urs": None if c["base"] is None else {"rev": c["base"]["rev"], "requisitos": len(c["base"]["existentes"])},
                "existente": hay, "hay_otro_en_marcha": bool(otro), "consentimiento": {"vigente": bool(cons["vigente"])}})
        except Exception as e:
            return self._rur_error_interno(db, e, "al estimar")

    def _rur_trabajos_post(self, pid, user):
        """POST .../redactor-urs/trabajos {modo, confirmo_maximo_usd} -- deja el trabajo en cola y responde enseguida (202). La
        persona confirma el maximo que mostro el servidor; si cambio, 409 estimado_cambio."""
        S = _S
        db = S._get_db()
        usuario = self._rur_puerta_gasto(db, user, pid)
        if usuario is None:
            return
        data = self._rur_cuerpo(("modo", "confirmo_maximo_usd"))
        if data is None:
            return
        modo, confirmo = self._rur_modo(data["modo"]), data["confirmo_maximo_usd"]
        if modo is None:
            return self._send_json(400, {"ok": False, "campo": "modo", "error": "El modo no es válido."})
        if not _numero(confirmo):
            return self._send_json(400, {"ok": False, "campo": "confirmo_maximo_usd", "error": "Falta confirmar el máximo."})
        try:
            if not self._rur_consentimiento(db, pid):
                return
            c = self._rur_calcular(db, pid, modo)
            if c is None:
                return
            listo = alm.buscar_por_clave(db, pid, c["clave"], ("listo",))
            if listo is not None and listo["guardado_en"] is None:
                return self._send_json(200, {"ok": True, "reutilizado": True, "trabajo": resumen(listo)})
            for estados, razon, msg in ((alm.ACTIVOS, "trabajo_en_curso", "Ya hay un trabajo de redacción en marcha para este proyecto."),
                                        (alm.CONTINUABLES, "hay_parcial", "Ya hay un trabajo a medias con estas mismas fuentes: se puede "
                                                                          "continuar sin volver a pagar lo redactado.")):
                otro = alm.buscar_por_clave(db, pid, c["clave"], estados)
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
                return self._send_json(*respuesta_sin_cupo(sin_cupo))
            try:
                tid = transaccion_proyecto(db, pid, lambda d: alm.crear(
                    d, pid, clave=c["clave"], huella_fuentes=c["huella"], modo=modo, base_rev=c["base_rev"], modelo=c["modelo"],
                    versiones=c["versiones"], plan=c["tandas"], estimado_usd=est["estimado_usd"], techo_usd=est["maximo_usd"],
                    usuario=usuario))
            except BaseException as e:
                devolver_cupo(S, db, usuario, n_tandas)
                if isinstance(e, llec.ErrorLectura):
                    return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
                if isinstance(e, alm.ErrorRedactor):
                    return self._send_json(e.estado, {"ok": False, "reason": e.razon, "error": e.mensaje, **e.extra})
                raise
            pend = self._rur_auditar(db, user, pid, "redactor_urs_inicio",
                                     f"Trabajo {tid} en cola: modo {modo}, {len(c['tandas'])} tandas, estimado USD {est['estimado_usd']}, "
                                     f"máximo USD {est['maximo_usd']}.")
            trabajador(S).despertar()
            resp = {"ok": True, "trabajo": resumen(alm.obtener(db, pid, tid))}
            if pend:
                resp["auditoria_pendiente"] = True
            return self._send_json(202, resp)
        except Exception as e:
            return self._rur_error_interno(db, e, "al crear el trabajo")

    # ── cancelar, reanudar ──────────────────────────────────────────────────────────────────────────────────────
    def _rur_limite_edicion(self, tabla=None, maximo=None) -> bool:
        """Limite por minuto de lo que no gasta pero escribe (decisiones, cancelar; el guardado trae el suyo). False si ya respondio 429."""
        if _S._rate_limit(_REV_ATTEMPTS if tabla is None else tabla, self._get_client_ip(),
                          _S.config.REDACTOR_URS_REVISIONES_POR_MIN if maximo is None else maximo):
            return True
        self._descartar_cuerpo()
        self._send_json(429, {"ok": False, "reason": "limite", "error": MSG_LIMITE})
        return False

    def _rur_cancelar(self, pid, tid, user):
        S = _S
        db = S._get_db()
        if not self._rur_escritura(db, user, pid):
            return
        if not habilitado(S):
            return self._rur_apagado(True)
        if not self._rur_limite_edicion():
            return
        self._descartar_cuerpo()
        try:
            t = self._rur_trabajo(db, pid, tid)
            if t is None:
                return
            r = alm.pedir_cancelacion(db, pid, tid)
            if r is None:
                return self._send_json(409, {"ok": False, "reason": "no_activo", "error": "Este trabajo ya no está en marcha.",
                                             "trabajo": resumen(alm.obtener(db, pid, tid))})
            self._rur_auditar(db, user, pid, "redactor_urs_cancelar", f"Trabajo {tid}: cancelación pedida ({r}).")
            return self._send_json(200, {"ok": True, "resultado": r, "trabajo": resumen(alm.obtener(db, pid, tid))})
        except Exception as e:
            return self._rur_error_interno(db, e, "al cancelar")

    def _rur_reanudar(self, pid, tid, user):
        """POST .../trabajos/{id}/reanudar {confirmo_maximo_usd?} -- continua desde la primera tanda sin redactar. Lo que falta se
        estima de nuevo: sin maximo (o con uno distinto) responde 409 con el estimado; con el maximo confirmado vuelve a la cola."""
        S = _S
        db = S._get_db()
        usuario = self._rur_puerta_gasto(db, user, pid)
        if usuario is None:
            return
        data = self._rur_cuerpo((), ("confirmo_maximo_usd",), vacio_ok=True)
        if data is None:
            return
        confirmo = data.get("confirmo_maximo_usd")
        if confirmo is not None and not _numero(confirmo):
            return self._send_json(400, {"ok": False, "campo": "confirmo_maximo_usd", "error": "Falta confirmar el máximo."})
        try:
            t = self._rur_trabajo(db, pid, tid)
            if t is None:
                return
            if not self._rur_consentimiento(db, pid):      # antes que cualquier otra puerta: sin consentimiento no se gasta
                return
            if t["estado"] not in alm.CONTINUABLES or t["guardado_en"] is not None:
                return self._send_json(409, {"ok": False, "reason": "no_continuable", "error": "Este trabajo no se puede continuar.",
                                             "trabajo": resumen(t)})
            if t["modo"] == "agregar":
                fila, err = S._doc_resolve(db, pid, "URS", None)
                if err or fila is None or int(fila["rev"]) != t["base_rev"]:
                    return self._send_json(409, {"ok": False, "reason": "urs_cambio", "error": MENSAJES_ERROR["urs_cambio"]})
            tope, saldo = self._rur_saldo(db, pid)
            if tope is None:
                return self._send_json(503, {"ok": False, "reason": "tope_mal_configurado", "error": MENSAJES_ERROR["tope_mal_configurado"]})
            res = leer_fuentes(S, db, pid)
            if not res["ok"] or fu.huella_paquete(res["paquete"]) != t["huella_fuentes"]:
                return self._send_json(409, {"ok": False, "reason": "fuentes_cambiaron", "error": MENSAJES_ERROR["fuentes_cambiaron"]})
            hechas = {p["tanda"] for p in t["progreso"] if p.get("resultado") == "redactado"}
            faltan = [x for x in t["plan"] if x["id"] not in hechas]
            est = mod.estimar(res["paquete"], faltan, t["modelo"], saldo)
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
                return self._send_json(*respuesta_sin_cupo(sin_cupo))
            try:
                cambio = transaccion_proyecto(db, pid, lambda d: alm.reencolar(d, pid, tid, usuario, round(t["gastado_usd"] + est["maximo_usd"], 4)))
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
            self._rur_auditar(db, user, pid, "redactor_urs_reanudar",
                              f"Trabajo {tid} reanudado: {len(faltan)} tandas por redactar, máximo USD {est['maximo_usd']}.")
            trabajador(S).despertar()
            return self._send_json(202, {"ok": True, "trabajo": resumen(alm.obtener(db, pid, tid))})
        except Exception as e:
            return self._rur_error_interno(db, e, "al reanudar")

    # ── revision ────────────────────────────────────────────────────────────────────────────────────────────────
    def _rur_revision(self, pid, tid, user):
        """POST .../trabajos/{id}/revision {ids[<=50], decision, texto?, tipo?, criticidad?} -- decisiones de la persona. Tipo y
        criticidad confirmados se exigen en el servidor; el texto editado pasa por la misma verificacion de forma y cifras."""
        S = _S
        db = S._get_db()
        if not self._rur_escritura(db, user, pid):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            self._descartar_cuerpo()
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not habilitado(S):
            return self._rur_apagado(True)
        if not self._rur_limite_edicion():
            return
        data = self._rur_cuerpo(("ids", "decision"), ("texto", "tipo", "criticidad"))
        if data is None:
            return
        ids = data["ids"]
        if (not isinstance(ids, list) or not 1 <= len(ids) <= MAX_IDS_REVISION
                or any(not isinstance(i, str) or alm.RE_ID.fullmatch(i) is None for i in ids) or len(set(ids)) != len(ids)):
            return self._send_json(400, {"ok": False, "campo": "ids", "error": "Los requisitos elegidos no son válidos."})
        if not isinstance(data["decision"], str) or data["decision"] not in alm.DECISIONES:
            return self._send_json(400, {"ok": False, "campo": "decision", "error": "La decisión no es válida."})
        datos = {k: data[k] for k in ("decision", "texto", "tipo", "criticidad") if k in data}
        try:
            with gu._cerrojo_de(pid):       # el mismo cerrojo del guardado: una decision no se cuela entre su lectura y su escritura
                t = self._rur_trabajo(db, pid, tid)
                if t is None:
                    return
                if t["guardado_en"] is not None:
                    return self._send_json(409, {"ok": False, "reason": "ya_guardado", "error": "El URS de este trabajo ya se guardó."})
                if t["estado"] in alm.ACTIVOS:
                    return self._send_json(409, {"ok": False, "reason": "en_marcha", "error": "El trabajo todavía está en marcha."})
                filas = {f["id"]: f for f in alm.filas_de(db, tid)}
                if any(i not in filas for i in ids):
                    return self._send_json(404, {"ok": False, "reason": "requisito_no_encontrado", "error": "Algún requisito no existe."})
                if datos["decision"] == "editar" and len(ids) == 1:
                    error = self._rur_verificar_texto(db, pid, t, filas[ids[0]], datos.get("texto"))
                    if error is not None:
                        return self._send_json(error[0], error[1])
                n = alm.decidir(db, pid, tid, ids, datos, usuario)
                self._rur_auditar(db, user, pid, "redactor_urs_revision", f"Trabajo {tid}: decisión {datos['decision']} sobre {n} requisito(s).")
                return self._send_json(200, {"ok": True, "tocadas": n, "pendientes": alm.pendientes_de_confirmar(db, tid),
                                             "trabajo": resumen(alm.obtener(db, pid, tid))})
        except alm.ErrorRedactor as e:
            cuerpo = ({"ok": False, "campo": e.extra.get("campo", e.razon), "reason": e.razon, "error": e.mensaje} if e.estado == 400
                      else {"ok": False, "reason": e.razon, "error": e.mensaje, **e.extra})
            return self._send_json(e.estado, cuerpo)
        except Exception as e:
            return self._rur_error_interno(db, e, "al decidir")

    def _rur_verificar_texto(self, db, pid, t, fila, texto):
        """(estado, cuerpo) si el texto editado no vale; None si vale. Contra las fuentes vigentes: sin ellas no se puede verificar."""
        res = leer_fuentes(_S, db, pid)
        if not res["ok"]:
            return 409, {"ok": False, "reason": "faltan_precondiciones", "faltantes": res["faltantes"],
                         "error": "Faltan datos del proyecto para verificar el texto."}
        tanda = next((x for x in t["plan"] if x["id"] == fila["tanda"]), None)
        try:
            motivo = mod.verificar_texto_editado(" ".join(texto.split()) if isinstance(texto, str) else texto,
                                                 {"origenes": fila["origenes"]}, tanda, res["paquete"])
        except (KeyError, StopIteration, TypeError):
            return 409, {"ok": False, "reason": "fuentes_cambiaron", "error": MENSAJES_ERROR["fuentes_cambiaron"]}
        if motivo is not None:
            return 400, {"ok": False, "campo": "texto", "reason": motivo,
                         "error": "El texto no cumple la forma pedida o trae cifras que no están en la fuente."}
        return None

    # ── guardar ─────────────────────────────────────────────────────────────────────────────────────────────────
    def _rur_guardar(self, pid, tid, user):
        """POST .../trabajos/{id}/guardar {confirmo_total} -- arma el URS, lo pasa por el motor y lo escribe como borrador. Permisos:
        los del redactor mas escribir_documentos. No necesita consentimiento (no sale nada al proveedor) pero si el interruptor."""
        S = _S
        db = S._get_db()
        if not (self._rur_escritura(db, user, pid) and self._exigir(db, user, "escribir_documentos", pid)):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            self._descartar_cuerpo()
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not habilitado(S):
            return self._rur_apagado(True)
        if not self._rur_limite_edicion(_GUARDADO_ATTEMPTS, _S.config.REDACTOR_URS_GUARDADOS_POR_MIN):
            return
        data = self._rur_cuerpo(("confirmo_total",))
        if data is None:
            return
        total = data["confirmo_total"]
        if isinstance(total, bool) or not isinstance(total, int) or not 0 <= total <= MAX_TOTAL_GUARDAR:
            return self._send_json(400, {"ok": False, "campo": "confirmo_total", "error": "Falta la cantidad de requisitos que viste."})
        ip = self._get_client_ip()
        try:
            if self._rur_trabajo(db, pid, tid) is None:
                return

            def leer_urs(d, p):
                fila, err = S._doc_resolve(d, p, "URS", None)
                if err:
                    return {"ambiguo": True}
                if fila is None:
                    return None
                contenido = S._doc_content(fila)
                return {"rev": int(fila["rev"]), "contenido": contenido} if isinstance(contenido, dict) else {"ambiguo": True}

            def datos_proyecto(d, p):
                f = d.execute("SELECT system_name, cliente FROM projects WHERE id = ?", (p,)).fetchone()
                return {"system_name": f["system_name"], "cliente": f["cliente"]} if f else {}

            r = gu.guardar(
                db, pid, tid, usuario, ip, confirmo_total=total, leer_documentos=S._docs_for_engine,
                leer_fuentes=lambda d, p: leer_fuentes(S, d, p), leer_urs=leer_urs, datos_proyecto=datos_proyecto,
                calcular_pack=lambda p, docs, para: S._llamar_motor("POST", "/coherence-pack",
                                                                    {"projectId": p, "documents": docs, "generatingFor": para}),
                analizar=S._call_analytics_analyze, diferencias=S._diff_new_issues,
                escribir=lambda d, p, tipo, payload, expected_rev=None: S._doc_write(
                    d, p, tipo, payload, code=None, expected_rev=expected_rev, username=usuario, ip=ip, source="api",
                    requested_status="draft"),
                auditar=lambda d, u, accion, p, texto: self._rur_auditar(d, user, p, accion, texto))
            if not r["ok"]:
                cuerpo = {k: v for k, v in r.items() if k != "status"}
                cuerpo["error"] = MENSAJES_GUARDAR.get(r["reason"], MENSAJES_GUARDAR["error_escritura"])
                return self._send_json(r["status"], cuerpo)
            return self._send_json(200, {**r, "trabajo": resumen(alm.obtener(db, pid, tid))})
        except Exception as e:
            return self._rur_error_interno(db, e, "al guardar")
