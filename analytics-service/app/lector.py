"""Lector de documentos segun el esquema de su tipo: `leer(documento, tipo)` devuelve una vista normalizada.

La vista tiene, por cada lista que declara el esquema (`esquemas.py`), los registros del documento con sus campos
ya resueltos (nombres historicos incluidos) y, aparte, los problemas de forma que encontro (campo obligatorio
faltante, campo de tipo incorrecto). Los modulos del motor leen de la vista en vez de probar claves a mano.

  - Registro: `forma` ('objeto' o 'fila'), `id` (Id legible o None), `id_crudo` (el texto del id tal cual),
    `familia` (familia del id, aunque este mal formado), `valor(nombre)`, `texto(nombre)`, `tiene(nombre)`.
  - Un tipo sin esquema se lee como hoy: la vista queda vacia y `sin_esquema` es True (el modulo que la use decide).
  - Nunca lanza: lo que no tiene la forma esperada se saltea.
"""
from typing import Any, Iterable, Optional

from . import identificadores as ident
from .esquemas import Campo, Esquema, Lista, esquema_de

FALTANTE = 'campo-obligatorio-faltante'
TIPO_INCORRECTO = 'campo-de-tipo-incorrecto'
_MAX_PROBLEMAS = 5000        # tope de problemas que se acumulan por documento


def texto(valor: Any) -> str:
    """Texto de un valor de documento: una celda `{"text": ...}` da su texto; None da vacio; lo demas, su texto."""
    if isinstance(valor, dict):
        t = valor.get('text', '')
        return '' if t is None else str(t).strip()
    return '' if valor is None else str(valor).strip()


class Registro:
    __slots__ = ('lista', 'forma', 'seccion', 'tipo_seccion', 'pos', 'crudo', 'campos', 'claves', 'id', 'id_crudo',
                 'familia', 'n_celdas')

    def __init__(self, lista: str, forma: str, seccion: int, tipo_seccion: str, pos: int, crudo: Any):
        self.lista = lista
        self.forma = forma
        self.seccion = seccion
        self.tipo_seccion = tipo_seccion
        self.pos = pos
        self.crudo = crudo
        self.campos: dict = {}      # nombre normalizado -> valor tal cual esta en el documento
        self.claves: dict = {}      # nombre normalizado -> clave (o columna) de donde se leyo
        self.id: Optional[ident.Id] = None
        self.id_crudo = ''
        self.familia: Optional[str] = None
        self.n_celdas = len(crudo) if isinstance(crudo, list) else 0

    def tiene(self, nombre: str) -> bool:
        return nombre in self.campos

    def valor(self, nombre: str, defecto: Any = None) -> Any:
        return self.campos.get(nombre, defecto)

    def texto(self, nombre: str) -> str:
        return texto(self.campos.get(nombre))

    @property
    def canonico(self) -> Optional[str]:
        return self.id.canonico if self.id is not None and self.id.legible else None


class Problema:
    __slots__ = ('tipo', 'lista', 'campo', 'clave', 'seccion', 'tipo_seccion', 'pos', 'id_crudo', 'encontrado', 'esperado',
                 'ruta')

    def __init__(self, tipo, lista, campo, clave, seccion, tipo_seccion, pos, id_crudo, encontrado, esperado, ruta):
        self.tipo, self.lista, self.campo, self.clave = tipo, lista, campo, clave
        self.seccion, self.tipo_seccion, self.pos = seccion, tipo_seccion, pos
        self.id_crudo, self.encontrado, self.esperado = id_crudo, encontrado, esperado
        self.ruta = ruta         # donde esta el registro: secciones[3].tcs[5]


class Vista:
    def __init__(self, tipo: str, esquema: Optional[Esquema]):
        self.tipo = tipo
        self.esquema = esquema
        self.sin_esquema = esquema is None
        self.listas: dict = {x.nombre: [] for x in (esquema.listas if esquema else ())}
        self.problemas: list = []

    def registros(self, nombre: str) -> list:
        return self.listas.get(nombre, [])


# ── Tipos de campo ────────────────────────────────────────────────────────────

def _es_entero(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    try:
        f = float(str(v).strip().replace(',', '.'))
    except (TypeError, ValueError):
        return False
    return f == f and f not in (float('inf'), float('-inf')) and f == int(f)


def _es_numero(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    try:
        f = float(str(v).strip().replace(',', '.'))
    except (TypeError, ValueError):
        return False
    return f == f and f not in (float('inf'), float('-inf'))


def _vacio(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, (list, dict, tuple)) and not v)


def _cumple(tipo: str, v: Any) -> bool:
    """El valor (no vacio) tiene la forma que pide el tipo de campo."""
    if tipo == 'texto':
        if isinstance(v, bool):
            return False
        if isinstance(v, dict):
            return isinstance(v.get('text'), (str, int, float)) and not isinstance(v.get('text'), bool)
        return isinstance(v, (str, int, float))
    if tipo == 'entero':
        return _es_entero(v)
    if tipo == 'numero':
        return _es_numero(v)
    if tipo == 'ids':
        if isinstance(v, str):
            return True
        return isinstance(v, list) and all(isinstance(x, str) or (isinstance(x, dict) and 'text' in x) for x in v)
    if tipo == 'lista-texto':
        return isinstance(v, list) and all(isinstance(x, str) for x in v)
    if tipo == 'lista-objetos':
        return isinstance(v, list) and all(isinstance(x, dict) for x in v)
    if tipo == 'objeto':
        return isinstance(v, dict)
    if tipo == 'booleano':
        return isinstance(v, bool)
    return True


def _nombre_tipo(v: Any) -> str:
    if isinstance(v, bool):
        return 'booleano'
    if isinstance(v, dict):
        return 'objeto'
    if isinstance(v, list):
        return 'lista'
    if isinstance(v, str):
        return 'texto'
    return 'numero' if isinstance(v, (int, float)) else type(v).__name__


_PIDE = {'texto': 'texto', 'entero': 'numero entero', 'numero': 'numero', 'ids': 'lista de ids',
         'lista-texto': 'lista de textos', 'lista-objetos': 'lista de objetos', 'objeto': 'objeto', 'booleano': 'verdadero o falso'}


# ── Lectura ───────────────────────────────────────────────────────────────────

def _col_por_encabezado(sec: dict, campo: Campo) -> Optional[int]:
    columnas = sec.get('columnas')
    if not campo.encabezados or not isinstance(columnas, list):
        return None
    for i, h in enumerate(columnas):
        t = texto(h).lower()
        if any(e in t for e in campo.encabezados):
            return i
    return None


def _leer_campos(reg: Registro, lista: Lista, sec: dict, fila: Any) -> None:
    for c in lista.campos:
        if reg.forma not in c.formas:
            continue
        if reg.forma == 'objeto':
            for k in c.claves_de_lectura():
                if k in fila:
                    reg.campos[c.nombre] = fila[k]
                    reg.claves[c.nombre] = k
                    break
        elif c.col is not None:
            col = c.col
            h = _col_por_encabezado(sec, c)
            if h is not None and h > 0:
                col = h
            n = len(fila)
            if -n <= col < n:
                reg.campos[c.nombre] = fila[col]
                reg.claves[c.nombre] = col
            elif c.col_respaldo is not None and -n <= c.col_respaldo < n:
                reg.campos[c.nombre] = fila[c.col_respaldo]
                reg.claves[c.nombre] = c.col_respaldo


def _familia_de(crudo: str) -> Optional[str]:
    i = ident.identificar(crudo)
    return i.familia if i else ident.parece_id(crudo)


def _obligatorio(c: Campo, tipo_seccion: str) -> bool:
    return tipo_seccion in c.obligatorio if isinstance(c.obligatorio, tuple) else bool(c.obligatorio)


def _clave_legible(clave: Any, c: Campo) -> str:
    """Clave del documento donde se leyo el campo; en una fila de celdas (donde la clave es una columna), su nombre."""
    return clave if isinstance(clave, str) else c.nombre


def _ruta(reg: Registro, lista: Lista) -> str:
    return f'secciones[{reg.seccion}]' + (f'.{lista.contenedor}[{reg.pos}]' if lista.contenedor else '')


def _verificar(reg: Registro, lista: Lista, escala: str, problemas: list) -> None:
    for c in lista.campos:
        if reg.forma not in c.formas or (reg.forma == 'fila' and c.col is None):
            continue
        if c.escala and c.escala != escala:
            continue
        presente = c.nombre in reg.campos
        v = reg.campos.get(c.nombre)
        if not presente or _vacio(v):
            if _obligatorio(c, reg.tipo_seccion) and len(problemas) < _MAX_PROBLEMAS:
                problemas.append(Problema(FALTANTE, lista.nombre, c.nombre, c.clave_canonica(), reg.seccion,
                                          reg.tipo_seccion, reg.pos, reg.id_crudo, 'falta' if not presente else 'vacio',
                                          _PIDE.get(c.tipo, c.tipo), _ruta(reg, lista)))
            continue
        if not _cumple(c.tipo, v) and len(problemas) < _MAX_PROBLEMAS:
            problemas.append(Problema(TIPO_INCORRECTO, lista.nombre, c.nombre, _clave_legible(reg.claves.get(c.nombre), c),
                                      reg.seccion, reg.tipo_seccion, reg.pos, reg.id_crudo, _nombre_tipo(v),
                                      _PIDE.get(c.tipo, c.tipo), _ruta(reg, lista)))


def _filas(sec: dict, lista: Lista) -> Iterable:
    if lista.contenedor == '':
        return [sec]
    filas = sec.get(lista.contenedor)
    return filas if isinstance(filas, list) else []


def leer(documento: Any, tipo: Any) -> Vista:
    """Vista normalizada de `documento` segun el esquema de `tipo` (mayuscula o minuscula, con o sin sufijo)."""
    esquema = esquema_de(tipo)
    vista = Vista(str(tipo), esquema)
    if esquema is None or not isinstance(documento, dict):
        return vista
    secciones = documento.get('secciones')
    if not isinstance(secciones, list):
        return vista
    escala = None
    for lista in esquema.listas:
        id_campo = lista.campo(lista.id)
        salida = vista.listas[lista.nombre]
        for si, sec in enumerate(secciones):
            if not isinstance(sec, dict):
                continue
            ts = str(sec.get('tipo', ''))
            if lista.secciones is not None and ts not in lista.secciones:
                continue
            for pj, fila in enumerate(_filas(sec, lista)):
                if isinstance(fila, dict):
                    if 'objeto' not in lista.formas or fila.get('subheader') is not None:
                        continue
                    forma = 'objeto'
                elif isinstance(fila, list):
                    if 'fila' not in lista.formas or not fila or id_campo is None or id_campo.col is None:
                        continue
                    forma = 'fila'
                else:
                    continue
                reg = Registro(lista.nombre, forma, si, ts, pj, fila)
                _leer_campos(reg, lista, sec, fila)
                reg.id_crudo = reg.texto(lista.id)
                reg.id = ident.identificar(reg.id_crudo)
                reg.familia = reg.id.familia if reg.id else ident.parece_id(reg.id_crudo)
                propia = ts in lista.propias
                if not (propia or not lista.familias or reg.familia in lista.familias):
                    continue
                salida.append(reg)
                if any(c.escala for c in lista.campos) and escala is None:
                    from .riesgo import escala_de_documento
                    escala = escala_de_documento(documento)[0]
                _verificar(reg, lista, escala or '', vista.problemas)
    return vista
