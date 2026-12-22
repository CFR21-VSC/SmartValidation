"""
routers/projects.py — Listado + ciclo de vida de proyectos (fase 5).

Un proyecto sigue sin "crearse" explícitamente (sección 4) — aparece la primera
vez que se carga un documento bajo ese project_id (ver ensure_project, llamado
desde documents.load_document). Lo que sí es nuevo acá es que ese proyecto
implícito ahora tiene estado propio: activo / cerrado / archivado / eliminado.
"""
import re
import time

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict

from ..audit import log_system_event
from ..db import FOR_SHARE, FOR_UPDATE, get_db, translate_db_error
from ..deps import assert_owner_if_private, can_see_ownerless_private, get_current_user, has_any_grant_in_project, is_project_owner, is_superadmin_fresh, project_has_active_owner, require_drp
from ..doc_order import sort_docs


def has_signature_evidence(db, document_id: str) -> bool:
    """¿Existe alguna firma real (activa o invalidada) para este documento? Compartida entre
    delete_document (documents.py) y delete_project (acá abajo) -- Codex encontró (tercera
    devolución, 2026-09-19) que delete_project no aplicaba esta protección en absoluto, solo
    chequeaba `locked`, así que un proyecto con un documento con firma de revisión activa se
    borraba entero y la cascada se llevaba la firma puesta.

    rf_review_signatures: toda fila representa una firma YA emitida (sign_review solo inserta
    al firmar, nunca antes) -- no necesita filtro extra. rf_approval_signers es distinto: una
    fila existe desde que se DESIGNA un firmante al crear la ronda, con signed_at NULL hasta
    que esa persona realmente firma -- una ronda configurada pero sin firmar todavía no es
    evidencia de firma electrónica y no debe bloquear el borrado (precisión pedida por Codex
    en la misma devolución)."""
    has_review_sig = db.execute(
        "SELECT 1 FROM rf_review_signatures WHERE document_id=? LIMIT 1", (document_id,)
    ).fetchone()
    if has_review_sig:
        return True
    has_approval_sig = db.execute(
        "SELECT 1 FROM rf_approval_signers sig JOIN rf_approval_rounds rnd ON rnd.id = sig.round_id "
        "WHERE rnd.document_id=? AND sig.signed_at IS NOT NULL LIMIT 1", (document_id,)
    ).fetchone()
    return bool(has_approval_sig)


# F-04 (informe de simulación adversarial 2026-09-23): alias fijado a la función real en
# tiempo de definición, no al nombre del módulo. delete_project/delete_document (documents.py)
# lo usan para el re-chequeo final DENTRO de la transacción con lock de escritura ya tomado
# (BEGIN IMMEDIATE) -- ese re-chequeo tiene que quedar aislado de cualquier cosa que pueda
# estar enganchada al nombre público `has_signature_evidence` en tiempo de ejecución. Si el
# re-chequeo reentrara ahí y ese código intentara abrir su propia transacción de escritura,
# quedaría esperando indefinidamente un lock que esta misma llamada no va a soltar hasta que
# esa reentrada termine -- auto-deadlock. El chequeo previo (fuera del lock, fail-fast) sigue
# usando el nombre público sin problema.
_has_signature_evidence_locked = has_signature_evidence


def _assert_project_deletable(db, project_id: str, *, evidence_check) -> list[str]:
    """Levanta 409 si el proyecto no se puede borrar (documento sellado o con evidencia de
    firma). Devuelve el doc_type de todos los documentos del proyecto. Se llama dos veces
    desde delete_project: una vez fuera de cualquier transacción (fail-fast, con el chequeo
    público) y otra vez fresca, adentro del BEGIN IMMEDIATE (con `_has_signature_evidence_locked`,
    ver nota arriba) -- misma lógica, una sola fuente de verdad para el mensaje y el criterio.

    `evidence_check` no tiene default a propósito: si lo tuviera, Python lo fijaría UNA vez al
    definir esta función (import time), capturando el objeto función de ese momento -- daría
    igual qué esté enganchado después en `has_signature_evidence`. Pasarlo siempre explícito
    en el call site hace que se resuelva recién ahí, en cada llamada."""
    locked = db.execute(
        "SELECT doc_type FROM rf_documents WHERE project_id=? AND locked=1", (project_id,)
    ).fetchall()
    if locked:
        types = ", ".join(r["doc_type"] for r in locked)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"No se puede eliminar: tiene documento(s) sellado(s) ({types})",
        )
    all_docs = db.execute(
        "SELECT id, doc_type FROM rf_documents WHERE project_id=?", (project_id,)
    ).fetchall()
    con_firmas = [d["doc_type"] for d in all_docs if evidence_check(db, d["id"])]
    if con_firmas:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "No se puede eliminar: documento(s) con firmas registradas (" + ", ".join(con_firmas) + ") "
            "-- conservan evidencia de firma electrónica, el proyecto entero no se puede borrar "
            "mientras existan (tampoco eliminándolos uno por uno: delete_document aplica el mismo "
            "bloqueo)",
        )
    return [d["doc_type"] for d in all_docs]


router = APIRouter(prefix="/projects", tags=["projects"])

# Sin prefijo /projects — es el audit trail de sistema UNIFICADO, cruzando todos los
# proyectos a la vez (confirmado por el usuario 2026-08-30: "no lo logro ver si no estoy
# dentro de un proyecto"). El endpoint scoped por proyecto (/projects/{id}/audit-log) sigue
# existiendo para cuando sí importa filtrar por uno solo.
audit_router = APIRouter(tags=["audit"])


def find_auto_owner(db, sender_email: str | None) -> dict | None:
    """Dueno automatico por correo (solo al CREAR un proyecto por el puente): devuelve la cuenta
    activa, rol drp y NO superadmin cuyo correo coincide EXACTAMENTE (en minuscula) con el del
    remitente; None en cualquier otro caso (sin correo, sin coincidencia, ambiguo, inactiva,
    superadmin, partner/cliente). Falla cerrado: ante la duda, proyecto sin dueno."""
    if not sender_email or not isinstance(sender_email, str):
        return None
    email = sender_email.strip().lower()
    if not email:
        return None
    rows = db.execute(
        "SELECT id, username, role, is_active, is_superadmin FROM rf_users WHERE LOWER(email)=?" + FOR_SHARE,
        (email,)
    ).fetchall()
    if len(rows) != 1:
        return None
    r = rows[0]
    if r["role"] != "drp" or not r["is_active"] or r["is_superadmin"]:
        return None
    return {"id": r["id"], "username": r["username"]}


def confirmed_auto_owner(db, project_id: str, auto_owner: dict | None) -> dict | None:
    """auto_owner solo si quedó realmente grabado como titular del proyecto recién creado."""
    if not auto_owner:
        return None
    row = db.execute("SELECT owner_user_id FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    return auto_owner if row and row["owner_user_id"] == auto_owner["id"] else None


def audit_auto_owner(actor: dict, project_id: str, auto_owner: dict | None, sender_username: str | None) -> None:
    """Auditoria de la asignacion automatica (ya confirmada). Sin el correo; con la cuenta del
    gestor que disparo el envio (dato informado por el gestor autenticado, no por el usuario)."""
    if not auto_owner:
        return
    por = f" (disparado por la cuenta del gestor {sender_username})" if sender_username else ""
    log_system_event(
        actor, "project_owner_auto_assigned",
        f"Dueño asignado automáticamente por el puente al crear el proyecto: "
        f"{auto_owner['username']} [{auto_owner['id']}]{por}",
        project_id=project_id,
    )


def ensure_project(db, project_id: str, username: str, *, private: bool = False,
                   owner_user_id: str | None = None) -> bool:
    """Crea la fila rf_projects si no existe todavía. Idempotente.
    Devuelve True solo si la creó recién ahora (para loguear project_created una sola vez).
    `private=True` (lo usa el puente con la Suite Documental) la crea privada y SIN dueño
    (is_private=1, owner_user_id NULL): solo la ven quienes tengan una asignación. Un proyecto
    que ya existe no cambia nunca, ni de privacidad ni de dueño. `owner_user_id` (ya validado
    por quien llama, ver find_auto_owner) solo se aplica al crearlo y solo si es privado, y se
    RE-VALIDA dentro del mismo INSERT (subconsulta con FOR SHARE: activa, drp, no superadmin):
    si la cuenta se desactivó o cambió de rol entre la lectura y el alta, el proyecto nace sin
    dueño en vez de con un dueño inválido. Quien llama usa confirmed_auto_owner para auditar."""
    existing = db.execute("SELECT id FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    if existing:
        return False
    now = time.time()
    db.execute(
        "INSERT INTO rf_projects (id, status, created_by, created_at, updated_at, is_private, owner_user_id) "
        "VALUES (?,'active',?,?,?,?,"
        "(SELECT id FROM rf_users WHERE id=? AND is_active=1 AND role='drp' AND is_superadmin=0" + FOR_SHARE + "))",
        (project_id, username, now, now, 1 if private else 0, owner_user_id if private else None),
    )
    return True


def _get_project_or_404(db, project_id: str, user: dict) -> dict:
    """`user` es obligatorio -- todos los llamadores de esta función son endpoints DRP-only
    de ciclo de vida del proyecto (close/archive/reopen/rename/branding/delete), exactamente
    los que necesitan el chequeo de privacidad (pedido del usuario, 2026-09-19: un proyecto
    privado es invisible incluso para otro DRP que no sea su dueño)."""
    row = db.execute("SELECT * FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    if row:
        proj = dict(row)
    else:
        # Migración: proyectos con documentos cargados ANTES de que existiera rf_projects
        # (fase 5) no tienen fila propia todavía — sin este backfill, close/archive/delete
        # les devuelven 404 aunque existan de verdad, y el bloqueo por sellado del DELETE
        # nunca llega a evaluarse (encontrado en QA real 2026-08-30). Self-healing: si tiene
        # al menos un documento, se lo trata como activo y se crea la fila recién ahora.
        has_docs = db.execute("SELECT 1 FROM rf_documents WHERE project_id=? LIMIT 1", (project_id,)).fetchone()
        if not has_docs:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Proyecto no encontrado")
        ensure_project(db, project_id, "sistema")
        db.commit()
        proj = dict(db.execute("SELECT * FROM rf_projects WHERE id=?", (project_id,)).fetchone())
    # Gestionar un proyecto privado: su dueño, o el superadmin si no tiene dueño (puente). Quien
    # solo tiene una asignación lo ve pero no lo gestiona (403); sin asignación, 404.
    assert_owner_if_private(db, user, project_id)
    return proj


_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")


class CreateProjectBody(BaseModel):
    id: str
    is_private: bool = False


@router.post("")
def create_project(body: CreateProjectBody, user: dict = Depends(require_drp)):
    """Creación explícita de un proyecto (pedido del usuario, 2026-09-19) -- antes un
    proyecto solo "aparecía" al cargar su primer documento (ensure_project, llamado desde
    _upsert_document), sin ningún momento donde decidir si es privado. Eso sigue funcionando
    igual para proyectos públicos comunes (no hace falta pasar por acá); esta vía es la única
    forma de crear uno PRIVADO desde el primer instante, sin una ventana donde exista como
    público. is_private=true es exclusivo de superadmin -- releído fresco de la base, nunca
    del token (ver is_superadmin_fresh)."""
    project_id = body.id.strip()
    if not project_id or not _ID_RE.match(project_id):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "El id debe tener 1-120 caracteres: letras, números, punto, guión o guión bajo",
        )
    db = get_db()
    existing = db.execute("SELECT id FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    has_docs = db.execute("SELECT 1 FROM rf_documents WHERE project_id=? LIMIT 1", (project_id,)).fetchone()
    if existing or has_docs:
        raise HTTPException(status.HTTP_409_CONFLICT, "Ya existe un proyecto con ese id")
    if body.is_private and not is_superadmin_fresh(db, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo superadmin puede crear proyectos privados")

    now = time.time()
    owner = user.get("uid") if body.is_private else None
    db.execute(
        "INSERT INTO rf_projects (id, status, created_by, created_at, updated_at, is_private, owner_user_id) "
        "VALUES (?,'active',?,?,?,?,?)",
        (project_id, user["u"], now, now, int(body.is_private), owner),
    )
    db.commit()
    log_system_event(
        user, "project_created",
        f"{user['u']} creó el proyecto" + (" (privado)" if body.is_private else ""),
        project_id=project_id,
    )
    return {"ok": True, "id": project_id, "is_private": body.is_private}


class ProjectOwnersBody(BaseModel):
    """Titular y segundo dueno. Ambos obligatorios en el cuerpo (null = sin asignar): un PUT
    siempre describe el estado final completo. Campos extra rechazados."""
    model_config = ConfigDict(extra="forbid")
    owner_user_id: str | None
    owner2_user_id: str | None


def _owner_label(db, uid: str | None) -> str:
    if not uid:
        return "(sin asignar)"
    r = db.execute("SELECT username FROM rf_users WHERE id=?", (uid,)).fetchone()
    return f"{r['username']} [{uid}]" if r else f"(cuenta inexistente) [{uid}]"


def _validate_owner_candidate(db, uid: str, campo: str) -> None:
    r = db.execute(
        "SELECT role, is_active, is_superadmin FROM rf_users WHERE id=?" + FOR_SHARE, (uid,)
    ).fetchone()
    if not r:
        raise HTTPException(422, f"{campo}: la cuenta no existe")
    if r["is_superadmin"]:
        raise HTTPException(
            422, f"{campo}: el superadministrador no puede ser dueño de un proyecto",
        )
    if r["role"] != "drp":
        raise HTTPException(422, f"{campo}: solo una cuenta DRP puede ser dueña")
    if not r["is_active"]:
        raise HTTPException(422, f"{campo}: la cuenta está desactivada")


@router.put("/{project_id}/owners")
def set_project_owners(project_id: str, body: ProjectOwnersBody, user: dict = Depends(require_drp)):
    """Asigna titular y segundo dueno de un proyecto PRIVADO. Solo el superadministrador
    (releido fresco de la base). Cada dueno debe ser una cuenta DRP activa y no superadmin; no
    pueden ser la misma. Si viene solo el segundo, queda como titular. Ambos null = el proyecto
    vuelve al regimen sin dueno (gestiona solo el superadmin). Idempotente; audita el valor
    anterior y el nuevo."""
    db = get_db()
    if not is_superadmin_fresh(db, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el superadministrador puede asignar dueños")
    titular = (body.owner_user_id or "").strip() or None
    segundo = (body.owner2_user_id or "").strip() or None
    if titular and titular == segundo:
        raise HTTPException(422, "Los dos dueños no pueden ser la misma cuenta")
    if segundo and not titular:
        titular, segundo = segundo, None
    db.execute("BEGIN IMMEDIATE")
    try:
        # Orden de bloqueos UNICO en todo el servicio: usuarios (FOR SHARE) antes que proyecto
        # (FOR UPDATE), igual que deactivate/delete/update_role (que tocan la cuenta y despues
        # sueltan sus proyectos) y que el alta automatica. Asi no hay interbloqueo posible.
        for uid, campo in ((titular, "owner_user_id"), (segundo, "owner2_user_id")):
            if uid:
                _validate_owner_candidate(db, uid, campo)
        row = db.execute(
            "SELECT is_private, owner_user_id, owner2_user_id FROM rf_projects WHERE id=?" + FOR_UPDATE,
            (project_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Proyecto no encontrado")
        if not row["is_private"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "Solo los proyectos privados tienen dueños asignables")
        antes = (row["owner_user_id"], row["owner2_user_id"])
        cambio = antes != (titular, segundo)
        if cambio:
            db.execute(
                "UPDATE rf_projects SET owner_user_id=?, owner2_user_id=?, updated_at=? WHERE id=?",
                (titular, segundo, time.time(), project_id),
            )
            log_system_event(
                user, "project_owners_changed",
                f"{user['u']} cambió los dueños del proyecto. Anterior: titular {_owner_label(db, antes[0])}, "
                f"segundo {_owner_label(db, antes[1])}. Nuevo: titular {_owner_label(db, titular)}, "
                f"segundo {_owner_label(db, segundo)}",
                project_id=project_id, commit=False,
            )
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(exc)
        if out is None:
            raise
        raise out from exc
    return {"ok": True, "owner_user_id": titular, "owner2_user_id": segundo, "changed": cambio}


@router.get("/{project_id}/owners")
def get_project_owners(project_id: str, user: dict = Depends(require_drp)):
    """Dueños actuales y cuentas candidatas (DRP activas, no superadmin). Solo superadmin."""
    db = get_db()
    if not is_superadmin_fresh(db, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el superadministrador puede ver los dueños")
    row = db.execute(
        "SELECT is_private, owner_user_id, owner2_user_id FROM rf_projects WHERE id=?", (project_id,)
    ).fetchone()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Proyecto no encontrado")
    candidatos = db.execute(
        "SELECT id, username, display_name FROM rf_users "
        "WHERE role='drp' AND is_active=1 AND is_superadmin=0 ORDER BY username"
    ).fetchall()
    # Dueños actuales con su estado: uno que ya no es candidato (inactivo, cambio de rol o
    # superadmin) debe poder mostrarse en la UI como "ya no habilitado", sin borrarlo en silencio.
    ids_cand = {c["id"] for c in candidatos}
    actuales = []
    for uid in (row["owner_user_id"], row["owner2_user_id"]):
        if uid is None:
            continue
        u = db.execute("SELECT username, display_name FROM rf_users WHERE id=?", (uid,)).fetchone()
        actuales.append({
            "id": uid, "username": u["username"] if u else None,
            "display_name": u["display_name"] if u else None, "enabled": uid in ids_cand,
        })
    return {
        "ok": True, "is_private": bool(row["is_private"]),
        "owner_user_id": row["owner_user_id"], "owner2_user_id": row["owner2_user_id"],
        "current_owners": actuales,
        "candidates": [{"id": c["id"], "username": c["username"], "display_name": c["display_name"]} for c in candidatos],
    }


def release_owner_projects(db, actor: dict, user_id: str, label: str) -> int:
    """Quita a `user_id` como dueno de todo proyecto donde lo sea, DENTRO de la transaccion
    abierta de quien llama (sin commit). Si era el titular y hay segundo, el segundo pasa a
    titular. Audita cada proyecto con el estado anterior y el nuevo. Devuelve cuantos tocó."""
    rows = db.execute(
        "SELECT id, owner_user_id, owner2_user_id FROM rf_projects WHERE owner_user_id=? OR owner2_user_id=?" + FOR_UPDATE,
        (user_id, user_id),
    ).fetchall()
    for r in rows:
        if r["owner_user_id"] == user_id:
            nuevo = (r["owner2_user_id"] if r["owner2_user_id"] != user_id else None, None)
        else:
            nuevo = (r["owner_user_id"], None)
        db.execute(
            "UPDATE rf_projects SET owner_user_id=?, owner2_user_id=?, updated_at=? WHERE id=?",
            (nuevo[0], nuevo[1], time.time(), r["id"]),
        )
        log_system_event(
            actor, "project_owner_removed",
            f"{label} dejó de ser dueño del proyecto. Anterior: titular {_owner_label(db, r['owner_user_id'])}, "
            f"segundo {_owner_label(db, r['owner2_user_id'])}. Nuevo: titular {_owner_label(db, nuevo[0])}, "
            f"segundo {_owner_label(db, nuevo[1])}",
            project_id=r["id"], commit=False,
        )
    return len(rows)


# Un comentario sin resolver más viejo que esto se marca "atrasado" en el dossier — ayuda
# a detectar cuellos de botella (sección pedida por el usuario 2026-08-31).
STALE_COMMENT_DAYS = 3


@router.get("/{project_id}/dossier")
def get_dossier(project_id: str, user: dict = Depends(get_current_user)):
    """Estado en vivo + KPIs de tiempo por documento (acompañamiento visual del proyecto,
    sección pedida por el usuario 2026-08-31 — inspirado en el "Dossier en vivo" de la Suite
    de Validación, pero con KPIs de ciclo propios: acá sí hay timestamps reales de cada
    etapa). DRP ve todos los documentos del proyecto. Partner (rol intermedio, 2026-09-19 --
    una empresa que colabora activamente en el proyecto, ej. EMARA, sin ser DRP) ve el
    dossier COMPLETO del proyecto en cuanto tiene al menos un documento otorgado ahí -- no
    queda limitado a sus documentos puntuales como cliente, que sigue viendo solo lo que
    tiene habilitado uno por uno. Si el proyecto es privado (2026-09-19), el bypass de rol
    drp NO alcanza para un DRP que no sea el dueño -- cae al mismo camino que partner/cliente,
    o sea nada a menos que tenga un grant puntual (mismo criterio que check_document_access)."""
    db = get_db()
    proj = db.execute("SELECT is_private, owner_user_id, owner2_user_id FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    is_owner = bool(proj) and is_project_owner(proj, user.get("uid"))
    private_and_not_owner = bool(proj) and proj["is_private"] and not is_owner
    role = user.get("r")
    full_visibility = (not private_and_not_owner and role == "drp") or (
        role == "partner" and not private_and_not_owner and has_any_grant_in_project(db, user.get("uid"), project_id)
    )
    if full_visibility:
        docs = db.execute(
            "SELECT id, doc_type, status, locked, created_at, locked_at, display_order "
            "FROM rf_documents WHERE project_id=?",
            (project_id,),
        ).fetchall()
    else:
        docs = db.execute(
            "SELECT d.id, d.doc_type, d.status, d.locked, d.created_at, d.locked_at, d.display_order "
            "FROM rf_documents d "
            "JOIN rf_document_access_grants g ON g.project_id=d.project_id AND g.doc_type=d.doc_type "
            "WHERE d.project_id=? AND g.user_id=?",
            (project_id, user.get("uid")),
        ).fetchall()
    # Orden por cascada GxP (doc_order.py), no alfabético -- ver list_documents en documents.py.
    docs = sort_docs([dict(d) for d in docs])

    now = time.time()
    stale_cutoff = now - STALE_COMMENT_DAYS * 86400

    # Un SELECT por sub-métrica para TODOS los documentos a la vez (agrupado por
    # document_id), en vez de 3 queries por documento en un loop -- con un proyecto de
    # 20-30 documentos eso son ~60-90 queries evitadas por cada apertura del panel.
    doc_ids = [d["id"] for d in docs]
    first_review_by_doc: dict = {}
    open_round_docs: set = set()
    pending_by_doc: dict = {}
    if doc_ids:
        placeholders = ",".join("?" for _ in doc_ids)
        for r in db.execute(
            f"SELECT document_id, MIN(signed_at) AS t FROM rf_review_signatures "
            f"WHERE document_id IN ({placeholders}) GROUP BY document_id",
            tuple(doc_ids),
        ):
            first_review_by_doc[r["document_id"]] = r["t"]
        for r in db.execute(
            f"SELECT DISTINCT document_id FROM rf_approval_rounds "
            f"WHERE document_id IN ({placeholders}) AND status='open'",
            tuple(doc_ids),
        ):
            open_round_docs.add(r["document_id"])
        # parent_id IS NULL: solo cuenta hilos raíz sin resolver -- una respuesta (sección
        # 2026-09-01) nunca se resuelve por sí sola, así que no debe inflar este contador.
        for r in db.execute(
            f"SELECT document_id, COUNT(*) AS n, MIN(created_at) AS oldest FROM rf_section_comments "
            f"WHERE document_id IN ({placeholders}) AND resolved=0 AND parent_id IS NULL GROUP BY document_id",
            tuple(doc_ids),
        ):
            pending_by_doc[r["document_id"]] = {"n": r["n"], "oldest": r["oldest"]}

    result = []
    for d in docs:
        first_review = first_review_by_doc.get(d["id"])
        pending = pending_by_doc.get(d["id"], {"n": 0, "oldest": None})

        sealed_at = d["locked_at"] if d["locked"] else None
        result.append({
            "doc_type": d["doc_type"],
            "status": d["status"],
            "locked": bool(d["locked"]),
            "created_at": d["created_at"],
            "first_review_signed_at": first_review,
            "has_open_approval_round": d["id"] in open_round_docs,
            "sealed_at": sealed_at,
            "kpi_load_to_review_s": (first_review - d["created_at"]) if first_review else None,
            "kpi_review_to_seal_s": (sealed_at - first_review) if (sealed_at and first_review) else None,
            "kpi_total_s": (sealed_at - d["created_at"]) if sealed_at else None,
            "pending_comments": pending["n"],
            "pending_comments_stale": pending["n"] > 0 and pending["oldest"] is not None and pending["oldest"] < stale_cutoff,
            "oldest_pending_comment_at": pending["oldest"],
        })

    return {"ok": True, "stale_comment_days": STALE_COMMENT_DAYS, "documents": result}


def _owners_only_row(db, pid: str, m) -> dict:
    """Fila mínima para el superadministrador de un privado con dueño: sin estado, conteos,
    documentos ni firmantes. Solo id (que es el código), nombre visible y los dueños actuales."""
    owners = []
    for uid in (m["owner_user_id"], m["owner2_user_id"]):
        if uid is None:
            continue
        u = db.execute("SELECT username, display_name FROM rf_users WHERE id=?", (uid,)).fetchone()
        owners.append({"username": u["username"] if u else None, "display_name": u["display_name"] if u else None})
    return {
        "id": pid, "display_name": m["display_name"] or pid,
        "solo_duenos": True, "owners": owners,
    }


@router.get("")
def list_projects(include_archived: bool = False, user: dict = Depends(get_current_user)):
    """DRP ve todos los proyectos con documentos cargados, MÁS los creados explícitamente
    (POST /projects) aunque todavía no tengan ningún documento -- sin el UNION, un proyecto
    recién creado (típicamente uno privado, que se crea vacío) no aparecía en ningún lado
    hasta el primer documento. Cliente/partner solo los que tienen al menos un documento
    habilitado (sección 3, Capa 2). Los archivados quedan afuera del listado por default
    (siguen existiendo, solo se ocultan).

    Privacidad (2026-09-19): un proyecto privado se excluye del todo para cualquiera que no
    sea su dueño -- incluido otro DRP -- salvo que tenga al menos un grant ahí (mismo criterio
    que el resto: "compartir para firmar" pesa más que "sos DRP pero no el dueño")."""
    db = get_db()
    if user.get("r") == "drp":
        rows = db.execute(
            "SELECT project_id FROM rf_documents "
            "UNION SELECT id AS project_id FROM rf_projects "
            "ORDER BY project_id"
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT DISTINCT project_id FROM rf_document_access_grants WHERE user_id=? ORDER BY project_id",
            (user.get("uid"),),
        ).fetchall()
    ids = [r["project_id"] for r in rows]

    meta = {}
    if ids:
        placeholders = ",".join("?" for _ in ids)
        for r in db.execute(
            f"SELECT id, status, display_name, partner_name, partner_logo, is_private, owner_user_id, owner2_user_id "
            f"FROM rf_projects WHERE id IN ({placeholders})",
            tuple(ids),
        ):
            meta[r["id"]] = {
                "status": r["status"], "display_name": r["display_name"],
                "partner_name": r["partner_name"], "partner_logo": r["partner_logo"],
                "is_private": r["is_private"], "owner_user_id": r["owner_user_id"],
                "owner2_user_id": r["owner2_user_id"],
            }

    result = []
    sa_fresh = user.get("r") == "drp" and is_superadmin_fresh(db, user)
    for pid in ids:
        m = meta.get(pid, {
            "status": "active", "display_name": None, "partner_name": None, "partner_logo": None,
            "is_private": 0, "owner_user_id": None, "owner2_user_id": None,
        })
        if m["status"] == "archived" and not include_archived:
            continue
        is_owner = is_project_owner(m, user.get("uid"))
        if m["is_private"] and not is_owner and not has_any_grant_in_project(db, user.get("uid"), pid):
            # El superadmin sí ve en su lista los privados SIN dueño (nacidos por el puente):
            # es quien tiene que asignarlos. Los privados con dueño ajeno siguen ocultos.
            if not (not project_has_active_owner(db, m) and can_see_ownerless_private(db, user, pid)):
                # Superadmin (releído fresco): privado CON dueño activo -> SOLO una fila mínima
                # para poder reasignar dueños. Ninguna otra ruta se abre por esto.
                if user.get("r") == "drp" and sa_fresh:
                    result.append(_owners_only_row(db, pid, m))
                continue
        result.append({
            "id": pid, "status": m["status"], "display_name": m["display_name"],
            "partner_name": m["partner_name"], "partner_logo": m["partner_logo"],
            "is_private": bool(m["is_private"]), "is_owner": is_owner,
        })

    return {"ok": True, "projects": result}


@router.patch("/{project_id}/close")
def close_project(project_id: str, user: dict = Depends(require_drp)):
    db = get_db()
    proj = _get_project_or_404(db, project_id, user)
    if proj["status"] == "closed":
        raise HTTPException(status.HTTP_409_CONFLICT, "El proyecto ya está cerrado")
    now = time.time()
    # closed_at no se pisa: un proyecto cerrado y despues archivado conserva la fecha de su cierre original.
    # Condicionado al estado que se leyo: si otro pedido lo cambio entre la lectura y la escritura, no se pisa (409).
    cur = db.execute("UPDATE rf_projects SET status='closed', closed_at=COALESCE(closed_at, ?), updated_at=? WHERE id=? AND status=?",
                     (now, now, project_id, proj["status"]))
    if cur.rowcount == 0:
        db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, "El estado del proyecto cambió mientras tanto. Actualizá y volvé a intentar.")
    db.commit()
    log_system_event(user, "project_closed", f"{user['u']} cerró el proyecto", project_id=project_id)
    return {"ok": True}


@router.patch("/{project_id}/archive")
def archive_project(project_id: str, user: dict = Depends(require_drp)):
    db = get_db()
    proj = _get_project_or_404(db, project_id, user)
    if proj["status"] == "archived":
        raise HTTPException(status.HTTP_409_CONFLICT, "El proyecto ya está archivado")
    now = time.time()
    cur = db.execute("UPDATE rf_projects SET status='archived', archived_at=?, updated_at=? WHERE id=? AND status=?",
                     (now, now, project_id, proj["status"]))
    if cur.rowcount == 0:
        db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, "El estado del proyecto cambió mientras tanto. Actualizá y volvé a intentar.")
    db.commit()
    log_system_event(user, "project_archived", f"{user['u']} archivó el proyecto", project_id=project_id)
    return {"ok": True}


@router.patch("/{project_id}/reopen")
def reopen_project(project_id: str, user: dict = Depends(require_drp)):
    """Solo DESARCHIVA (es visibilidad). Lo cerrado no se reabre ni se edita: la correccion se documenta por adenda, fuera
    del proyecto. Un archivado que nunca se cerro vuelve a activo; uno que se cerro antes de archivarlo vuelve a cerrado
    conservando la fecha de su cierre."""
    db = get_db()
    proj = _get_project_or_404(db, project_id, user)
    if proj["status"] == "active":
        raise HTTPException(status.HTTP_409_CONFLICT, "El proyecto ya está activo")
    if proj["status"] == "closed":
        log_system_event(user, "project_reopen_rejected", "intento de reapertura de un proyecto cerrado", project_id=project_id)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "El proyecto está cerrado y no admite cambios. La corrección se documenta por adenda, fuera de este proyecto.",
        )
    now = time.time()
    # Condicionado a lo leido (estado y marca de cierre): si otro pedido lo cerro o lo cambio entre la lectura y la escritura, no se pisa.
    if proj.get("closed_at") is not None:
        cur = db.execute("UPDATE rf_projects SET status='closed', archived_at=NULL, updated_at=? WHERE id=? AND status=? AND closed_at IS NOT NULL",
                         (now, project_id, proj["status"]))
    else:
        cur = db.execute(
            "UPDATE rf_projects SET status='active', closed_at=NULL, archived_at=NULL, updated_at=? WHERE id=? AND status=? AND closed_at IS NULL",
            (now, project_id, proj["status"]),
        )
    if cur.rowcount == 0:
        db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, "El estado del proyecto cambió mientras tanto. Actualizá y volvé a intentar.")
    db.commit()
    log_system_event(user, "project_unarchived", f"{user['u']} desarchivó el proyecto", project_id=project_id)
    return {"ok": True}


class RenameProjectBody(BaseModel):
    display_name: str = ""


@router.patch("/{project_id}/display-name")
def rename_project(project_id: str, body: RenameProjectBody, user: dict = Depends(require_drp)):
    """Nombre legible opcional, puramente cosmético (sección 2026-09-01) -- el `id` real
    NUNCA cambia acá, sigue siendo la clave que usa el bridge con la Suite Documental para
    encontrar este mismo proyecto en cada push. Mandar display_name vacío borra el nombre
    (vuelve a mostrarse el id crudo)."""
    db = get_db()
    _get_project_or_404(db, project_id, user)
    name = body.display_name.strip() or None
    now = time.time()
    db.execute(
        "UPDATE rf_projects SET display_name=?, updated_at=? WHERE id=?",
        (name, now, project_id),
    )
    db.commit()
    log_system_event(
        user, "project_renamed",
        f"{user['u']} renombró el proyecto a '{name}'" if name else f"{user['u']} quitó el nombre del proyecto",
        project_id=project_id,
    )
    return {"ok": True, "display_name": name}


class ProjectBrandingBody(BaseModel):
    partner_name: str = ""
    partner_logo: str | None = None  # None = no tocar; "" = quitar; data:image/... = nuevo logo


_MAX_LOGO_B64_LEN = 2_000_000  # mismo tope que _api_project_set_branding en la Suite Documental


@router.patch("/{project_id}/branding")
def set_project_branding(project_id: str, body: ProjectBrandingBody, user: dict = Depends(require_drp)):
    """Marca de partner/cliente editable directamente desde Firmas (pedido del usuario,
    2026-09-19: "agreguemoslo en la suite de firmas así queda todo centralizado") -- antes
    solo se podía cargar desde la Suite de Validación y llegaba acá vía el push de un
    documento (bridge.py, PushDocumentBody.branding). Esta escritura es independiente de esa
    otra vía: si más tarde alguien empuja un documento nuevo desde Validación, ese push sigue
    mandando SU copia de `branding` (aunque esté vacía) y la va a pisar -- Firmas no
    sincroniza este cambio de vuelta hacia Validación, es una escritura local nada más."""
    db = get_db()
    _get_project_or_404(db, project_id, user)

    partner_logo = body.partner_logo
    if partner_logo is not None:
        partner_logo = partner_logo.strip()
        if partner_logo and not partner_logo.startswith("data:image/"):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "partner_logo debe ser un data URL de imagen")
        if len(partner_logo) > _MAX_LOGO_B64_LEN:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "El logo es demasiado pesado")

    name = body.partner_name.strip()
    now = time.time()
    if partner_logo is None:
        db.execute(
            "UPDATE rf_projects SET partner_name=?, updated_at=? WHERE id=?",
            (name or None, now, project_id),
        )
    else:
        db.execute(
            "UPDATE rf_projects SET partner_name=?, partner_logo=?, updated_at=? WHERE id=?",
            (name or None, partner_logo or None, now, project_id),
        )
    db.commit()
    log_system_event(
        user, "project_branding_updated",
        f"{user['u']} actualizó la marca del partner del proyecto" + (f" a '{name}'" if name else ""),
        project_id=project_id,
    )
    row = db.execute("SELECT partner_name, partner_logo FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    return {"ok": True, "partner_name": row["partner_name"], "partner_logo": row["partner_logo"]}


@router.delete("/{project_id}")
def delete_project(project_id: str, user: dict = Depends(require_drp)):
    """Elimina el proyecto y todo su contenido (documentos, correcciones, firmas,
    accesos). Bloqueado si algún documento ya está sellado, o si algún documento (sellado
    o no) tiene evidencia de firma electrónica -- la inmutabilidad de un documento firmado
    no se salta borrando el proyecto entero en vez del documento puntual."""
    db = get_db()
    _get_project_or_404(db, project_id, user)

    # Chequeo fail-fast, sin lock -- rechaza el caso común (proyecto no borrable) sin pagar
    # el costo de una transacción de escritura. No es la protección real contra la carrera;
    # ver la relectura de abajo, DENTRO del lock.
    _assert_project_deletable(db, project_id, evidence_check=has_signature_evidence)

    # F-04 (informe de simulación adversarial 2026-09-23): los SELECT de arriba y los DELETE
    # de abajo corrían como statements sueltos en autocommit (ver db.py), sin nada que
    # impidiera una firma real -- sign_review/sign_approval SÍ toman BEGIN IMMEDIATE -- de
    # intercalarse entre la comprobación "no hay firmas" y el borrado. El proyecto se borraba
    # igual, perdiendo una firma que acababa de confirmarse. Mismo patrón que sign_review/
    # sign_approval/reopen_document: comprobar y escribir dentro de la MISMA transacción con
    # lock de escritura. La relectura usa `_has_signature_evidence_locked` (no el nombre
    # público) -- ver la nota junto a esa asignación, arriba, sobre por qué.
    db.execute("BEGIN IMMEDIATE")
    try:
        # FOR_UPDATE sobre TODOS los documentos del proyecto, en orden estable por id (sin cruzar
        # bloqueos con otro borrado de proyecto), antes de releer sellado/evidencia: una firma
        # simultánea (que bloquea un solo documento) entra antes y este borrado se rechaza, o entra
        # después y encuentra el documento borrado. Sin interbloqueo posible: las firmas toman un
        # único lock de documento y los borrados los toman en el mismo orden. Vacío en SQLite.
        # La fila del proyecto primero (FOR UPDATE): el alta de un documento o de una asignación la toma
        # FOR SHARE, así que o termina antes de que se enumeren los documentos (y se la ve) o espera a este
        # borrado y encuentra el proyecto ya inexistente. Sin esto quedaban documentos/asignaciones huérfanos.
        db.execute("SELECT id FROM rf_projects WHERE id=?" + FOR_UPDATE, (project_id,)).fetchall()
        locked_ids: list[str] = []
        if FOR_UPDATE:
            locked_ids = [r["id"] for r in db.execute(
                "SELECT id FROM rf_documents WHERE project_id=? ORDER BY id" + FOR_UPDATE, (project_id,)
            ).fetchall()]
        doc_types = _assert_project_deletable(db, project_id, evidence_check=_has_signature_evidence_locked)
        doc_count = len(doc_types)

        if FOR_UPDATE:
            # Solo se borran los documentos que se bloquearon y revisaron: uno cargado justo después del
            # bloqueo (no revisado) no se lleva por delante; si apareció, se rechaza y se reintenta.
            for doc_id in locked_ids:
                db.execute("DELETE FROM rf_documents WHERE id=?", (doc_id,))  # cascada: corrections/firmas
            nuevos = db.execute("SELECT COUNT(*) AS n FROM rf_documents WHERE project_id=?", (project_id,)).fetchone()
            if nuevos["n"]:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "Se cargó un documento mientras se eliminaba el proyecto — reintentá",
                )
        else:
            db.execute("DELETE FROM rf_documents WHERE project_id=?", (project_id,))  # cascada: corrections/firmas
        db.execute("DELETE FROM rf_document_access_grants WHERE project_id=?", (project_id,))
        db.execute("DELETE FROM rf_projects WHERE id=?", (project_id,))
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(
            exc, fk=(status.HTTP_409_CONFLICT, "El proyecto cambió mientras se eliminaba — reintentá"))
        if out is None:
            raise
        raise out from exc

    # El Libro de Validación (People Book) de este proyecto NO se borra — queda como
    # registro histórico de que existió y fue eliminado (no se destruyen audit trails).
    log_system_event(
        user, "project_deleted",
        f"{user['u']} eliminó el proyecto ({doc_count} documento(s))",
        project_id=project_id,
    )
    return {"ok": True}


@router.get("/{project_id}/audit-log")
def get_system_audit_log(project_id: str, user: dict = Depends(require_drp)):
    """Audit trail de sistema de UN proyecto (DRP-only) — separado del Libro de Validación."""
    db = get_db()
    assert_owner_if_private(db, user, project_id)
    rows = db.execute(
        "SELECT username, event_type, project_id, doc_type, description, created_at "
        "FROM rf_system_audit_log WHERE project_id=? ORDER BY created_at",
        (project_id,),
    ).fetchall()
    return {"ok": True, "events": [dict(r) for r in rows]}


@audit_router.get("/audit-log")
def get_global_audit_log(user: dict = Depends(require_drp)):
    """Audit trail de sistema UNIFICADO — todos los proyectos a la vez, más reciente primero.
    No requiere estar parado dentro de un proyecto para trazar qué pasó en el sistema.

    Sin el filtro de privacidad, este endpoint solo era un atajo para leer TODO lo que pasa en
    cualquier proyecto -- incluidos los privados de otra persona, con project_id y descripción
    en texto plano (encontrado revisando este pedido, 2026-09-19: hubiera dejado sin efecto la
    privacidad entera de un proyecto secreto)."""
    db = get_db()
    rows = db.execute(
        "SELECT a.username, a.event_type, a.project_id, a.doc_type, a.description, a.created_at "
        "FROM rf_system_audit_log a LEFT JOIN rf_projects p ON p.id = a.project_id "
        "WHERE p.id IS NULL OR p.is_private=0 OR p.owner_user_id=? OR p.owner2_user_id=? "
        "ORDER BY a.created_at DESC LIMIT 500",
        (user.get("uid"), user.get("uid")),
    ).fetchall()
    return {"ok": True, "events": [dict(r) for r in rows]}
