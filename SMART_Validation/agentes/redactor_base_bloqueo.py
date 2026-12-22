"""Redactores: bloqueos tempranos. Se miran ANTES de reservar cupo o gastar; el guardado conserva su propio freno.

Un proyecto cerrado no admite redactar nada. Un documento firmado o aprobado no admite que se vuelva a redactar ese tipo (los otros
siguen). Falla cerrada: si no se puede determinar el estado, no se habilita. Nunca devuelve ni registra texto libre: solo codigos.

«Proyecto cerrado» junta las tres nociones que el servidor ya usa (cualquiera cierra):
  1. `projects.status` en CERRADOS (closed, archived, finalized, completed);
  2. el proyecto finalizado en su snapshot (`_estado_finalizado`, la misma regla que protege la evidencia);
  3. el VSR (informe de validacion) aprobado y sellado en Omega o con estado `approved` (`_doc_lock_state`).
«Documento firmado» es `_doc_lock_state` del tipo: la misma comprobacion que hace `_doc_write` al guardar, adelantada.
"""
CERRADOS = ("closed", "archived", "finalized", "completed")

PROYECTO_CERRADO = "proyecto_cerrado"
DOCUMENTO_FIRMADO = "documento_firmado"
FIRMAS_SIN_DATO = "firmas_sin_dato"
ESTADO_SIN_DATO = "estado_sin_dato"

ESTADO_HTTP = {PROYECTO_CERRADO: 409, DOCUMENTO_FIRMADO: 409, FIRMAS_SIN_DATO: 503, ESTADO_SIN_DATO: 503}
MENSAJES = {
    PROYECTO_CERRADO: "El proyecto está cerrado: ya no se redactan documentos.",
    DOCUMENTO_FIRMADO: "El {doc} ya está firmado o aprobado: no se puede volver a redactar.",
    FIRMAS_SIN_DATO: "No se pudo confirmar con Omega si el {doc} está firmado. Probá de nuevo en unos minutos.",
    ESTADO_SIN_DATO: "No se pudo confirmar el estado del proyecto. Probá de nuevo en unos minutos.",
}


def mensaje(codigo: str, tipo: str = "") -> str:
    return MENSAJES.get(codigo, MENSAJES[ESTADO_SIN_DATO]).format(doc=tipo)


def _lock(S, db, pid, doc_type, fresh):
    row, err = S._doc_resolve(db, pid, doc_type, None)
    return S._doc_lock_state(db, pid, doc_type, None if err else row, fresh=fresh)


def _vsr_posible(db, pid) -> bool:
    """El proyecto tiene (o tuvo enviado a Omega) un VSR: solo entonces puede haber uno sellado alla."""
    return (db.execute("SELECT 1 FROM documents WHERE project_id = ? AND UPPER(doc_type) = 'VSR' LIMIT 1", (pid,)).fetchone() is not None
            or db.execute("SELECT 1 FROM audit_events WHERE project_id = ? AND action = 'sent_to_firmas' AND UPPER(doc_type) = 'VSR' LIMIT 1",
                          (pid,)).fetchone() is not None)


def consultar_firmas(S, db, pid, fresh=False):
    """Solo la consulta a Omega por el VSR (deja el resultado en la cache de estados), si el proyecto tiene o envio un VSR. Para
    adelantarla fuera de una transaccion de escritura; no decide nada."""
    if _vsr_posible(db, pid):
        _lock(S, db, pid, "VSR", fresh)


def del_proyecto(S, db, pid, fresh=False, solo_con_vsr=False, finalizado=None):
    """None si el proyecto esta abierto; si no, el codigo del bloqueo. `solo_con_vsr`: la consulta a Omega por el VSR sellado se hace solo
    si el proyecto tiene o envio un VSR (para el camino de escritura de documentos, que no debe llamar a Omega de mas).
    `fresh`: False = cache vigente, True = consulta en el momento, "cache" = solo la cache (sin red; lo que falta es sin dato).
    `finalizado`: si quien llama ya tiene leido el snapshot guardado, pasa su projectData.finalized y no se vuelve a leer ni parsear."""
    try:
        fila = db.execute("SELECT status FROM projects WHERE id = ?", (pid,)).fetchone()
        if fila is None:
            return ESTADO_SIN_DATO
        if str(fila["status"] or "").strip().lower() in CERRADOS:
            return PROYECTO_CERRADO
        if (S._estado_finalizado(db, pid)["proyecto"] if finalizado is None else finalizado is True):
            return PROYECTO_CERRADO
        if solo_con_vsr and not _vsr_posible(db, pid):
            return None
        lock = _lock(S, db, pid, "VSR", fresh)
        if lock == "aprobado":
            return PROYECTO_CERRADO
        if lock != "libre":
            return FIRMAS_SIN_DATO if lock == "sin_dato" else ESTADO_SIN_DATO
        return None
    except Exception:
        return ESTADO_SIN_DATO


def del_documento(S, db, pid, doc_type, fresh=False):
    """None si el tipo se puede redactar; si no, el codigo del bloqueo. Solo mira el documento (no el proyecto)."""
    try:
        lock = _lock(S, db, pid, doc_type, fresh)
    except Exception:
        return ESTADO_SIN_DATO
    if lock == "libre":
        return None
    return DOCUMENTO_FIRMADO if lock == "aprobado" else FIRMAS_SIN_DATO if lock == "sin_dato" else ESTADO_SIN_DATO


def de(S, db, pid, doc_type, fresh=False):
    """El proyecto manda; despues el documento. None = se puede redactar."""
    return del_proyecto(S, db, pid, fresh) or del_documento(S, db, pid, doc_type, fresh)
