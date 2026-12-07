"""
routers/bridge.py — Integración servicio-a-servicio con la Suite Documental (server.py).

Todo acá vive bajo Depends(require_service_token) -- nunca sesión de usuario, nunca cookie.
La Suite Documental es siempre quien llama, y este servicio nunca inicia una llamada hacia
ella: Validación empuja documentos y proyectos (escritura), y consulta comentarios y el
estado de firma de los documentos de un proyecto (lectura: GET .../documents-status, solo
SELECT, sin contenido ni datos personales). Reusa la misma lógica interna que ya usan los
endpoints de usuario (_upsert_document, _list_comments en documents.py) para no duplicar
validaciones -- documento sellado, proyecto activo, etc. quedan cubiertas igual acá.
"""
import json
import re
import time
import unicodedata
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from ..audit import log_system_event
from ..db import get_db
from ..deps import require_service_token
from .book import limpiar_involucrados, limpiar_marca_blanca_nombre
from .documents import _list_comments, _upsert_document
from .projects import _ID_RE, audit_auto_owner, confirmed_auto_owner, ensure_project, find_auto_owner

router = APIRouter(prefix="/bridge/projects/{project_id}/documents", tags=["bridge"])

# Sin /documents en el prefijo -- acciones a nivel proyecto, no documento.
project_router = APIRouter(prefix="/bridge/projects", tags=["bridge"])


_SENDER_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean_sender_email(v):
    """Correo de la cuenta del gestor que disparo el envio, solo para elegir dueno al CREAR el
    proyecto. Minuscula, formato basico y <=254; cualquier otra cosa se descarta (None): un
    correo dudoso nunca bloquea el envio, simplemente no asigna dueno."""
    if v is None:
        return None
    if not isinstance(v, str):
        raise ValueError("sender_email debe ser texto")
    v = v.strip().lower()
    if not v or len(v) > 254 or not _SENDER_EMAIL_RE.match(v):
        return None
    return v


def _clean_sender_username(v):
    """Cuenta del gestor que disparo el envio (solo para el detalle de auditoria). Texto sin
    caracteres de control/formato, <=80; cualquier otra cosa se descarta (None)."""
    if v is None:
        return None
    if not isinstance(v, str):
        raise ValueError("sender_username debe ser texto")
    v = v.strip()
    if not v or len(v) > 80 or any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in v):
        return None
    return v


def _iso_utc(ts) -> str | None:
    """Epoch (float) -> ISO 8601 en UTC. None si falta o es inválido (falla cerrado)."""
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


# Una sola consulta, sin N+1. "Ronda vigente" = la MÁS RECIENTE del documento (created_at DESC,
# desempate por id; mismo criterio que GET approval-round en signatures.py). Tras una reapertura
# esa ronda queda 'cancelled' y el documento unlocked, así que nunca se puede leer "aprobado".
# Los firmantes solo se cuentan si la ronda vigente está open/sealed y sin invalidar.
_DOCS_STATUS_SQL = """
SELECT d.doc_type, d.status, d.locked, d.review_closed_at, d.json_hash,
       r.status AS round_status, r.sealed_at AS round_sealed_at,
       CASE WHEN r.status IN ('open','sealed') THEN
            (SELECT COUNT(*) FROM rf_approval_signers s
              WHERE s.round_id = r.id AND s.invalidated_at IS NULL)
            ELSE 0 END AS signers_total,
       CASE WHEN r.status IN ('open','sealed') THEN
            (SELECT COUNT(*) FROM rf_approval_signers s
              WHERE s.round_id = r.id AND s.invalidated_at IS NULL AND s.signed_at IS NOT NULL)
            ELSE 0 END AS signers_signed
  FROM rf_documents d
  LEFT JOIN rf_approval_rounds r
    ON r.id = (SELECT r2.id FROM rf_approval_rounds r2
                WHERE r2.document_id = d.id
                ORDER BY r2.created_at DESC, r2.id DESC LIMIT 1)
 WHERE d.project_id = ?
 ORDER BY d.doc_type
"""


@project_router.get("/{project_id}/documents-status")
def documents_status(project_id: str, actor: dict = Depends(require_service_token)):
    """Estado de firma de cada documento de un proyecto, SOLO LECTURA (sin contenido ni
    nombres de firmantes). Proyecto inexistente en Firmas -> lista vacía (para quien consulta
    significa "nada enviado"). Solo `sealed` + `locked` permite concluir "aprobado"; en
    cualquier otro caso sealed_at y json_hash van en null."""
    if not project_id or not _ID_RE.match(project_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "project_id inválido")
    db = get_db()
    out = []
    for row in db.execute(_DOCS_STATUS_SQL, (project_id,)).fetchall():
        locked = bool(row["locked"])
        rstatus = row["round_status"]
        if rstatus not in ("open", "sealed", "cancelled"):
            rstatus = None
        sealed = locked and rstatus == "sealed"
        out.append({
            "doc_type": row["doc_type"],
            "status": row["status"],
            "locked": locked,
            "review_closed": row["review_closed_at"] is not None,
            "approval_round": rstatus,
            "sealed_at": _iso_utc(row["round_sealed_at"]) if sealed else None,
            "json_hash": (row["json_hash"] or None) if sealed else None,
            "signers_total": int(row["signers_total"] or 0),
            "signers_signed": int(row["signers_signed"] or 0),
        })
    return {"ok": True, "documents": out}


# Firmantes de documentos SELLADOS. Una sola consulta, sin N+1. La ronda vigente se elige con el
# mismo criterio que _DOCS_STATUS_SQL; solo cuentan documentos locked=1 con esa ronda 'sealed'.
# No se selecciona justification_text ni json_data (datos que el puente no necesita).
_SEALED_SIGNERS_SQL = """
SELECT d.doc_type, d.json_hash, s.role_label, s.display_name_at_signing, s.signature_name_at_signing,
       s.username, s.sign_order, s.signed_at, s.content_fingerprint
  FROM rf_documents d
  JOIN rf_approval_rounds r
    ON r.id = (SELECT r2.id FROM rf_approval_rounds r2
                WHERE r2.document_id = d.id
                ORDER BY r2.created_at DESC, r2.id DESC LIMIT 1)
  JOIN rf_approval_signers s ON s.round_id = r.id
 WHERE d.project_id = ?
   AND d.locked = 1
   AND r.status = 'sealed'
   AND s.signed_at IS NOT NULL
   AND s.invalidated_at IS NULL
 ORDER BY d.doc_type, s.sign_order
"""


# Firmas de REVISION de los mismos documentos sellados (solo las vigentes). Mismo criterio de documento sellado que
# _SEALED_SIGNERS_SQL; no se selecciona justification_text ni json_data.
_SEALED_REVIEW_SQL = """
SELECT d.doc_type, d.json_hash, s.role_label, s.display_name_at_signing, s.signature_name_at_signing,
       s.username, s.signed_at, s.content_fingerprint
  FROM rf_documents d
  JOIN rf_approval_rounds r
    ON r.id = (SELECT r2.id FROM rf_approval_rounds r2
                WHERE r2.document_id = d.id
                ORDER BY r2.created_at DESC, r2.id DESC LIMIT 1)
  JOIN rf_review_signatures s ON s.document_id = d.id
 WHERE d.project_id = ?
   AND d.locked = 1
   AND r.status = 'sealed'
   AND s.signed_at IS NOT NULL
   AND s.invalidated_at IS NULL
 ORDER BY d.doc_type, s.signed_at
"""


@project_router.get("/{project_id}/sealed-signers")
def sealed_signers(project_id: str, actor: dict = Depends(require_service_token)):
    """Firmantes de los documentos sellados de un proyecto, SOLO LECTURA, para que la Suite
    Documental arme la matriz de aprobaciones. Contiene nombres de personas: solo responde con
    el token del puente. Nunca incluye justification_text ni el contenido del documento.
    Proyecto inexistente -> entries vacío."""
    if not project_id or not _ID_RE.match(project_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "project_id inválido")
    db = get_db()
    entries = []
    for row in db.execute(_SEALED_SIGNERS_SQL, (project_id,)).fetchall():
        entries.append({
            "doc_type": row["doc_type"],
            "round_status": "sealed",
            "phase": "approval",
            "signed_at": float(row["signed_at"]),
            "role_label": row["role_label"],
            "display_name": row["display_name_at_signing"] or row["username"],
            "signature_name": row["signature_name_at_signing"],
            "username": row["username"],
            "sign_order": row["sign_order"],
            "audit_hash": row["content_fingerprint"],
            "json_hash": row["json_hash"] or None,
        })
    # Revision: clave aparte (aditiva) para no cambiar el contrato de `entries` (aprobacion).
    review_entries = []
    for row in db.execute(_SEALED_REVIEW_SQL, (project_id,)).fetchall():
        review_entries.append({
            "doc_type": row["doc_type"],
            "round_status": "sealed",
            "phase": "review",
            "signed_at": float(row["signed_at"]),
            "role_label": row["role_label"],
            "display_name": row["display_name_at_signing"] or row["username"],
            "signature_name": row["signature_name_at_signing"],
            "username": row["username"],
            "sign_order": None,
            "audit_hash": row["content_fingerprint"],
            "json_hash": row["json_hash"] or None,
        })
    return {"ok": True, "entries": entries, "review_entries": review_entries}


class BrandingBody(BaseModel):
    name: str
    logo: str | None = None


def _clean_identity_text(v: str | None) -> str | None:
    """Texto de identidad del proyecto: sin caracteres de control/formato/sustitutos, recortado.
    Devuelve '' si queda vacío (= borrar el dato). El largo lo limita el modelo (422)."""
    if v is None:
        return None
    if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in v):
        raise ValueError("caracteres no permitidos")
    return v.strip()


class ProjectIdentityBody(BaseModel):
    """Identidad del proyecto en el gestor. Todo opcional: un envío sin este bloque (cliente
    viejo del puente) sigue funcionando igual. String vacío = el gestor no tiene el dato ->
    se borra; clave ausente / null = no se toca."""
    code: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=200)
    system_name: str | None = Field(default=None, max_length=200)
    # Personas que participaron sin firmar [{nombre, rol}]. Opcional y tolerante: una lista invalida se DESCARTA (queda
    # None = no se toca lo guardado) sin hacer fallar el envio del documento. [] = el gestor la vacio.
    involucrados: Any = None
    # Marca blanca del proyecto (sin ningun logo; solo un nombre en texto). Opcional y tolerante: un valor invalido se DESCARTA
    # (queda None = no se toca lo guardado) sin hacer fallar el envio. marca_blanca solo vale si es un booleano.
    marca_blanca: Any = None
    marca_blanca_nombre: Any = None

    @field_validator("marca_blanca", mode="before")
    @classmethod
    def _clean_marca_blanca(cls, v):
        return v if isinstance(v, bool) else None

    @field_validator("marca_blanca_nombre", mode="before")
    @classmethod
    def _clean_marca_blanca_nombre(cls, v):
        return limpiar_marca_blanca_nombre(v)

    @field_validator("code", "name", "system_name")
    @classmethod
    def _clean(cls, v):
        return _clean_identity_text(v)

    @field_validator("involucrados", mode="before")
    @classmethod
    def _clean_involucrados(cls, v):
        return limpiar_involucrados(v) if v is not None else None


def _apply_project_identity(db, project_id: str, ident: "ProjectIdentityBody | None") -> None:
    """Guarda código y nombre del sistema (siempre que vengan) y completa el nombre legible
    solo si está vacío (un nombre puesto a mano en Firmas no se pisa). SQL parametrizado."""
    if ident is None:
        return
    now = time.time()
    if ident.code is not None:
        db.execute("UPDATE rf_projects SET project_code=?, updated_at=? WHERE id=?",
                   (ident.code or None, now, project_id))
    if ident.system_name is not None:
        db.execute("UPDATE rf_projects SET system_name=?, updated_at=? WHERE id=?",
                   (ident.system_name or None, now, project_id))
    if ident.involucrados is not None:
        db.execute("UPDATE rf_projects SET involucrados=?, updated_at=? WHERE id=?",
                   (json.dumps(ident.involucrados, ensure_ascii=False), now, project_id))
    if ident.marca_blanca is not None:
        db.execute("UPDATE rf_projects SET marca_blanca=?, updated_at=? WHERE id=?",
                   (1 if ident.marca_blanca else 0, now, project_id))
    if ident.marca_blanca_nombre is not None:
        db.execute("UPDATE rf_projects SET marca_blanca_nombre=?, updated_at=? WHERE id=?",
                   (ident.marca_blanca_nombre or None, now, project_id))
    if ident.name:
        db.execute(
            "UPDATE rf_projects SET display_name=?, updated_at=? "
            "WHERE id=? AND (display_name IS NULL OR display_name='')",
            (ident.name, now, project_id),
        )


def _apply_project_branding(db, project_id: str, branding: "BrandingBody | None") -> None:
    """Guarda la empresa partner/cliente (nombre y logo) del proyecto. None = no se toca. Lo usan el
    envío de un documento y el PUT del proyecto. SQL parametrizado."""
    if branding is None:
        return
    db.execute(
        "UPDATE rf_projects SET partner_name=?, partner_logo=?, updated_at=? WHERE id=?",
        (branding.name or None, branding.logo, time.time(), project_id),
    )


class EnsureProjectBody(BaseModel):
    display_name: str | None = None  # nombre legible inicial, solo si el proyecto es nuevo acá
    sender_email: str | None = None  # correo de quien dispara el envío (dueño automático al crear)
    sender_username: str | None = None  # cuenta del gestor que dispara el envío (solo auditoría)
    # Identidad y cliente/logo del proyecto, opcionales: mismo bloque y mismas reglas que el envío de un documento.
    # Sin ellos el PUT se comporta como siempre (solo crea el proyecto).
    project: ProjectIdentityBody | None = None
    branding: BrandingBody | None = None

    @field_validator("sender_email")
    @classmethod
    def _clean_sender(cls, v):
        return _clean_sender_email(v)

    @field_validator("sender_username")
    @classmethod
    def _clean_sender_user(cls, v):
        return _clean_sender_username(v)


@project_router.put("/{project_id}")
def ensure_project_endpoint(
    project_id: str, body: EnsureProjectBody, actor: dict = Depends(require_service_token),
):
    """Crea la fila del proyecto en Firmas sin necesidad de empujar un documento todavía --
    para que un proyecto recién creado en la Suite Documental quede vinculado acá desde el
    principio, no recién cuando llega el primer documento (sección pedida por el usuario
    2026-09-19). No reemplaza la carga manual de un documento en Firmas bajo cualquier
    project_id (eso sigue sin requerir que el proyecto exista de antes -- uso real para demos
    sueltas, confirmado con el usuario): esto es solo el camino AUTOMÁTICO desde Validación.

    display_name solo se aplica si el proyecto es nuevo (created=True) -- si ya existía, puede
    tener un nombre puesto a mano en Firmas (PATCH /projects/{id}/display-name) que no hay que
    pisar con cada creación de proyecto en Validación.

    Un proyecto que llega por el puente nace PRIVADO y sin dueño: nadie lo ve en Firmas hasta
    que el superadministrador asigna a un DRP a alguno de sus documentos. Un proyecto que ya
    existe no cambia."""
    db = get_db()
    auto_owner = find_auto_owner(db, body.sender_email)
    created = ensure_project(
        db, project_id, actor["u"], private=True, owner_user_id=auto_owner["id"] if auto_owner else None,
    )
    if created and body.display_name:
        db.execute("UPDATE rf_projects SET display_name=? WHERE id=?", (body.display_name.strip(), project_id))
    # También si el proyecto ya existía: así un cambio de marca blanca, código, sistema, involucrados o
    # cliente/logo en el gestor llega sin esperar al próximo envío de un documento. Mismas funciones que
    # ese envío (_apply_project_branding / _apply_project_identity): display_name puesto a mano no se pisa.
    _apply_project_branding(db, project_id, body.branding)
    _apply_project_identity(db, project_id, body.project)
    db.commit()
    if created:
        log_system_event(actor, "project_created", f"Proyecto vinculado automáticamente desde la Suite Documental", project_id=project_id)
        audit_auto_owner(actor, project_id, confirmed_auto_owner(db, project_id, auto_owner), body.sender_username)
    return {"ok": True, "created": created}


class PushDocumentBody(BaseModel):
    json_data: dict[str, Any]
    branding: BrandingBody | None = None  # empresa partner/cliente del proyecto, opcional
    project: ProjectIdentityBody | None = None  # código/nombre/sistema del proyecto, opcional
    sender_email: str | None = None  # correo de quien dispara el envío (dueño automático al crear)
    sender_username: str | None = None  # cuenta del gestor que dispara el envío (solo auditoría)

    @field_validator("sender_email")
    @classmethod
    def _clean_sender(cls, v):
        return _clean_sender_email(v)

    @field_validator("sender_username")
    @classmethod
    def _clean_sender_user(cls, v):
        return _clean_sender_username(v)


@router.put("/{doc_type}")
def push_document(
    project_id: str, doc_type: str, body: PushDocumentBody, actor: dict = Depends(require_service_token),
):
    db = get_db()
    result = _upsert_document(db, project_id, doc_type, body.json_data, actor, sender_email=body.sender_email, sender_username=body.sender_username)
    # server.py manda `branding` en TODOS los push, aunque esté vacío -- es la única forma de
    # que una limpieza de logo en Validación se propague acá (si se omitiera cuando no hay
    # logo, esta fila nunca se actualizaba y quedaba con el branding viejo para siempre;
    # encontrado en revisión de Codex, 2026-09-19). No hay edición de branding directa en
    # Firmas (no existe ese endpoint/UI acá), así que no hay nada propio que este UPDATE
    # pueda pisar por accidente.
    _apply_project_branding(db, project_id, body.branding)
    # Identidad del proyecto (carátula del Libro de Firmas): se actualiza en cada envío, así
    # los proyectos ya existentes se completan con el próximo reenvío.
    _apply_project_identity(db, project_id, body.project)
    db.commit()
    return result


@router.get("/{doc_type}/comments")
def pull_comments(project_id: str, doc_type: str, actor: dict = Depends(require_service_token)):
    db = get_db()
    return {"ok": True, "comments": _list_comments(db, project_id, doc_type)}
