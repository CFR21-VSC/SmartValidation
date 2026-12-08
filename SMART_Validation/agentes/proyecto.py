"""Descripción del sistema guardada en el proyecto (columna projects.descripcion_sistema).
El texto nunca se registra: quien llama solo deja largo y huella (D-012)."""
import hashlib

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
