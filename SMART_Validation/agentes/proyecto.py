"""Descripción del sistema guardada en el proyecto (columna projects.descripcion_sistema).
El texto nunca se registra: quien llama solo deja largo y huella (D-012)."""
import hashlib
from datetime import datetime, timezone

from . import config
from .contrato_gamp import ErrorContrato

CAMPO = "descripcion_sistema"


def huella(texto: str) -> str:
    """sha256 hex del UTF-8; la misma cuenta que bitacora.registrar."""
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def validar_descripcion(valor):
    """None o texto solo con espacios -> None. Devuelve el texto recortado. No exige el mínimo de la corrida."""
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ErrorContrato(CAMPO, "La descripción del sistema debe ser un texto.")
    if "\x00" in valor:
        raise ErrorContrato(CAMPO, "La descripción del sistema contiene caracteres no permitidos.")
    texto = valor.strip()
    if not texto:
        return None
    if len(texto) > config.DESCRIPCION_MAX:
        raise ErrorContrato(CAMPO, f"La descripción del sistema es muy larga (máximo {config.DESCRIPCION_MAX} caracteres).")
    return texto


def leer_descripcion(db, project_id: str):
    fila = db.execute("SELECT descripcion_sistema FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not fila:
        return None
    return fila[0]


def guardar_descripcion(db, project_id: str, texto) -> None:
    """Guarda el texto ya recortado (o None para borrar). No toca updated_at."""
    db.execute("UPDATE projects SET descripcion_sistema = ? WHERE id = ?", (texto, project_id))


# ------------------------------------------------------------------ consentimiento por proyecto (D-013)
CONSENTIMIENTO_VERSION = "1"   # cambia cada vez que cambia el texto: un consentimiento de otra versión no vale
CONSENTIMIENTO_TEXTO = """\
Al aceptar, la descripción del sistema que cargaste en este proyecto se envía al proveedor de inteligencia artificial que usa la aplicación, para que proponga la categoría GAMP. Quien acepta declara que el contrato con el cliente permite ese envío. El consentimiento vale solo para este proyecto y se puede retirar cuando quieras."""


def estado_consentimiento(db, project_id: str) -> dict:
    """dado: hay un consentimiento guardado; vigente: además es de la versión actual del texto."""
    fila = db.execute("SELECT ia_consent_usuario, ia_consent_en, ia_consent_version FROM projects WHERE id = ?",
                      (project_id,)).fetchone()
    usuario, en, version = (fila[0], fila[1], fila[2]) if fila else (None, None, None)
    dado = bool(usuario) and bool(version)
    return {"dado": dado, "vigente": dado and version == CONSENTIMIENTO_VERSION,
            "usuario": usuario, "en": en, "version": version}


def dar_consentimiento(db, project_id: str, usuario: str, version: str) -> bool:
    """False (sin guardar) si la versión no es la del texto vigente."""
    if version != CONSENTIMIENTO_VERSION:
        return False
    db.execute("UPDATE projects SET ia_consent_usuario = ?, ia_consent_en = ?, ia_consent_version = ? WHERE id = ?",
               (usuario, datetime.now(timezone.utc).isoformat(), version, project_id))
    return True


def retirar_consentimiento(db, project_id: str) -> None:
    db.execute("UPDATE projects SET ia_consent_usuario = NULL, ia_consent_en = NULL, ia_consent_version = NULL "
               "WHERE id = ?", (project_id,))
