"""
Lector unico de identificadores GxP.

TODO el motor lee los ids de los documentos con este modulo: nadie mas tiene expresiones propias para
URS, RA, TC, FRS ni COMP. Python puro, sin dependencias del resto del motor.

Formatos canonicos (prefijo en mayuscula, guion, numero de 3 digitos; con 4 o mas digitos solo si hace falta):

    URS-001  URS-NF-001  RA-007  TC-IQ-001  TC-OQ-019  TC-PQ-001  FRS-023  FRS-IF-004  COMP-001

Los componentes por categoria los numera la ficha del sistema con 2 digitos (3 o mas solo si hace falta):

    COMP-SW-01  COMP-INF-01  COMP-SEC-01        (`COMP-001` es el formato heredado y se sigue leyendo)

Lectura tolerante: "urs-4", "URS 004", "URS_004", "URS–004" (guion medio), "ＵＲＳ-００４" se leen como URS-004
y se marcan como NO exactos (`Id.exacto == False`), para que el motor los informe como mal formados en vez de
perderlos en silencio. Lo que parece un id pero no se puede leer ("URS-001b", "URS-12345678901") se devuelve
como ilegible (`Id.legible == False`).

Entradas hostiles: todos los patrones tienen cuantificadores acotados (separadores como maximo 8, digitos como
maximo 9 en un id legible), el texto se recorta antes de leerlo y la cantidad de ids por texto tiene tope. Ninguna
funcion lanza: una entrada que no es texto se lee como "sin ids".
"""

import re
import unicodedata
from typing import Any, Iterable, NamedTuple, Optional

# Orden de las familias: el mismo de la tabla de CLAUDE.md; los componentes por categoria, antes del heredado.
FAMILIAS_COMP = ('COMP-SW', 'COMP-INF', 'COMP-SEC')
FAMILIAS = ('URS', 'URS-NF', 'RA', 'TC-IQ', 'TC-OQ', 'TC-PQ', 'FRS', 'FRS-IF') + FAMILIAS_COMP + ('COMP',)
FAMILIAS_URS = ('URS', 'URS-NF')
FAMILIAS_TC = ('TC-IQ', 'TC-OQ', 'TC-PQ')

MAX_TEXTO_ID = 200              # un id suelto no pasa de esto (si no, "no es un id")
MAX_TEXTO_ESCANEO = 200_000     # caracteres que se leen de un texto libre
MAX_IDS_POR_TEXTO = 2000        # ids que se devuelven de un texto libre
MAX_DIGITOS = 9                 # digitos de un id legible
MAX_RANGO = 200                 # largo maximo de un rango "TC-OQ-014 a 016" que se expande

# Formato canonico de cada familia (anclado y acotado): tres digitos, o cuatro a nueve sin ceros de mas.
_NUM_CANONICO = r'(?:[0-9]{3}|[1-9][0-9]{3,8})'
_NUM_COMP = r'(?:[0-9]{2}|[1-9][0-9]{2,8})'          # componentes por categoria: dos digitos
PATRONES_CANONICOS = {f: re.compile('^' + re.escape(f) + '-' + (_NUM_COMP if f in FAMILIAS_COMP else _NUM_CANONICO) + '$')
                      for f in FAMILIAS}

# Prefijos leidos con tolerancia: separadores "-", "_" o espacio, de 0 a 8.
_SEP = r'[-_ ]{0,8}'
_PREFIJO = (r'(URS' + _SEP + r'NF|URS|FRS' + _SEP + r'IF|FRS|RA|TC' + _SEP + r'(?:IQ|OQ|PQ)|'
            r'COMP' + _SEP + r'(?:SW|INF|SEC)|COMP)')

_RE_ID = re.compile('^' + _PREFIJO + _SEP + r'([0-9]{1,' + str(MAX_DIGITOS) + r'})$', re.I)
_RE_PARECE = re.compile('^' + _PREFIJO + _SEP + r'[0-9]', re.I)
_RE_PREFIJO_DE = re.compile('^' + _PREFIJO + r'(?![A-Za-z0-9])', re.I)
_RE_ESCANEO = re.compile(r'(?<![A-Za-z0-9])' + _PREFIJO + _SEP + r'([0-9]+)([A-Za-z]?)', re.I)
# Despues de un id: "a 016", "al TC-OQ-016", "- 016" (rango de numeros de la misma familia).
_RE_RANGO = re.compile(r'\s{0,3}(?:a|al|-)\s{0,3}(?:' + _PREFIJO + _SEP + r')?([0-9]{1,' + str(MAX_DIGITOS) + r'})(?![0-9A-Za-z])',
                       re.I)
_RE_BLANCOS = re.compile(r'\s+')

# Caracteres que se quitan o se unifican antes de leer.
_TRADUCCION = {}
for _c in '­​‌‍‎‏⁠﻿':      # invisibles
    _TRADUCCION[ord(_c)] = None
for _c in '‐‑‒–—―−﹘﹣－':   # guiones y signo menos
    _TRADUCCION[ord(_c)] = '-'


class Id(NamedTuple):
    """Un identificador leido. `canonico` y `numero` son None si el id es ilegible."""
    crudo: str
    familia: str
    numero: Optional[int]
    canonico: Optional[str]
    exacto: bool          # estaba escrito tal cual el formato canonico
    legible: bool = True


# ── Normalizacion ────────────────────────────────────────────────────────────

def _texto(valor: Any) -> str:
    """Texto de un valor de documento (celda con {'text': ...}, numero, etc.). Nunca lanza."""
    if isinstance(valor, str):
        return valor
    if isinstance(valor, dict):
        t = valor.get('text')
        return t if isinstance(t, str) else ('' if t is None else str(t))
    if valor is None or isinstance(valor, (list, tuple, set, bytes, bytearray)):
        return ''
    try:
        return str(valor)
    except Exception:  # noqa: BLE001
        return ''


def _limpiar(texto: str, limite: int) -> str:
    """Texto recortado, en NFKC, sin invisibles, con guiones unificados y blancos colapsados."""
    t = texto[:limite]
    if not t.isascii():
        t = unicodedata.normalize('NFKC', t).translate(_TRADUCCION)
    return _RE_BLANCOS.sub(' ', t)


def normalizar_texto(texto: Any, limite: int = MAX_TEXTO_ID) -> str:
    """Texto en mayuscula, sin invisibles, con guiones unificados y blancos colapsados, recortado a `limite`.
    Sirve para comparar prefijos ('COMP-SW-01'.startswith('COMP-')) sin repetir la limpieza."""
    return _limpiar(_texto(texto), limite).strip().upper()


def _familia(grupo: str) -> str:
    limpio = re.sub(r'[-_ ]+', '', grupo).upper()
    for fam in FAMILIAS:
        if limpio == fam.replace('-', ''):
            return fam
    return limpio


def canonico(familia: str, numero: int) -> str:
    """'URS', 7 -> 'URS-007'; 'COMP-SW', 7 -> 'COMP-SW-07'."""
    return f'{familia}-{numero:0{2 if familia in FAMILIAS_COMP else 3}d}'


def _armar(crudo: str, grupo_prefijo: str, digitos: str, exacto_con: str) -> Id:
    fam, n = _familia(grupo_prefijo), int(digitos)
    canon = canonico(fam, n)
    return Id(crudo=crudo, familia=fam, numero=n, canonico=canon, exacto=(exacto_con == canon))


# ── Un texto = un id ─────────────────────────────────────────────────────────

def identificar(texto: Any) -> Optional[Id]:
    """Lee un texto que es UN id (una celda). None si no es un id legible. `exacto` es True si el texto,
    tal cual vino (sin recortar espacios), ya es el formato canonico."""
    crudo = _texto(texto)
    if not crudo or len(crudo) > MAX_TEXTO_ID:
        return None
    m = _RE_ID.match(_limpiar(crudo, MAX_TEXTO_ID).strip())
    if not m:
        return None
    return _armar(crudo, m.group(1), m.group(2), crudo)


def normalizar(texto: Any) -> Optional[str]:
    """Id canonico de un texto que es un id ('urs 4' -> 'URS-004'), o None."""
    i = identificar(texto)
    return i.canonico if i else None


def parece_id(texto: Any) -> Optional[str]:
    """Familia a la que PARECE pertenecer un texto (empieza como un id: prefijo y un numero), aunque no se
    pueda leer ('URS-001 a URS-005', 'URS-001b'). None si no parece un id."""
    t = _texto(texto)
    if not t:
        return None
    m = _RE_PARECE.match(_limpiar(t, MAX_TEXTO_ID).lstrip())
    return _familia(m.group(1)) if m else None


def prefijo_de(texto: Any) -> Optional[str]:
    """Familia cuyo prefijo tiene el texto al empezar, sin mirar el numero ('COMP-SW-01' -> 'COMP-SW')."""
    t = _texto(texto)
    if not t:
        return None
    m = _RE_PREFIJO_DE.match(_limpiar(t, MAX_TEXTO_ID).lstrip())
    return _familia(m.group(1)) if m else None


def clasificar(textos: Iterable[Any]) -> dict:
    """{familia: [ids canonicos legibles, en orden]} para una lista de textos (uno por celda), mas la clave
    'ilegibles' con los textos que parecen un id y no se pueden leer."""
    out: dict = {f: [] for f in FAMILIAS}
    out['ilegibles'] = []
    for t in textos or ():
        i = identificar(t)
        if i:
            out[i.familia].append(i.canonico)
        elif parece_id(t):
            out['ilegibles'].append(_texto(t))
    return out


# ── Texto libre = varios ids ─────────────────────────────────────────────────

def _rango_desde(texto: str, pos: int, i: Id):
    """Si despues del id (posicion pos) sigue un rango de la misma familia, (ultimo_numero, fin) o None."""
    m = _RE_RANGO.match(texto, pos)
    if not m:
        return None
    if m.group(1) is not None and _familia(m.group(1)) != i.familia:
        return None
    b = int(m.group(2))
    if i.numero < b <= i.numero + MAX_RANGO:
        return b, m.end()
    return None


def extraer(texto: Any, familias: Optional[Iterable[str]] = None, rangos: bool = False,
            max_ids: int = MAX_IDS_POR_TEXTO) -> list:
    """Ids que aparecen en un texto libre, en orden. Incluye los no exactos (leidos) y los ilegibles
    (`legible == False`). Un prefijo en minuscula pegado a un numero solo cuenta con guion o guion bajo
    ('urs-2' si, 'ra 3' no). Con `rangos=True`, 'TC-OQ-014 a 016' se expande."""
    t = _texto(texto)
    if not t:
        return []
    t = _limpiar(t, MAX_TEXTO_ESCANEO)
    permitidas = set(familias) if familias is not None else None
    out: list = []
    pos = 0
    while len(out) < max_ids:
        m = _RE_ESCANEO.search(t, pos)
        if not m:
            break
        pos = m.end()
        grupo, digitos, cola = m.group(1), m.group(2), m.group(3)
        sep = t[m.end(1):m.start(2)]
        if '-' not in sep and '_' not in sep and not grupo.isupper():
            continue
        fam = _familia(grupo)
        if permitidas is not None and fam not in permitidas:
            continue
        if cola or len(digitos) > MAX_DIGITOS:
            out.append(Id(crudo=m.group(0), familia=fam, numero=None, canonico=None, exacto=False, legible=False))
            continue
        i = _armar(m.group(0), grupo, digitos, m.group(0))
        out.append(i)
        if rangos:
            r = _rango_desde(t, pos, i)
            if r:
                fin, pos = r
                for n in range(i.numero + 1, fin + 1):
                    if len(out) >= max_ids:
                        break
                    out.append(Id(crudo=i.crudo, familia=fam, numero=n, canonico=canonico(fam, n), exacto=False))
    return out


def mal_formados(texto: Any, familias: Optional[Iterable[str]] = None) -> list:
    """Ids de un texto libre que no estan en formato canonico: los que se leen igual (`urs-2`) y los ilegibles."""
    return [i for i in extraer(texto, familias) if not i.exacto]


def leer_referencias(valor: Any, familias: Optional[Iterable[str]] = None, rangos: bool = False) -> list:
    """Ids canonicos, sin repetir y en orden, citados en un valor de documento: un texto ('URS-001, URS-002'),
    una lista de textos o celdas, o una celda. Ignora lo ilegible y lo que no es un id."""
    if isinstance(valor, (list, tuple)):
        textos = [_texto(v) for v in valor[:MAX_IDS_POR_TEXTO]]
    else:
        textos = [_texto(valor)]
    permitidas = set(familias) if familias is not None else None
    vistos: dict = {}
    for t in textos:
        entero = identificar(t)          # una celda que es un id se lee con tolerancia total ('urs 4')
        if entero:
            if permitidas is None or entero.familia in permitidas:
                vistos.setdefault(entero.canonico, None)
            continue
        for i in extraer(t, familias, rangos):
            if i.legible:
                vistos.setdefault(i.canonico, None)
    return list(vistos)
