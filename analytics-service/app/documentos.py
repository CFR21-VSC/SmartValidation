"""Saneo de los documentos que recibe el motor: un documento (o una parte) con forma imposible se saltea.

`sanear(documents)` devuelve una copia en la que:
  - un valor que no es un objeto (texto, numero, lista) se descarta y se anota en `omitidos`
    (None y {} cuentan como "no hay documento", sin aviso);
  - `secciones` es siempre una lista de objetos; las listas conocidas de cada seccion (`filas`, `tcs`, `bloques`,
    `items`, `riesgos`, `factores`) son siempre listas (y `tcs`/`riesgos` solo traen objetos);
  - `package`, `document` y `document.extras` son siempre objetos.
No cambia nada de un documento bien formado. No lanza.
"""
from typing import Any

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
