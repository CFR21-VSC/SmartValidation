"""deps.py — Dependencias de FastAPI para autenticación y autorización."""
import hmac

from fastapi import Cookie, Depends, Header, HTTPException, status

from . import config, security
from .db import get_db


def get_current_user(rf_session: str | None = Cookie(default=None)) -> dict:
    payload = security.decode_token(rf_session or "")
    if not payload:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No autenticado")
    # El token en sí es válido (firma + vencimiento) hasta acá, pero eso no basta: hay que
    # confirmar que su nonce sigue vigente en rf_sessions. Sin este chequeo, logout() y el
    # borrado de la sesión anterior en cada login (_issue_session, auth.py) no tenían ningún
    # efecto real -- el token viejo seguía sirviendo hasta su vencimiento natural (12h) sin
    # importar cuántas veces se cerrara sesión o se volviera a loguear desde otro dispositivo
    # (reportado por el usuario 2026-08-31: "permite concurrencia de sesiones del mismo
    # usuario"). Como _issue_session borra la fila de sesión anterior al crear una nueva, este
    # chequeo también hace que solo quede una sesión activa por usuario a la vez.
    # Se suma el chequeo de is_active en la MISMA consulta: desactivar un usuario (sección
    # pedida por el usuario 2026-09-03) tiene que cortarle el acceso al instante, no recién
    # cuando el token de sesión vence solo (hasta 12h más tarde) -- sin esto, is_active=0
    # solo bloqueaba un LOGIN nuevo, no una sesión ya abierta.
    db = get_db()
    row = db.execute(
        "SELECT s.revoked_at, u.is_active FROM rf_sessions s "
        "JOIN rf_users u ON u.username = s.username WHERE s.nonce=?",
        (payload.get("n"),),
    ).fetchone()
    if not row or row["revoked_at"] or not row["is_active"]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No autenticado")
    return payload


def require_drp(user: dict = Depends(get_current_user)) -> dict:
    if user.get("r") != "drp":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requiere rol DRP")
    return user


def require_service_token(x_bridge_key: str = Header(default="")) -> dict:
    """Auth del bridge servicio-a-servicio (router bridge.py) -- NO mira la cookie de
    sesión en absoluto, solo el header X-Bridge-Key. Un usuario logueado (DRP o cliente)
    no tiene forma de autenticarse acá; solo lo puede hacer quien conozca BRIDGE_API_KEY
    (la Suite Documental). Si el server no tiene BRIDGE_API_KEY configurada, rechaza
    siempre -- nunca queda abierto por falta de configuración.
    Devuelve un actor sintético para loguear en el audit trail (log_event/log_system_event
    solo necesitan la clave "u", y usan .get() para el resto)."""
    if not config.BRIDGE_API_KEY or not hmac.compare_digest(x_bridge_key, config.BRIDGE_API_KEY):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No autorizado")
    return {"uid": None, "u": "suite-documental"}


def is_project_owner(row, uid) -> bool:
    """Unico punto donde se decide "es dueno del proyecto": hay hasta dos duenos (titular y
    segundo) con exactamente los mismos permisos. Falla cerrado: sin fila o sin uid, False."""
    if not row or not uid:
        return False
    return uid == row["owner_user_id"] or uid == row["owner2_user_id"]


def project_has_owner(row) -> bool:
    """El proyecto tiene al menos un dueno (titular o segundo)."""
    return bool(row) and (row["owner_user_id"] is not None or row["owner2_user_id"] is not None)


def project_has_active_owner(db, row) -> bool:
    """El proyecto tiene al menos un dueño que hoy puede ejercer como tal: cuenta activa con rol
    drp. Si todos los dueños quedaron inactivos o dejaron de ser DRP (p. ej. por una carrera),
    el proyecto se trata como sin dueño para que el superadmin no pierda la gestión. Es SOLO
    para gestión/listado; ver documentos y firmar siguen dependiendo de is_project_owner."""
    if not project_has_owner(row):
        return False
    ids = [i for i in (row["owner_user_id"], row["owner2_user_id"]) if i is not None]
    marks = ",".join("?" for _ in ids)
    hit = db.execute(
        f"SELECT 1 FROM rf_users WHERE id IN ({marks}) AND is_active=1 AND role='drp' LIMIT 1", tuple(ids)
    ).fetchone()
    return bool(hit)


def is_superadmin_fresh(db, user: dict) -> bool:
    """Nunca confiar en user['sa'] del token para una decisión de autorización real -- queda
    en el token tal como estaba al loguearse, hasta 12h, aunque is_superadmin se revoque
    después en la base (mismo criterio ya establecido para este chequeo puntual en
    sign_approval, ver signatures.py). Se relee siempre fresco de rf_users."""
    row = db.execute("SELECT is_superadmin FROM rf_users WHERE id=?", (user.get("uid"),)).fetchone()
    return bool(row and row["is_superadmin"])


def _has_document_grant(db, user_id: str, project_id: str, doc_type: str) -> bool:
    row = db.execute(
        "SELECT id FROM rf_document_access_grants WHERE user_id=? AND project_id=? AND doc_type=?",
        (user_id, project_id, doc_type),
    ).fetchone()
    return bool(row)


def check_document_access(user: dict, project_id: str, doc_type: str) -> None:
    """DRP ve todo -- salvo que el proyecto sea privado y no sea suyo (rol superadmin, pedido
    del usuario 2026-09-19: "proyectos... que los vea solo yo, ni siquiera otros usuarios
    DRP"). Partner y cliente solo si tienen un grant explícito para ese documento puntual
    (sección 3, Capa 2 — habilitación a nivel documento, no a nivel proyecto); ESE grant
    también es lo que deja entrar a alguien (drp, partner o cliente) a un documento puntual de
    un proyecto privado ajeno -- es la vía explícita de "compartir para firmar" que el dueño
    del proyecto usa a propósito, tiene que pesar más que el bypass de rol drp de abajo.
    404 (no 403) cuando el bloqueo es por privacidad: un 403 confirmaría que el documento
    existe; alguien sin acceso no tiene por qué poder distinguir "no existe" de "existe pero
    es privado de otra persona"."""
    db = get_db()
    proj = db.execute(
        "SELECT is_private, owner_user_id, owner2_user_id FROM rf_projects WHERE id=?", (project_id,)
    ).fetchone()
    is_owner = bool(proj) and is_project_owner(proj, user.get("uid"))
    if proj and proj["is_private"] and not is_owner:
        if not _has_document_grant(db, user.get("uid"), project_id, doc_type):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Documento no encontrado")
        return
    if user.get("r") == "drp":
        return
    if not _has_document_grant(db, user.get("uid"), project_id, doc_type):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No tenés acceso a este documento")


def has_sign_access(user: dict, project_id: str, doc_type: str) -> bool:
    """Versión sin excepción de check_can_sign -- para que el frontend sepa de antemano si
    mostrar las acciones de firma (ver campo `can_sign` en GET .../{doc_type}, documents.py),
    en vez de mostrarlas siempre para cualquier DRP y que el 403 llegue recién al apretar el
    botón (reportado por el usuario 2026-09-23: "entré [sin asignación] y tenía disponible
    todo el menú de firmas... como si nunca hubiera perdido la funcionalidad"). Se asume que
    quien llama YA pasó check_document_access (puede ver el documento) -- acá solo falta el
    criterio más estricto de firma: dueño o grant. El superadministrador no firma documentos
    (separación de funciones): siempre False, releído fresco de la base."""
    db = get_db()
    if is_superadmin_fresh(db, user):
        return False
    proj = db.execute("SELECT owner_user_id, owner2_user_id FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    if proj and is_project_owner(proj, user.get("uid")):
        return True
    return _has_document_grant(db, user.get("uid"), project_id, doc_type)


def check_can_sign(user: dict, project_id: str, doc_type: str) -> None:
    """Como check_document_access, pero para las acciones formales de firma/cierre de revisión
    (sign_review, close_review, sign_approval) -- pedido explícito del usuario 2026-09-23: ser
    DRP alcanza para VER un documento de un proyecto no privado (bypass de rol de
    check_document_access, sin cambios), pero no para FIRMARLO -- necesita una asignación
    (grant) explícita a ese documento puntual, igual que un partner o un cliente. Un DRP puede
    autoasignarse ese grant (es admin, puede otorgárselo a sí mismo desde Usuarios) pero hasta
    que lo haga, no puede firmar. El superadministrador NO firma documentos (separación de
    funciones, roles y proyectos privados): 403 siempre, releído fresco de la base. El dueño de
    un proyecto privado sí puede firmar sin grant. 404 (no 403) para proyecto privado ajeno -- mismo motivo de no
    confirmar existencia que check_document_access; 403 para "sos DRP pero no estás asignado a
    este documento", que no es información sensible (el proyecto ya es visible)."""
    db = get_db()
    proj = db.execute(
        "SELECT is_private, owner_user_id, owner2_user_id FROM rf_projects WHERE id=?", (project_id,)
    ).fetchone()
    is_owner = bool(proj) and is_project_owner(proj, user.get("uid"))
    if proj and proj["is_private"] and not is_owner:
        if not _has_document_grant(db, user.get("uid"), project_id, doc_type):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Documento no encontrado")
    if is_superadmin_fresh(db, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "El superadministrador no firma documentos.")
    if proj and proj["is_private"] and not is_owner:
        return
    if is_owner:
        return
    if not _has_document_grant(db, user.get("uid"), project_id, doc_type):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "No tenés una asignación en este documento -- pedile a un DRP que te otorgue "
            "acceso antes de firmar",
        )


def can_see_ownerless_private(db, user: dict, project_id: str) -> bool:
    """Para LISTAR un proyecto privado SIN dueño (los que nacen por el puente): lo ve un DRP con
    al menos una asignación (grant) en él y el superadministrador (releído fresco de la base,
    nunca del token) para poder asignarlo. Ver un proyecto NO es poder gestionarlo: eso lo
    decide project_manage_state."""
    if user.get("r") != "drp":
        return False
    uid = user.get("uid")
    return is_superadmin_fresh(db, user) or (bool(uid) and has_any_grant_in_project(db, uid, project_id))


def is_ownerless_private(db, project_id: str) -> bool:
    row = db.execute("SELECT is_private, owner_user_id, owner2_user_id FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    return bool(row) and bool(row["is_private"]) and not project_has_active_owner(db, row)


def project_manage_state(db, user: dict, project_id: str) -> str:
    """¿Puede esta persona GESTIONAR el proyecto (cerrar, reabrir, archivar, borrar, renombrar,
    marca, reordenar, cargar/borrar/reabrir/enviar documentos, ver quién tiene acceso, auditoría
    y libro del proyecto)? Devuelve "ok", "hidden" (404: ni se entera de que existe) o
    "denied" (403: ve el proyecto, pero no le corresponde gestionarlo).
      - sin fila o público: "ok" (como siempre, cualquier DRP).
      - privado CON dueño: solo el dueño; los demás "hidden".
      - privado SIN dueño: solo el superadministrador (fresco); un DRP con alguna asignación es
        "denied" (la asignación le da trabajo sobre SUS documentos, no gestión); sin asignación
        "hidden"."""
    row = db.execute(
        "SELECT is_private, owner_user_id, owner2_user_id FROM rf_projects WHERE id=?", (project_id,)
    ).fetchone()
    if not row or not row["is_private"]:
        return "ok"
    uid = user.get("uid")
    if project_has_active_owner(db, row):
        return "ok" if is_project_owner(row, uid) else "hidden"
    if user.get("r") == "drp" and is_superadmin_fresh(db, user):
        return "ok"
    if uid and has_any_grant_in_project(db, uid, project_id):
        return "denied"
    return "hidden"


def assert_owner_if_private(db, user: dict, project_id: str) -> None:
    """Para endpoints exclusivos de DRP a nivel PROYECTO, sin mecanismo de grant propio
    (renombrar, cerrar/archivar/borrar, marca del partner, audit-log, libro compilado, listado
    de accesos otorgados, orden de documentos, cargar/borrar/enviar documentos): un proyecto
    privado es invisible incluso para otro DRP que no sea su dueño (404, no confirmar
    existencia). En un privado SIN dueño (nacido por el puente) gestiona solo el
    superadministrador; quien tiene una asignación lo ve pero recibe 403. Ver
    project_manage_state."""
    estado = project_manage_state(db, user, project_id)
    if estado == "hidden":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proyecto no encontrado")
    if estado == "denied":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Solo el superadministrador o el dueño del proyecto pueden hacer esto.",
        )


def assert_can_assign_in_project(db, user: dict, project_id: str) -> None:
    """Quién puede dar o quitar asignaciones (grants) en un proyecto. Público: cualquier DRP,
    como siempre. Privado: solo su dueño o el superadministrador (fresco de la base) -- un DRP
    con asignación NO puede asignar a otros ni autoasignarse más documentos. 404 con el MISMO
    cuerpo "Proyecto no encontrado" para uno privado ajeno y para uno que no existe (sin fila
    en rf_projects ni documentos): nunca se revela que un proyecto privado existe."""
    row = db.execute(
        "SELECT is_private, owner_user_id, owner2_user_id FROM rf_projects WHERE id=?", (project_id,)
    ).fetchone()
    if row is None:
        if not db.execute("SELECT 1 FROM rf_documents WHERE project_id=? LIMIT 1", (project_id,)).fetchone():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Proyecto no encontrado")
        return  # documentos viejos sin fila de proyecto (la migración de arranque los vuelve privados)
    if row["is_private"] and not is_project_owner(row, user.get("uid")) and not is_superadmin_fresh(db, user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proyecto no encontrado")


def has_any_grant_in_project(db, user_id: str, project_id: str) -> bool:
    """¿Tiene este usuario AL MENOS UN documento otorgado en este proyecto? Rol "partner"
    (2026-09-19, pedido del usuario -- una empresa que colabora activamente en el proyecto,
    ej. EMARA, sin ser DRP): a diferencia de cliente, un partner con acceso a cualquier
    documento del proyecto ve el dossier/estado COMPLETO de ese proyecto, no solo sus
    documentos puntuales -- usado por get_dossier (projects.py)."""
    row = db.execute(
        "SELECT 1 FROM rf_document_access_grants WHERE user_id=? AND project_id=? LIMIT 1",
        (user_id, project_id),
    ).fetchone()
    return bool(row)


def ensure_project_active(db, project_id: str) -> None:
    """Bloquea escritura (cargar/corregir/firmar) en proyectos cerrados o archivados —
    fase 5. Un proyecto sin fila propia todavía (nunca se creó) se trata como activo:
    sigue sin existir un endpoint de "crear proyecto" separado (sección 4)."""
    row = db.execute("SELECT status FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    if row and row["status"] != "active":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"El proyecto está {row['status']} — no admite cambios",
        )
