"""Validadores puros del servidor: formato de identificadores y nombres de archivo.

Sin estado y sin dependencias del resto del servidor (solo `os` y `re`). Mudado tal cual desde server.py
(etapa 2, paso S1); server.py los re-exporta con los mismos nombres.
"""
import os
import re

# VULN-12: validación de formato para path params — previene path traversal y SQL injection.
# Se aceptan todos los formatos de project ID generados por el cliente:
#   - UUID v4      → generados por el server (uuid.uuid4())
#   - proj_XXX     → formato timestamp del cliente (projects-manager.js)
#   - __XXX__      → IDs de proyectos demo y especiales
#   - Cualquier combinación de [a-z0-9_-], sin separadores de path ni caracteres de control.
# Lo que se bloquea es: '/', '..', caracteres de control, strings vacíos, strings > 80 chars.
_UUID_RE     = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.IGNORECASE)
_CLI_PROJ_RE = re.compile(r'^[a-z0-9_-]{2,80}$', re.IGNORECASE)

def _is_valid_uuid(v: str) -> bool:
    return bool(v and _UUID_RE.match(v))

def _is_valid_proj_id(v: str) -> bool:
    return bool(v and (_UUID_RE.match(v) or _CLI_PROJ_RE.match(v)))

_DOC_TYPE_RE = re.compile(r'^[a-zA-Z0-9_-]{1,60}$')

def _is_valid_doc_type(v: str) -> bool:
    return bool(v and _DOC_TYPE_RE.match(v))


# VULN-09: nombres de dispositivos reservados en Windows — abrirlos como archivo cuelga el proceso
_WINDOWS_RESERVED_RE = re.compile(
    r'^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\.|$)', re.IGNORECASE
)


def _safe_filename(name: str, fallback: str) -> str:
    """VULN-09: sanitiza nombre de archivo bloqueando dispositivos Windows reservados."""
    safe = os.path.basename(name or fallback) or fallback
    if _WINDOWS_RESERVED_RE.match(safe):
        safe = fallback
    return safe or fallback
