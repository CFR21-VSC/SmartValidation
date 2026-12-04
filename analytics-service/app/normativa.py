"""Lector del catalogo normativo (una sola fuente: SMART_Validation/js/normativa-catalogo.json).

El mismo archivo lo sirve el servidor al frontend (/js/normativa-catalogo.json) y lo lee el motor desde aca.
No hay copias. Si el archivo falta o esta roto, el motor lo dice en voz alta (no inventa citas).
"""
import json
import re
from functools import lru_cache
from pathlib import Path

NOMBRE_ARCHIVO = 'normativa-catalogo.json'
ID_ANMAT = 'ar-anmat-4159-anexo6'


def _candidatos() -> list:
    aqui = Path(__file__).resolve()
    raiz = aqui.parents[2]
    # En el repo: <raiz>/SMART_Validation/js/. En la imagen de deploy: SMART_Validation/ se copia como /app/,
    # y el motor queda en /app/analytics-service/app/, asi que el archivo esta en <raiz>/js/.
    return [raiz / 'SMART_Validation' / 'js' / NOMBRE_ARCHIVO, raiz / 'js' / NOMBRE_ARCHIVO]


@lru_cache(maxsize=1)
def catalogo() -> dict:
    for ruta in _candidatos():
        if ruta.is_file():
            with open(ruta, encoding='utf-8') as f:
                return json.load(f)
    raise FileNotFoundError(f'No se encontro {NOMBRE_ARCHIVO} (se buscó en: ' + ', '.join(map(str, _candidatos())) + ')')


def norma(id_norma: str) -> dict:
    for n in catalogo()['normas']:
        if n['id'] == id_norma:
            return n
    raise KeyError(id_norma)


@lru_cache(maxsize=1)
def _validos_anmat() -> frozenset:
    out = set()
    for p in norma(ID_ANMAT)['puntos']:
        out.add(p['punto'])
        out.update(p.get('numerales', []))
    return frozenset(out)


def punto_anmat_existe(valor: str) -> bool:
    """True si 'valor' ("9", "4.7") es un punto o un numeral del Anexo 6 segun el catalogo."""
    return str(valor).strip() in _validos_anmat()


def cita_anmat() -> str:
    return norma(ID_ANMAT)['citaCorta']


def cita(id_norma: str) -> str:
    """Nombre corto de la norma, tal como figura en el catalogo."""
    return norma(id_norma)['citaCorta']


@lru_cache(maxsize=None)
def _indice(id_norma: str) -> dict:
    """{punto o numeral: texto} de una norma. El texto es el resumen del numeral o el titulo del punto."""
    out = {}
    for p in norma(id_norma).get('puntos', []):
        out[p['punto']] = p['titulo']
        res = p.get('resumenes', {})
        for n in p.get('numerales', []):
            out[n] = res.get(n, p['titulo'])
    return out


def punto_existe(id_norma: str, valor: str) -> bool:
    """True si 'valor' es un punto o un numeral de esa norma segun el catalogo."""
    return str(valor).strip() in _indice(id_norma)


def texto_punto(id_norma: str, valor: str) -> str:
    """Titulo (o resumen) del punto o numeral. KeyError si no existe en el catalogo."""
    return _indice(id_norma)[str(valor).strip()]
