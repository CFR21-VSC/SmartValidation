"""Rutas de Mapi (mapeador de procesos) para SyncHandler, como mezcla de metodos.

server.py solo engancha: `SyncHandler(..., MapeadorRutas)`, `vincular(sys.modules[__name__])`, la expresion regular y el
despacho `_api_mapeador`. La logica vive aca. Las funciones del servidor (permisos, auditoria, topes) se buscan en el modulo
vinculado en cada llamada, nunca por copia.

Permisos: leer = ver_ficha; todo lo que cambia o gasta = usar_ia + ver_proyecto + editar_ficha (como el lector). Nunca se
registra ni audita texto libre (respuesta de la persona, salida del modelo): solo ids, codigos y conteos.
"""
import json
import os
import re

from . import config, mapeador_almacen as alm, mapeador_contrato as mct, mapeador_conversacion as conv
from . import mapeador_modelo as mm, mapeador_procesos as mp, redactor_base_bloqueo as bq
from . import mapeador_asignaciones as asig, mapeador_citas as citas, mapeador_tramo as mt
from . import bitacora, proveedor as prov_mod
from .lector_levantar_trabajo import costo_con_reserva
from .lector_lecturas import ErrorLectura, max_simultaneas, tope_usd

_S = None
ETIQUETA_ERROR = "Error interno del mapeador de procesos."
ACCIONES_GET = ("estado", "revisiones", "contrato", "contrato.csv", "tabla.csv")
ACCIONES_POST = ("turno", "editar", "confirmar", "cerrar", "reabrir", "deshacer", "deshacer_cambio", "aceptar_sugerencia",
                 "descartar_sugerencia", "restaurar", "tramo_vista_previa", "tramo_quitar", "deshacer_tramo")
ACCIONES_TRAMO = ("tramo_vista_previa", "tramo_quitar", "deshacer_tramo")      # solo bajo procesos/PRn y con la edicion avanzada
MSG_TRAMO = {
    "paso_inexistente": "Alguno de los pasos del tramo ya no existe en el mapa.",
    "sin_camino": "No hay un camino entre esos dos pasos: elegí otros.",
    "tramo_vacio": "El tramo no tiene ningún paso para quitar.",
    "tramo_demasiado_grande": f"El tramo tiene más de {mt.MAX_TRAMO} pasos: quitalo en partes.",
    "enganche_faltante": "Falta elegir a dónde sigue cada paso que entraba al tramo.",
    "enganche_invalido": "Alguna de las elecciones no corresponde a este tramo.",
    "inicio_requerido": "El tramo incluye el inicio del proceso: elegí con qué paso empieza ahora.",
    "fin_requerido": "El tramo incluye el último final del proceso: elegí un paso que sea el nuevo final (o agregá uno antes).",
    "mapa_incoherente": "Quitar el tramo dejaría el mapa inconsistente.",
}
MAX_OPS_EDICION = 20
# Fuente de las «funciones conocidas» de Reedi: [{id, nombre, pagina}]. Hoy no hay tabla de levantamientos; otra linea
# puede reemplazar esta funcion sin tocar el resto. Debe devolver una lista (vacia si no hay datos).
EDICIONES_POR_MIN = 600     # limite propio y holgado de las rutas sin modelo (el cupo de IA por minuto es solo de `turno`)
_EDIT_ATTEMPTS: dict = {}
_MSG_NO_HABILITADO = "El mapeador de procesos no está habilitado en este servidor."


def _funciones_simuladas(db, proj_id) -> list:
    """Solo fuera de produccion y con MAPEADOR_FUNCIONES_SIMULADAS (ruta a un JSON con una lista de {id, nombre, pagina}):
    permite probar el vinculo con las funciones de Reedi sin la tabla real."""
    if _S is not None and _S.config._IS_PROD:
        return []
    ruta = os.environ.get("MAPEADOR_FUNCIONES_SIMULADAS", "").strip()
    if not ruta:
        return []
    try:
        with open(ruta, encoding="utf-8") as f:
            lista = json.load(f)
    except (OSError, ValueError):
        return []
    if isinstance(lista, dict) and lista.get("falla"):
        raise RuntimeError("fuente de funciones simulada caida")        # prueba de «no se pudieron leer las funciones»
    return lista if isinstance(lista, list) else []


def _funciones_del_proyecto(db, proj_id) -> list:
    """Funciones que una persona marco «se usa» en el levantamiento del manual (Reedi). Las simuladas, solo fuera de
    produccion, tienen prioridad para las pruebas."""
    sim = _funciones_simuladas(db, proj_id)
    if sim:
        return sim
    from . import lector_levantamientos     # import tardio: modulo de otro agente
    return lector_levantamientos.funciones_en_uso(db, proj_id)


FUNCIONES_PROVIDER = _funciones_del_proyecto


def vincular(modulo_servidor) -> None:
    global _S
    _S = modulo_servidor


def _rotulo(proceso) -> str:
    """Encabezado del detalle de auditoria: el codigo del proceso solo si no es PR1 (los textos de PR1 no cambian)."""
    return "Mapa de proceso" if proceso == mp.PRIMERO else f"Mapa de proceso {proceso}"


def _funciones(db, proj_id) -> list:
    try:
        lista = FUNCIONES_PROVIDER(db, proj_id)
    except Exception:
        return []
    out = []
    for f in lista if isinstance(lista, list) else []:
        if isinstance(f, dict) and isinstance(f.get("id"), str) and mm._RE_FUNCION.fullmatch(f["id"]):
            out.append({"id": f["id"], "nombre": mm.limpiar(f.get("nombre"), 120), "pagina": f["pagina"] if isinstance(f.get("pagina"), int) else None})
    return out


def _funciones_o_none(db, proj_id):
    """Como `_funciones`, pero una falla de la fuente da None (no se pudo leer) en vez de «no hay funciones»: los avisos de
    cobertura no se inventan cuando Reedi no responde."""
    try:
        lista = FUNCIONES_PROVIDER(db, proj_id)
    except Exception:
        return None
    return _funciones(db, proj_id) if isinstance(lista, list) else None


def _funciones_de(db, proj_id, proceso, para) -> list:
    """Funciones con las que se trabaja en un proceso. `turno` (conversa con el modelo): con DOS O MAS procesos activos, solo las
    asignadas a ese proceso (el modelo no puede ofrecer ni vincular otras); con uno solo, todas las en uso, como siempre.
    `edicion` (a mano, aceptar una sugerencia): todas; vincular una la asigna al guardar."""
    todas = _funciones(db, proj_id)
    if para != "turno" or not todas:
        return todas
    try:
        if sum(1 for p in mp.leer_lista(db, proj_id)["procesos"] if p["estado"] == "activo") < 2:
            return todas
        asignadas = set(asig.activas_de(db, proj_id, proceso)) if asig.tabla_disponible() else set()
    except Exception as e:
        _S._db_rollback_quiet(db)
        print(f"[MAPEADOR] No se pudieron leer las funciones del proceso: {type(e).__name__}")
        return []              # ante la duda, el modelo no ve ninguna (nunca todas por error)
    return [f for f in todas if f["id"] in asignadas]


def _hojas(obj, salida, nivel=0):
    if len(salida) >= 200 or nivel > 8:
        return
    if isinstance(obj, dict):
        v = obj.get("valor")
        if isinstance(v, str) and v.strip():
            salida.append(v.strip()[:200])
        for k in obj:
            if k != "valor":
                _hojas(obj[k], salida, nivel + 1)
    elif isinstance(obj, list):
        for x in obj[:100]:
            _hojas(x, salida, nivel + 1)


def _ficha_texto(db, proj_id) -> str:
    try:
        actual = _S._fi_almacen.leer_actual(db, proj_id)
        hojas = []
        _hojas(actual["datos"] if actual else None, hojas)
        return "\n".join(hojas)[:conv.FICHA_MAX]
    except Exception:
        return ""


def _limites_turnos(S) -> dict:
    c = S.config
    return {"usuario_dia": c.MAPEADOR_TURNOS_DIA_USUARIO, "sistema_dia": c.MAPEADOR_TURNOS_DIA, "sistema_mes": c.MAPEADOR_TURNOS_MES}


def _usados(db, clave, periodo) -> int:
    try:
        f = db.execute("SELECT n FROM usage_counters WHERE period = ? AND counter_key = ?", (periodo, clave)).fetchone()
    except Exception:
        return 0
    return int(f["n"]) if f else 0


def _mensaje_tope_turnos(db, usuario, dia, mes, lim, clave):
    """(motivo, mensaje) del tope de turnos alcanzado: dice cual y cuando se renueva, sin datos de otros usuarios."""
    if clave == "error":
        return "contador_no_disponible", "No se pudo contar el uso de turnos. Probá de nuevo en un momento."
    if clave == f"mapa:user:{usuario}":
        return "tope_turnos_usuario", (f"Llegaste a tu tope de {lim['usuario_dia']} turnos de Mapi por hoy. "
                                       "Se renueva mañana a las 00:00 (hora UTC); mientras tanto podés editar el mapa a mano.")
    if _usados(db, "mapa", dia) >= lim["sistema_dia"]:
        return "tope_turnos_sistema_dia", (f"El sistema llegó al tope de {lim['sistema_dia']} turnos de Mapi por hoy. "
                                           "Se renueva mañana a las 00:00 (hora UTC). Avisale al administrador si lo necesitás antes.")
    return "tope_turnos_sistema_mes", (f"El sistema llegó al tope de {lim['sistema_mes']} turnos de Mapi de este mes. "
                                       "Se renueva el primer día del mes próximo. Avisale al administrador si lo necesitás antes.")


class MapeadorRutas:
    # ── despacho ───────────────────────────────────────────────────────────────────────────────────────────────
    def _api_mapeador(self, proj_id, accion, user, metodo, proceso=None):
        """`proceso` None = ruta vieja (alias del proceso unico); un codigo PRn = ruta del proceso."""
        accion = accion or "estado"
        if metodo == "GET" and accion in ACCIONES_GET:
            return self._mp_leer(proj_id, accion, user, proceso)
        if metodo == "POST" and accion in ACCIONES_POST:
            return self._mp_escribir(proj_id, accion, user, proceso)
        self._send_json(404, {"ok": False, "error": "Ruta no encontrada"})

    def _api_mapeador_procesos(self, proj_id, resto, user, metodo):
        """/mapeador/procesos: la lista (GET) y su edicion (POST editar); `PRn/<accion>` actua sobre ese proceso (las mismas acciones
        de siempre). Cualquier otra forma, 404. El codigo se valida con una lista cerrada antes de tocar la base."""
        partes = resto.split("/") if resto else []
        if not partes and metodo == "GET":
            return self._mp_lista(proj_id, user)
        if partes == ["editar"] and metodo == "POST":
            return self._mp_procesos_editar(proj_id, user)
        if partes in (["contrato"], ["contrato.csv"]) and metodo == "GET":
            return self._mp_contrato_proyecto(proj_id, user, partes[0].endswith(".csv"))
        if len(partes) == 2 and partes[1] and mp.RE_CODIGO.fullmatch(partes[0]) and partes[1] not in ACCIONES_TRAMO:
            return self._api_mapeador(proj_id, partes[1], user, metodo, proceso=partes[0])
        if metodo == "POST" and mp.RE_CODIGO.fullmatch(partes[0] if partes else ""):
            if len(partes) == 3 and partes[1] == "tramo" and partes[2] in ("vista_previa", "quitar"):
                return self._api_mapeador(proj_id, "tramo_" + partes[2], user, metodo, proceso=partes[0])
            if len(partes) == 2 and partes[1] == "deshacer_tramo":
                return self._api_mapeador(proj_id, "deshacer_tramo", user, metodo, proceso=partes[0])
        self._send_json(404, {"ok": False, "error": "Ruta no encontrada"})

    @staticmethod
    def _mp_vista(db, proj_id) -> dict:
        return mp.vista_lista(db, proj_id, max_activos=config.mapeador_procesos_max(), funciones=_funciones_o_none(db, proj_id))

    def _mp_lista(self, proj_id, user):
        """GET procesos: la lista con el estado de cada mapa, calculado por codigo. Permiso ver_ficha."""
        S = _S
        db = S._get_db()
        if not self._exigir(db, user, "ver_ficha", proj_id):
            return
        if not self._mp_activo():
            return self._mp_no_habilitado()
        if not self._mp_procesos_activo():
            return self._mp_procesos_no_habilitados()
        try:
            resp = {"ok": True, **self._mp_vista(db, proj_id), "motor": self._mp_motor(db, proj_id),
                    "bloqueo": bq.del_proyecto(S, db, proj_id),
                    "puede_editar": S.autorizado(db, user, "editar_ficha", proj_id) and S.autorizado(db, user, "usar_ia")}
        except Exception as e:
            S._db_rollback_quiet(db)
            print(f"[MAPEADOR] Error al leer los procesos: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": ETIQUETA_ERROR})
        return self._send_json(200, resp)

    def _mp_contrato_proyecto(self, proj_id, user, como_csv):
        """GET procesos/contrato[.csv]: el contrato del proyecto (`mapa-proceso/2`) con el `/1` de cada proceso activo. Solo lee
        (ver_ficha). El nombre del archivo no lleva nombres de procesos."""
        S = _S
        db = S._get_db()
        if not self._exigir(db, user, "ver_ficha", proj_id):
            return
        if not self._mp_activo():
            return self._mp_no_habilitado()
        if not self._mp_procesos_activo():
            return self._mp_procesos_no_habilitados()
        try:
            ilegibles = []
            actuales = alm.leer_actuales(db, proj_id, ilegibles)
            filas = db.execute("SELECT codigo, nombre FROM mapeador_areas WHERE project_id = ? AND estado = 'activa'", (proj_id,)).fetchall()
            c = mct.para_proyecto([x for x in mp.leer_lista(db, proj_id)["procesos"] if x["codigo"] not in ilegibles], {k: {"rev": v["rev"], "mapa": v["mapa"]} for k, v in actuales.items()},
                                  asig.listar(db, proj_id) if asig.tabla_disponible() else [], _funciones_o_none(db, proj_id),
                                  areas={f["codigo"]: {"nombre": f["nombre"]} for f in filas}, ilegibles=ilegibles)
        except Exception as e:
            S._db_rollback_quiet(db)
            print(f"[MAPEADOR] Error al armar el contrato del proyecto: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": ETIQUETA_ERROR})
        if como_csv:
            return self._mp_csv(mct.csv_proyecto(c), "mapa-proyecto-contrato.csv")
        return self._send_json(200, {"ok": True, "contrato": c})

    def _mp_procesos_editar(self, proj_id, user):
        """POST procesos/editar {version, operaciones}: altas, renombres, archivado, orden, areas. Sin modelo. Todo o nada, con
        version de la lista (409 conflicto_lista si cambio). Permiso: usar_ia + ver_proyecto + editar_ficha."""
        S = _S
        db = S._get_db()
        if not self._mp_exigir_escritura(db, user, proj_id):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not self._mp_activo():
            self._descartar_cuerpo()
            return self._mp_no_habilitado()
        if not self._mp_procesos_activo():
            self._descartar_cuerpo()
            return self._mp_procesos_no_habilitados()
        cierre = bq.del_proyecto(S, db, proj_id, fresh=True)
        if cierre is not None:
            self._descartar_cuerpo()
            return self._send_json(bq.ESTADO_HTTP[cierre], {"ok": False, "reason": cierre, "error": bq.mensaje(cierre)})
        ip = self._get_client_ip()
        if not S._rate_limit(_EDIT_ATTEMPTS, ip, EDICIONES_POR_MIN):
            self._descartar_cuerpo()
            return self._send_json(429, {"ok": False, "reason": "limite",
                                         "error": "Demasiadas solicitudes. Esperá un momento antes de volver a intentar."})
        data = self._leer_cuerpo_agentes()
        if data is None:
            return
        version, ops = (data.get("version"), data.get("operaciones")) if isinstance(data, dict) else (None, None)
        if (not isinstance(data, dict) or set(data) != {"version", "operaciones"} or isinstance(version, bool) or not isinstance(version, int)
                or not 0 <= version <= 10**9 or not isinstance(ops, list) or not 1 <= len(ops) <= mp.OPERACIONES_MAX):
            return self._send_json(400, {"ok": False, "error": "El cuerpo no tiene el formato esperado."})
        try:
            funciones = _funciones(db, proj_id)
            res = self._lector_transaccion_proyecto(
                db, proj_id, lambda d: mp.aplicar(d, proj_id, version, ops, usuario=usuario, max_activos=config.mapeador_procesos_max(),
                                                  funciones=funciones))
        except mp.ErrorProcesos as e:
            extra = {}
            if e.razon == "conflicto_lista":
                try:
                    extra = self._mp_vista(db, proj_id)         # la lista vigente, para que la pantalla se actualice
                except Exception:
                    S._db_rollback_quiet(db)
            return self._send_json(e.estado, {"ok": False, "reason": e.razon, "error": mp.MENSAJES.get(e.razon, "No se pudo completar la operación."), **extra})
        except ErrorLectura as e:
            if e.razon == "sin_acceso":
                return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
            return self._send_json(409, {"ok": False, "reason": e.razon, "error": e.mensaje})
        except Exception as e:
            S._db_rollback_quiet(db)
            print(f"[MAPEADOR] Error al editar los procesos: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": ETIQUETA_ERROR})
        # Auditoria: solo acciones y codigos (PRn / ARn), nunca nombres.
        cambios = "; ".join(f"{a['op']} {a['codigo']}" if a["codigo"] else a["op"] for a in res["aplicadas"])
        pend = self._mp_auditar(db, user, proj_id, "mapeador_procesos", f"Procesos del mapa v{res['version']}: {cambios}", ip)
        try:
            resp = {"ok": True, "aplicadas": res["aplicadas"], **self._mp_vista(db, proj_id)}
        except Exception as e:
            S._db_rollback_quiet(db)
            print(f"[MAPEADOR] Error al leer los procesos: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": ETIQUETA_ERROR})
        if pend:
            resp["auditoria_pendiente"] = True
        return self._send_json(200, resp)

    @staticmethod
    def _mp_procesos_activo() -> bool:
        """Interruptor de los procesos (MAPEADOR_PROCESOS_HABILITADO) aparte del de Mapi: las rutas por codigo lo exigen, las viejas no."""
        return bool(config.mapeador_procesos_habilitado(_S.config._IS_PROD))

    def _mp_procesos_no_habilitados(self):
        return self._send_json(503, {"ok": False, "reason": "procesos_no_habilitados", "error": "Los procesos del proyecto no están habilitados."})

    @staticmethod
    def _mp_activo() -> bool:
        """Interruptores: agentes encendidos, MAPEADOR_HABILITADO y tablas creadas."""
        S = _S
        return bool(S._agentes_encendidos() and config.mapeador_habilitado(S.config._IS_PROD) and alm.tabla_disponible())

    def _mp_no_habilitado(self):
        return self._send_json(503, {"ok": False, "reason": "mapeador_no_habilitado", "error": _MSG_NO_HABILITADO})

    # ── lectura ────────────────────────────────────────────────────────────────────────────────────────────────
    def _mp_error_proceso(self, e):
        """ErrorProcesos -> respuesta con codigo cerrado y texto fijo (nunca texto de la persona)."""
        return self._send_json(e.estado, {"ok": False, "reason": e.razon, "error": mp.MENSAJES.get(e.razon, "No se pudo completar la operación.")})

    def _mp_resolver(self, db, proj_id, proceso, escribir, usuario=None):
        """Codigo del proceso sobre el que actua el pedido, o None si ya respondio (404 / 409). Sin codigo (ruta vieja): el unico
        proceso activo, o PR1 si el proyecto todavia no tiene lista; con dos o mas, 409 proceso_requerido. Para escribir el
        proceso tiene que estar activo, y el PR1 de un proyecto sin fila se persiste."""
        try:
            lista = mp.leer_lista(db, proj_id)
            filas = {p["codigo"]: p for p in lista["procesos"]}
            if proceso is None:
                codigo = mp.resolver_alias(db, proj_id)
                if escribir and (not filas or filas[codigo]["virtual"]):
                    mp.asegurar_primero(db, proj_id, usuario or "sistema")
            else:
                codigo = proceso
                if mp.RE_CODIGO.fullmatch(codigo) is None or codigo not in filas:
                    raise mp.ErrorProcesos("proceso_inexistente", 404)
                if escribir:
                    if filas[codigo]["virtual"]:
                        mp.asegurar_primero(db, proj_id, usuario or "sistema")
                    mp.exigir_activo(db, proj_id, codigo)
            return codigo
        except mp.ErrorProcesos as e:
            self._mp_error_proceso(e)
            return None

    def _mp_cargar(self, db, proj_id, proceso=mp.PRIMERO):
        """(rev, mapa) vigente o (0, mapa vacio). ValueError si lo guardado no se puede leer."""
        a = alm.leer_actual(db, proj_id, proceso=proceso)
        return (0, mm.mapa_vacio()) if a is None else (a["rev"], a["mapa"])

    @staticmethod
    def _mp_avanzada() -> bool:
        """Interruptor de la edicion avanzada (editar en cerrado, mover pasos, tramos)."""
        return bool(config.mapeador_edicion_avanzada_habilitada(_S.config._IS_PROD))

    def _mp_motor(self, db, proj_id) -> dict:
        S = _S
        encendido = bool(S._agentes_encendidos())
        habilitado = bool(config.mapeador_habilitado(S.config._IS_PROD)) and alm.tabla_disponible()
        modelo = config.modelo_de(conv.AGENTE)
        tope = tope_usd()
        g = alm.gasto(db, proj_id) if alm.tabla_disponible() else {"gastado_usd": 0.0, "reservado_usd": 0.0}
        saldo = None if tope is None else max(0.0, round(tope - g["gastado_usd"] - g["reservado_usd"], 6))
        if not encendido:
            motivo = "apagado"
        elif not habilitado:
            motivo = "mapeador_no_habilitado"
        elif tope is None:
            motivo = "tope_mal_configurado"
        elif not S._ag_proveedor.disponible(S._get_api_key(), S.config._IS_PROD):
            motivo = "sin_clave"
        else:
            motivo = None
        return {"encendido": encendido, "habilitado": habilitado, "edicion_avanzada": self._mp_avanzada(), "modelo": modelo, "tope_usd": tope,
                "gastado_usd": g["gastado_usd"], "reservado_usd": g["reservado_usd"], "saldo_usd": saldo, "motivo_no": motivo,
                "nombre_agente": conv.NOMBRE_AGENTE}

    def _mp_leer(self, proj_id, accion, user, proceso=None):
        S = _S
        db = S._get_db()
        if not self._exigir(db, user, "ver_ficha", proj_id):
            return
        if not self._mp_activo():
            return self._mp_no_habilitado()
        if proceso is not None and not self._mp_procesos_activo():
            return self._mp_procesos_no_habilitados()
        try:
            codigo = self._mp_resolver(db, proj_id, proceso, False)
            if codigo is None:
                return
            sufijo = "" if codigo == mp.PRIMERO else f"-{codigo}"       # el nombre del archivo de PR1 no cambia
            if accion == "revisiones":
                return self._send_json(200, {"ok": True, "revisiones": alm.listar(db, proj_id, proceso=codigo)})
            rev, mapa = self._mp_cargar(db, proj_id, codigo)
            fuente = _funciones_o_none(db, proj_id)
            funciones = fuente or []
            de_turno = _funciones_de(db, proj_id, codigo, "turno")
            propias = set(asig.activas_de(db, proj_id, codigo)) if asig.tabla_disponible() else set()
            if accion == "contrato":
                return self._send_json(200, {"ok": True, "contrato": mct.para_agentes(mapa, rev, funciones or None)})
            if accion == "contrato.csv":
                return self._mp_csv(mct.csv_contrato(mct.para_agentes(mapa, rev, funciones or None)), f"mapa-proceso-contrato{sufijo}-r{rev}.csv")
            if accion == "tabla.csv":
                return self._mp_csv(mct.csv_cinco_columnas(mapa), f"mapa-proceso{sufijo}-r{rev}.csv")
            motor = self._mp_motor(db, proj_id)
            largo = len(conv.mensaje_usuario(mapa, mm.huecos(mapa), "x" * 400, mapa["turnos"] + 1, de_turno, "")) + 800
            costos = alm.costos(motor["modelo"], largo)
            ultimo = alm.leer_actual(db, proj_id, proceso=codigo) if rev else None
            bloqueo = bq.del_proyecto(S, db, proj_id)         # solo un codigo: la pantalla deshabilita las acciones y dice el motivo
            resp = {"ok": True, "rev": rev, "mapa": mapa, "huecos": mm.huecos(mapa), "motor": motor, "bloqueo": bloqueo,
                    "puede_editar": S.autorizado(db, user, "editar_ficha", proj_id) and S.autorizado(db, user, "usar_ia"),
                    "turno_en_curso": alm.en_curso(db, proj_id), "turno_en_curso_proceso": alm.en_curso(db, proj_id, proceso=codigo),
                    "proceso": self._mp_ficha_proceso(db, proj_id, codigo), "funciones_conocidas": len(funciones), "funciones_asignadas": len(propias), "funciones_sin_lectura": fuente is None,
                    "funciones_para_turno": len(de_turno),
                    "consentimiento": {"vigente": bool(S._ag_proyecto.estado_consentimiento(db, proj_id)["vigente"]),
                                       "puede_darlo": S.autorizado(db, user, "editar_datos_proyecto", proj_id)},
                    "puede_deshacer": bool(ultimo and ultimo["tipo"] == "turno"),
                    "ultima_revision_tipo": ultimo["tipo"] if ultimo else None,       # la pantalla ofrece deshacer un tramo al recargar
                    "turnos_uso": {"hoy": _usados(db, f"mapa:user:{user.get('u')}", S._budget_periods()[0]),
                                   "limite_dia": _limites_turnos(S)["usuario_dia"]},
                    "estimado_usd": costos["estimado_usd"], "techo_usd": costos["techo_usd"],
                    "limites": {"turnos": mm.MAX_TURNOS, "sugerencias": mm.MAX_SUGERENCIAS, "respuesta": mm.RESPUESTA_MAX, "pasos": mm.MAX_PASOS}}
        except ValueError:
            return self._send_json(500, {"ok": False, "reason": "mapa_ilegible",
                                         "error": "El mapa guardado no se pudo leer. Avisale a quien administra el servidor."})
        except Exception as e:
            S._db_rollback_quiet(db)
            print(f"[MAPEADOR] Error al leer: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": ETIQUETA_ERROR})
        return self._send_json(200, resp)

    @staticmethod
    def _mp_ficha_proceso(db, proj_id, codigo) -> dict:
        """{codigo, nombre, nombre_provisorio, estado} del proceso (PR1 sin fila: el provisorio de siempre)."""
        for p in mp.leer_lista(db, proj_id)["procesos"]:
            if p["codigo"] == codigo:
                return {"codigo": codigo, "nombre": p["nombre"], "nombre_provisorio": p["nombre_provisorio"], "estado": p["estado"]}
        return {"codigo": codigo, "nombre": mp.NOMBRE_PROVISORIO, "nombre_provisorio": True, "estado": "activo"}

    def _mp_csv(self, texto, nombre):
        S = _S
        body = ("﻿" + texto).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{nombre}"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        S._send_cors_headers(self)
        S._add_sec_headers(self)
        self.end_headers()
        self.wfile.write(body)

    # ── escritura ──────────────────────────────────────────────────────────────────────────────────────────────
    def _mp_exigir_escritura(self, db, user, proj_id) -> bool:
        return (self._exigir(db, user, "usar_ia") and self._exigir(db, user, "ver_proyecto", proj_id)
                and self._exigir(db, user, "editar_ficha", proj_id))

    def _mp_cuerpo(self, claves):
        """Cuerpo JSON objeto con solo las claves permitidas; None si ya se respondio."""
        data = self._leer_cuerpo_agentes()
        if data is None:
            return None
        if not isinstance(data, dict) or set(data) - set(claves):
            self._send_json(400, {"ok": False, "error": "El cuerpo no tiene el formato esperado."})
            return None
        rev = data.get("rev")
        if isinstance(rev, bool) or not isinstance(rev, int) or rev < 0 or rev > 10**9:
            self._send_json(400, {"ok": False, "campo": "rev", "error": "Falta la revisión del mapa que estás viendo."})
            return None
        return data

    def _mp_escribir(self, proj_id, accion, user, proceso=None):
        S = _S
        db = S._get_db()
        if not self._mp_exigir_escritura(db, user, proj_id):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not self._mp_activo():
            self._descartar_cuerpo()
            return self._mp_no_habilitado()
        if proceso is not None and not self._mp_procesos_activo():
            self._descartar_cuerpo()
            return self._mp_procesos_no_habilitados()
        if accion in ACCIONES_TRAMO and (proceso is None or not self._mp_avanzada()):      # la ruta vieja y el interruptor apagado no las ofrecen
            self._descartar_cuerpo()
            return self._send_json(404, {"ok": False, "error": "Ruta no encontrada"})
        cierre = bq.del_proyecto(S, db, proj_id, fresh=True)     # proyecto cerrado (o sin saber): no se escribe ni se gasta; la lectura sigue abierta
        if cierre is not None:
            self._descartar_cuerpo()
            return self._send_json(bq.ESTADO_HTTP[cierre], {"ok": False, "reason": cierre, "error": bq.mensaje(cierre)})
        ip = self._get_client_ip()
        # Solo `turno` (llama al modelo) consume el cupo de IA por minuto; las demas rutas tienen su propio limite holgado.
        limite_ok = (S._rate_limit(S._AI_ATTEMPTS, ip, S._LECTOR_IA_POR_MIN) if accion == "turno"
                     else S._rate_limit(_EDIT_ATTEMPTS, ip, EDICIONES_POR_MIN))
        if not limite_ok:
            self._descartar_cuerpo()
            return self._send_json(429, {"ok": False, "reason": "limite",
                                         "error": "Demasiadas solicitudes. Esperá un momento antes de volver a intentar."})
        try:
            codigo = self._mp_resolver(db, proj_id, proceso, True, usuario)
        except Exception as e:
            S._db_rollback_quiet(db)
            print(f"[MAPEADOR] Error al resolver el proceso: {type(e).__name__}")
            self._descartar_cuerpo()
            return self._send_json(500, {"ok": False, "error": ETIQUETA_ERROR})
        if codigo is None:
            self._descartar_cuerpo()
            return
        claves = {"turno": ("rev", "turno_id", "texto", "opcion"), "editar": ("rev", "operaciones"),
                  "confirmar": ("rev", "paso", "accion"), "deshacer_cambio": ("rev", "cambio"),
                  "aceptar_sugerencia": ("rev", "sugerencia"), "descartar_sugerencia": ("rev", "sugerencia"),
                  "restaurar": ("rev", "desde"),
                  "tramo_vista_previa": ("rev", "desde", "hasta", "incluye_extremos", "enganches", "nuevo_inicio", "nuevo_fin"),
                  "tramo_quitar": ("rev", "desde", "hasta", "incluye_extremos", "enganches", "nuevo_inicio", "nuevo_fin")}.get(accion, ("rev",))
        data = self._mp_cuerpo(claves)
        if data is None:
            return
        try:
            if accion == "turno":
                return self._mp_turno(db, proj_id, user, usuario, ip, data, codigo)
            if accion in ACCIONES_TRAMO:
                return self._mp_tramo(db, proj_id, user, usuario, ip, accion, data, codigo)
            return self._mp_sin_modelo(db, proj_id, user, usuario, ip, accion, data, codigo)
        except Exception as e:
            S._db_rollback_quiet(db)
            print(f"[MAPEADOR] Error en {accion}: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": ETIQUETA_ERROR})

    def _mp_auditar(self, db, user, proj_id, accion, detalle, ip):
        S = _S
        if not (S._auditar(db, user, accion, proj_id, None, detalle, ip) or S._auditar(db, user, accion, proj_id, None, detalle, ip)):
            print(f"[MAPEADOR] auditoria pendiente accion={accion} project_id={proj_id}")
            return True
        return False

    def _mp_responder_guardado(self, db, proj_id, user, ip, rev, mapa, tipo, accion_audit, detalle, extra=None, proceso=mp.PRIMERO):
        """Respuesta comun tras guardar una revision. Tambien asigna al proceso las funciones que ahora enlazan sus pasos."""
        pend = self._mp_auditar(db, user, proj_id, accion_audit, f"{_rotulo(proceso)} r{rev}: {detalle}", ip)
        resp = {"ok": True, "rev": rev, "mapa": mapa, "huecos": mm.huecos(mapa), **(extra or {}),
                "funciones_asignadas_automaticamente": self._mp_sincronizar(db, proj_id, user, proceso, mapa)}
        if pend:
            resp["auditoria_pendiente"] = True
        return self._send_json(200, resp)

    def _mp_sincronizar(self, db, proj_id, user, proceso, mapa) -> list:
        """Asigna (origen paso) las funciones que enlazan los pasos del mapa recien guardado. Una falla no tumba la respuesta: la
        proxima escritura recorre todo el mapa y lo recupera."""
        if not asig.tabla_disponible():
            return []
        try:
            return asig.sincronizar_desde_mapa(db, proj_id, proceso, mapa, user.get("u") if isinstance(user, dict) else None)
        except Exception as e:
            _S._db_rollback_quiet(db)
            print(f"[MAPEADOR] No se pudieron asignar las funciones de los pasos: {type(e).__name__}")
            return []

    def _mp_sin_modelo(self, db, proj_id, user, usuario, ip, accion, data, proceso=mp.PRIMERO):
        """editar | confirmar | cerrar | reabrir | deshacer: sin modelo, una sola revision nueva condicionada a la vigente."""
        S = _S
        try:
            rev, mapa = self._mp_cargar(db, proj_id, proceso)
        except ValueError:
            return self._send_json(500, {"ok": False, "reason": "mapa_ilegible", "error": "El mapa guardado no se pudo leer."})
        if data["rev"] != rev:
            return self._send_json(409, {"ok": False, "reason": "conflicto_rev", "rev": rev,
                                         "error": "El mapa cambió desde que lo abriste. Se muestra la versión actual."})
        if alm.en_curso(db, proj_id, proceso=proceso):      # un turno de OTRO proceso no frena esta edicion
            return self._send_json(409, {"ok": False, "reason": "turno_en_curso",
                                         "error": "Mapi está procesando una respuesta. Esperá a que termine."})
        ahora = S.time.time()
        tipo, nuevo, detalle, extra = None, None, "", None
        avanzada = self._mp_avanzada()
        reabre = accion == "editar" and mapa["estado"] == "cerrado" and avanzada      # editar un mapa cerrado lo reabre en el mismo pedido
        if accion not in ("reabrir", "deshacer", "restaurar") and mapa["estado"] == "cerrado" and not reabre:
            return self._send_json(409, {"ok": False, "reason": "mapa_cerrado", "error": "El mapa está cerrado. Reabrilo para editarlo."})
        if accion == "editar":
            ops = data.get("operaciones")
            if not isinstance(ops, list) or not ops or len(ops) > MAX_OPS_EDICION:
                return self._send_json(400, {"ok": False, "campo": "operaciones", "error": "Las operaciones no tienen el formato esperado."})
            funciones = _funciones(db, proj_id)
            sin_permiso = 0
            if not avanzada:      # con el interruptor apagado «mover_paso» no existe: se descarta como cualquier operacion desconocida
                sin_permiso = sum(1 for o in ops if isinstance(o, dict) and o.get("op") == "mover_paso")
                ops = [o for o in ops if not (isinstance(o, dict) and o.get("op") == "mover_paso")]
            base = dict(mapa, estado="abierto") if reabre else mapa
            nuevo, res = mm.aplicar_operaciones(base, ops, autoridad="persona", funciones=funciones, rev_base=rev) if ops else (base, {"aplicadas": 0, "descartadas": {}})
            if sin_permiso:
                res["descartadas"]["operacion"] = res["descartadas"].get("operacion", 0) + sin_permiso
            if res["aplicadas"] == 0:
                return self._send_json(422, {"ok": False, "reason": "sin_cambios", "descartadas": res["descartadas"],
                                             "error": "No se pudo aplicar ningún cambio."})
            tipo, detalle, extra = "edicion", f"edición directa, {res['aplicadas']} cambios, {sum(res['descartadas'].values())} descartados", {
                "aplicadas": res["aplicadas"], "descartadas": res["descartadas"]}
        elif accion == "confirmar":
            pid, que = data.get("paso"), data.get("accion")
            if not isinstance(pid, str) or not mm._RE_ID.fullmatch(pid) or que not in ("campos", "paso", "reabrir"):
                return self._send_json(400, {"ok": False, "error": "El pedido de confirmación no tiene el formato esperado."})
            if mm.buscar(mapa, pid) is None:
                return self._send_json(404, {"ok": False, "reason": "paso_inexistente", "error": "El paso no existe."})
            try:
                nuevo = (mm.confirmar_campos(mapa, pid, usuario, ahora) if que == "campos"
                         else mm.confirmar_paso(mapa, pid, usuario, ahora) if que == "paso" else mm.reabrir_paso(mapa, pid))
            except ValueError as e:
                msg = {"propuestos_sin_confirmar": "Primero confirmá o corregí lo que propuso el agente en este paso.",
                       "campo_vacio": "Al paso le falta quién, dónde o dato. Completalo o marcalo como pendiente."}.get(str(e), "No se pudo confirmar.")
                return self._send_json(422, {"ok": False, "reason": str(e), "error": msg})
            tipo, detalle = "confirmacion", f"{que} {pid}"
        elif accion == "cerrar":
            bloq = [h for h in mm.huecos(mapa) if h["bloqueante"]]
            if bloq:
                return self._send_json(422, {"ok": False, "reason": "huecos_bloqueantes", "huecos": bloq,
                                             "error": "Todavía hay huecos que impiden cerrar el mapa."})
            nuevo = dict(mapa, estado="cerrado")
            tipo, detalle = "cierre", "cierre del mapa"
        elif accion == "reabrir":
            if mapa["estado"] != "cerrado":
                return self._send_json(409, {"ok": False, "reason": "no_cerrado", "error": "El mapa no está cerrado."})
            nuevo = dict(mapa, estado="abierto")
            tipo, detalle = "reapertura", "reapertura del mapa"
        elif accion in ("deshacer_cambio", "aceptar_sugerencia", "descartar_sugerencia"):
            ref = data.get("cambio" if accion == "deshacer_cambio" else "sugerencia")
            if not isinstance(ref, str) or not re.fullmatch(r"[CS][0-9]{1,6}", ref):
                return self._send_json(400, {"ok": False, "error": "El pedido no tiene el formato esperado."})
            try:
                if accion == "deshacer_cambio":
                    nuevo, tipo, detalle = mm.deshacer_cambio(mapa, ref), "cambio", f"se deshizo el cambio {ref}"
                elif accion == "aceptar_sugerencia":
                    nuevo, tipo, detalle = mm.aceptar_sugerencia(mapa, ref, _funciones(db, proj_id)), "sugerencia", f"se aceptó la sugerencia {ref}"
                else:
                    nuevo, tipo, detalle = mm.descartar_sugerencia(mapa, ref), "sugerencia", f"se descartó la sugerencia {ref}"
            except ValueError as e:
                codigo = str(e)
                msg = {"cambio_inexistente": "Ese cambio ya no está.", "sugerencia_inexistente": "Esa sugerencia ya no está.",
                       "cambio_obsoleto": "Ese dato se modificó después; no se puede deshacer solo este cambio.",
                       "sugerencia_obsoleta": "La sugerencia quedó vieja: el paso o el dato ya cambió.",
                       "mapa_invalido": "Aplicarlo dejaría el mapa inconsistente."}.get(codigo)
                if msg is None:
                    raise
                return self._send_json(409 if codigo.endswith(("obsoleto", "obsoleta")) else 404 if codigo.endswith("inexistente") else 422,
                                       {"ok": False, "reason": codigo, "error": msg})
        elif accion == "restaurar":
            desde = data.get("desde")
            if isinstance(desde, bool) or not isinstance(desde, int) or not 1 <= desde <= rev:
                return self._send_json(400, {"ok": False, "campo": "desde", "error": "La revisión elegida no existe."})
            elegida = alm.leer_rev(db, proj_id, desde, proceso=proceso)
            if elegida is None:
                return self._send_json(404, {"ok": False, "reason": "revision_inexistente", "error": "La revisión elegida no existe."})
            nuevo = mm.fusionar_retirados(mapa, dict(elegida["mapa"], turnos=max(mapa["turnos"], elegida["mapa"].get("turnos", 0))))   # ni el contador de ids baja ni un retirado se reusa
            tipo, detalle = "restauracion", f"se volvió a la revisión {desde}"
        else:  # deshacer
            ult = alm.leer_actual(db, proj_id, proceso=proceso) if rev else None
            previa = alm.leer_anterior(db, proj_id, rev, proceso=proceso) if ult else None
            if not ult or ult["tipo"] != "turno" or previa is None:
                return self._send_json(409, {"ok": False, "reason": "nada_que_deshacer",
                                             "error": "Solo se puede deshacer el último turno, y solo si no hubo cambios después."})
            nuevo = mm.fusionar_retirados(mapa, dict(previa["mapa"], turnos=ult["mapa"]["turnos"]))    # el contador de turnos nunca baja: deshacer no da turnos gratis
            tipo, detalle = "deshacer", f"se deshizo el turno {ult['turno']}"
        if nuevo is None:
            return self._send_json(500, {"ok": False, "error": ETIQUETA_ERROR})
        if nuevo == (dict(mapa, estado="abierto") if reabre else mapa) and accion not in ("deshacer", "restaurar"):
            # la operacion no cambio nada: no se agrega una revision vacia
            return self._send_json(200, {"ok": True, "rev": rev, "mapa": mapa, "huecos": mm.huecos(mapa), "sin_cambios": True})
        S._db_rollback_quiet(db)
        if reabre:
            # reapertura implicita: dos revisiones (no atomicas). Si la segunda choca, el mapa queda reabierto y la respuesta lo dice.
            r_ab = alm.guardar(db, proj_id, rev, dict(mapa, estado="abierto"), tipo="reapertura", turno=mapa.get("turnos"), autor=usuario, proceso=proceso)
            if r_ab is None:
                return self._send_json(409, {"ok": False, "reason": "conflicto_rev", "rev": alm.rev_actual(db, proj_id, proceso=proceso),
                                             "error": "El mapa cambió desde que lo abriste. Se muestra la versión actual."})
            self._mp_auditar(db, user, proj_id, "mapeador_reapertura", f"{_rotulo(proceso)} r{r_ab}: reapertura del mapa por una edición", ip)
            rev = r_ab
            extra = {**(extra or {}), "reabierto": True}
        nueva = alm.guardar(db, proj_id, rev, nuevo, tipo=tipo, turno=nuevo.get("turnos"), autor=usuario, proceso=proceso)
        if nueva is None:
            return self._send_json(409, {"ok": False, "reason": "conflicto_rev", "rev": alm.rev_actual(db, proj_id, proceso=proceso),
                                         **({"reabierto": True, "error": "El mapa quedó reabierto pero tu cambio no se aplicó."} if reabre
                                            else {"error": "El mapa cambió desde que lo abriste. Se muestra la versión actual."})})
        return self._mp_responder_guardado(db, proj_id, user, ip, nueva, nuevo, tipo, f"mapeador_{tipo}", detalle, extra, proceso)

    # ── edicion por tramo (sin modelo, sin gasto) ───────────────────────────────────────────────────────────────
    @staticmethod
    def _mp_forma_tramo(data):
        """Cuerpo de vista_previa/quitar ya validado, o None. Ids con la forma de paso; enganches acotados y de claves cerradas."""
        def id_ok(x, nulo=False):
            return (x is None and nulo) or (isinstance(x, str) and mm._RE_ID.fullmatch(x) is not None)
        if not id_ok(data.get("desde")) or not id_ok(data.get("hasta")):
            return None
        ext = data.get("incluye_extremos", True)
        if not isinstance(ext, bool) or not id_ok(data.get("nuevo_inicio"), True) or not id_ok(data.get("nuevo_fin"), True):
            return None
        eng = data.get("enganches", [])
        if not isinstance(eng, list) or len(eng) > 60:
            return None
        for e in eng:
            if (not isinstance(e, dict) or set(e) != {"desde", "etiqueta", "hacia"} or not id_ok(e["desde"]) or not id_ok(e["hacia"], True)
                    or not (e["etiqueta"] is None or (isinstance(e["etiqueta"], str) and 1 <= len(e["etiqueta"]) <= mm.ETIQUETA_MAX))):
                return None
        return {"desde": data["desde"], "hasta": data["hasta"], "incluye_extremos": ext, "enganches": eng,
                "nuevo_inicio": data.get("nuevo_inicio"), "nuevo_fin": data.get("nuevo_fin")}

    def _mp_impacto(self, db, proj_id, proceso, pasos) -> dict:
        """Items de documentos guardados que citan estos pasos. Nunca bloquea: si no se puede leer, lo dice."""
        S = _S

        def firmado(tipo):
            r = bq.del_documento(S, db, proj_id, tipo)
            return False if r is None else True if r == bq.DOCUMENTO_FIRMADO else None
        try:
            return citas.citas_de_pasos(db, proj_id, proceso, pasos, firmado=firmado)
        except Exception as e:
            S._db_rollback_quiet(db)
            print(f"[MAPEADOR] Error al leer las citas: {type(e).__name__}")
            return {"por_paso": {}, "items": 0, "documentos": [], "sin_lectura": list(citas.TIPOS_QUE_CITAN)}

    def _mp_tramo(self, db, proj_id, user, usuario, ip, accion, data, proceso):
        S = _S
        try:
            rev, mapa = self._mp_cargar(db, proj_id, proceso)
        except ValueError:
            return self._send_json(500, {"ok": False, "reason": "mapa_ilegible", "error": "El mapa guardado no se pudo leer."})
        if data["rev"] != rev:
            return self._send_json(409, {"ok": False, "reason": "conflicto_rev", "rev": rev,
                                         "error": "El mapa cambió desde que lo abriste. Se muestra la versión actual."})
        if alm.en_curso(db, proj_id, proceso=proceso):
            return self._send_json(409, {"ok": False, "reason": "turno_en_curso", "error": "Mapi está procesando una respuesta. Esperá a que termine."})
        if accion == "deshacer_tramo":
            return self._mp_deshacer_tramo(db, proj_id, user, usuario, ip, rev, mapa, proceso)
        f = self._mp_forma_tramo(data)
        if f is None:
            return self._send_json(400, {"ok": False, "error": "El pedido del tramo no tiene el formato esperado."})
        reabre = mapa["estado"] == "cerrado"
        base = dict(mapa, estado="abierto") if reabre else mapa
        try:
            tramo = mt.calcular(base, f["desde"], f["hasta"], f["incluye_extremos"])
            if accion == "tramo_vista_previa":
                vp = mt.vista_previa(base, tramo, enganches=f["enganches"], nuevo_inicio=f["nuevo_inicio"], nuevo_fin=f["nuevo_fin"])
                return self._send_json(200, {"ok": True, "rev": rev, "tramo": {"pasos": tramo["pasos"], "desde": f["desde"], "hasta": f["hasta"],
                                                                                 "incluye_extremos": f["incluye_extremos"]},
                                             "entradas": tramo["entradas"], "salidas": tramo["salidas"], "enganches": vp["enganches"],
                                             "requiere": vp["requiere"], "antes": vp["antes"], "despues": vp["despues"],
                                             "impacto": self._mp_impacto(db, proj_id, proceso, tramo["pasos"]), "reabre_mapa": reabre})
            nuevo, info = mt.quitar(base, tramo, enganches=f["enganches"], nuevo_inicio=f["nuevo_inicio"], nuevo_fin=f["nuevo_fin"],
                                    rev_base=rev, usuario=usuario, ahora=S.time.time())
        except mt.ErrorTramo as e:
            return self._send_json(422, {"ok": False, "reason": e.razon, "error": MSG_TRAMO.get(e.razon, "No se pudo quitar el tramo.")})
        S._db_rollback_quiet(db)
        extra = {"retirados": info["retirados"], "reabierto": reabre, "omitidos": info["omitidos"], "sin_enganche": info["sin_enganche"]}
        rev_esp = rev
        if reabre:
            r_ab = alm.guardar(db, proj_id, rev, base, tipo="reapertura", turno=mapa.get("turnos"), autor=usuario, proceso=proceso)
            if r_ab is None:
                return self._send_json(409, {"ok": False, "reason": "conflicto_rev", "rev": alm.rev_actual(db, proj_id, proceso=proceso),
                                             "error": "El mapa cambió desde que lo abriste. Se muestra la versión actual."})
            self._mp_auditar(db, user, proj_id, "mapeador_reapertura", f"{_rotulo(proceso)} r{r_ab}: reapertura del mapa por un tramo", ip)
            rev_esp = r_ab
        nueva = alm.guardar(db, proj_id, rev_esp, nuevo, tipo="tramo", turno=nuevo.get("turnos"), autor=usuario, proceso=proceso)
        if nueva is None:
            return self._send_json(409, {"ok": False, "reason": "conflicto_rev", "rev": alm.rev_actual(db, proj_id, proceso=proceso),
                                         **({"reabierto": True, "error": "El mapa quedó reabierto pero el tramo no se quitó."} if reabre
                                            else {"error": "El mapa cambió desde que lo abriste. Se muestra la versión actual."})})
        quitados = info["retirados"]
        detalle = f"se quitó el tramo {quitados[0]}–{quitados[-1]} ({len(quitados)} pasos), {info['sin_enganche']} sin enganche"
        return self._mp_responder_guardado(db, proj_id, user, ip, nueva, nuevo, "tramo", "mapeador_tramo", detalle, extra, proceso)

    def _mp_deshacer_tramo(self, db, proj_id, user, usuario, ip, rev, mapa, proceso):
        S = _S
        ult = alm.leer_actual(db, proj_id, proceso=proceso) if rev else None
        previa = alm.leer_anterior(db, proj_id, rev, proceso=proceso) if ult else None
        if not ult or ult["tipo"] != "tramo" or previa is None:
            return self._send_json(409, {"ok": False, "reason": "tramo_obsoleto",
                                         "error": "Después hubo otros cambios; si querés volver igual, usá «Volver a esta revisión»."})
        nuevo = mm.fusionar_retirados(mapa, dict(previa["mapa"], turnos=mapa["turnos"]))
        S._db_rollback_quiet(db)
        nueva = alm.guardar(db, proj_id, rev, nuevo, tipo="restauracion", turno=nuevo.get("turnos"), autor=usuario, proceso=proceso)
        if nueva is None:
            return self._send_json(409, {"ok": False, "reason": "conflicto_rev", "rev": alm.rev_actual(db, proj_id, proceso=proceso),
                                         "error": "El mapa cambió desde que lo abriste. Se muestra la versión actual."})
        return self._mp_responder_guardado(db, proj_id, user, ip, nueva, nuevo, "restauracion", "mapeador_restauracion",
                                           f"se deshizo el tramo de la revisión {rev}", None, proceso)

    # ── turno con modelo ──────────────────────────────────────────────────────────────────────────────────────
    def _mp_turno(self, db, proj_id, user, usuario, ip, data, proceso=mp.PRIMERO):
        S = _S
        turno_id, texto, opcion = data.get("turno_id"), data.get("texto"), data.get("opcion")
        if not isinstance(turno_id, str) or alm.RE_CLAVE.fullmatch(turno_id) is None:
            return self._send_json(400, {"ok": False, "campo": "turno_id", "error": "Falta el identificador del turno."})
        if (texto is None) == (opcion is None) or (texto is not None and not isinstance(texto, str)) \
                or (opcion is not None and (isinstance(opcion, bool) or not isinstance(opcion, int))):
            return self._send_json(400, {"ok": False, "campo": "respuesta", "error": "Mandá tu respuesta escrita o una opción."})
        try:
            consentimiento = S._ag_proyecto.estado_consentimiento(db, proj_id)
        except Exception as e:
            print(f"[MAPEADOR] Error al leer el consentimiento: {type(e).__name__}")
            return self._send_json(500, {"ok": False, "error": ETIQUETA_ERROR})
        if not consentimiento["vigente"]:      # falla cerrada: sin consentimiento de la version actual no sale nada al proveedor
            return self._send_json(403, {"ok": False, "reason": "sin_consentimiento",
                                         "error": "Falta el consentimiento de este proyecto para enviar datos al proveedor de IA."})
        tope, maximo = tope_usd(), max_simultaneas()
        if tope is None:
            return self._send_json(503, {"ok": False, "reason": "tope_mal_configurado",
                                         "error": "El tope de gasto está mal configurado. Avisale a quien administra el servidor."})
        if maximo is None:
            return self._send_json(503, {"ok": False, "reason": "simultaneas_mal_configuradas",
                                         "error": "El tope de llamadas simultáneas está mal configurado."})
        try:
            rev, mapa = self._mp_cargar(db, proj_id, proceso)
        except ValueError:
            return self._send_json(500, {"ok": False, "reason": "mapa_ilegible", "error": "El mapa guardado no se pudo leer."})
        if data["rev"] != rev:
            return self._send_json(409, {"ok": False, "reason": "conflicto_rev", "rev": rev,
                                         "error": "El mapa cambió desde que lo abriste. Se muestra la versión actual."})
        if mapa["estado"] == "cerrado":
            return self._send_json(409, {"ok": False, "reason": "mapa_cerrado", "error": "El mapa está cerrado. Reabrilo para seguir."})
        if mapa["turnos"] >= mm.MAX_TURNOS:
            return self._send_json(409, {"ok": False, "reason": "limite_turnos",
                                         "error": f"Se alcanzó el máximo de {mm.MAX_TURNOS} turnos de este mapa."})
        if opcion is not None:
            abierta = mapa.get("pregunta_abierta") or {}
            ops_ = abierta.get("opciones") or []
            if not 0 <= opcion < len(ops_):
                return self._send_json(400, {"ok": False, "campo": "opcion", "error": "Esa opción no existe."})
            texto = ops_[opcion]
        respuesta = mm.sanear_respuesta(texto)
        if respuesta is None:
            return self._send_json(400, {"ok": False, "campo": "respuesta",
                                         "error": f"La respuesta debe tener entre 1 y {mm.RESPUESTA_MAX} caracteres."})
        try:
            prov = S._ag_proveedor.crear_proveedor(S._get_api_key(), S.config._IS_PROD)
        except prov_mod.ErrorProveedor:
            return self._send_json(503, {"ok": False, "reason": "sin_proveedor", "error": "Servicio de IA no disponible."})
        numero = mapa["turnos"] + 1
        funciones, ficha = _funciones_de(db, proj_id, proceso, "turno"), _ficha_texto(db, proj_id)
        mensaje = conv.mensaje_usuario(mapa, mm.huecos(mapa), respuesta, numero, funciones, ficha)
        modelo = config.modelo_de(conv.AGENTE)
        reserva = alm.costos(modelo, len(mensaje))["techo_usd"]
        if not S._lector_modelo_tomar(maximo):
            return self._send_json(503, {"ok": False, "reason": "mapeador_ocupado",
                                         "error": "Hay varias consultas en curso. Esperá un momento y volvé a intentar."})
        try:
            return self._mp_turno_tomado(db, proj_id, user, usuario, ip, rev, mapa, numero, respuesta, turno_id, prov, modelo,
                                         reserva, tope, funciones, ficha, mensaje, proceso)
        finally:
            S._lector_modelo_soltar()

    def _mp_turno_tomado(self, db, proj_id, user, usuario, ip, rev, mapa, numero, respuesta, turno_id, prov, modelo, reserva, tope,
                         funciones, ficha, mensaje, proceso=mp.PRIMERO):
        S = _S
        barridas = []

        def tomar(d):
            mp.exigir_activo(d, proj_id, proceso)       # dentro de la misma transaccion: un archivado concurrente no deja un turno huerfano
            return alm.reservar(d, proj_id, clave=turno_id, reserva_usd=reserva, tope=tope, usuario=usuario, barridas=barridas,
                                proceso=proceso)

        try:
            tid = self._lector_transaccion_proyecto(db, proj_id, tomar)
        except mp.ErrorProcesos as e:
            return self._mp_error_proceso(e)
        except ErrorLectura as e:
            if e.razon == "sin_acceso":
                return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
            return self._send_json(409, {"ok": False, "reason": e.razon, "error": e.mensaje})
        day, month = S._budget_periods()
        try:
            lim = _limites_turnos(S)
            agotado = S._budget_take([(f"mapa:user:{usuario}", day, lim["usuario_dia"]), ("mapa", day, lim["sistema_dia"]),
                                      ("mapa", month, lim["sistema_mes"])])
        except BaseException:
            alm.cerrar_turno(db, tid, estado="fallida", costo_usd=0.0)
            raise
        if agotado:
            alm.cerrar_turno(db, tid, estado="fallida", costo_usd=0.0)
            reason, msg = _mensaje_tope_turnos(db, usuario, day, month, lim, agotado)
            return self._send_json(429, {"ok": False, "reason": reason, "error": msg})
        cid, sin_base, costo_real = None, False, None
        try:
            soltada = S._lector_soltar_conexion()
            if soltada:
                db = None
            try:
                salida = conv.turno(mapa, respuesta, prov, numero=numero, modelo=modelo, funciones=funciones, ficha=ficha)
            finally:
                if soltada:
                    try:
                        db = S._get_db()
                    except Exception:
                        db, sin_base = None, True
            if sin_base:
                raise RuntimeError("sin conexion")   # la reserva vence sola y cuenta entera
            uso = salida["uso"]
            costo = float(uso.get("costo_usd") or 0.0)
            if salida["resultado"] != "ok":
                cod = (salida.get("error") or {}).get("codigo") or "otro"
                cobrado = costo_con_reserva(costo, salida["resultado"], cod, reserva)
                if cobrado != costo:                     # sin uso informado: se cuenta la reserva entera (como Reedi y los redactores)
                    costo, uso = cobrado, {**uso, "costo_usd": cobrado}
            costo_real = costo
            if not S._proyecto_existe(db, proj_id):
                alm.cerrar_turno(db, tid, estado="fallida", costo_usd=0.0)
                return self._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
            registro = {"resultado": {"ok": "propuesta"}.get(salida["resultado"], salida["resultado"]), "uso": uso,
                        "error": salida["error"], "categoria_propuesta": None,
                        "resumen_aplicacion": {"aplicadas": salida["aplicadas"], "degradadas": salida["degradadas"],
                                               "descartadas": salida["descartadas"]}}
            try:
                cid = bitacora.registrar(db, agente=conv.AGENTE, project_id=proj_id, usuario=usuario, entrada=mensaje, salida=registro)
            except Exception as e:
                S._db_rollback_quiet(db)
                print(f"[MAPEADOR] No se pudo registrar la corrida: {type(e).__name__}")
            ok = salida["resultado"] == "ok"
            guardada = None
            if ok:
                nuevo = dict(salida["mapa"], turnos=numero)
                nuevo["pregunta_abierta"] = salida["pregunta"]
                guardada = alm.guardar(db, proj_id, rev, nuevo, tipo="turno", turno=numero, autor=usuario, proceso=proceso)
            cerrado = alm.cerrar_turno(db, tid, estado="lista" if ok else "fallida", costo_usd=costo, corrida_id=cid)
            pend = self._mp_auditar(db, user, proj_id, "agente_corrida",
                                    f"Corrida {cid or '-'} de {conv.NOMBRE_AGENTE}{'' if proceso == mp.PRIMERO else ' (' + proceso + ')'}: {salida['resultado']}. Modelo: {uso.get('modelo') or '-'}. "
                                    f"Tokens entrada/salida: {uso.get('tokens_entrada', 0)}/{uso.get('tokens_salida', 0)}. "
                                    f"Costo USD: {costo}. Operaciones aplicadas/descartadas: {salida['aplicadas']}/"
                                    f"{sum(salida['descartadas'].values())}.", ip)
            base = {"corrida_id": cid, "gasto": alm.gasto(db, proj_id)}
            if pend:
                base["auditoria_pendiente"] = True
            if salida["resultado"] == "error_proveedor":
                return self._send_json(502, {"ok": False, "reason": "error_proveedor", **base,
                                             "error": "El servicio de IA no pudo completar la consulta. Lo gastado cuenta para el tope."})
            if salida["resultado"] == "error_contrato":
                return self._send_json(422, {"ok": False, "reason": "error_contrato", **base, "error": conv.MSG_CONTRATO + " Lo gastado cuenta para el tope."})
            if guardada is None or not cerrado:
                return self._send_json(409, {"ok": False, "reason": "conflicto_rev", "rev": alm.rev_actual(db, proj_id, proceso=proceso), **base,
                                             "error": "El mapa cambió mientras Mapi pensaba y no se aplicó. Volvé a responder."})
            self._mp_auditar(db, user, proj_id, "mapeador_turno",
                             f"{_rotulo(proceso)} r{guardada}: turno {numero}, {salida['aplicadas']} operaciones aplicadas, "
                             f"{sum(salida['descartadas'].values())} descartadas, {salida['degradadas']} sin origen verificable.", ip)
            return self._send_json(200, {"ok": True, "rev": guardada, "mapa": nuevo, "huecos": mm.huecos(nuevo),
                                         "funciones_asignadas_automaticamente": self._mp_sincronizar(db, proj_id, user, proceso, nuevo),
                                         "pregunta": salida["pregunta"], "resumen_para_confirmar": salida["resumen"],
                                         "aplicadas": salida["aplicadas"], "descartadas": salida["descartadas"],
                                         "degradadas": salida["degradadas"], "degradadas_por": salida.get("degradadas_por", {}), "cambios_aplicados": salida.get("cambios", []), "sugeridas": salida.get("sugeridas", 0), **base})
        except Exception as e:
            print(f"[MAPEADOR] Error en el turno: {type(e).__name__}")
            if not sin_base:
                try:
                    db = S._get_db()
                    if cid is not None:
                        # la corrida ya quedo registrada con su costo real: se cierra el turno con esa corrida (sin sumarlo dos veces)
                        alm.cerrar_turno(db, tid, estado="fallida", costo_usd=costo_real or 0.0, corrida_id=cid)
                    else:
                        alm.cerrar_turno(db, tid, estado="fallida", costo_usd=reserva)
                except Exception:
                    pass
            return self._send_json(500, {"ok": False, "error": ETIQUETA_ERROR})
