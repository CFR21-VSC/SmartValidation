"""Saneo de los documentos que recibe el motor: un documento (o una parte) con forma imposible se saltea.

`sanear(documents)` devuelve una copia en la que:
  - un valor que no es un objeto (texto, numero, lista) se descarta y se anota en `omitidos`
    (None y {} cuentan como "no hay documento", sin aviso);
  - `secciones` es siempre una lista de objetos; las listas conocidas de cada seccion (`filas`, `tcs`, `bloques`,
    `items`, `riesgos`, `factores`) son siempre listas (y `tcs`/`riesgos` solo traen objetos);
  - `package`, `document` y `document.extras` son siempre objetos.
No cambia nada de un documento bien formado. No lanza.
"""
import re
from typing import Any

_RE_CLAVE = re.compile(r'^([a-z][a-z_]{1,19})(?:-(?:mod)?\d{1,3})?$')

_LISTAS = ('filas', 'tcs', 'bloques', 'items', 'riesgos', 'factores')
_SOLO_OBJETOS = ('tcs', 'riesgos')


def _seccion(s: dict) -> dict:
    out = dict(s)
    for k in _LISTAS:
        if k not in out:
            continue
        v = out[k]
        if not isinstance(v, list):
            out[k] = []
        elif k in _SOLO_OBJETOS:
            out[k] = [x for x in v if isinstance(x, dict)]
        elif k == 'filas':
            out[k] = [x for x in v if isinstance(x, (list, dict))]
    return out


def _documento(d: dict) -> dict:
    out = dict(d)
    if 'secciones' in out:
        sec = out['secciones']
        out['secciones'] = [_seccion(s) for s in sec if isinstance(s, dict)] if isinstance(sec, list) else []
    for k in ('package', 'document'):
        if k in out and not isinstance(out[k], dict):
            out[k] = {}
    doc = out.get('document')
    if isinstance(doc, dict) and 'extras' in doc and not isinstance(doc['extras'], dict):
        out['document'] = dict(doc, extras={})
    return out


def sanear(documents: Any) -> tuple:
    """(documentos_limpios, claves_omitidas)."""
    if not isinstance(documents, dict):
        return {}, []
    limpio: dict = {}
    omitidos: list = []
    for k, v in documents.items():
        if isinstance(v, dict):
            limpio[k] = _documento(v)
        elif v not in (None, '', [], ()):
            omitidos.append(str(k))
    return limpio, omitidos


def tipo_de_clave(clave: Any) -> str:
    """Tipo de documento de una clave: 'urs-2' y 'piq-mod1' son 'urs' y 'piq'; 'URS' es 'urs'."""
    c = str(clave).strip().lower()
    m = _RE_CLAVE.match(c)
    return m.group(1) if m else c


def agrupar_por_tipo(documents: Any) -> dict:
    """{tipo: [documentos]} con la clave base primero y despues las repetidas (tipo-2, tipo-3, tipo-mod1) por clave.
    Solo documentos que son objetos no vacios."""
    claves = sorted((str(k).lower(), k) for k in (documents or {}) if isinstance(documents[k], dict) and documents[k])
    grupos: dict = {}
    for c, k in sorted(claves, key=lambda x: (tipo_de_clave(x[0]) != x[0], x[0])):
        grupos.setdefault(tipo_de_clave(c), []).append(documents[k])
    return grupos
