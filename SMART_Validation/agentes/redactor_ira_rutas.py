"""Rutas del IRA armado por codigo desde la ficha, como mezcla de metodos de SyncHandler (mismo molde que redactor_base_rutas).

GET  /api/projects/{P}/redactor/IRA/armado  -- permiso ver_ficha: faltantes (codigos cerrados), conteos, huella, documento y bloqueo.
POST /api/projects/{P}/redactor/IRA/armar   -- ver_proyecto + editar_ficha + escribir_documentos (sin usar_ia ni consentimiento: nada
     sale a un proveedor). Cuerpo: {huella, rev_documento, confirmo_reemplazo?, autoverificacion_aceptada?, motivo?}; cualquier otra
     clave se rechaza (el documento lo arma el servidor).

Puertas antes de leer el cuerpo: permiso, interruptor del tipo, limite por minuto y bloqueo (proyecto cerrado o IRA firmado). Funciona
con los agentes apagados. Ante una excepcion, 500 sin traza y sin guardar nada.
"""
import re
from types import SimpleNamespace

from . import codigo_documento, redactor_base_guardar as gu, redactor_base_rutas as base, redactor_ira_fuentes as fi
from . import redactor_ira_guardar as ira, redactor_urs_fuentes as fu, redactor_base_bloqueo as bq

RE_ARMADO = re.compile(r"^/api/projects/([^/]+)/redactor/IRA/armado$")
RE_ARMAR = re.compile(r"^/api/projects/([^/]+)/redactor/IRA/armar$")
MAX_HUELLA = 128
MAX_REV = 10 ** 9
_PERFIL = SimpleNamespace(documento=ira.TIPO)
MENSAJES = {
    "documento_ambiguo": "El proyecto tiene más de un IRA: no se puede elegir cuál reemplazar.",
    "documento_aprobado": "El IRA está aprobado y no se puede modificar.",
    "documento_cambio": "El IRA cambió desde que lo viste. Volvé a cargar la pantalla.",
    "falta_confirmar_reemplazo": "El proyecto ya tiene un IRA en borrador: confirmá que querés reemplazarlo.",
    "faltan_datos": "Faltan datos de la ficha del sistema para armar el IRA.",
    "fuentes_cambiaron": "La ficha o los documentos del proyecto cambiaron desde que los viste. Volvé a cargar la pantalla.",
    "motor_no_disponible": "El motor de análisis no está disponible: no se guardó nada. Probá de nuevo en un momento.",
    "documento_invalido": "No se pudo armar el documento con los datos de la ficha.",
    "autoverificacion": "El sistema encontró una inconsistencia en el IRA armado y no lo guardó. Nada se escribió.",
    "bloqueos_de_coherencia": "El motor de análisis encontró problemas de coherencia con este IRA. No se guardó nada.",
    "firmas_sin_dato": "No se pudo confirmar con Omega si el IRA está aprobado. No se guardó; probá de nuevo en unos minutos.",
    "error_escritura": "No se pudo guardar el IRA.",
}
MENSAJES["falta_motivo"] = f"Para guardar igual hay que escribir el motivo (hasta {ira.MOTIVO_MAX} caracteres)."

_S = None


def vincular(modulo_servidor) -> None:
    global _S
    _S = modulo_servidor


def _motivo_limpio(x):
    """El motivo del «guardar igual», en una linea y sin caracteres de control; None si no es texto o es demasiado largo."""
    if x is None:
        return ""
    if not isinstance(x, str) or len(x) > ira.MOTIVO_MAX:
        return None
    try:
        x.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", x).split())


class IraRutas:
    def _ira_armado(self, pid, user):
        S = _S
        db = S._get_db()
        if not self._red_lectura(db, user, pid):
            return
        if not base.habilitado(S, ira.TIPO):
            return self._red_apagado(ira.TIPO)
        try:
            res = fi.reunir(db, pid, S._docs_for_engine(db, pid))
            paquete = res["paquete"]
            actual = base.leer_documento(S, db, pid, ira.TIPO)
            documento = None if actual is None else ({"rev": None, "estado": "ambiguo"} if actual.get("ambiguo")
                                                     else {"rev": actual["rev"], "estado": actual["estado"]})
            return self._send_json(200, {
                "ok": True, "listo": bool(res["ok"]), "faltantes": res["faltantes"], "avisos": res["avisos"],
                "conteos": ira.conteos(paquete) if res["ok"] else None,
                "huella": fu.huella_paquete(paquete) if res["ok"] else None,
                "documento": documento, "bloqueo": bq.de(S, db, pid, ira.TIPO),
                "puede_armar": all(S.autorizado(db, user, a, pid) for a in ("ver_proyecto", "editar_ficha", "escribir_documentos"))})
        except Exception as e:
            return self._red_error_interno(db, e, "al leer el estado del armado", ira.TIPO)

    def _ira_armar(self, pid, user):
        S = _S
        db = S._get_db()
        if not (self._exigir(db, user, "ver_proyecto", pid) and self._exigir(db, user, "editar_ficha", pid)
                and self._exigir(db, user, "escribir_documentos", pid)):
            return
        usuario = user.get("u") if isinstance(user, dict) else None
        if not isinstance(usuario, str) or not usuario:
            self._descartar_cuerpo()
            return self._send_json(401, {"ok": False, "error": "No autenticado"})
        if not base.habilitado(S, ira.TIPO):
            return self._red_apagado(ira.TIPO, True)
        if not self._red_limite_edicion(base._GUARDADO_ATTEMPTS, S.config.REDACTOR_URS_GUARDADOS_POR_MIN):
            return
        try:
            if self._red_bloqueado(db, pid, ira.TIPO, _PERFIL, fresh=True, cuerpo=True):
                return
            data = self._red_cuerpo(("huella", "rev_documento"), ("confirmo_reemplazo", "autoverificacion_aceptada", "motivo"))
            if data is None:
                return
            huella, rev = data["huella"], data["rev_documento"]
            confirmo, motivo = data.get("confirmo_reemplazo", False), _motivo_limpio(data.get("motivo"))
            aceptados = gu.normalizar_hallazgos(data.get("autoverificacion_aceptada"))
            for campo, mal in (("huella", not isinstance(huella, str) or not 0 < len(huella) <= MAX_HUELLA),
                               ("rev_documento", isinstance(rev, bool) or not isinstance(rev, int) or not 0 <= rev <= MAX_REV),
                               ("confirmo_reemplazo", not isinstance(confirmo, bool)),
                               ("autoverificacion_aceptada", aceptados is None), ("motivo", motivo is None)):
                if mal:
                    return self._send_json(400, {"ok": False, "campo": campo, "error": "El pedido tiene un dato que no es válido."})
            ip = self._get_client_ip()

            def datos_proyecto(d, p):
                f = d.execute("SELECT system_name, cliente FROM projects WHERE id = ?", (p,)).fetchone()
                return {"system_name": f["system_name"], "cliente": f["cliente"],
                        "codigo_sistema": codigo_documento.codigo_sistema_de_ficha(d, p)} if f else {}

            r = ira.guardar(
                db, pid, usuario, huella=huella, rev_documento=rev, confirmo_reemplazo=confirmo, aceptados=aceptados, motivo=motivo,
                leer_documentos=S._docs_for_engine,
                leer_documento=lambda d, p, t, con=False: base.leer_documento(S, d, p, t, con_contenido=con),
                datos_proyecto=datos_proyecto,
                calcular_pack=lambda p, docs, para: S._llamar_motor("POST", "/coherence-pack",
                                                                    {"projectId": p, "documents": docs, "generatingFor": para}),
                analizar=S._call_analytics_analyze, diferencias=S._diff_new_issues,
                escribir=lambda d, p, t, payload, expected_rev=None: S._doc_write(
                    d, p, t, payload, code=None, expected_rev=expected_rev, username=usuario, ip=ip, source="api",
                    requested_status="draft"),
                auditar=lambda accion, texto: self._red_auditar(db, user, pid, accion, texto))
            if not r["ok"]:
                cuerpo = {k: v for k, v in r.items() if k != "status"}
                cuerpo["error"] = (bq.mensaje(r["reason"], ira.TIPO) if r["reason"] in bq.ESTADO_HTTP
                                   else MENSAJES.get(r["reason"], MENSAJES["error_escritura"]))
                return self._send_json(r["status"], cuerpo)
            return self._send_json(200, r)
        except Exception as e:
            return self._red_error_interno(db, e, "al armar", ira.TIPO)
