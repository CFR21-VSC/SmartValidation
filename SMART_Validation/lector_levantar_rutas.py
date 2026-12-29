"""Rutas del levantamiento del manual (Reedi, «Levantar el manual»). Linea REEDI-PANTALLA.

Cada funcion recibe el manejador del pedido (`h`, el SyncHandler) y el modulo del servidor (`S`) para no importar server.py
desde aca. En server.py solo hay el enganche (`despachar`, `al_arrancar`, el borrado de proyectos y la creacion de tablas).
Permisos como el resto del lector (usar_ia, ver_proyecto, editar_ficha), CSRF lo resuelve el servidor para todo POST. La
auditoria lleva codigos, ids y conteos; nunca texto del manual, del modelo ni de la persona.
"""
import csv
import io
import json
import re
import threading
from urllib.parse import parse_qs, urlparse

from agentes import (lector_documentos as ldocs, lector_entrada as lent, lector_levantamiento as ll, lector_levantamientos as lv,
                     lector_lecturas as llec, lector_depuracion as ldep)
from agentes.lector_levantar_trabajo import Trabajador, transaccion_proyecto

_ID = r"([^/]+)"
_P = r"^/api/projects/" + _ID + r"/lector/"
RE_ESTIMAR = re.compile(_P + r"documentos/" + _ID + r"/levantar/estimar$")
RE_INICIAR = re.compile(_P + r"documentos/" + _ID + r"/levantar$")
RE_LISTA = re.compile(_P + r"levantamientos$")
RE_UNO = re.compile(_P + r"levantamientos/" + _ID + r"$")
RE_CANCELAR = re.compile(_P + r"levantamientos/" + _ID + r"/cancelar$")
RE_REANUDAR = re.compile(_P + r"levantamientos/" + _ID + r"/reanudar$")
RE_RESULTADO = re.compile(_P + r"levantamientos/" + _ID + r"/resultado$")
RE_DECISIONES = re.compile(_P + r"levantamientos/" + _ID + r"/decisiones$")
RE_EXPORTAR = re.compile(_P + r"levantamientos/" + _ID + r"/exportar$")
_RE_ID32 = re.compile(r"[0-9a-f]{32}", re.ASCII)
_CLAVES_INICIAR = frozenset(("paginas", "marcadores", "confirmo_maximo_usd"))

MSG_APAGADO = "«Levantar el manual» todavía no está habilitado en este servidor."
MSG_NO_ENCONTRADO = {"ok": False, "reason": "levantamiento_no_encontrado", "error": "Levantamiento no encontrado"}
MENSAJES_ERROR = {
    "reinicio": "El servidor se reinició mientras se leía. Lo ya leído está guardado: se puede continuar.",
    "contrato": "El modelo no devolvió una respuesta con el formato pedido en uno de los bloques.",
    "sin_proveedor": "El servicio de IA no está disponible.",
    "interno": "Hubo un error interno. Lo ya leído está guardado.",
    "tope_mal_configurado": "El tope de gasto del lector está mal configurado.",
    "sin_texto": "El texto del manual ya no está guardado: hay que empezar de nuevo con el PDF.",
    "maximo": "Se llegó al costo máximo que se había confirmado. Lo ya leído está guardado: se puede continuar confirmando un máximo nuevo.",
    "tope_bloque": "Un bloque costó más de lo previsto y se frenó. Lo ya leído está guardado: se puede continuar.",
    "colgado": "La lectura dejó de dar señales y se cortó. Lo ya leído está guardado: se puede continuar.",
    "sin_consentimiento": "Falta el consentimiento vigente del proyecto para enviar datos al proveedor de IA.",
}
_MENSAJE_PROVEEDOR = "El servicio de IA no pudo completar la lectura de un bloque."
ROTULOS_DECISION = {"usa": "Se usa en el proceso", "no_usa": "No se usa", "incorrecto": "Incorrecto"}

_trabajador = None
_cerrojo = threading.Lock()


def trabajador(S) -> Trabajador:
    global _trabajador
    with _cerrojo:
        if _trabajador is None:
            _trabajador = Trabajador(
                S._get_db, S._release_db, lambda: S._ag_proveedor.crear_proveedor(S._get_api_key(), S.config._IS_PROD),
                lambda db, usuario, accion, pid, texto: S._auditar(db, usuario, accion, pid, None, texto, None),
                consentimiento_vigente=lambda db, pid: bool(S._ag_proyecto.estado_consentimiento(db, pid)["vigente"]),
                tomar_lugar=lambda: S._lector_modelo_tomar(llec.max_simultaneas() or llec.MAX_SIMULTANEAS_DEFECTO),
                soltar_lugar=S._lector_modelo_soltar)
        return _trabajador


def al_arrancar(db, S) -> None:
    """Recupera lo que quedo a medias por un reinicio: pasa a parcial (sin relanzarse solo) y deja un evento por cada uno."""
    if not lv.tabla_disponible():
        return
    try:
        for lid, pid in lv.recuperar_al_arrancar(db):
            S._auditar(db, "sistema", "lector_levantamiento_recuperado", pid, None,
                       f"Levantamiento {lid} quedó a medias por un reinicio del servidor: pasó a parcial (o a cancelado si ya se había pedido).", None)
        lv.purgar_textos(db)
        for lid, pid in lv.vencer_textos(db):
            S._auditar(db, "sistema", "lector_levantamiento_texto_vencido", pid, None,
                       f"Levantamiento {lid}: se borró el texto guardado (más de 7 días sin continuar).", None)
    except Exception as e:
        print(f"[LECTOR] No se pudieron recuperar los levantamientos a medias: {type(e).__name__}")


# ── Comunes ───────────────────────────────────────────────────────────────

def _usuario(user):
    u = user.get("u") if isinstance(user, dict) else None
    return u if isinstance(u, str) and u else None


def _habilitado(S) -> bool:
    return (bool(S.config_agentes.lector_habilitado(S.config._IS_PROD))
            and bool(S.config_agentes.lector_levantar_habilitado(S.config._IS_PROD))
            and lv.tabla_disponible() and S._ag_lector_lect.tabla_disponible())


def _puerta(h, S, db, user, pid, modelo: bool, cuerpo: bool = False) -> bool:
    """Permisos, interruptores y (si llama al modelo) agentes encendidos. True si se puede seguir; si no, ya respondio."""
    if not h._exigir_lector(db, user, pid):
        return False
    if not _habilitado(S):
        if cuerpo:
            h._descartar_cuerpo()
        h._send_json(503, {"ok": False, "reason": "lector_no_habilitado", "error": MSG_APAGADO})
        return False
    if modelo and not S._agentes_encendidos():
        if cuerpo:
            h._descartar_cuerpo()
        h._send_json(503, {"ok": False, "reason": "agentes_apagados", "error": "La generación está deshabilitada en este servidor."})
        return False
    return True


def _error(h, e: lv.ErrorLevantamiento):
    cuerpo = {"ok": False, "reason": e.razon, "error": e.mensaje, **e.extra}
    if e.estado == 400:
        cuerpo = {"ok": False, "campo": e.extra.get("campo", e.razon), "error": e.mensaje}
    return h._send_json(e.estado, cuerpo)


def _mensaje_error(codigo):
    if not codigo:
        return None
    return MENSAJES_ERROR.get(codigo, _MENSAJE_PROVEEDOR)


def resumen(lev: dict) -> dict:
    """Estado y progreso, sin resultado ni texto."""
    activo = lev["estado"] in lv.ACTIVOS
    prog = [{"indice": b.get("indice"), "paginas": [min(b["paginas"]), max(b["paginas"])] if b.get("paginas") else None,
             "items": b.get("items", 0), "costo_usd": b.get("costo_usd", 0.0), "resultado": b.get("resultado")}
            for b in lev["progreso"]]
    return {"id": lev["id"], "documento_id": lev["documento_id"], "estado": lev["estado"],
            "cancelando": bool(lev["cancelar"]) and lev["estado"] == "en_curso",
            "bloques_total": lev["bloques_total"], "bloques_hechos": lev["bloques_hechos"], "paginas": lev["paginas"],
            "gastado_usd": lev["gastado_usd"], "estimado_usd": lev["estimado_usd"], "maximo_usd": lev["techo_usd"],
            "error": None if not lev["error_codigo"] else {"codigo": lev["error_codigo"], "mensaje": _mensaje_error(lev["error_codigo"])},
            "progreso": prog, "creado_por": lev["creado_por"], "creado_en": lev["creado_en"],
            "actualizado_en": lev["actualizado_en"], "terminado_en": lev["terminado_en"],
            "con_texto": lev["con_texto"], "reanudado_por": lev["reanudado_por"],
            "puede": {"cancelar": activo, "continuar": lev["estado"] in lv.CONTINUABLES and lev["con_texto"],
                      "decidir": lev["estado"] in ("listo", "parcial", "tope", "error", "cancelado")}}


def _lev_o_404(h, S, db, pid, lid):
    lev = lv.obtener(db, pid, lid) if isinstance(lid, str) else None
    if lev is None:
        h._send_json(404, MSG_NO_ENCONTRADO)
        return None
    return lev


def _auditar(h, S, db, user, pid, accion, texto):
    ok = S._auditar(db, user, accion, pid, None, texto, h._get_client_ip()) or S._auditar(db, user, accion, pid, None, texto, h._get_client_ip())
    if not ok:
        print(f"[LECTOR] auditoria pendiente accion={accion} project_id={pid}")
    return not ok


def _saldo(S, db, pid):
    tope = llec.tope_usd()
    g = lv.gasto_proyecto(db, pid)      # UNICO punto de «cuanto lleva gastado el proyecto» de este modulo
    return tope, (None if tope is None else max(0.0, round(tope - g["gastado_usd"] - g["reservado_usd"], 6)))


def _tomar_cupo(S, usuario, n: int):
    """Descuenta `n` generaciones de los cupos diario por usuario, diario global y mensual global (los mismos que la propuesta
    de descripcion), todas o ninguna. Devuelve None si alcanzo o el nombre del cupo agotado."""
    from sv import limites as _lim
    dia, mes = S._budget_periods()
    presupuestos = [(f"ai:user:{usuario}", dia, S._AI_DAILY_LIMIT_PER_USER), ("ai", dia, S._AI_DAILY_LIMIT),
                    ("ai", mes, S._AI_MONTHLY_LIMIT)]
    with _lim._BUDGET_LOCK:
        try:
            db = S._get_db()
            for clave, periodo, limite in presupuestos:
                f = db.execute("SELECT n FROM usage_counters WHERE period = ? AND counter_key = ?", (periodo, clave)).fetchone()
                if (f["n"] if f else 0) + n > limite:
                    return clave
            for clave, periodo, _l in presupuestos:
                db.execute("INSERT INTO usage_counters (period, counter_key, n) VALUES (?, ?, ?) "
                           "ON CONFLICT(period, counter_key) DO UPDATE SET n = usage_counters.n + ?", (periodo, clave, n, n))
            return None
        except Exception:
            return "error"      # si no se puede contar, no se gasta


MSG_CUPO = "Se alcanzó el tope de generaciones del período. Avisale al administrador del sistema."


# ── Preparar el texto (estimar e iniciar) ─────────────────────────────────

def _preparar(h, S, db, pid, doc_id, usuario, iniciar: bool):
    """Semaforo + limite por usuario + documento + cuerpo + validacion. Devuelve {"doc","paginas","huella","confirmo"} o None
    (ya respondio). El texto solo vive en memoria hasta guardarlo (iniciar)."""
    if not S._LECTOR_SEMAFORO.acquire(blocking=False):
        h._descartar_cuerpo()
        h._send_json(429, {"ok": False, "reason": "ocupado", "error": "Hay otras lecturas en curso. Probá en unos segundos."})
        return None
    temprana, listo, sin_leer = None, None, True
    try:
        if not S._rate_limit(S._LECTOR_ATTEMPTS, "lev:" + usuario, S._LECTOR_REDUCIR_POR_MIN):
            temprana = (429, {"ok": False, "reason": "limite", "error": "Hiciste muchos pedidos seguidos. Esperá un minuto."})
        else:
            try:
                doc = ldocs.obtener(db, pid, doc_id)
                if doc is None:
                    temprana = (404, h._LECTOR_NO_DOC)
                elif doc["retirado"]:
                    temprana = (409, {"ok": False, "reason": "retirado", "error": "El documento fue retirado."})
                elif S._fi_edicion.clave_codigo(doc["codigo"]) not in h._lector_codigos_en_ficha(db, pid):
                    temprana = (409, {"ok": False, "reason": "sin_alta_en_ficha",
                                      "error": "Primero hay que dar de alta el documento en «Documentos del cliente» de la ficha."})
                else:
                    h._respondido = False
                    cuerpo = h._read_json_body(max_bytes=S._LECTOR_MAX_BODY, api_errors=True, claves_unicas=True,
                                                mensaje_413="El texto del manual supera los 4 MB que se pueden procesar.",
                                                plazo_total=S._LECTOR_LECTURA_MAX_S,
                                                mensaje_lento="La carga del texto tardó demasiado. Probá de nuevo.")
                    sin_leer = False
                    if cuerpo is None:
                        if not h._respondido:
                            h._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El cuerpo debe ser un objeto JSON."})
                        return None
                    confirmo = None
                    if iniciar:
                        if not isinstance(cuerpo, dict) or set(cuerpo) != _CLAVES_INICIAR:
                            h._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El pedido no tiene los campos esperados."})
                            return None
                        confirmo = cuerpo.pop("confirmo_maximo_usd")
                        if isinstance(confirmo, bool) or not isinstance(confirmo, (int, float)) or confirmo != confirmo or confirmo < 0:
                            h._send_json(400, {"ok": False, "campo": "confirmo_maximo_usd", "error": "Falta confirmar el máximo."})
                            return None
                    try:
                        entrada = lent.validar(cuerpo, doc["paginas"])
                    except lent.ErrorEntrada as e:
                        if e.razon:
                            h._send_json(422, {"ok": False, "reason": e.razon, "error": e.mensaje})
                        else:
                            h._send_json(400, {"ok": False, "campo": e.campo, "error": e.mensaje})
                        return None
                    finally:
                        del cuerpo
                    paginas = lv.paginas_de_entrada(entrada)
                    del entrada
                    if not any(p["texto"].strip() for p in paginas):
                        h._send_json(400, {"ok": False, "campo": "paginas", "error": "El manual no tiene texto para leer."})
                        return None
                    listo = {"doc": doc, "paginas": paginas, "huella": lv.huella_paginas(paginas), "confirmo": confirmo}
            except Exception as e:
                if sin_leer:
                    h._descartar_cuerpo()
                h._lector_error_interno(db, e, "al preparar el levantamiento")
                return None
    finally:
        S._LECTOR_SEMAFORO.release()
    if temprana is not None:
        h._descartar_cuerpo()
        h._send_json(*temprana)
        return None
    return listo


def _calcular(S, db, pid, prep):
    """Estimado y maximo del servidor, saldo y clave. Devuelve (est, tope, saldo, modelo, versiones, clave) o lanza ValueError."""
    modelo = S.config_agentes.modelo_de(ll.AGENTE)
    tope, saldo = _saldo(S, db, pid)
    est = lv.estimar_total(prep["doc"]["codigo"], prep["paginas"], modelo, saldo)
    versiones = lv.versiones_vigentes()
    return est, tope, saldo, modelo, versiones, lv.clave_levantamiento(prep["huella"], versiones, modelo)


def estimar(h, S, user, pid, doc_id):
    """POST .../documentos/{doc}/levantar/estimar {paginas, marcadores} -- estimado y maximo calculados por el servidor, saldo
    del proyecto y si ya hay un levantamiento de este mismo texto (para continuarlo o verlo en vez de pagar de nuevo)."""
    db = S._get_db()
    if not _puerta(h, S, db, user, pid, True, True):
        return
    usuario = _usuario(user)
    if usuario is None:
        return h._send_json(401, {"ok": False, "error": "No autenticado"})
    if not _RE_ID32.fullmatch(doc_id or ""):
        h._descartar_cuerpo()
        return h._send_json(404, h._LECTOR_NO_DOC)
    if llec.tope_usd() is None:
        h._descartar_cuerpo()
        return h._send_json(503, {"ok": False, "reason": "tope_mal_configurado",
                                  "error": "El tope de gasto del lector está mal configurado. Avisale a quien administra el servidor."})
    prep = _preparar(h, S, db, pid, doc_id, usuario, False)
    if prep is None:
        return
    try:
        est, tope, saldo, modelo, versiones, clave = _calcular(S, db, pid, prep)
        previo = lambda estados: lv.buscar_por_clave(db, pid, doc_id, clave, estados)   # noqa: E731
        hay = {k: (None if (x := previo(e)) is None or (k == "continuable" and not x["con_texto"]) else x["id"]) for k, e in
               (("en_marcha", lv.ACTIVOS), ("continuable", lv.CONTINUABLES), ("listo", ("listo",)))}
        sin_texto = sum(1 for p in prep["paginas"] if not p["texto"].strip())
        # ya leido, pero sin el texto guardado: la pantalla ofrece guardarlo (iniciar), sin volver a pagar
        falta = (hay["listo"] is not None and lv.vigente_de(db, pid, doc_id) == hay["listo"]
                 and not lv.obtener(db, pid, hay["listo"])["con_texto"])
        return h._send_json(200, {"ok": True, **est, "tope_usd": tope, "saldo_usd": saldo, "modelo": modelo,
                                  "paginas": len(prep["paginas"]), "paginas_sin_texto": sin_texto,
                                  "alcanza": saldo is not None and saldo >= est["estimado_usd"], "existente": hay, "falta_texto": falta})
    except ValueError:
        return h._send_json(400, {"ok": False, "campo": "documento", "error": "El código del documento no es válido."})
    except Exception as e:
        return h._lector_error_interno(db, e, "al estimar el levantamiento")


def iniciar(h, S, user, pid, doc_id):
    """POST .../documentos/{doc}/levantar {paginas, marcadores, confirmo_maximo_usd} -- guarda el texto, deja el levantamiento en
    cola y responde enseguida (202). La persona confirma el maximo que mostro el servidor; si cambio, 409 estimado_cambio."""
    db = S._get_db()
    if not _puerta(h, S, db, user, pid, True, True):
        return
    usuario = _usuario(user)
    if usuario is None:
        return h._send_json(401, {"ok": False, "error": "No autenticado"})
    if not _RE_ID32.fullmatch(doc_id or ""):
        h._descartar_cuerpo()
        return h._send_json(404, h._LECTOR_NO_DOC)
    ip = h._get_client_ip()
    if not S._rate_limit(S._AI_ATTEMPTS, ip, S._LECTOR_IA_POR_MIN):
        h._descartar_cuerpo()
        return h._send_json(429, {"ok": False, "reason": "limite", "error": "Demasiadas solicitudes. Esperá un momento antes de volver a intentar."})
    if llec.tope_usd() is None:
        h._descartar_cuerpo()
        return h._send_json(503, {"ok": False, "reason": "tope_mal_configurado",
                                  "error": "El tope de gasto del lector está mal configurado. Avisale a quien administra el servidor."})
    if not h._lector_consentimiento(db, pid):
        return
    prep = _preparar(h, S, db, pid, doc_id, usuario, True)
    if prep is None:
        return
    try:
        est, tope, saldo, modelo, versiones, clave = _calcular(S, db, pid, prep)
        listo = lv.buscar_por_clave(db, pid, doc_id, clave, ("listo",))
        if listo is not None:
            if not listo["con_texto"]:      # leido antes de que el texto se conservara: se guarda ahora, sin llamar al modelo
                try:
                    guardado = transaccion_proyecto(db, pid, lambda d: lv.guardar_texto_vigente(d, pid, listo["id"], prep["paginas"]))
                except llec.ErrorLectura:
                    return h._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
                if guardado:
                    _auditar(h, S, db, user, pid, "lector_levantamiento_texto_guardado",
                             f"Levantamiento {listo['id']} del documento {doc_id}: texto guardado, sin volver a leer.")
                    listo = lv.obtener(db, pid, listo["id"])
            return h._send_json(200, {"ok": True, "reutilizado": True, "levantamiento": resumen(listo)})
        for estados, razon, msg in ((lv.ACTIVOS, "levantamiento_en_curso", "Ya hay un levantamiento en marcha para este manual."),
                                    (lv.CONTINUABLES, "hay_parcial", "Este manual ya tiene un levantamiento a medias: se puede continuar sin volver a pagar lo leído.")):
            otro = lv.buscar_por_clave(db, pid, doc_id, clave, estados)
            if otro is not None and (estados is lv.ACTIVOS or otro["con_texto"]):
                return h._send_json(409, {"ok": False, "reason": razon, "error": msg, "levantamiento_id": otro["id"]})
        if abs(float(prep["confirmo"]) - est["maximo_usd"]) > 0.00051:
            return h._send_json(409, {"ok": False, "reason": "estimado_cambio", "estimado": est,
                                      "error": "El costo máximo cambió desde que lo viste. Revisalo y confirmá de nuevo."})
        if saldo is None or saldo < est["estimado_usd"]:
            return h._send_json(409, {"ok": False, "reason": "saldo_insuficiente", "saldo_usd": saldo, "estimado": est,
                                      "error": "Al proyecto no le queda tope de gasto para este levantamiento. Avisale a quien administra el servidor."})
        try:
            lev_id = transaccion_proyecto(db, pid, lambda d: lv.crear(
                d, pid, doc_id, paginas=prep["paginas"], clave=clave, huella_texto=prep["huella"], modelo=modelo,
                versiones=versiones, bloques=est["bloques"], estimado_usd=est["estimado_usd"], techo_usd=est["maximo_usd"],
                usuario=usuario, n_paginas=len(prep["paginas"])))
        except llec.ErrorLectura:
            return h._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
        except lv.ErrorLevantamiento as e:
            return _error(h, e)
        if _tomar_cupo(S, usuario, est["bloques"] + 1) is not None:     # un cupo por bloque y uno por la depuracion
            lv.pedir_cancelacion(db, pid, lev_id)
            return h._send_json(429, {"ok": False, "reason": "tope_generaciones", "error": MSG_CUPO})
        pendiente = _auditar(h, S, db, user, pid, "lector_levantamiento_inicio",
                             f"Levantamiento {lev_id} del documento {doc_id} puesto en cola: {len(prep['paginas'])} páginas, "
                             f"{est['bloques']} bloques, estimado USD {est['estimado_usd']}, máximo USD {est['maximo_usd']}.")
        del prep
        trabajador(S).despertar()
        resp = {"ok": True, "levantamiento": resumen(lv.obtener(db, pid, lev_id))}
        if pendiente:
            resp["auditoria_pendiente"] = True
        return h._send_json(202, resp)
    except ValueError:
        return h._send_json(400, {"ok": False, "campo": "documento", "error": "El código del documento no es válido."})
    except Exception as e:
        return h._lector_error_interno(db, e, "al iniciar el levantamiento")


# ── Estado, cancelar, reanudar ────────────────────────────────────────────

def listar(h, S, user, pid):
    """GET .../levantamientos[?documento=ID] -- los ultimos levantamientos del proyecto (sin resultado)."""
    db = S._get_db()
    if not _puerta(h, S, db, user, pid, False):
        return
    q = parse_qs(urlparse(h.path).query)
    doc = (q.get("documento") or [None])[0]
    if doc is not None and not _RE_ID32.fullmatch(doc):
        return h._send_json(400, {"ok": False, "campo": "documento", "error": "El documento no es válido."})
    try:
        return h._send_json(200, {"ok": True, "levantamientos": [resumen(x) for x in lv.listar(db, pid, doc)]})
    except Exception as e:
        return h._lector_error_interno(db, e, "al listar los levantamientos")


def estado(h, S, user, pid, lid):
    db = S._get_db()
    if not _puerta(h, S, db, user, pid, False):
        return
    try:
        lev = _lev_o_404(h, S, db, pid, lid)
        if lev is not None:
            h._send_json(200, {"ok": True, "levantamiento": resumen(lev)})
    except Exception as e:
        return h._lector_error_interno(db, e, "al leer el levantamiento")


def cancelar(h, S, user, pid, lid):
    db = S._get_db()
    if not _puerta(h, S, db, user, pid, False, True):
        return
    h._descartar_cuerpo()
    try:
        lev = _lev_o_404(h, S, db, pid, lid)
        if lev is None:
            return
        r = lv.pedir_cancelacion(db, pid, lid)
        if r is None:
            return h._send_json(409, {"ok": False, "reason": "no_activo", "error": "Este levantamiento ya no está en marcha.",
                                      "levantamiento": resumen(lv.obtener(db, pid, lid))})
        _auditar(h, S, db, user, pid, "lector_levantamiento_cancelar",
                 f"Levantamiento {lid} del documento {lev['documento_id']}: cancelación pedida ({r}).")
        h._send_json(200, {"ok": True, "resultado": r, "levantamiento": resumen(lv.obtener(db, pid, lid))})
    except Exception as e:
        return h._lector_error_interno(db, e, "al cancelar el levantamiento")


def reanudar(h, S, user, pid, lid):
    """POST .../levantamientos/{id}/reanudar {confirmo_maximo_usd?} -- continua desde el primer bloque sin leer. Lo que falta
    se estima de nuevo: sin `confirmo_maximo_usd` (o con uno distinto al del servidor) responde 409 con el estimado para que la
    pantalla lo muestre; con el maximo confirmado, vuelve a la cola."""
    db = S._get_db()
    if not _puerta(h, S, db, user, pid, True, True):
        return
    usuario = _usuario(user)
    if usuario is None:
        h._descartar_cuerpo()
        return h._send_json(401, {"ok": False, "error": "No autenticado"})
    if not S._rate_limit(S._AI_ATTEMPTS, h._get_client_ip(), S._LECTOR_IA_POR_MIN):
        h._descartar_cuerpo()
        return h._send_json(429, {"ok": False, "reason": "limite", "error": "Demasiadas solicitudes. Esperá un momento antes de volver a intentar."})
    h._respondido = False
    if (h.headers.get("Content-Length") or "0").strip() == "0":
        cuerpo = {}          # sin cuerpo = sin confirmacion: responde el estimado para confirmar
    else:
        cuerpo = h._read_json_body(max_bytes=S._AGENTES_MAX_BODY, api_errors=True, claves_unicas=True,
                                   mensaje_413=f"El cuerpo supera el tamaño máximo de {S._AGENTES_MAX_BODY // 1024} KB.")
    if cuerpo is None:
        if not h._respondido:
            h._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El cuerpo debe ser un objeto JSON."})
        return
    try:
        lev = _lev_o_404(h, S, db, pid, lid)
        if lev is None:
            return
        if not isinstance(cuerpo, dict) or not set(cuerpo) <= {"confirmo_maximo_usd"}:
            return h._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El pedido no tiene los campos esperados."})
        confirmo = cuerpo.get("confirmo_maximo_usd")
        if confirmo is not None and (isinstance(confirmo, bool) or not isinstance(confirmo, (int, float)) or confirmo != confirmo
                                     or confirmo < 0):
            return h._send_json(400, {"ok": False, "campo": "confirmo_maximo_usd", "error": "Falta confirmar el máximo."})
        if not h._lector_consentimiento(db, pid):     # antes de estimar o gastar nada; el proyecto ya se sabe propio
            return
        if lev["estado"] not in lv.CONTINUABLES:
            return h._send_json(409, {"ok": False, "reason": "no_continuable", "error": "Este levantamiento no se puede continuar.",
                                      "levantamiento": resumen(lev)})
        paginas = lv.cargar_texto(db, lid)
        if paginas is None:
            return h._send_json(409, {"ok": False, "reason": "sin_texto", "error": MENSAJES_ERROR["sin_texto"]})
        tope, saldo = _saldo(S, db, pid)
        if tope is None:
            return h._send_json(503, {"ok": False, "reason": "tope_mal_configurado", "error": MENSAJES_ERROR["tope_mal_configurado"]})
        doc = ldocs.obtener(db, pid, lev["documento_id"])
        if doc is None:
            return h._send_json(404, h._LECTOR_NO_DOC)
        leidas = set(((lv.cargar_resultado(db, pid, lid) or {}).get("resultado") or {}).get("leidas") or [])
        est = lv.estimar_total(doc["codigo"], [p for p in paginas if p["n"] not in leidas], lev["modelo"], saldo)
        if confirmo is None:
            return h._send_json(409, {"ok": False, "reason": "falta_confirmar", "estimado": est, "saldo_usd": saldo,
                                      "error": "Confirmá el costo máximo de lo que falta leer para continuar."})
        if abs(float(confirmo) - est["maximo_usd"]) > 0.00051:
            return h._send_json(409, {"ok": False, "reason": "estimado_cambio", "estimado": est, "saldo_usd": saldo,
                                      "error": "El costo máximo cambió desde que lo viste. Revisalo y confirmá de nuevo."})
        if saldo is None or saldo < est["estimado_usd"]:
            return h._send_json(409, {"ok": False, "reason": "saldo_insuficiente", "saldo_usd": saldo, "estimado": est,
                                      "error": "Al proyecto no le queda tope de gasto para terminar este levantamiento. Avisale a quien administra el servidor."})
        try:
            cambio = transaccion_proyecto(db, pid, lambda d: lv.reencolar(
                d, pid, lid, usuario, round(lev["gastado_usd"] + est["maximo_usd"], 4)))
        except lv.ErrorLevantamiento as e:
            return _error(h, e)
        except llec.ErrorLectura:
            return h._send_json(404, {"ok": False, "reason": "sin_acceso", "error": "Proyecto no encontrado"})
        if not cambio:
            return h._send_json(409, {"ok": False, "reason": "no_continuable", "error": "Este levantamiento no se puede continuar.",
                                      "levantamiento": resumen(lv.obtener(db, pid, lid))})
        if _tomar_cupo(S, usuario, est["bloques"] + 1) is not None:
            lv.desencolar(db, pid, lid)
            return h._send_json(429, {"ok": False, "reason": "tope_generaciones", "error": MSG_CUPO})
        _auditar(h, S, db, user, pid, "lector_levantamiento_reanudar",
                 f"Levantamiento {lid} del documento {lev['documento_id']} reanudado desde el bloque {lev['bloques_hechos'] + 1}: "
                 f"{est['bloques']} bloques por leer, máximo USD {est['maximo_usd']}.")
        trabajador(S).despertar()
        h._send_json(202, {"ok": True, "levantamiento": resumen(lv.obtener(db, pid, lid))})
    except Exception as e:
        return h._lector_error_interno(db, e, "al reanudar el levantamiento")


# ── Resultado, decisiones, exportar ───────────────────────────────────────

def _entero_q(q, nombre, defecto, minimo, maximo):
    v = (q.get(nombre) or [None])[0]
    if v is None:
        return defecto
    if not re.fullmatch(r"[0-9]{1,7}", v, re.ASCII):
        raise ValueError(nombre)
    n = int(v)
    if not minimo <= n <= maximo:
        raise ValueError(nombre)
    return n


def resultado(h, S, user, pid, lid):
    """GET .../levantamientos/{id}/resultado?tipo=&modulo=&decision=&desde=&limite= -- items EN ORDEN DE PAGINA, filtrados sin
    alterar el orden, con la decision de cada uno, la cobertura y lo que Reedi no encontro."""
    db = S._get_db()
    if not _puerta(h, S, db, user, pid, False):
        return
    q = parse_qs(urlparse(h.path).query)
    try:
        tipo = (q.get("tipo") or [""])[0]
        modulo = (q.get("modulo") or [""])[0]
        decision = (q.get("decision") or [""])[0]
        if tipo and tipo not in ll.TIPOS or len(modulo) > 80 or decision and decision not in lv.DECISIONES:
            raise ValueError("filtro")
        desde = _entero_q(q, "desde", 0, 0, 1_000_000)
        limite = _entero_q(q, "limite", lv.LIMITE_DEFECTO, 1, lv.LIMITE_MAX)
    except ValueError:
        return h._send_json(400, {"ok": False, "campo": "filtros", "error": "Los filtros no son válidos."})
    try:
        lev = _lev_o_404(h, S, db, pid, lid)
        if lev is None:
            return
        res = lv.cargar_resultado(db, pid, lid) or {}
        decs = lv.decisiones(db, lid)
        vista = lv.vista_resultado(res, decs, tipo=tipo or None, modulo=modulo or None, decision=decision or None,
                                   desde=desde, limite=limite)
        doc = ldocs.obtener(db, pid, lev["documento_id"])
        autores = h._ficha_autores(db, [lev["creado_por"]] + [d["decidido_por"] for d in decs.values()])
        h._send_json(200, {"ok": True, "levantamiento": resumen(lev), "documento": None if doc is None else
                           {"id": doc["id"], "codigo": doc["codigo"], "titulo": doc["titulo"], "version": doc["version"]},
                           "autores": autores, "rotulos": ll.ROTULOS, **vista})
    except Exception as e:
        return h._lector_error_interno(db, e, "al leer el resultado")


def decidir(h, S, user, pid, lid):
    """POST .../levantamientos/{id}/decisiones {clave, decision, motivo?, nota?} -- «Se usa» / «No se usa» (motivo obligatorio) /
    «Incorrecto» / sin decidir. Guarda quien y cuando. Solo con el levantamiento detenido."""
    db = S._get_db()
    if not _puerta(h, S, db, user, pid, False, True):
        return
    usuario = _usuario(user)
    if usuario is None:
        h._descartar_cuerpo(max_bytes=S._AGENTES_MAX_BODY)
        return h._send_json(401, {"ok": False, "error": "No autenticado"})
    if not isinstance(lid, str) or not _RE_ID32.fullmatch(lid):
        h._descartar_cuerpo(max_bytes=S._AGENTES_MAX_BODY)
        return h._send_json(404, MSG_NO_ENCONTRADO)
    h._respondido = False
    cuerpo = h._read_json_body(max_bytes=S._AGENTES_MAX_BODY, api_errors=True, claves_unicas=True,
                               mensaje_413=f"El cuerpo supera el tamaño máximo de {S._AGENTES_MAX_BODY // 1024} KB.")
    if cuerpo is None:
        if not h._respondido:
            h._send_json(400, {"ok": False, "campo": "cuerpo", "error": "El cuerpo debe ser un objeto JSON."})
        return
    try:
        datos = lv.validar_decision(cuerpo)
    except lv.ErrorLevantamiento as e:
        return _error(h, e)
    try:
        lev = _lev_o_404(h, S, db, pid, lid)
        if lev is None:
            return
        if lev["estado"] in lv.ACTIVOS:
            return h._send_json(409, {"ok": False, "reason": "en_marcha", "error": "Esperá a que termine la lectura para decidir."})
        res = lv.cargar_resultado(db, pid, lid) or {}
        if datos["clave"] not in {i["clave"] for i in lv.items_de(res)}:
            return h._send_json(404, {"ok": False, "reason": "item_no_encontrado", "error": "Ese ítem no está en el levantamiento."})
        antes = (lv.decisiones(db, lid).get(datos["clave"]) or {}).get("decision", "sin_decidir")
        lv.guardar_decision(db, pid, lid, datos, usuario)
        pendiente = _auditar(h, S, db, user, pid, "lector_levantamiento_decision",
                             f"Levantamiento {lid}: ítem {datos['clave']} de {antes} a {datos['decision']}.")
        decs = lv.decisiones(db, lid)
        presentes = {i["clave"] for i in lv.items_de(res)}
        resp = {"ok": True, "clave": datos["clave"], "decision": decs.get(datos["clave"]),
                "decididos": sum(1 for c in decs if c in presentes)}
        if pendiente:
            resp["auditoria_pendiente"] = True
        h._send_json(200, resp)
    except Exception as e:
        return h._lector_error_interno(db, e, "al guardar la decisión")


def _celda(v):
    """Texto protegido contra formulas: lo que empieza (tras espacios) con = + - @ lleva una comilla delante."""
    if v is None:
        return ""
    s = str(v)
    return ("'" + s) if s.lstrip()[:1] in ("=", "+", "-", "@") or s[:1] in ("\t", "\r") else s


def _fecha(t):
    import datetime
    try:
        return (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=float(t))).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OverflowError):
        return ""


def csv_de(items: list, decs: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["Orden", "Id", "Tipo", "Módulo", "Nombre", "Detalle", "Sección", "Páginas", "Citas", "Cita incompleta",
                "Aparece en (lugares)", "Decisión", "Motivo", "Nota", "Decidido por", "Decidido (UTC)"])
    for k, i in enumerate(items, 1):
        d = decs.get(i["clave"]) or {}
        citas = " | ".join(f"p. {c['pagina']}: {c['cita']}" for c in i.get("citas") or [])
        w.writerow([k, i["id"], ll.ROTULOS.get(i["tipo"], i["tipo"]), _celda(i.get("modulo")), _celda(i["nombre"]),
                    _celda(i["detalle"]), _celda(i.get("seccion")), ", ".join(str(p) for p in i.get("paginas") or []),
                    _celda(citas), "sí" if i.get("cita_incompleta") else "no", max(1, len(i.get("apariciones") or [])),
                    ROTULOS_DECISION.get(d.get("decision"), "Sin decidir"), _celda(d.get("motivo")), _celda(d.get("nota")),
                    _celda(d.get("decidido_por")), _fecha(d.get("decidido_en")) if d else ""])
    return buf.getvalue()


def exportar(h, S, user, pid, lid):
    """GET .../levantamientos/{id}/exportar -- CSV (UTF-8 con BOM), protegido contra formulas, mismo permiso que la pantalla."""
    db = S._get_db()
    if not _puerta(h, S, db, user, pid, False):
        return
    try:
        lev = _lev_o_404(h, S, db, pid, lid)
        if lev is None:
            return
        res = lv.cargar_resultado(db, pid, lid) or {}
        items = lv.items_de(res)
        decs, _avisos = lv.decisiones_efectivas(res, lv.decisiones(db, lid))
        doc = ldocs.obtener(db, pid, lev["documento_id"])
        nombre = "levantamiento-" + (doc["codigo"] if doc and re.fullmatch(r"[A-Za-z0-9._-]{3,40}", doc["codigo"]) else "manual") + ".csv"
        cuerpo = ("﻿" + csv_de(items, decs)).encode("utf-8")
        _auditar(h, S, db, user, pid, "lector_levantamiento_exportar", f"Levantamiento {lid} exportado a CSV: {len(items)} ítems, {len(decs)} decididos.")
        h.send_response(200)
        h.send_header("Content-Type", "text/csv; charset=utf-8")
        h.send_header("Content-Disposition", f'attachment; filename="{nombre}"')
        h.send_header("Content-Length", str(len(cuerpo)))
        h.send_header("Cache-Control", "no-store")
        S._send_cors_headers(h)
        S._add_sec_headers(h)
        h.end_headers()
        h.wfile.write(cuerpo)
    except Exception as e:
        return h._lector_error_interno(db, e, "al exportar el levantamiento")


# ── Despacho ──────────────────────────────────────────────────────────────

_GET = ((RE_LISTA, listar, False), (RE_UNO, estado, True), (RE_RESULTADO, resultado, True), (RE_EXPORTAR, exportar, True))
_POST = ((RE_ESTIMAR, estimar, True), (RE_INICIAR, iniciar, True), (RE_CANCELAR, cancelar, True), (RE_REANUDAR, reanudar, True),
         (RE_DECISIONES, decidir, True))


def despachar(h, S, metodo: str, path: str, user) -> bool:
    """True si la ruta es del levantamiento y ya se respondio."""
    if "/lector/" not in path:
        return False
    for patron, funcion, con_id in (_GET if metodo == "GET" else _POST):
        m = patron.match(path)
        if m:
            funcion(h, S, user, *m.groups())
            return True
    return False
