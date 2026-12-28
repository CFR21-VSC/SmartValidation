"""Nombres de documento: lee la lista unica que tambien usa el navegador (js/validation-suite/core/nombres-documentos.json)."""
import functools
import json
import os

_RUTA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "js", "validation-suite", "core",
                     "nombres-documentos.json")


@functools.lru_cache(maxsize=1)
def _lista() -> dict:
    with open(_RUTA, encoding="utf-8") as f:
        return json.load(f)["documentos"]


def es(sigla: str) -> str:
    """Nombre en espanol de la sigla (KeyError si no esta en la lista: nunca se muestra un nombre inventado)."""
    return _lista()[sigla]["es"]


def portada(sigla: str, sigla_en_encabezado: bool = True) -> dict:
    """Los tres titulos de la portada y el encabezado de un documento (KeyError si la sigla no esta en la lista)."""
    n = _lista()[sigla]
    return {"titleEs": n["es"].upper(), "titleEn": f"{n['en'].upper()} ({sigla})",
            "headerTitle": f"{n['es']} ({sigla})" if sigla_en_encabezado else n["es"]}
