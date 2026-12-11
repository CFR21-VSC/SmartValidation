"""Registro de versiones legibles de las piezas de los agentes (instrucciones, guía, etc.).

versiones.json: {pieza: {legible: huella}}. La huella es el sha256 del texto (con finales de línea normalizados),
primeros 12 hex. Nunca guarda texto de usuarios.
"""
import hashlib
import json
import os

_RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "versiones.json")


def huella_texto(texto: str) -> str:
    normal = texto.replace("\r\n", "\n")
    return hashlib.sha256(normal.encode("utf-8")).hexdigest()[:12]


def registro() -> dict:
    with open(_RUTA, encoding="utf-8") as f:
        return json.load(f)


def registrada(pieza: str, legible: str, huella: str) -> bool:
    mapa = registro().get(pieza)
    return isinstance(mapa, dict) and mapa.get(legible) == huella


def pieza(legible: str, huella: str) -> dict:
    return {"legible": legible, "huella": huella}
