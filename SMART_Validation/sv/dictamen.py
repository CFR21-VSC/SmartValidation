"""Confirmacion del dictamen de un protocolo por el administrador: validacion pura de la entrada.

Sin base de datos ni HTTP (se prueba directo). El servidor la llama antes de escribir; la entrada viene del
navegador y no se confia en ella: solo se aceptan los cuatro resultados, un comentario acotado y una marca
corta de "sobre que resultados de pruebas se confirmo" (para detectar despues que cambiaron).
"""
import re

VALORES = ("NO_CUMPLE", "CUMPLE_LIMITACIONES", "CUMPLE_OBSERVACIONES", "CUMPLE")
MAX_COMENTARIO = 400   # entra completo en el detalle de la auditoria (tope de 500 caracteres)
_RE_BASE = re.compile(r'^[0-9a-f]{1,32}$')
_RE_ID_PROTOCOLO = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,119}$')
_RE_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def id_protocolo_valido(valor) -> bool:
    return isinstance(valor, str) and bool(_RE_ID_PROTOCOLO.match(valor))


def validar_confirmacion(cuerpo):
    """Devuelve (datos, None) o (None, mensaje). datos = {valor, propuesto, comentario, base}.
    - `valor` y `propuesto`: uno de VALORES (textos exactos).
    - `comentario`: texto de hasta MAX_COMENTARIO; obligatorio (con texto) si `valor` difiere de `propuesto`.
    - `base`: marca hexadecimal corta de los resultados sobre los que se confirmo."""
    if not isinstance(cuerpo, dict):
        return None, "Cuerpo inválido"
    valor, propuesto = cuerpo.get("valor"), cuerpo.get("propuesto")
    if not isinstance(valor, str) or valor not in VALORES:
        return None, "El dictamen no es uno de los cuatro resultados válidos."
    if not isinstance(propuesto, str) or propuesto not in VALORES:
        return None, "Falta el resultado propuesto por el sistema."
    comentario = cuerpo.get("comentario", "")
    if comentario is None:
        comentario = ""
    if not isinstance(comentario, str):
        return None, "El comentario debe ser un texto."
    comentario = _RE_CONTROL.sub(" ", comentario).strip()
    if len(comentario) > MAX_COMENTARIO:
        return None, f"El comentario es demasiado largo (máximo {MAX_COMENTARIO} caracteres)."
    if valor != propuesto and not comentario:
        return None, "Si el dictamen es distinto del propuesto, el comentario es obligatorio."
    base = cuerpo.get("base")
    if not isinstance(base, str) or not _RE_BASE.match(base):
        return None, "Falta la marca de los resultados sobre los que se confirma."
    return {"valor": valor, "propuesto": propuesto, "comentario": comentario, "base": base}, None
