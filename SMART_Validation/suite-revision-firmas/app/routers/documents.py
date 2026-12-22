"""
routers/documents.py — Vista de revisión (Capa 3 / sección 4 del diseño).

Panel izquierdo: JSON fuente cargado a mano por DRP, inmutable durante la
revisión. Panel derecho: comentarios de revisión por sección — varios por
sección, cada uno atribuido a su autor, guardado explícito (no autosave) para
poder avisar por mail sin saturar. Nunca pisan el JSON fuente ni se mezclan
con el contenido en ninguna vista previa (confirmado con el usuario
2026-08-31: "Ver PDF" siempre muestra el original). Ambos requieren
habilitación granular por documento (excepto DRP, que ve todo).
"""
import base64
import hashlib
import json
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from .. import config, email_resend, validacion_bridge
from ..audit import log_event, log_system_event
from ..db import FOR_SHARE, FOR_UPDATE, get_db, translate_db_error
from ..deps import (
    assert_owner_if_private, check_document_access, ensure_project_active, get_current_user,
    has_sign_access, is_ownerless_private, is_project_owner, require_drp,
)
from ..doc_order import sort_docs
from ..signature_consent import get_consent_id_for_signing
from .book import (
    aplicar_marca_blanca, collect_signatures_split, fecha as _fmt_fecha, iniciales as _fmt_iniciales,
    inject_signatures_section, _resolve_consent_ids,
)
from .projects import _has_signature_evidence_locked, audit_auto_owner, confirmed_auto_owner, ensure_project, find_auto_owner

router = APIRouter(prefix="/projects/{project_id}/documents", tags=["documents"])

# Sin prefijo /projects/{project_id} -- es "mis pendientes" cruzando TODOS los proyectos a
# la vez (sección 2026-09-01, mismo criterio que audit_router en projects.py: no depende de
# estar parado dentro de un proyecto).
me_router = APIRouter(prefix="/me", tags=["comments"])


@me_router.get("/pending-comments")
def my_pending_comments(user: dict = Depends(get_current_user)):
    """DRP ve todos los hilos raíz sin resolver del sistema -- es el único rol que puede
    resolver, así que todo pendiente es accionable por él (sección 2026-09-01). Cliente ve
    solo los de los documentos que tiene con grant -- mismo criterio de visibilidad que
    list_documents/check_document_access, sin inventar un concepto de acceso nuevo. Un solo
    SELECT en cada rama, sin loop -- evita el patrón N+1 (mismo criterio pedido por el
    usuario para el bridge)."""
    db = get_db()
    base_select = (
        "SELECT c.id AS comment_id, c.section_key, c.content, c.username AS author, "
        "c.created_at, d.project_id, d.doc_type "
        "FROM rf_section_comments c JOIN rf_documents d ON d.id = c.document_id "
    )
    if user.get("r") == "drp":
        rows = db.execute(
            base_select + "WHERE c.parent_id IS NULL AND c.resolved = 0 ORDER BY c.created_at",
        ).fetchall()
    else:
        rows = db.execute(
            base_select + "JOIN rf_document_access_grants g "
            "ON g.project_id = d.project_id AND g.doc_type = d.doc_type "
            "WHERE g.user_id = ? AND c.parent_id IS NULL AND c.resolved = 0 ORDER BY c.created_at",
            (user.get("uid"),),
        ).fetchall()

    items = []
    for r in rows:
        content = r["content"] or ""
        items.append({
            "project_id": r["project_id"], "doc_type": r["doc_type"], "section_key": r["section_key"],
            "comment_id": r["comment_id"], "author": r["author"], "created_at": r["created_at"],
            "content_preview": content if len(content) <= 200 else content[:200] + "…",
        })
    return {"ok": True, "count": len(items), "items": items}


class LoadDocumentBody(BaseModel):
    json_data: dict[str, Any]


class CommentBody(BaseModel):
    content: str
    parent_id: int | None = None  # None = comentario raíz; si no, responde a esa raíz


class PushToValidacionBody(BaseModel):
    confirmed: bool = False


def _branding_for_document(db, project_id: str, doc: dict) -> dict | None:
    """Marca de partner/cliente a mostrar para ESTE documento. Si está sellado y tiene un
    snapshot fijado al momento de firmar (Ronda 18: branding_captured_at_signing=True), usa
    ESE snapshot tal cual -- incluso si es "sin marca" (se selló sin partner a propósito), sin
    caer al branding actual del proyecto. Antes se inferían las dos cosas ("nunca se capturó"
    vs "se capturó vacío") de lo mismo -- branding_logo_at_signing NULL -- así que un documento
    sellado SIN marca terminaba mostrando la marca ACTUAL si alguien la cargaba después
    (encontrado en segunda revisión de Codex, 2026-09-19). Solo cuando no hay snapshot en
    absoluto (documento sin sellar, o sellado antes de que existiera este campo) cae al
    branding actual del proyecto, gateado por logo -- mismo criterio que get_book_package."""
    if doc.get("locked") and doc.get("branding_captured_at_signing"):
        if doc.get("branding_logo_at_signing"):
            return {"name": doc.get("branding_name_at_signing") or "", "logo": doc["branding_logo_at_signing"]}
        return None  # snapshot fijado explícitamente SIN marca -- no es lo mismo que "desconocido"
    proj = db.execute(
        "SELECT partner_name, partner_logo FROM rf_projects WHERE id=?", (project_id,)
    ).fetchone()
    if proj and proj["partner_logo"]:
        return {"name": proj["partner_name"] or "", "logo": proj["partner_logo"]}
    return None


_MSG_CONTENIDO_CERRADO = (
    "La revisión de este documento está cerrada (o ya está en aprobación) — no se puede modificar su contenido. "
    "Un DRP tiene que reabrirlo explícitamente antes de poder editarlo"
)


def _has_open_approval_round(db, document_id: str) -> bool:
    return db.execute(
        "SELECT 1 FROM rf_approval_rounds WHERE document_id=? AND status='open'", (document_id,)
    ).fetchone() is not None


def _comments_state(db, doc_id: str, user: dict) -> tuple[str | None, str | None]:
    """(tipo, mensaje) por el que los comentarios del documento están cerrados para ESTA
    persona, o (None, None) si puede comentar/resolver. tipo: 'closed' (sellado, revisión
    cerrada o en aprobación: nadie comenta) o 'signed' (solo quien ya firmó su revisión).
    Se relee de la base cada vez (nunca de una copia leída antes): se llama también adentro
    de la transacción de escritura, así un cierre de revisión, un sellado o una firma que se
    cuelan en el medio no dejan pasar un comentario. La firma de revisión vigente de la
    persona la deja sin comentar aunque la ronda siga abierta para los demás (su firma
    atestigua la revisión que hizo). Reabrir invalida las firmas y borra el cierre, así que
    todo vuelve a habilitarse solo."""
    row = db.execute(
        "SELECT locked, review_closed_at FROM rf_documents WHERE id=?" + FOR_UPDATE, (doc_id,)
    ).fetchone()
    if not row:
        return "closed", "Documento no encontrado"
    if row["locked"]:
        return "closed", "El documento está sellado — no admite comentarios"
    if row["review_closed_at"]:
        return "closed", ("La revisión de este documento está cerrada — no admite comentarios. "
                          "Un DRP tiene que reabrirlo para volver a comentar")
    if _has_open_approval_round(db, doc_id):
        return "closed", "El documento está en fase de aprobación — no admite comentarios"
    if user.get("uid") and db.execute(
        "SELECT 1 FROM rf_review_signatures WHERE document_id=? AND user_id=? AND invalidated_at IS NULL",
        (doc_id, user["uid"]),
    ).fetchone():
        return "signed", "Ya firmaste la revisión: no se pueden agregar comentarios"
    return None, None


def _comments_closed_reason(db, doc_id: str, user: dict) -> str | None:
    return _comments_state(db, doc_id, user)[1]


def _content_fingerprint(json_data_str: str) -> str:
    """sha256 del JSON tal como está guardado (el string exacto, no un re-serializado) --
    tiene que ser el MISMO valor que ve el cliente al leer el documento y el que se
    recalcula acá al firmar/guardar, o el chequeo de contenido cambiado da falso positivo."""
    return hashlib.sha256(json_data_str.encode("utf-8")).hexdigest()


def sealed_json_string(json_data_str: str) -> str:
    """El json_data tal como queda al sellar: el único cambio es document.status = "Aprobado"
    (Ronda 20). Lo usan sign_approval (que guarda y hashea este string) y signed-render
    (que anticipa el estado final a quien está por sellar): una sola función, para que el
    json_hash que se anticipa sea idéntico al que se graba. Ante un JSON inesperado devuelve
    el string sin tocar (no se bloquea el sellado por un campo cosmético)."""
    try:
        parsed = json.loads(json_data_str)
        parsed.setdefault("document", {})["status"] = "Aprobado"
        return json.dumps(parsed, ensure_ascii=False)
    except (ValueError, AttributeError):
        return json_data_str


def _upsert_document(db, project_id: str, doc_type: str, json_data: dict, actor: dict,
                     sender_email: str | None = None, sender_username: str | None = None) -> dict:
    """Carga o reemplaza el JSON fuente de un documento. Rechaza si el documento ya está
    sellado/inmutable, si ya tiene alguna firma (revisión o aprobación, no solo el sellado
    final -- Ronda 18, 2026-09-19: antes un documento con 3 de 4 aprobadores firmados seguía
    totalmente editable y las firmas ya grabadas quedaban apuntando a contenido reemplazado),
    o si el proyecto está cerrado/archivado. Compartida entre la carga manual (`load_document`,
    sesión DRP) y el bridge de servicio (push automático desde la Suite Documental) -- `actor`
    es el dict a loguear, solo necesita la clave "u". Para volver a editar un documento con
    firmas, ver reopen_document -- es la única vía, invalida las firmas explícitamente en vez
    de dejarlas silenciosamente desactualizadas."""
    ensure_project_active(db, project_id)
    existing = db.execute(
        "SELECT id, locked, edit_locked, review_closed_at FROM rf_documents WHERE project_id=? AND doc_type=?",
        (project_id, doc_type)
    ).fetchone()
    if existing and existing["locked"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "El documento está sellado — no puede modificarse")
    if existing and (existing["review_closed_at"] or _has_open_approval_round(db, existing["id"])):
        raise HTTPException(status.HTTP_409_CONFLICT, _MSG_CONTENIDO_CERRADO)
    if existing and existing["edit_locked"]:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "El documento ya tiene firmas registradas — un DRP tiene que reabrirlo explícitamente antes de poder editarlo",
        )

    now = time.time()
    if existing:
        # Ronda 18, segunda vuelta (revisión de Codex, 2026-09-19): el chequeo de arriba y
        # este UPDATE eran dos pasos separados -- una firma podía colarse justo entre medio
        # (demostrado por Codex intercalando esta función dentro de sign_review). La condición
        # WHERE hace que el propio UPDATE sea el chequeo: si alguien puso edit_locked=1 o
        # locked=1 entre el SELECT de arriba y acá, esta sentencia no toca ninguna fila
        # (rowcount=0) en vez de pisar el guardia silenciosamente -- una sola sentencia SQL es
        # atómica en sí misma en SQLite y en Postgres, sin necesitar una transacción explícita
        # para esto en particular.
        cur = db.execute(
            "UPDATE rf_documents SET json_data=?, loaded_by=?, updated_at=? "
            "WHERE id=? AND locked=0 AND edit_locked=0 AND review_closed_at IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM rf_approval_rounds r WHERE r.document_id=rf_documents.id AND r.status='open')",
            (json.dumps(json_data), actor["u"], now, existing["id"]),
        )
        if cur.rowcount == 0:
            fresh = db.execute(
                "SELECT locked, edit_locked, review_closed_at FROM rf_documents WHERE id=?", (existing["id"],)
            ).fetchone()
            if not fresh:  # lo borraron mientras esperaba el lock
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Documento no encontrado")
            if fresh and fresh["locked"]:
                raise HTTPException(status.HTTP_409_CONFLICT, "El documento está sellado — no puede modificarse")
            if fresh["review_closed_at"] or _has_open_approval_round(db, existing["id"]):
                raise HTTPException(status.HTTP_409_CONFLICT, _MSG_CONTENIDO_CERRADO)
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "El documento ya tiene firmas registradas — un DRP tiene que reabrirlo explícitamente antes de poder editarlo",
            )
        doc_id = existing["id"]
    else:
        doc_id = str(uuid.uuid4())
        # Alta del documento (y del proyecto, si es el primero) en UNA transacción que toma la fila del
        # proyecto FOR SHARE: no hay clave foránea documento->proyecto, así que sin este lock un borrado de
        # proyecto concurrente (que enumera sus documentos y luego borra la fila del proyecto) podía no ver
        # este documento y dejarlo huérfano. Con el lock el borrado espera a este alta (y luego lo ve y lo
        # borra con el resto) o termina antes (y entonces el proyecto se vuelve a crear con este documento:
        # el orden "borrar y luego cargar", consistente). Vacío en SQLite, donde BEGIN IMMEDIATE ya serializa.
        db.execute("BEGIN IMMEDIATE")
        try:
            proj = db.execute("SELECT status FROM rf_projects WHERE id=?" + FOR_SHARE, (project_id,)).fetchone()
            created_project = False
            auto_owner = None
            if proj is None:
                auto_owner = find_auto_owner(db, sender_email) if actor.get("uid") is None else None
                created_project = ensure_project(
                    db, project_id, actor["u"], private=actor.get("uid") is None,
                    owner_user_id=auto_owner["id"] if auto_owner else None,
                )
                auto_owner = confirmed_auto_owner(db, project_id, auto_owner) if created_project else None
                proj = db.execute("SELECT status FROM rf_projects WHERE id=?" + FOR_SHARE, (project_id,)).fetchone()
                if proj is None:  # lo borraron justo en el medio
                    raise HTTPException(status.HTTP_409_CONFLICT, "El proyecto cambió mientras se cargaba el documento — reintentá")
            if proj["status"] != "active":
                raise HTTPException(status.HTTP_409_CONFLICT, f"El proyecto está {proj['status']} — no admite cambios")
            db.execute(
                "INSERT INTO rf_documents (id, project_id, doc_type, json_data, loaded_by, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (doc_id, project_id, doc_type, json.dumps(json_data), actor["u"], now, now),
            )
            db.execute("COMMIT")
        except Exception as exc:
            db.execute("ROLLBACK")
            out = None if isinstance(exc, HTTPException) else translate_db_error(
                exc, unique=(status.HTTP_409_CONFLICT, "El documento se cargó a la vez desde otro lado — reintentá"))
            if out is None:
                raise
            raise out from exc
        if created_project:
            log_system_event(actor, "project_created", f"{actor['u']} creó el proyecto", project_id=project_id)
            audit_auto_owner(actor, project_id, auto_owner, sender_username)
        log_event(project_id, doc_type, actor, "document_loaded", f"{actor['u']} cargó {doc_type}")
        return {"ok": True, "document_id": doc_id}
    # El puente (actor de servicio, sin uid) crea el proyecto PRIVADO y sin dueño; un DRP que
    # carga a mano un proyecto nuevo lo sigue creando público como siempre.
    auto_owner = find_auto_owner(db, sender_email) if actor.get("uid") is None else None
    created_project = ensure_project(
        db, project_id, actor["u"], private=actor.get("uid") is None,
        owner_user_id=auto_owner["id"] if auto_owner else None,
    )
    auto_owner = confirmed_auto_owner(db, project_id, auto_owner) if created_project else None
    db.commit()
    if created_project:
        log_system_event(actor, "project_created", f"{actor['u']} creó el proyecto", project_id=project_id)
        audit_auto_owner(actor, project_id, auto_owner, sender_username)
    log_event(project_id, doc_type, actor, "document_loaded", f"{actor['u']} cargó {doc_type}")
    return {"ok": True, "document_id": doc_id}


@router.put("/{doc_type}")
def load_document(project_id: str, doc_type: str, body: LoadDocumentBody, user: dict = Depends(require_drp)):
    """DRP carga (o reemplaza) el JSON fuente. Rechaza si el documento ya está sellado/inmutable
    o si el proyecto está cerrado/archivado."""
    db = get_db()
    assert_owner_if_private(db, user, project_id)
    try:
        return _upsert_document(db, project_id, doc_type, body.json_data, user)
    except HTTPException:
        raise
    except Exception as exc:  # el UPDATE espera el lock de una firma en curso: tope de espera -> 409 limpio
        out = translate_db_error(exc)
        if out is None:
            raise
        raise out from exc


@router.delete("/{doc_type}")
def delete_document(project_id: str, doc_type: str, user: dict = Depends(require_drp)):
    """Elimina un documento puntual (no el proyecto entero). Bloqueado si está sellado —
    la inmutabilidad de un documento firmado no se salta borrándolo. El evento queda en
    el audit trail de sistema, no en el People Book (ese es del ciclo GxP del documento,
    no de acciones administrativas — sección 5 de la arquitectura)."""
    db = get_db()
    assert_owner_if_private(db, user, project_id)
    doc = _get_document_or_404(db, project_id, doc_type)
    if doc["locked"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "El documento está sellado — no puede eliminarse")
    # Ronda 18, segunda vuelta (revisión de Codex, 2026-09-19): antes solo miraba `locked` --
    # un documento con una firma de revisión (edit_locked=1, pero locked sigue en 0 porque
    # nunca llegó a sellarse) se borraba igual, y la cascada de la FK se llevaba puesta la
    # firma con él. El bloqueo tiene que depender de que EXISTA evidencia de firma, activa o
    # invalidada -- no del flag de edición actual, que un DRP puede volver a poner en 0 al
    # reabrir sin que eso implique que la historia dejó de importar. has_signature_evidence
    # (projects.py, compartida con delete_project) también excluye designaciones de ronda sin
    # firmar todavía (signed_at IS NULL) -- eso no es evidencia de firma electrónica (tercera
    # devolución de Codex).
    #
    # F-04 (informe de simulación adversarial 2026-09-23, mismo defecto que delete_project):
    # el chequeo de arriba y el DELETE de abajo corrían sueltos en autocommit -- una firma real
    # (sign_review SÍ toma BEGIN IMMEDIATE) podía intercalarse entre medio y perderse en la
    # cascada. Se releen locked/evidencia DENTRO de la misma transacción con lock de escritura
    # que el DELETE, mismo patrón que delete_project -- usando `_has_signature_evidence_locked`
    # para la relectura, no el nombre público (ver nota junto a esa asignación en projects.py).
    db.execute("BEGIN IMMEDIATE")
    try:
        # FOR_UPDATE (Postgres; vacío en SQLite): toma el lock de la fila del documento ANTES de releer
        # locked y la evidencia, como sign_review/sign_approval. Una firma simultánea entra antes (este
        # borrado la ve y se rechaza con 409) o después (encuentra el documento ya borrado y recibe 404).
        fresh_doc = db.execute(
            "SELECT locked FROM rf_documents WHERE id=?" + FOR_UPDATE, (doc["id"],)
        ).fetchone()
        if not fresh_doc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Documento no encontrado")
        if fresh_doc["locked"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "El documento está sellado — no puede eliminarse")
        if _has_signature_evidence_locked(db, doc["id"]):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "El documento tiene firmas registradas (activas o invalidadas) — no se puede eliminar, "
                "conserva evidencia de firma electrónica",
            )
        db.execute("DELETE FROM rf_documents WHERE id=?", (doc["id"],))  # cascada: corrections/comentarios
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(exc)
        if out is None:
            raise
        raise out from exc
    log_system_event(user, "document_deleted", f"{user['u']} eliminó {doc_type}", project_id=project_id, doc_type=doc_type)
    return {"ok": True}


@router.get("/{doc_type}/grants")
def list_document_grants(project_id: str, doc_type: str, user: dict = Depends(require_drp)):
    """Quién tiene acceso a ESTE documento puntual — usado por el panel "Asignar acceso"
    del dashboard, para no tener que ir a la pantalla de Usuarios a ver/otorgar accesos
    documento por documento."""
    db = get_db()
    assert_owner_if_private(db, user, project_id)
    rows = db.execute(
        "SELECT g.id, g.user_id, u.username, u.display_name, u.email, u.role, "
        "g.granted_by, g.granted_at "
        "FROM rf_document_access_grants g JOIN rf_users u ON u.id = g.user_id "
        "WHERE g.project_id=? AND g.doc_type=? ORDER BY g.granted_at",
        (project_id, doc_type),
    ).fetchall()
    return {"ok": True, "grants": [dict(r) for r in rows]}


@router.get("")
def list_documents(project_id: str, user: dict = Depends(get_current_user)):
    """DRP ve todos los documentos del proyecto. Cliente solo los que tiene habilitados.

    Orden: el que DRP haya elegido a mano para este proyecto (display_order), o si nunca
    reordenó nada, la cascada GxP por defecto -- no alfabético (doc_order.py; pedido del
    usuario 2026-09-19: alfabético mezclaba tipos sin relación con el ciclo de vida real del
    proyecto, ej. IOQ antes que HLRA, y además quería poder reordenar a mano).

    Privacidad (2026-09-19): un proyecto privado ajeno hace caer a un DRP no-dueño al mismo
    camino que cliente/partner -- mismo criterio que get_dossier (projects.py)."""
    db = get_db()
    proj = db.execute("SELECT is_private, owner_user_id, owner2_user_id FROM rf_projects WHERE id=?", (project_id,)).fetchone()
    is_owner = bool(proj) and is_project_owner(proj, user.get("uid"))
    private_and_not_owner = bool(proj) and proj["is_private"] and not is_owner
    if user.get("r") == "drp" and not private_and_not_owner:
        rows = db.execute(
            "SELECT id, doc_type, status, locked, review_closed_at, created_at, updated_at, display_order "
            "FROM rf_documents WHERE project_id=?",
            (project_id,),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT d.id, d.doc_type, d.status, d.locked, d.review_closed_at, d.created_at, d.updated_at, d.display_order "
            "FROM rf_documents d "
            "JOIN rf_document_access_grants g ON g.project_id=d.project_id AND g.doc_type=d.doc_type "
            "WHERE d.project_id=? AND g.user_id=?",
            (project_id, user.get("uid")),
        ).fetchall()
    return {"ok": True, "documents": sort_docs([dict(r) for r in rows])}


class DocumentsOrderBody(BaseModel):
    doc_types: list[str]  # orden deseado, de arriba a abajo


@router.patch("/order")
def set_documents_order(project_id: str, body: DocumentsOrderBody, user: dict = Depends(require_drp)):
    """Guarda el orden elegido a mano por DRP para los documentos de este proyecto (pedido
    del usuario, 2026-09-19: "el orden lo doy yo, quiero poder reordenar a piacere y que se
    guarde"). display_order queda como el índice dentro de `doc_types` -- se pisa entero en
    cada guardado, no se hace merge con el orden anterior. Solo toca los doc_type que existen
    en este proyecto; cualquier otro valor en la lista se ignora en silencio (defensivo, no
    debería pasar si el frontend manda la lista completa que él mismo mostró)."""
    db = get_db()
    assert_owner_if_private(db, user, project_id)
    for idx, doc_type in enumerate(body.doc_types):
        db.execute(
            "UPDATE rf_documents SET display_order=? WHERE project_id=? AND doc_type=?",
            (idx, project_id, doc_type),
        )
    db.commit()
    log_system_event(
        user, "documents_reordered", f"{user['u']} reordenó los documentos del proyecto",
        project_id=project_id,
    )
    return {"ok": True}


def _get_document_or_404(db, project_id: str, doc_type: str) -> dict:
    row = db.execute(
        "SELECT * FROM rf_documents WHERE project_id=? AND doc_type=?", (project_id, doc_type)
    ).fetchone()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Documento no encontrado")
    return dict(row)


@router.post("/{doc_type}/push-to-validacion")
def push_to_validacion(
    project_id: str, doc_type: str, body: PushToValidacionBody, user: dict = Depends(require_drp),
):
    """Manda el documento tal como está guardado acá (con las correcciones ya aplicadas) de
    vuelta a la Suite Documental (server.py) para que el motor de coherencia lo re-valide
    antes de pisar el documento real allá -- dirección INVERSA del bridge original, que solo
    empujaba Validación -> Firmas. Ver validacion_bridge.py para el detalle del contrato
    (bloqueo por CRITICO nuevo, confirmación por MAYOR/MENOR nuevo)."""
    db = get_db()
    assert_owner_if_private(db, user, project_id)
    doc = _get_document_or_404(db, project_id, doc_type)
    result = validacion_bridge.push_correction(
        project_id, doc_type, json.loads(doc["json_data"]), user["u"], confirmed=body.confirmed,
    )
    if result.get("ok"):
        log_system_event(
            user, "corrected_pushed_to_validacion",
            f"{user['u']} envió una corrección de {doc_type} a Alfa",
            project_id=project_id, doc_type=doc_type,
        )
    return JSONResponse(status_code=result.get("status") or 502, content=result)


@router.get("/{doc_type}")
def get_document(project_id: str, doc_type: str, user: dict = Depends(get_current_user)):
    check_document_access(user, project_id, doc_type)
    db = get_db()
    doc = _get_document_or_404(db, project_id, doc_type)
    comments = db.execute(
        "SELECT id, section_key, content, resolved, user_id, username, created_at, parent_id "
        "FROM rf_section_comments WHERE document_id=? ORDER BY section_key, created_at",
        (doc["id"],),
    ).fetchall()
    # content_fingerprint ANTES de parsear json_data -- tiene que ser el hash del string
    # exacto guardado, no de un re-serializado (Ronda 18: el cliente lo guarda tal cual y lo
    # reenvía al firmar/guardar; el backend recalcula del mismo string al recibirlo).
    content_fingerprint = _content_fingerprint(doc["json_data"])
    branding = _branding_for_document(db, project_id, doc)
    doc["json_data"] = json.loads(doc["json_data"])
    # 2026-09-23 (reportado por el usuario): check_document_access (arriba) deja ver este
    # documento a cualquier DRP de un proyecto no privado, pero firmarlo ahora exige
    # asignación (check_can_sign, ver deps.py) -- sin este campo, review.html mostraba el
    # menú de firmas igual para cualquier DRP, y el 403 recién aparecía al apretar el botón.
    can_sign = has_sign_access(user, project_id, doc_type)
    # La pantalla decide qué mostrar con esto (solo lectura), pero el control real está en los
    # endpoints de comentarios y de carga, que lo rechazan con 409 por su cuenta.
    comments_closed, comments_closed_reason = _comments_state(db, doc["id"], user)
    return {
        "ok": True, "document": doc, "comments": [dict(c) for c in comments],
        "partner_branding": branding, "content_fingerprint": content_fingerprint,
        "can_sign": can_sign,
        "comments_closed": comments_closed, "comments_closed_reason": comments_closed_reason,
    }


@router.get("/{doc_type}/signed-render")
def get_signed_render(
    project_id: str, doc_type: str, include_pending: bool = False, user: dict = Depends(get_current_user),
):
    """JSON del documento con la sección 'firmas-horizontales' rellena con las firmas reales
    (revisión + aprobación, Ronda 20 -- reemplaza a la vieja 'tabla-firmas-final', tipo
    eliminado del sistema de renderizado) — para que "Ver PDF" de un documento suelto muestre
    lo mismo que va a mostrar el Libro compilado, en vez de una tabla vacía o desactualizada.

    `include_pending=true` (usado al generar el PDF que se va a adjuntar en la firma que
    sella) suma también la propia firma del usuario logueado si es firmante de una ronda de
    aprobación abierta y todavía no firmó — esa firma se va a grabar un instante después, en
    la misma acción de sellar, así que el documento hasheado para siempre tiene que mostrarla."""
    check_document_access(user, project_id, doc_type)
    db = get_db()
    doc = _get_document_or_404(db, project_id, doc_type)
    # Del contenido REAL guardado, no de esta proyección (que ya trae firmas/branding
    # inyectados) -- es lo que sign_review/sign_approval van a recalcular para comparar.
    content_fingerprint = _content_fingerprint(doc["json_data"])
    data = json.loads(doc["json_data"])
    firmas_split = collect_signatures_split(db, [doc["id"]])[doc["id"]]
    firmas_revision, firmas_aprobacion = firmas_split["revision"], firmas_split["aprobacion"]

    # Estado final anticipado: solo para quien está por dar la firma que SELLA (ver abajo).
    sellando = False
    json_hash_final = None
    if include_pending:
        pending = db.execute(
            "SELECT sig.role_label, sig.round_id, sig.sign_order FROM rf_approval_signers sig "
            "JOIN rf_approval_rounds rnd ON rnd.id = sig.round_id "
            "WHERE rnd.document_id=? AND rnd.status='open' AND sig.user_id=? AND sig.signed_at IS NULL",
            (doc["id"], user["uid"]),
        ).fetchone()
        if pending:
            nombre = user["d"] or user["u"]
            # 2026-09-23: previsualización de la firma cursiva propia (todavía no firmó, no
            # hay snapshot -- se lee el valor configurado ahora, en vivo, como preview de lo
            # que va a quedar congelado apenas firme de verdad).
            urow_pending = db.execute(
                "SELECT signature_display_name, is_superadmin FROM rf_users WHERE id=?", (user["uid"],)
            ).fetchone()
            firma_cursiva = (urow_pending["signature_display_name"] if urow_pending else None) or nombre
            firma = {
                "rol": pending["role_label"] or "Aprobador", "nombre": nombre,
                "iniciales": _fmt_iniciales(nombre), "firmaCursiva": firma_cursiva,
                "fecha": _fmt_fecha(time.time()),
            }
            # Misma regla que sign_approval: sella quien tiene el mayor sign_order de la ronda
            # y ya firmaron todos los anteriores; el superadmin no firma. Se decide acá, en el
            # servidor, con datos releídos -- nada viene del cliente.
            todos = db.execute(
                "SELECT sign_order, signed_at FROM rf_approval_signers WHERE round_id=?",
                (pending["round_id"],),
            ).fetchall()
            es_ultimo = pending["sign_order"] == max(t["sign_order"] for t in todos)
            faltan_antes = any(t["sign_order"] < pending["sign_order"] and not t["signed_at"] for t in todos)
            es_superadmin = bool(urow_pending["is_superadmin"]) if urow_pending else False
            sellando = bool(es_ultimo and not faltan_antes and not es_superadmin and not doc["locked"])
            if sellando:
                # La conformidad que va a quedar grabada en la firma es la vigente de la
                # persona (misma consulta que sign_approval); acá no se inventa un id, se
                # reutiliza el mismo y _resolve_consent_ids lo rotula igual que después.
                firma["consent_id"] = get_consent_id_for_signing(db, user["uid"])
            firmas_aprobacion.append(firma)

    if sellando:
        sealed_str = sealed_json_string(doc["json_data"])
        data = json.loads(sealed_str)
        json_hash_final = hashlib.sha256(sealed_str.encode()).hexdigest()
        # branding_captured_at_signing=0: sign_approval fija al sellar la marca ACTUAL del
        # proyecto; un snapshot viejo que quedara en la fila no debe pisarla en la anticipada.
        doc = dict(doc, locked=1, locked_at=time.time(), pdf_hash=None, json_hash=json_hash_final,
                   branding_captured_at_signing=0)

    _resolve_consent_ids(db, firmas_revision, firmas_aprobacion)
    data = inject_signatures_section(data, doc, firmas_revision, firmas_aprobacion)
    if sellando:
        # La huella del PDF no puede ir dentro del propio PDF: el renderer lo dice en vez de
        # imprimir una huella que no sea la real.
        next(x for x in data["secciones"] if x.get("tipo") == "firmas-horizontales")["pdfHashEnRegistro"] = True
    # Si está sellado, usa el branding FIJADO al sellar (Ronda 18) -- no el actual del
    # proyecto. Solo en esta proyección de render -- nunca se guarda, `data` acá es lo que ya
    # devuelve inject_signatures_section (firmas incluidas "as of now"), no el documento
    # editable. template-base.js lee este campo para dibujar el segundo logo/nombre.
    branding = _branding_for_document(db, project_id, doc)
    if branding:
        data["_partnerBranding"] = branding
    # Marca blanca del proyecto (sin ningun logo; solo un nombre en texto), solo en esta proyeccion de render.
    aplicar_marca_blanca(db, project_id, data)
    # is_original=False siempre acá -- esta es una proyección regenerada con datos actuales
    # (firmas "as of now", branding actual), nunca el artefacto exacto que se selló. Ver
    # GET .../original para los bytes reales del PDF sellado, cuando existen.
    return {"ok": True, "data": data, "content_fingerprint": content_fingerprint, "is_original": False}


class ReopenDocumentBody(BaseModel):
    reason: str


@router.post("/{doc_type}/reopen")
def reopen_document(
    project_id: str, doc_type: str, body: ReopenDocumentBody, user: dict = Depends(get_current_user),
):
    """Única vía para volver a editar un documento con firmas (Ronda 18, 2026-09-19). Nunca
    borra una firma -- las marca invalidated_at/invalidated_reason, quedan como evidencia de
    que existieron y de por qué dejaron de valer. Si hay una ronda de aprobación abierta con
    firmantes parciales, se cancela (no queda "medio abierta" sobre contenido que va a
    cambiar). Requiere motivo explícito, no vacío -- se audita.

    DRP siempre puede reabrir. Partner (rol intermedio, 2026-09-19) puede reabrir solo los
    documentos donde tiene un grant explícito -- check_document_access ya hace exactamente
    esa distinción (DRP pasa siempre, cualquier otro rol necesita el grant); cliente queda
    afuera acá explícitamente, aunque tenga grant, porque reabrir no es parte de lo que
    puede hacer ese rol."""
    if user.get("r") not in ("drp", "partner"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requiere rol DRP o partner con acceso a este documento")
    db = get_db()
    if is_ownerless_private(db, project_id):
        # Reabrir invalida firmas: en un privado sin dueño (puente) solo el superadmin; un
        # asignado (DRP o partner) recibe 403 y quien no tiene acceso, 404.
        assert_owner_if_private(db, user, project_id)
        if user.get("r") != "drp":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el superadministrador o el dueño del proyecto pueden hacer esto.")
    else:
        check_document_access(user, project_id, doc_type)
    # Lo cerrado (o archivado: un archivado cerrado vuelve a cerrado al desarchivarlo) no se reabre: solo una ronda en curso.
    ensure_project_active(db, project_id)
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El motivo de reapertura es obligatorio")
    doc = _get_document_or_404(db, project_id, doc_type)
    if doc["locked"]:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "El documento está sellado (aprobación completa) — no se puede reabrir",
        )
    # Un documento con la revisión cerrada también hay que poder reabrirlo aunque todavía no
    # tenga firmas (edit_locked=0): antes quedaba "Revisión cerrada" para siempre.
    if not doc["edit_locked"] and not doc["review_closed_at"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El documento no tiene firmas, no hace falta reabrirlo")

    now = time.time()
    # Codex (tercera devolución, 2026-09-19): inyectando un fallo en el UPDATE final
    # (edit_locked=0) con estos como statements sueltos en autocommit (ver db.py), las firmas
    # ya quedaban invalidadas -- committeadas cada una por su cuenta -- mientras edit_locked
    # seguía en 1: reapertura fallida a medias, firmas invalidadas sin poder volver a editar
    # ni reintentar limpio. db.commit() al final no agrupaba nada retroactivamente, cada
    # execute() ya se había confirmado solo. Mismo patrón que sign_review/sign_approval:
    # invalidar + cancelar + desbloquear, todo en una sola transacción real.
    #
    # F-03 (informe de simulación adversarial 2026-09-23): el `doc["locked"]` chequeado arriba
    # se leyó ANTES de este BEGIN IMMEDIATE y nunca se releía adentro -- un sellado real podía
    # intercalarse entre esa lectura y acá, y esta función invalidaba igual las firmas de un
    # documento que ya había terminado de sellarse en el medio. Mismo motivo por el que
    # sign_review/sign_approval releen `locked` fresco dentro de su propia transacción; acá
    # faltaba ese re-chequeo pese a que el comentario de arriba ya hablaba de "una sola
    # transacción real".
    db.execute("BEGIN IMMEDIATE")
    try:
        # FOR_UPDATE: serializa con una firma simultánea (que toma el mismo lock): o la firma entra
        # antes y esta reapertura la invalida, o entra después sobre el documento ya reabierto.
        fresh_doc = db.execute(
            "SELECT locked, edit_locked, review_closed_at FROM rf_documents WHERE id=?" + FOR_UPDATE, (doc["id"],)
        ).fetchone()
        if not fresh_doc or fresh_doc["locked"]:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "El documento está sellado (aprobación completa) — no se puede reabrir",
            )
        if not fresh_doc["edit_locked"] and not fresh_doc["review_closed_at"]:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "El documento no tiene firmas, no hace falta reabrirlo")
        db.execute(
            "UPDATE rf_review_signatures SET invalidated_at=?, invalidated_reason=? "
            "WHERE document_id=? AND invalidated_at IS NULL",
            (now, reason, doc["id"]),
        )
        open_rounds = db.execute(
            "SELECT id FROM rf_approval_rounds WHERE document_id=? AND status='open'", (doc["id"],)
        ).fetchall()
        for rnd in open_rounds:
            db.execute(
                "UPDATE rf_approval_signers SET invalidated_at=?, invalidated_reason=? "
                "WHERE round_id=? AND invalidated_at IS NULL",
                (now, reason, rnd["id"]),
            )
            db.execute("UPDATE rf_approval_rounds SET status='cancelled' WHERE id=?", (rnd["id"],))
        # Al reabrir también se reabre la revisión: las firmas quedaron invalidadas y el contenido
        # va a cambiar, así que el cierre anterior ya no vale (había que volver a cerrarla).
        db.execute(
            "UPDATE rf_documents SET edit_locked=0, review_closed_at=NULL, review_closed_by=NULL, updated_at=? WHERE id=?",
            (now, doc["id"]),
        )
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(exc)
        if out is None:
            raise
        raise out from exc
    log_system_event(
        user, "document_reopened", f"{user['u']} reabrió {doc_type} para editar — motivo: {reason}",
        project_id=project_id, doc_type=doc_type,
    )
    return {"ok": True}


@router.get("/{doc_type}/original")
def get_original_pdf(project_id: str, doc_type: str, user: dict = Depends(get_current_user)):
    """Bytes exactos del PDF que se selló, tal cual se guardaron -- nunca regenerado. Distinto
    de /signed-render, que siempre arma una proyección con datos actuales. 404 explícito (no
    un PDF inventado), con un mensaje que distingue el motivo real entre TRES estados
    (revisión de Codex, 2026-09-19, segunda y tercera devolución): documento que todavía no se
    selló; sellado antes de que original_stored existiera (histórico esperado, sin PDF por
    diseño); y original_stored=1 sin pdf_data (inconsistencia de ALMACENAMIENTO -- el sellado
    creyó haber guardado el PDF y no está, un bug o una pérdida de datos, no un documento
    "anterior a la funcionalidad" -- antes los dos últimos casos compartían el mismo mensaje)."""
    check_document_access(user, project_id, doc_type)
    db = get_db()
    doc = _get_document_or_404(db, project_id, doc_type)
    if not doc["locked"]:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Este documento todavía no está sellado — no existe un PDF original que descargar.",
        )
    if doc["original_stored"] and not doc["pdf_data"]:
        log_system_event(
            user, "original_pdf_missing_inconsistency",
            f"{user['u']} pidió el PDF original de {doc_type}: original_stored=1 pero sin pdf_data "
            "(inconsistencia de almacenamiento, no un documento histórico)",
            project_id=project_id, doc_type=doc_type,
        )
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Este documento debería tener el PDF original guardado pero no está disponible — "
            "es una inconsistencia de almacenamiento, no un documento sellado antes de esta "
            "función. Contactá a soporte, no reintentar el sellado.",
        )
    if not doc["original_stored"]:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Este documento se selló antes de que se empezara a guardar el artefacto original — "
            "solo se conserva su hash, no se puede descargar el PDF original exacto.",
        )
    pdf_bytes = base64.b64decode(doc["pdf_data"])
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{doc_type}-original.pdf"'},
    )


def _reject_if_comments_closed(db, doc_id: str, user: dict, project_id: str, doc_type: str, evento: str) -> None:
    """Rechazo temprano (409) con rastro en el People Book: un comentario o una resolución
    contra un documento cerrado no debería llegar nunca desde la pantalla (no ofrece la caja),
    así que cuando llega es un intento directo contra la API y vale dejarlo asentado."""
    reason = _comments_closed_reason(db, doc_id, user)
    if reason:
        try:
            log_event(project_id, doc_type, user, evento, f"{user['u']}: rechazado (409) {reason}")
        except Exception:
            pass
        raise HTTPException(status.HTTP_409_CONFLICT, reason)


@router.post("/{doc_type}/sections/{section_key}/comments")
def add_comment(
    project_id: str, doc_type: str, section_key: str, body: CommentBody,
    user: dict = Depends(get_current_user),
):
    """Guardado explícito (no autosave) — el revisor escribe y toca "Guardar comentario".
    Cada comentario es una fila nueva, atribuida a su autor; no pisa comentarios de otros
    revisores en la misma sección. Nunca toca rf_documents.json_data.

    Sin `parent_id`: es un comentario raíz nuevo, dispara mail a TODO DRP activo, sin excluir
    al autor — confirmado con el usuario (2026-08-31): con un solo DRP en el sistema, excluir
    al autor significaba que nunca le llegaba nada a él mismo cuando comentaba.

    Con `parent_id`: es una respuesta (hilo plano, sección pedida 2026-09-01) -- notifica SOLO
    al autor del comentario raíz, no a todo DRP, salvo que se esté respondiendo a sí mismo."""
    check_document_access(user, project_id, doc_type)
    db = get_db()
    ensure_project_active(db, project_id)
    doc = _get_document_or_404(db, project_id, doc_type)
    if doc["locked"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "El documento está sellado — no admite comentarios")
    _reject_if_comments_closed(db, doc["id"], user, project_id, doc_type, "comment_rejected")

    parent = None
    if body.parent_id is not None:
        parent = db.execute(
            "SELECT id, document_id, parent_id, user_id FROM rf_section_comments WHERE id=?",
            (body.parent_id,),
        ).fetchone()
        if not parent or parent["document_id"] != doc["id"]:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Comentario padre no encontrado en este documento")
        if parent["parent_id"] is not None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "No se puede responder a una respuesta -- respondé al comentario raíz del hilo",
            )

    now = time.time()
    recent = db.execute(
        "SELECT COUNT(*) AS n FROM rf_section_comments WHERE user_id=? AND created_at>?",
        (user["uid"], now - config.COMMENT_RATE_WINDOW_S),
    ).fetchone()["n"]
    if recent >= config.COMMENT_RATE_MAX:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Demasiados comentarios en poco tiempo -- esperá unos minutos antes de seguir.",
        )
    # Transacción con lock de la fila del documento: se vuelve a comprobar que los comentarios
    # sigan abiertos JUSTO antes de escribir (un cierre de revisión o una firma simultánea no
    # pueden colarse entre el chequeo de arriba y el INSERT).
    db.execute("BEGIN IMMEDIATE")
    try:
        reason = _comments_closed_reason(db, doc["id"], user)
        if reason:
            raise HTTPException(status.HTTP_409_CONFLICT, reason)
        cur = db.execute(
            "INSERT INTO rf_section_comments "
            "(document_id, section_key, content, resolved, user_id, username, created_at, parent_id) "
            "VALUES (?,?,?,0,?,?,?,?)",
            (doc["id"], section_key, body.content, user["uid"], user["u"], now, body.parent_id),
        )
        comment_id = cur.lastrowid
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(exc)
        if out is None:
            raise
        raise out from exc
    log_event(
        project_id, doc_type, user,
        "comment_reply_added" if parent else "comment_added",
        f"{user['u']} " + (
            f"respondió un comentario en la sección '{section_key}'" if parent
            else f"comentó la sección '{section_key}'"
        ),
    )

    doc_link = f"{config.APP_BASE_URL}/app/review.html?project={project_id}&doc={doc_type}"
    if parent:
        if parent["user_id"] and parent["user_id"] != user["uid"]:
            author = db.execute("SELECT email, display_name FROM rf_users WHERE id=?", (parent["user_id"],)).fetchone()
            if author and author["email"]:
                email_resend.send_comment_reply_email(
                    author["email"], author["display_name"], project_id, doc_type,
                    section_key, user["u"], body.content, doc_link,
                )
    else:
        drp_users = db.execute(
            "SELECT email, display_name FROM rf_users WHERE role='drp' AND is_active=1"
        ).fetchall()
        for drp in drp_users:
            email_resend.send_new_comment_email(
                drp["email"], drp["display_name"], project_id, doc_type, section_key, user["u"], body.content, doc_link,
            )

    return {
        "ok": True,
        "comment": {
            "id": comment_id, "section_key": section_key, "content": body.content,
            "resolved": 0, "user_id": user["uid"], "username": user["u"], "created_at": now,
            "parent_id": body.parent_id,
        },
    }


@router.get("/{doc_type}/people-book")
def get_people_book(project_id: str, doc_type: str, user: dict = Depends(require_drp)):
    """Libro de Validación, sección People — audit trail del documento (sección 6).
    Sin interfaz visual todavía: expone los datos crudos para que DRP los consulte."""
    db = get_db()
    # Trabajo sobre el documento (no gestión del proyecto): lo ve quien puede ver ESE documento
    # (en un privado, dueño o asignado a él).
    check_document_access(user, project_id, doc_type)
    rows = db.execute(
        "SELECT username, event_type, description, created_at FROM rf_people_book_events "
        "WHERE project_id=? AND doc_type=? ORDER BY created_at",
        (project_id, doc_type),
    ).fetchall()
    return {"ok": True, "events": [dict(r) for r in rows]}


def _list_comments(db, project_id: str, doc_type: str) -> list[dict]:
    """Comentarios de sección de un documento, más viejo primero por sección. Compartida
    entre el endpoint de usuario (`list_comments`) y el bridge de servicio."""
    doc = _get_document_or_404(db, project_id, doc_type)
    rows = db.execute(
        "SELECT id, section_key, content, resolved, user_id, username, created_at, parent_id "
        "FROM rf_section_comments WHERE document_id=? ORDER BY section_key, created_at",
        (doc["id"],),
    ).fetchall()
    return [dict(r) for r in rows]


@router.get("/{doc_type}/comments")
def list_comments(project_id: str, doc_type: str, user: dict = Depends(get_current_user)):
    check_document_access(user, project_id, doc_type)
    db = get_db()
    return {"ok": True, "comments": _list_comments(db, project_id, doc_type)}


@router.patch("/{doc_type}/sections/{section_key}/comments/{comment_id}/resolve")
def resolve_comment(
    project_id: str, doc_type: str, section_key: str, comment_id: int, user: dict = Depends(require_drp),
):
    """DRP confirma que ya consideró ese comentario puntual — habilita la firma de revisión
    cuando todos los comentarios del documento están resueltos (sección 5.1). Avisa por mail
    al autor del comentario (sección pedida 2026-09-01), salvo que DRP se esté resolviendo
    un comentario propio.

    2026-10-07 (security-checklist, medida 14): único endpoint DRP-only de este router sin
    assert_owner_if_private -- un DRP no dueño de un proyecto privado podía resolver
    comentarios ahí conociendo los IDs, igual que ya lo tienen load_document/delete_document/
    list_document_grants/set_documents_order/push_to_validacion/get_people_book."""
    db = get_db()
    # Resolver comentarios es trabajo sobre el documento asignado, no gestión del proyecto.
    check_document_access(user, project_id, doc_type)
    doc = _get_document_or_404(db, project_id, doc_type)
    comment = db.execute(
        "SELECT user_id FROM rf_section_comments WHERE id=? AND document_id=? AND section_key=?",
        (comment_id, doc["id"], section_key),
    ).fetchone()
    if not comment:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Comentario no encontrado")
    _reject_if_comments_closed(db, doc["id"], user, project_id, doc_type, "comment_resolve_rejected")
    db.execute("BEGIN IMMEDIATE")
    try:
        reason = _comments_closed_reason(db, doc["id"], user)
        if reason:
            raise HTTPException(status.HTTP_409_CONFLICT, reason)
        db.execute(
            "UPDATE rf_section_comments SET resolved=1 WHERE id=? AND document_id=? AND section_key=?",
            (comment_id, doc["id"], section_key),
        )
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        out = None if isinstance(exc, HTTPException) else translate_db_error(exc)
        if out is None:
            raise
        raise out from exc
    log_event(project_id, doc_type, user, "comment_resolved", f"DRP resolvió un comentario en la sección '{section_key}'")

    if comment["user_id"] and comment["user_id"] != user["uid"]:
        author = db.execute("SELECT email, display_name FROM rf_users WHERE id=?", (comment["user_id"],)).fetchone()
        if author and author["email"]:
            doc_link = f"{config.APP_BASE_URL}/app/review.html?project={project_id}&doc={doc_type}"
            email_resend.send_comment_resolved_email(
                author["email"], author["display_name"], project_id, doc_type, section_key, doc_link,
            )
    return {"ok": True}
