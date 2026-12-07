"""
routers/users.py — Alta de usuarios, invitaciones y accesos a documentos.

Todo este router es exclusivo de DRP (require_drp): capa 2 del diseño —
"solo DRP invita, solo DRP decide qué documento ve cada invitado".
"""
import re
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
import unicodedata

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .. import config, email_resend, security
from ..audit import log_system_event
from ..db import FOR_SHARE, FOR_UPDATE, get_db, translate_db_error
from ..deps import assert_can_assign_in_project, is_project_owner, is_superadmin_fresh, require_drp
from .projects import release_owner_projects

router = APIRouter(prefix="/users", tags=["users"])

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,40}$")


class CreateUserBody(BaseModel):
    username: str
    email: EmailStr
    display_name: str
    role: str  # 'drp' | 'partner' | 'cliente'


class GrantBody(BaseModel):
    project_id: str
    doc_type: str


def _invite_link_for(db, user: dict, invite_link: str) -> dict:
    """El link de activación solo vuelve en la respuesta si quien lo pidió es el
    superadministrador (2026-10-03). Con ese link se define la contraseña Y el PIN de firma
    de la cuenta: devolvérselo a cualquier DRP le permitía activar la cuenta de un externo,
    elegirle el PIN y firmar en su nombre. El resto de DRP depende del mail automático -- si
    el envío no está configurado, tiene que pedirle el link al superadministrador."""
    if is_superadmin_fresh(db, user):
        return {"invite_link": invite_link}
    return {"invite_link": None}


@router.post("")
def create_user(body: CreateUserBody, user: dict = Depends(require_drp)):
    if body.role not in ("drp", "partner", "cliente"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "role debe ser 'drp', 'partner' o 'cliente'")
    # .lower() -- 2026-09-23, pedido del usuario: "el sistema debe unir todo sea mayúsculas
    # minúsculas, el nombre de usuario no debe ser duplicable" -- antes "Fbongiovanni",
    # "fbongiovanni" y "fBONgiovanni" se guardaban como tres cuentas distintas. Se normaliza
    # SIEMPRE a minúscula al guardar, así el resto del sistema (login, sesiones, etc.) puede
    # seguir comparando con = simple una vez migrados los datos viejos (_migrate_normalize_
    # usernames_lowercase en db.py) -- LOWER() en el chequeo de abajo es además una segunda
    # red de seguridad por si quedara algún dato legado sin migrar.
    username = body.username.strip().lower()
    if not _USERNAME_RE.match(username):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "El usuario debe tener 3-40 caracteres: letras, números, punto, guión o guión bajo",
        )

    db = get_db()
    # Se guarda SIEMPRE en minuscula y la unicidad se comprueba sin distinguir mayusculas; el
    # UNIQUE exacto de la columna cubre la carrera entre dos altas/ediciones simultaneas porque
    # ambas escriben la forma normalizada. (No se agrega indice sobre LOWER(email): una base con
    # correos legados que difieren solo en mayusculas haria fallar la migracion.)
    email = str(body.email).strip().lower()
    existing_email = db.execute("SELECT id FROM rf_users WHERE LOWER(email)=?", (email,)).fetchone()
    if existing_email:
        raise HTTPException(status.HTTP_409_CONFLICT, "Ya existe un usuario con ese email")
    existing_username = db.execute("SELECT id FROM rf_users WHERE LOWER(username)=?", (username,)).fetchone()
    if existing_username:
        raise HTTPException(status.HTTP_409_CONFLICT, "Ya existe un usuario con ese nombre de usuario")

    now = time.time()
    user_id = str(uuid.uuid4())
    try:
        db.execute(
            "INSERT INTO rf_users (id, username, email, display_name, role, is_active, "
            "created_by, created_at, updated_at) VALUES (?,?,?,?,?,0,?,?,?)",
            (user_id, username, email, body.display_name, body.role, user["u"], now, now),
        )

        token = security.issue_invite(db, user_id, now, config.INVITE_TTL_H * 3600)
        db.commit()
    except Exception as exc:
        out = translate_db_error(exc, unique=(status.HTTP_409_CONFLICT, "Ya existe un usuario con ese email o nombre de usuario"))
        if out is None:
            raise
        raise out from exc

    # Ronda 20 (2026-09-21): token en el fragmento (#), no en el query string -- un fragmento
    # nunca se manda al servidor, así que no queda expuesto en logs de acceso/proxy ni en el
    # header Referer de pedidos posteriores (a diferencia de ?token=, que sí viaja en la
    # request line). invite.html acepta igual el viejo ?token= como fallback.
    invite_link = f"{config.APP_BASE_URL}/app/invite.html#token={token}"
    email_resend.send_invite_email(body.email, body.display_name, invite_link)

    log_system_event(user, "user_created", f"{user['u']} creó el usuario {body.email} ({body.role})")
    # send_invite_email es fire-and-forget (thread daemon) — no hay forma sincrónica de
    # saber si Resend efectivamente lo entregó. Lo único que se puede confirmar acá es si
    # el envío automático está configurado en este servicio; si no lo está, el frontend debe
    # avisar que hay que mandar el link a mano en vez de decir "invitación enviada" en falso.
    return {
        "ok": True, "user_id": user_id,
        "email_configured": bool(config.RESEND_API_KEY),
        **_invite_link_for(db, user, invite_link),
    }


@router.get("")
def list_users(user: dict = Depends(require_drp)):
    """Un usuario superadmin (pedido del usuario, 2026-09-19: "ellos no deberían ver mi
    usuario superadministrador") queda oculto de este listado para cualquier DRP que no sea
    superadmin él mismo -- ni username, ni email, ni el flag. Antes esta consulta devolvía
    literalmente todas las filas sin ningún filtro."""
    db = get_db()
    query = (
        "SELECT id, username, email, display_name, role, is_active, is_superadmin, pin_set, "
        "created_at, last_login FROM rf_users"
    )
    if not is_superadmin_fresh(db, user):
        query += " WHERE is_superadmin=0"
    query += " ORDER BY created_at DESC"
    rows = db.execute(query).fetchall()
    return {"ok": True, "users": [dict(r) for r in rows]}


def _assert_target_not_hidden_superadmin(db, requester: dict, target: dict) -> None:
    """Ocultar la fila en list_users no alcanza si el ID igual se puede usar a mano contra
    deactivate/reactivate/reset-credentials -- un DRP que consiga el id de otra forma (o lo
    adivine) podría desactivar o resetear la cuenta del superadmin sin verla nunca en la
    lista. 404, no 403, mismo motivo que en todos los demás chequeos de privacidad de esta
    ronda: no confirmar que existe."""
    if target["is_superadmin"] and not is_superadmin_fresh(db, requester):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")


def _revoke_active_sessions(db, username: str) -> None:
    db.execute(
        "UPDATE rf_sessions SET revoked_at=? WHERE username=? AND revoked_at IS NULL",
        (time.time(), username),
    )


@router.patch("/{user_id}/deactivate")
def deactivate_user(user_id: str, user: dict = Depends(require_drp)):
    """Desactiva sin borrar nada -- accesos y firmas quedan intactos por si la persona
    vuelve a trabajar con DRP más adelante (pedido explícito del usuario 2026-09-03:
    "eliminar perfiles (o desactivar mejor y reactivar...)"). Corta cualquier sesión ya
    abierta al instante (ver get_current_user en deps.py) -- no alcanza con solo bloquear
    logins nuevos."""
    db = get_db()
    target = db.execute("SELECT username, display_name, email, is_superadmin, is_active FROM rf_users WHERE id=?", (user_id,)).fetchone()
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
    _assert_target_not_hidden_superadmin(db, user, target)
    if target["username"] == user["u"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No podés desactivar tu propia cuenta")
    # El chequeo de "no desactivar al último superadmin activo" que vivía acá (contar otros
    # superadmin activos, bloquear si daba 0) quedó como código muerto con el filtro de arriba
    # (2026-09-19): para llegar hasta acá, quien actúa ya tuvo que pasar
    # _assert_target_not_hidden_superadmin, o sea YA es superadmin activo y distinto del
    # target (el self-check de arriba lo garantiza) -- por construcción, ese actor siempre
    # cuenta como "otro superadmin activo", así que el conteo nunca podía dar 0. La única
    # combinación que lo hacía disparar en la práctica (un DRP no-superadmin desactivando al
    # único superadmin) ahora ni siquiera llega hasta acá -- corta antes, oculto como si no
    # existiera.
    # Una sola transaccion: desactivar + quitarlo como dueño de proyectos (el otro dueño, o el
    # superadmin si no queda ninguno, vuelve a poder gestionarlos) + auditoria.
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("UPDATE rf_users SET is_active=0, updated_at=? WHERE id=?", (time.time(), user_id))
        _revoke_active_sessions(db, target["username"])
        target_label = target["display_name"] or target["email"]
        release_owner_projects(db, user, user_id, target["username"])
        log_system_event(user, "user_deactivated", f"{user['u']} desactivó a {target_label}", commit=False)
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(exc)
        if out is None:
            raise
        raise out from exc
    return {"ok": True}


@router.patch("/{user_id}/reactivate")
def reactivate_user(user_id: str, user: dict = Depends(require_drp)):
    db = get_db()
    target = db.execute("SELECT display_name, email, is_superadmin FROM rf_users WHERE id=?", (user_id,)).fetchone()
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
    _assert_target_not_hidden_superadmin(db, user, target)

    db.execute("UPDATE rf_users SET is_active=1, updated_at=? WHERE id=?", (time.time(), user_id))
    db.commit()

    target_label = target["display_name"] or target["email"]
    log_system_event(user, "user_reactivated", f"{user['u']} reactivó a {target_label}")
    return {"ok": True}


class UpdateRoleBody(BaseModel):
    role: str  # 'drp' | 'partner' | 'cliente'


@router.patch("/{user_id}/role")
def update_role(user_id: str, body: UpdateRoleBody, user: dict = Depends(require_drp)):
    """El rol quedaba fijo para siempre desde la creación -- pedido del usuario, 2026-09-23:
    "ahora es cliente, pero mañana puede ser partner". Mismas protecciones que ya existen
    para desactivar/eliminar: no tocar al superadmin oculto, no tocar la propia cuenta, y acá
    además no dejar sin ningún DRP activo al sistema (a diferencia de desactivar, esto SÍ
    puede sacarle el rol drp a alguien sin que se note hasta que ya no quede nadie con
    permisos de administración)."""
    if body.role not in ("drp", "partner", "cliente"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "role debe ser 'drp', 'partner' o 'cliente'")

    db = get_db()
    target = db.execute(
        "SELECT username, display_name, email, role, is_superadmin, is_active FROM rf_users WHERE id=?",
        (user_id,),
    ).fetchone()
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
    _assert_target_not_hidden_superadmin(db, user, target)
    if target["username"] == user["u"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No podés cambiar tu propio rol")
    if target["is_superadmin"] and body.role != "drp":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El superadministrador no puede tener un rol distinto de DRP")

    if target["role"] == "drp" and target["is_active"] and body.role != "drp":
        remaining = db.execute(
            "SELECT COUNT(*) AS n FROM rf_users WHERE role='drp' AND is_active=1 AND id != ?",
            (user_id,),
        ).fetchone()["n"]
        if remaining == 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se puede cambiar el rol del último DRP activo")

    old_role = target["role"]
    target_label = target["display_name"] or target["email"]
    # Una cuenta que deja de ser DRP no puede seguir siendo dueña: se la quita en la misma
    # transaccion (el otro dueño o el superadmin recupera la gestion).
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("UPDATE rf_users SET role=?, updated_at=? WHERE id=?", (body.role, time.time(), user_id))
        if body.role != "drp":
            release_owner_projects(db, user, user_id, target["username"])
        log_system_event(
            user, "user_role_changed",
            f"{user['u']} cambió el rol de {target_label} de '{old_role}' a '{body.role}'",
            commit=False,
        )
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(exc)
        if out is None:
            raise
        raise out from exc
    return {"ok": True, "role": body.role}


@router.delete("/{user_id}")
def delete_user(user_id: str, user: dict = Depends(require_drp)):
    """Borrado duro -- distinto de deactivate (arriba), que es la vía preferida para
    cuentas reales (pedido explícito del usuario 2026-09-03, ver deactivate_user). Este
    endpoint existe puntualmente para poder limpiar cuentas de prueba (QA/testing,
    2026-09-21) sin dejar basura permanente en el listado de usuarios.

    Reservado a superadmin y bloqueado si la cuenta ya firmó algo: rf_review_signatures/
    rf_approval_signers guardan user_id sin FK dura (y con username/display_name_at_signing
    ya snapshoteados) precisamente para sobrevivir sin la fila viva de rf_users, así que
    técnicamente no se pierde evidencia de firma -- pero igual preferimos no borrar la
    entidad de alguien que firmó algo real; para esos casos, desactivar."""
    db = get_db()
    if not is_superadmin_fresh(db, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el superadministrador puede eliminar usuarios")

    target = db.execute(
        "SELECT id, username, display_name, email, is_superadmin, role, is_active FROM rf_users WHERE id=?",
        (user_id,),
    ).fetchone()
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
    _assert_target_not_hidden_superadmin(db, user, target)
    if target["username"] == user["u"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No podés eliminar tu propia cuenta")

    has_signed = db.execute(
        "SELECT 1 FROM rf_review_signatures WHERE user_id=? "
        "UNION SELECT 1 FROM rf_approval_signers WHERE user_id=?",
        (user_id, user_id),
    ).fetchone()
    if has_signed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Esta cuenta ya firmó al menos un documento -- no se puede eliminar. Usá Desactivar para conservar la trazabilidad.",
        )

    if target["role"] == "drp" and target["is_active"]:
        remaining = db.execute(
            "SELECT COUNT(*) AS n FROM rf_users WHERE role='drp' AND is_active=1 AND id != ?",
            (user_id,),
        ).fetchone()["n"]
        if remaining == 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se puede eliminar el último usuario DRP activo")

    target_label = target["display_name"] or target["email"]
    _revoke_active_sessions(db, target["username"])
    # rf_document_access_grants tiene ON DELETE CASCADE sobre user_id -- se limpia solo.
    db.execute("BEGIN IMMEDIATE")
    try:
        # Antes de borrar la cuenta (para poder rotular el nombre en la auditoria): sus
        # proyectos pasan al otro dueño o quedan sin dueño, en la misma transaccion.
        release_owner_projects(db, user, user_id, target["username"])
        db.execute("DELETE FROM rf_signature_consent WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM rf_users WHERE id=?", (user_id,))
        log_system_event(
            user, "user_deleted", f"{user['u']} eliminó al usuario {target_label} ({target['role']})", commit=False,
        )
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(exc)
        if out is None:
            raise
        raise out from exc
    return {"ok": True}


class UpdateProfileBody(BaseModel):
    """Solo correo y nombre visible. Cualquier otro campo (username, rol, flags) se rechaza."""
    model_config = ConfigDict(extra="forbid")
    email: EmailStr | None = None
    display_name: str | None = Field(default=None, max_length=200)

    @field_validator("display_name")
    @classmethod
    def _clean_display_name(cls, v):
        if v is None:
            return None
        if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in v):
            raise ValueError("caracteres no permitidos")
        v = v.strip()
        if not v:
            raise ValueError("el nombre no puede quedar vacío")
        return v


@router.patch("/{user_id}/profile")
def update_profile(user_id: str, body: UpdateProfileBody, user: dict = Depends(require_drp)):
    """Edita correo y/o nombre visible de una cuenta. SOLO superadmin (releido fresco). No toca
    username, rol ni flags, ni el nombre ya congelado en firmas hechas (display_name_at_signing).
    Correo unico sin distinguir mayusculas (409). Audita anterior y nuevo."""
    db = get_db()
    if not is_superadmin_fresh(db, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el superadministrador puede editar perfiles")
    if body.email is None and body.display_name is None:
        raise HTTPException(422, "Indicá email y/o display_name")
    db.execute("BEGIN IMMEDIATE")
    try:
        target = db.execute(
            "SELECT username, email, display_name FROM rf_users WHERE id=?" + FOR_UPDATE, (user_id,)
        ).fetchone()
        if not target:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
        new_email = str(body.email).strip().lower() if body.email is not None else target["email"]
        new_name = body.display_name if body.display_name is not None else target["display_name"]
        if body.email is not None:
            clash = db.execute(
                "SELECT id FROM rf_users WHERE LOWER(email)=? AND id != ?", (new_email.lower(), user_id)
            ).fetchone()
            if clash:
                raise HTTPException(status.HTTP_409_CONFLICT, "Ya existe un usuario con ese email")
        changed = (new_email, new_name) != (target["email"], target["display_name"])
        if changed:
            db.execute(
                "UPDATE rf_users SET email=?, display_name=?, updated_at=? WHERE id=?",
                (new_email, new_name, time.time(), user_id),
            )
            log_system_event(
                user, "user_profile_changed",
                f"{user['u']} editó el perfil de {target['username']}. "
                f"Anterior: correo {target['email']}, nombre {target['display_name']}. "
                f"Nuevo: correo {new_email}, nombre {new_name}",
                commit=False,
            )
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(
            exc, unique=(status.HTTP_409_CONFLICT, "Ya existe un usuario con ese email"))
        if out is None:
            raise
        raise out from exc
    return {"ok": True, "changed": changed}


@router.post("/{user_id}/reset-credentials")
def reset_credentials(user_id: str, user: dict = Depends(require_drp)):
    """Cubre dos pedidos del usuario a la vez, porque son mecánicamente lo mismo (un link
    nuevo de rf_invites para terminar de configurar la cuenta): "resetear la contraseña" de
    alguien que ya activó su cuenta, y "reenviar invitación" si la original venció sin
    usarse. Invalida la contraseña actual (si tenía) y cualquier sesión abierta al instante
    -- y cualquier link anterior que siguiera pendiente muere en el mismo acto
    (security.issue_invite), haya sido usado o no."""
    db = get_db()
    target = db.execute(
        "SELECT username, email, display_name, is_superadmin FROM rf_users WHERE id=?", (user_id,)
    ).fetchone()
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
    _assert_target_not_hidden_superadmin(db, user, target)

    now = time.time()
    db.execute("UPDATE rf_users SET password_hash=NULL, updated_at=? WHERE id=?", (now, user_id))
    _revoke_active_sessions(db, target["username"])

    token = security.issue_invite(db, user_id, now, config.INVITE_TTL_H * 3600)
    db.commit()

    # Ronda 20 (2026-09-21): token en el fragmento (#), no en el query string -- un fragmento
    # nunca se manda al servidor, así que no queda expuesto en logs de acceso/proxy ni en el
    # header Referer de pedidos posteriores (a diferencia de ?token=, que sí viaja en la
    # request line). invite.html acepta igual el viejo ?token= como fallback.
    invite_link = f"{config.APP_BASE_URL}/app/invite.html#token={token}"
    email_resend.send_credentials_reset_email(target["email"], target["display_name"], invite_link)

    target_label = target["display_name"] or target["email"]
    log_system_event(user, "credentials_reset", f"{user['u']} generó un nuevo link de acceso para {target_label}")
    return {
        "ok": True,
        "email_configured": bool(config.RESEND_API_KEY),
        **_invite_link_for(db, user, invite_link),
    }


def _assert_target_not_superadmin(target) -> None:
    if target["is_superadmin"]:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "El superadministrador no recibe asignaciones de firma.",
        )



def _asegurar_proyecto_vivo(db, project_id: str) -> None:
    """Dentro de una transacción: toma la fila del proyecto FOR SHARE y comprueba que sigue existiendo (o que
    tiene documentos, para los viejos sin fila de proyecto). Si lo borraron en el medio -> 404 sin insertar."""
    fila = db.execute("SELECT id FROM rf_projects WHERE id=?" + FOR_SHARE, (project_id,)).fetchone()
    if fila is None and not db.execute(
        "SELECT 1 FROM rf_documents WHERE project_id=? LIMIT 1", (project_id,)
    ).fetchone():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proyecto no encontrado")


@router.post("/{user_id}/grants")
def grant_document_access(user_id: str, body: GrantBody, user: dict = Depends(require_drp)):
    """Asigna un documento. Proyecto privado: solo su dueño o el superadministrador (404
    "Proyecto no encontrado" para cualquier otro, idéntico al de un proyecto inexistente). El
    superadministrador no recibe asignaciones (separación de funciones)."""
    db = get_db()
    target = db.execute("SELECT display_name, email, is_superadmin FROM rf_users WHERE id=?", (user_id,)).fetchone()
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
    _assert_target_not_hidden_superadmin(db, user, target)
    _assert_target_not_superadmin(target)
    assert_can_assign_in_project(db, user, body.project_id)

    now = time.time()
    # Transacción con la fila del proyecto FOR SHARE: un borrado de proyecto concurrente no puede dejar esta
    # asignación huérfana (que reviviría si se vuelve a crear un proyecto con el mismo id).
    db.execute("BEGIN IMMEDIATE")
    try:
        _asegurar_proyecto_vivo(db, body.project_id)
        cur = db.execute(
            "INSERT OR IGNORE INTO rf_document_access_grants "
            "(user_id, project_id, doc_type, granted_by, granted_at) VALUES (?,?,?,?,?)",
            (user_id, body.project_id, body.doc_type, user["u"], now),
        )
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(exc)
        if out is None:
            raise
        raise out from exc
    if cur.rowcount:  # ya tenía este acceso -> no volver a notificar
        doc_link = f"{config.APP_BASE_URL}/app/review.html?project={body.project_id}&doc={body.doc_type}"
        email_resend.send_access_granted_email(
            target["email"], target["display_name"], body.project_id, body.doc_type, doc_link,
        )
    target_label = target["display_name"] or target["email"]
    log_system_event(
        user, "grant_created",
        f"{user['u']} otorgó a {target_label} acceso a {body.project_id}/{body.doc_type}",
        project_id=body.project_id, doc_type=body.doc_type,
    )
    return {"ok": True}


class BulkGrantBody(BaseModel):
    project_id: str


@router.post("/{user_id}/grants/bulk-project")
def grant_all_project_documents(user_id: str, body: BulkGrantBody, user: dict = Depends(require_drp)):
    """Otorga acceso a TODOS los documentos de un proyecto de una sola vez -- pedido del
    usuario, 2026-09-23: "al dar acceso a los documentos tengo que dar uno por uno, lo ideal
    seria dar todos juntos". Mismo INSERT OR IGNORE que grant_document_access, documento por
    documento (salteando los que ya tenía), pero sin el email individual por cada uno -- un
    proyecto con 15-20 documentos mandaría esa misma cantidad de mails de una, que es spam
    para lo que en la práctica es una sola acción del DRP."""
    db = get_db()
    target = db.execute("SELECT display_name, email, is_superadmin FROM rf_users WHERE id=?", (user_id,)).fetchone()
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
    _assert_target_not_hidden_superadmin(db, user, target)
    _assert_target_not_superadmin(target)
    # La privacidad se chequea ANTES que "tiene documentos": un privado ajeno (con o sin
    # documentos) y un proyecto inexistente responden lo mismo.
    assert_can_assign_in_project(db, user, body.project_id)

    doc_rows = db.execute(
        "SELECT doc_type FROM rf_documents WHERE project_id=?", (body.project_id,)
    ).fetchall()
    if not doc_rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proyecto no encontrado")

    now = time.time()
    granted = 0
    db.execute("BEGIN IMMEDIATE")
    try:
        _asegurar_proyecto_vivo(db, body.project_id)
        for r in doc_rows:
            cur = db.execute(
                "INSERT OR IGNORE INTO rf_document_access_grants "
                "(user_id, project_id, doc_type, granted_by, granted_at) VALUES (?,?,?,?,?)",
                (user_id, body.project_id, r["doc_type"], user["u"], now),
            )
            if cur.rowcount:
                granted += 1
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(exc)
        if out is None:
            raise
        raise out from exc

    target_label = target["display_name"] or target["email"]
    log_system_event(
        user, "grant_bulk_created",
        f"{user['u']} otorgó a {target_label} acceso a {granted} documento(s) nuevo(s) de {body.project_id} "
        f"(proyecto completo, {len(doc_rows)} documento(s) en total)",
        project_id=body.project_id,
    )
    return {"ok": True, "granted": granted, "total_documents": len(doc_rows)}


@router.get("/{user_id}/grants")
def list_grants(user_id: str, user: dict = Depends(require_drp)):
    db = get_db()
    rows = db.execute(
        "SELECT id, project_id, doc_type, granted_by, granted_at "
        "FROM rf_document_access_grants WHERE user_id=? ORDER BY granted_at DESC",
        (user_id,),
    ).fetchall()
    # Se omiten las asignaciones de proyectos privados donde quien consulta no es dueño ni
    # superadmin: listarlas revelaría que esos proyectos existen.
    privados = {
        r["id"]: r
        for r in db.execute(
            "SELECT id, owner_user_id, owner2_user_id FROM rf_projects WHERE is_private=1"
        ).fetchall()
    }
    ve_todo = is_superadmin_fresh(db, user)
    visibles = [
        r for r in rows
        if ve_todo or r["project_id"] not in privados or is_project_owner(privados[r["project_id"]], user.get("uid"))
    ]
    return {"ok": True, "grants": [dict(r) for r in visibles]}


@router.delete("/{user_id}/grants/{grant_id}")
def revoke_grant(user_id: str, grant_id: int, user: dict = Depends(require_drp)):
    db = get_db()
    grant = db.execute(
        "SELECT g.project_id, g.doc_type, u.display_name, u.email FROM rf_document_access_grants g "
        "JOIN rf_users u ON u.id = g.user_id WHERE g.id=? AND g.user_id=?",
        (grant_id, user_id),
    ).fetchone()
    if grant:
        # Quitar una asignación en un privado exige ser su dueño o superadmin (404 si no).
        assert_can_assign_in_project(db, user, grant["project_id"])
    db.execute(
        "DELETE FROM rf_document_access_grants WHERE id=? AND user_id=?",
        (grant_id, user_id),
    )
    db.commit()
    if grant:
        target_label = grant["display_name"] or grant["email"]
        log_system_event(
            user, "grant_revoked",
            f"{user['u']} revocó a {target_label} el acceso a {grant['project_id']}/{grant['doc_type']}",
            project_id=grant["project_id"], doc_type=grant["doc_type"],
        )
    return {"ok": True}
