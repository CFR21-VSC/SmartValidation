"""Verificaciones de coherencia del paquete documental (guia de generacion de paquetes DRP, secciones 4 a 7).

Son AVISOS: no cambian ningun documento, no frenan la creacion de documentos (no van a `blockingIssues`) y
solo bajan la nota del analisis de forma moderada (ver PENALIZACION_NOTA, una sola constante).

Recorren TODOS los documentos del paquete, tambien cuando hay varios del mismo tipo. Los documentos llegan en
`documents` con la clave del tipo ('urs', 'URS'); un segundo documento del mismo tipo llega con clave
'tipo-2', 'tipo-3' (o 'piq-mod1', como ya hacen los protocolos). Las verificaciones viejas siguen leyendo solo
la clave del tipo, sin cambios.

Robustez: ninguna verificacion lanza hacia arriba (si un documento tiene forma inesperada se saltea esa
verificacion para ese documento y se anota en `notas`). Las expresiones regulares tienen cuantificadores
acotados y reciben texto recortado (_MAX_TEXTO por texto y _PRESUPUESTO_CARACTERES en total), asi el costo es
lineal aunque el texto sea hostil.
"""
import itertools
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any, Callable, Optional

from . import identificadores as ident
from . import autoverificacion as autoverif
from . import normativa
from .lector import FALTANTE, TIPO_INCORRECTO, leer
from . import alcance as alc
from .tracer import _extract_mtr_rows, _mtr_declaraciones, _extract_tcs_from_protocol, _extract_urs_rows

# ── Ajustes (un solo lugar) ───────────────────────────────────────────────────

# Puntos que se descuentan de la nota del analisis por cada hallazgo, segun severidad, con un tope total.
# Moderado a proposito: son avisos, no fallas de trazabilidad. Poner todo en 0 deja la nota como antes.
PENALIZACION_NOTA = {'MAYOR': 2, 'MENOR': 1, 'INFO': 0}
TOPE_PENALIZACION_NOTA = 10
# Hallazgos que son solo aviso: no bajan la nota (el dueño decide despues si deben hacerlo).
SIN_PENALIZACION = (FALTANTE, TIPO_INCORRECTO)

_MAX_TEXTO = 20_000                  # caracteres de cada texto que entran a las expresiones regulares
_PRESUPUESTO_CARACTERES = 1_200_000  # caracteres de texto que se revisan en todo el paquete
_MAX_COINCIDENCIAS = 50              # coincidencias por texto y por regla
_MAX_UBICACIONES = 5
_MAX_LISTADO = 10

CICLO = ('hlra', 'vp', 'urs', 'frs', 'ds', 'ra', 'ira', 'rrm', 'mtr', 'piq', 'iiq', 'riq', 'poq', 'ioq', 'roq',
         'ncr', 'ppq', 'ipq', 'rpq', 'vsr', 'aex', 'evra', 'evprot', 'evir')
PROTOCOLOS = ('piq', 'poq', 'ppq')
INFORMES = ('iiq', 'ioq', 'ipq')
# Documentos que recogen resultados ejecutados: no pueden tener restos de plantilla.
CON_RESULTADOS = ('iiq', 'ioq', 'ipq', 'riq', 'roq', 'rpq', 'vsr', 'aex')
PAR_PROTOCOLO_INFORME = (('piq', 'iiq'), ('poq', 'ioq'), ('ppq', 'ipq'))

_RE_CLAVE = re.compile(r'^([a-z][a-z_]{1,19})(?:-(?:mod)?\d{1,3})?$')


# ── Resultado ─────────────────────────────────────────────────────────────────

@dataclass
class Hallazgo:
    tipo: str                 # slug estable
    severidad: str            # MAYOR / MENOR / INFO
    documentos: list
    ubicacion: str
    encontrado: str
    esperado: str
    mensaje: str

    def model_dump(self) -> dict:
        return asdict(self)


@dataclass
class _Doc:
    tipo: str
    clave: str
    data: dict
    etiqueta: str = ''
    textos: Optional[list] = field(default=None, repr=False)


class _Contexto:
    def __init__(self):
        self.notas: list = []
        self.presupuesto = _PRESUPUESTO_CARACTERES
        self.recortado = False


def _tipo_de_clave(clave: Any) -> str:
    c = str(clave).lower()[:40]
    m = _RE_CLAVE.match(c)
    return m.group(1) if m else c[:20]


def _dict(v: Any) -> dict:
    return v if isinstance(v, dict) else {}


def _lista(v: Any) -> list:
    return v if isinstance(v, list) else []


def _txt(v: Any, n: int = 200) -> str:
    # Se recorta ANTES de normalizar: un texto hostil de un millon de caracteres no se procesa entero.
    return ' '.join(str(v if v is not None else '')[:n * 4 + 100].split())[:n]


def armar_paquete(documents: Any) -> list:
    """Lista de documentos del paquete (todos, tambien varios del mismo tipo), ordenada por ciclo y clave."""
    docs = []
    for clave, v in (documents.items() if isinstance(documents, dict) else []):
        if not isinstance(v, dict) or not v:
            continue
        docs.append(_Doc(tipo=_tipo_de_clave(clave), clave=str(clave).lower(), data=v))
    docs.sort(key=lambda d: (CICLO.index(d.tipo) if d.tipo in CICLO else len(CICLO), d.clave))
    usadas: Counter = Counter()
    for d in docs:
        codigo = _txt(_dict(d.data.get('document')).get('code'), 60)
        base = codigo or d.clave.upper()
        usadas[base] += 1
        d.etiqueta = base if usadas[base] == 1 else f'{base} ({d.clave})'
    return docs


# ── Lectura de textos ─────────────────────────────────────────────────────────

def _textos(doc: _Doc, ctx: _Contexto) -> list:
    """[(ruta, texto)] de todos los textos del documento, recortados y con tope total (sin recursion)."""
    if doc.textos is not None:
        return doc.textos
    out = []
    pila = [('', doc.data)]
    while pila:
        ruta, nodo = pila.pop()
        if isinstance(nodo, str):
            if ctx.presupuesto <= 0:
                ctx.recortado = True
                continue
            t = nodo[:min(_MAX_TEXTO, ctx.presupuesto)]
            ctx.presupuesto -= len(t)
            if len(t) < len(nodo):
                ctx.recortado = True
            if t.strip():
                out.append((ruta, t))
        elif isinstance(nodo, dict):
            hijos = [(f'{ruta}.{k}' if ruta else str(k), v) for k, v in nodo.items()]
            pila.extend(reversed(hijos))
        elif isinstance(nodo, list):
            pila.extend(reversed([(f'{ruta}[{i}]', v) for i, v in enumerate(nodo)]))
    doc.textos = out
    return out


_RE_SECCION = re.compile(r'^secciones\[(\d{1,6})\]')


def _ubic(doc: _Doc, ruta: str) -> str:
    m = _RE_SECCION.match(ruta)
    if m:
        secs = _lista(doc.data.get('secciones'))
        i = int(m.group(1))
        if i < len(secs) and isinstance(secs[i], dict):
            titulo = _txt(secs[i].get('titulo'), 60)
            if titulo:
                return f'sección "{titulo}" ({ruta})'
    return ruta or 'documento'


def _recorte(s: str, n: int = 80) -> str:
    s = _txt(s, n + 1)
    return s if len(s) <= n else s[:n] + '…'


def _unir(items: list, limite: int = _MAX_LISTADO) -> str:
    items = list(dict.fromkeys(items))
    extra = len(items) - limite
    return '; '.join(items[:limite]) + (f'; y {extra} más' if extra > 0 else '')


def _h(tipo, sev, docs, ubic, enc, esp, msg) -> Hallazgo:
    return Hallazgo(tipo=tipo, severidad=sev, documentos=list(docs), ubicacion=ubic, encontrado=enc,
                    esperado=esp, mensaje=msg)


def _por_documento(nombre: str, paquete: list, ctx: _Contexto, fn: Callable, tipos: Optional[tuple] = None) -> list:
    """Corre fn(doc) sobre cada documento; si uno falla, lo saltea y lo anota."""
    out = []
    for d in paquete:
        if tipos is not None and d.tipo not in tipos:
            continue
        try:
            out.extend(fn(d) or [])
        except Exception as e:  # noqa: BLE001 - un documento raro no puede tumbar el analisis
            ctx.notas.append(f'Se salteó la verificación "{nombre}" para {d.etiqueta}: el documento tiene una forma '
                             f'inesperada ({type(e).__name__}).')
    return out


# ── 2. Version del sistema y categoria GAMP ───────────────────────────────────

def _mayoritario(pares: list) -> tuple:
    """(valor ganador, cantidad, hay_empate) de [(doc, valor)]. Ante empate gana el que aparece primero."""
    cuenta = Counter(v for _, v in pares)
    primero = {}
    for i, (_, v) in enumerate(pares):
        primero.setdefault(v, i)
    ganador = max(cuenta, key=lambda v: (cuenta[v], -primero[v]))
    empate = sum(1 for v in cuenta if cuenta[v] == cuenta[ganador]) > 1
    return ganador, cuenta[ganador], empate


_RE_GAMP_NUM = re.compile(r'GAMP\s{0,5}(\d)', re.I)


def verificar_version_y_gamp(paquete: list, ctx: _Contexto) -> list:
    out = []
    campos = (
        ('version-sistema-distinta', 'La versión del sistema', 'package.systemVersion',
         lambda d: _dict(d.data.get('package')).get('systemVersion')),
        ('categoria-gamp-distinta', 'La categoría GAMP', 'document.gampCategory',
         lambda d: _dict(d.data.get('document')).get('gampCategory')),
    )
    for tipo, rotulo, campo, leer in campos:
        pares = []
        for d in paquete:
            try:
                v = _txt(leer(d), 200)
            except Exception:  # noqa: BLE001
                ctx.notas.append(f'Se salteó la verificación "{tipo}" para {d.etiqueta}: forma inesperada.')
                continue
            if v:
                pares.append((d, v))
        if len({v for _, v in pares}) < 2:
            continue
        ganador, n, empate = _mayoritario(pares)
        nota = (' No hay un valor claramente mayoritario: revisá cuál es el correcto.' if empate else '')
        for d, v in pares:
            if v == ganador:
                continue
            sev = 'MAYOR'
            if tipo == 'categoria-gamp-distinta':
                a, b = _RE_GAMP_NUM.search(v), _RE_GAMP_NUM.search(ganador)
                sev = 'MAYOR' if (a and b and a.group(1) != b.group(1)) else 'MENOR'
            out.append(_h(tipo, sev, [d.etiqueta], campo, v, ganador,
                          f'{rotulo} en {d.etiqueta} dice "{v}", pero en {n} de {len(pares)} documentos del paquete '
                          f'dice "{ganador}". Dejá {"el mismo valor" if tipo == "version-sistema-distinta" else "la misma redacción"} '
                          f'en todos los documentos.{nota}'))
    return out


# ── 3. Citas normativas (tabla declarativa: agregar una regla es agregar una fila) ──

_SEC = r'(?:§|secci[oó]n|sec\.|cap[ií]tulo|cap\.|ap[eé]ndice|appendix)'
_RE_SEC = re.compile(_SEC, re.I)
REGLAS_CITAS = (
    {'tipo': 'cita-anexo-vi', 'severidad': 'MAYOR',
     're': re.compile(r'\bAnexo\s{1,5}VI\b', re.I), 'contexto': None,
     'esperado': normativa.cita_anmat(),
     'mensaje': 'En {doc} se cita "{ej}" ({n} vez/veces). La Disposición ANMAT 4159/2023 se cita como '
                '"Anexo 6 (Sistemas Informatizados)". Corregí la cita.'},
    {'tipo': 'cita-15-puntos', 'severidad': 'MAYOR',
     're': re.compile(r'(?<!\d)15\s{1,5}puntos?\b', re.I), 'contexto': ('anexo', 'anmat', '4159'),
     'esperado': '17 puntos (Anexo 6, alineado con el Annex 11)',
     'mensaje': 'En {doc} se habla de "{ej}" del Anexo 6 ({n} vez/veces). El Anexo 6 tiene 17 puntos. '
                'Corregí la cantidad.'},
    {'tipo': 'cita-gamp-con-seccion', 'severidad': 'MENOR',
     're': re.compile(r'GAMP\s{1,3}5[^\n§|]{0,35}?' + _SEC + r'\s{0,3}[A-Z]?\d{1,2}(?:\.\d{1,2}){0,3}', re.I),
     'contexto': None, 'esperado': 'GAMP 5 sin número de sección, o con el número cotejado contra la guía',
     'mensaje': 'En {doc} se cita GAMP 5 con número de sección ("{ej}", {n} vez/veces). No se puede verificar '
                'desde acá: cotejalo contra tu ejemplar de la guía o citá la guía sin número de sección.'},
    {'tipo': 'cita-ich-q9-con-seccion', 'severidad': 'MENOR',
     're': re.compile(r'ICH\s{0,3}Q9[^\n§|]{0,35}?' + _SEC + r'\s{0,3}[A-Z]?\d{1,2}(?:\.\d{1,2}){0,3}', re.I),
     'contexto': None, 'esperado': 'ICH Q9(R1) sin número de sección, o con el número cotejado contra el texto',
     'mensaje': 'En {doc} se cita ICH Q9 con número de sección ("{ej}", {n} vez/veces). No se puede verificar '
                'desde acá: cotejalo contra el texto oficial o citá la guía sin número de sección.'},
)


def _buscar(regla_re, texto: str):
    return itertools.islice(regla_re.finditer(texto), _MAX_COINCIDENCIAS)


def verificar_citas(paquete: list, ctx: _Contexto) -> list:
    def por_doc(d):
        out = []
        textos = _textos(d, ctx)
        for r in REGLAS_CITAS:
            n, ejemplos, ubics = 0, [], []
            for ruta, t in textos:
                # atajo: las reglas "con seccion" no pueden coincidir si el texto no nombra ninguna seccion
                if r['tipo'].endswith('-con-seccion') and not _RE_SEC.search(t):
                    continue
                for m in _buscar(r['re'], t):
                    if r['contexto']:
                        ventana = t[max(0, m.start() - 200): m.end() + 200].lower()
                        if not any(c in ventana for c in r['contexto']):
                            continue
                    n += 1
                    ejemplos.append(_recorte(m.group(0), 60))
                    ubics.append(_ubic(d, ruta))
            if n:
                ej = list(dict.fromkeys(ejemplos))
                out.append(_h(r['tipo'], r['severidad'], [d.etiqueta], _unir(ubics, _MAX_UBICACIONES),
                              _unir(ej, 3), r['esperado'], r['mensaje'].format(doc=d.etiqueta, ej=ej[0], n=n)))
        return out
    return _por_documento('citas normativas', paquete, ctx, por_doc)


# ── 3b. Citas de ANMAT contra el catalogo normativo ───────────────────────────
# Avisa (nunca bloquea) cuando se cita un punto/numeral del Anexo 6 que no existe en el catalogo ("Anexo 6, 9.1",
# "punto 18") o cuando se escribe "Sistemas Informáticos" (el encabezado oficial dice "Sistemas Informatizados").
# "Anexo VI" ya lo cubre la regla 'cita-anexo-vi' de arriba y no se repite aca.

_ANCLA = r'(?:anexo\s{0,3}(?:6|vi)\b|4159(?:\s{0,2}/\s{0,2}\d{2,4})?|anmat)'
_CLAVE_PUNTO = r'(?:puntos?|ptos?\.?|numerales?|apartados?|§)'
_NUM = r'\d{1,2}(?:\.\d{1,2})?(?![\d])(?!\s{0,2}(?:CFR|puntos?\b|%))'
_LISTA = _NUM + r'(?:\s{0,2}(?:,|y|e|a|al|-|–)\s{0,2}' + _NUM + r'){0,6}'
_RE_PUNTO_ANMAT = re.compile(
    r'(?:' + _ANCLA + r'[\s,;:.\-–—()|]{0,8}){1,4}(?P<kw>' + _CLAVE_PUNTO + r'\s{0,3})?(?P<lista>' + _LISTA + r')'
    r'|(?P<kw2>' + _CLAVE_PUNTO + r')\s{0,3}(?P<lista2>' + _LISTA + r')\s{0,3}(?:del|de\s{1,3}la|de)?\s{0,3}' + _ANCLA,
    re.I)
_RE_NUMS = re.compile(r'\d{1,2}(?:\.\d{1,2})?')
_RE_SIST_INFORMATICOS = re.compile(r'\bSistemas?\s{1,5}Inform[aá]ticos?\b', re.I)
_CONTEXTO_ANMAT = ('anmat', '4159', 'anexo 6')


def _puntos_citados(m) -> list:
    lista = m.group('lista') if m.group('lista') is not None else m.group('lista2')
    con_clave = (m.group('kw') if m.group('lista') is not None else m.group('kw2')) is not None
    nums = _RE_NUMS.findall(lista)
    # sin "punto"/"§" delante solo se tiene en cuenta la forma N.M ("Anexo 6, 9.1"): un entero suelto puede ser otra cosa
    return [x for x in nums if con_clave or '.' in x]


def verificar_citas_anmat(paquete: list, ctx: _Contexto) -> list:
    def por_doc(d):
        out = []
        textos = _textos(d, ctx)
        malos, ubics = [], []
        for ruta, t in textos:
            for m in _buscar(_RE_PUNTO_ANMAT, t):
                for x in _puntos_citados(m):
                    if not normativa.punto_anmat_existe(x):
                        malos.append(x)
                        ubics.append(_ubic(d, ruta))
        if malos:
            unicos = list(dict.fromkeys(malos))
            out.append(_h('cita-anmat-punto-inexistente', 'MAYOR', [d.etiqueta], _unir(ubics, _MAX_UBICACIONES),
                          _unir(unicos, 5), 'Un punto o numeral que exista en el Anexo 6 (17 puntos)',
                          f'En {d.etiqueta} se cita el punto "{unicos[0]}" de la Disposición ANMAT 4159/2023, Anexo 6, pero no existe '
                          f'({len(malos)} vez/veces). Los puntos 5, 6, 9, 10, 11, 13, 15, 16 y 17 no tienen subnumerales '
                          '(se cita "punto 9", no "9.1"). Corregí la cita.'))
        n, ejemplos, ub2 = 0, [], []
        for ruta, t in textos:
            for m in _buscar(_RE_SIST_INFORMATICOS, t):
                ventana = t[max(0, m.start() - 200): m.end() + 200].lower()
                if any(c in ventana for c in _CONTEXTO_ANMAT):
                    n += 1
                    ejemplos.append(_recorte(m.group(0), 60))
                    ub2.append(_ubic(d, ruta))
        if n:
            ej = list(dict.fromkeys(ejemplos))
            out.append(_h('cita-anmat-sistemas-informaticos', 'MENOR', [d.etiqueta], _unir(ub2, _MAX_UBICACIONES),
                          _unir(ej, 3), 'Sistemas Informatizados',
                          f'En {d.etiqueta} se escribe "{ej[0]}" junto a la Disposición ANMAT 4159/2023 ({n} vez/veces). '
                          'El encabezado oficial del Anexo 6 dice "Sistemas Informatizados". Corregí el nombre.'))
        return out
    return _por_documento('citas de ANMAT contra el catálogo', paquete, ctx, por_doc)


# ── 4. Restos de plantilla ────────────────────────────────────────────────────

# (slug, regex, es_instruccion_de_protocolo). Las instrucciones y las lineas de relleno son legitimas en un
# protocolo (se completan al ejecutar): ahi solo se buscan los restos que nunca son legitimos.
PATRONES_PLANTILLA = (
    ('Completar al…', re.compile(r'\bCompletar\s{1,5}(?:al|cuando|despu[eé]s|luego|antes|una\s{1,5}vez)\b', re.I), True),
    ('Exportar desde…', re.compile(r'\bExportar\s{1,5}desde\b', re.I), True),
    ('línea de relleno (___)', re.compile(r'_{3,200}'), True),
    ('TBD', re.compile(r'\bTBD\b'), False),
    ('[...]', re.compile(r'\[\s{0,3}(?:\.{3}|…)\s{0,3}\]'), False),
    ('XXXX', re.compile(r'(?<![A-Za-z0-9])X{4,30}(?![A-Za-z0-9])'), False),
    ('lorem ipsum', re.compile(r'\blorem\b', re.I), False),
)
_OBLIGATORIOS = (('document', 'code'), ('document', 'version'), ('document', 'issueDate'), ('document', 'status'),
                 ('document', 'processOwner'), ('package', 'systemName'), ('package', 'systemVersion'),
                 ('package', 'client'))
_SIN_PORTADA = ('evra', 'evprot', 'evir')
_VACIO = ('', '—', '-', '--', 'n/a', 'pendiente')


def _aprobado(d: _Doc) -> bool:
    return _txt(_dict(d.data.get('document')).get('status'), 30).lower() in ('aprobado', 'approved')


def verificar_restos_plantilla(paquete: list, ctx: _Contexto) -> list:
    def por_doc(d):
        if d.tipo not in CON_RESULTADOS and not _aprobado(d):
            return []
        out = []
        es_protocolo = d.tipo in PROTOCOLOS
        textos = _textos(d, ctx)
        for nombre, rx, instruccion in PATRONES_PLANTILLA:
            if instruccion and es_protocolo:
                continue
            n, ejemplos, ubics = 0, [], []
            for ruta, t in textos:
                for m in _buscar(rx, t):
                    n += 1
                    ejemplos.append(_recorte(t[max(0, m.start() - 20): m.end() + 30], 70))
                    ubics.append(_ubic(d, ruta))
            if n:
                out.append(_h('resto-plantilla', 'MAYOR', [d.etiqueta], _unir(ubics, _MAX_UBICACIONES),
                              _unir(ejemplos, 3), 'texto final, sin marcas de plantilla',
                              f'En {d.etiqueta} quedó un resto de plantilla ("{nombre}", {n} vez/veces). '
                              'Completalo o sacalo antes de aprobar el documento.'))
        if d.tipo not in _SIN_PORTADA:
            vacios = [f'{a}.{b}' for a, b in _OBLIGATORIOS
                      if _txt(_dict(d.data.get(a)).get(b), 100).lower() in _VACIO]
            if _aprobado(d):
                for i, fila in enumerate(_lista(d.data.get('matrizAprobaciones'))):
                    f = _dict(fila)
                    for campo in ('nombre', 'fecha'):
                        if _txt(f.get(campo), 100).lower() in _VACIO:
                            vacios.append(f'matrizAprobaciones[{i}].{campo}')
            if vacios:
                out.append(_h('campo-obligatorio-vacio', 'MAYOR', [d.etiqueta], _unir(vacios, _MAX_UBICACIONES),
                              'vacío', 'completo',
                              f'En {d.etiqueta} hay campos obligatorios vacíos ({_unir(vacios, 6)}). Completalos.'))
        return out
    return _por_documento('restos de plantilla', paquete, ctx, por_doc)


# ── Lectura de casos de prueba (titulos, resultados, vinculos) ────────────────

def _tid(tc: dict) -> Optional[str]:
    """Id canonico de TC (IQ, OQ o PQ) de un caso de prueba, o None si no tiene un id legible."""
    i = ident.identificar(str(tc.get('tcId', '')).strip())
    return i.canonico if i and i.familia in ident.FAMILIAS_TC else None


def _tcs_de(doc: _Doc, tipos_seccion: Optional[tuple] = None) -> list:
    """[(seccion_idx, titulo_seccion, tipo_seccion, tc_idx, dict)] de todos los TC con id valido del documento."""
    out = []
    for i, s in enumerate(_lista(doc.data.get('secciones'))):
        s = _dict(s)
        if tipos_seccion is not None and s.get('tipo') not in tipos_seccion and not (
                'prefijo' in tipos_seccion and str(s.get('tipo', '')).startswith('resumen-ejecucion')):
            continue
        for j, tc in enumerate(_lista(s.get('tcs'))):
            tc = _dict(tc)
            if _tid(tc) is not None:
                out.append((i, _txt(s.get('titulo'), 60), str(s.get('tipo', '')), j, tc))
    return out


# ── 5. Titulo del TC ──────────────────────────────────────────────────────────

def _norm_titulo(s: Any) -> str:
    return ' '.join(str(s or '')[:2000].split()).strip(' .').lower()


def verificar_titulos_tc(paquete: list, ctx: _Contexto) -> list:
    canon: dict = {}   # etiqueta -> {tcId: titulo}

    def por_doc(d):
        porTc: dict = {}
        for i, tit, tipo_s, j, tc in _tcs_de(d):
            t = _txt(tc.get('titulo'), 300)
            if t:
                porTc.setdefault(_tid(tc), []).append((tit or tipo_s, t, tipo_s))
        mapa = {}
        for tc_id, lst in porTc.items():
            pref = [t for _, t, tipo_s in lst if tipo_s == 'tabla-test-case'] or [lst[0][1]]
            mapa[tc_id] = pref[0]
        canon[d.etiqueta] = mapa
        distintos_tc, ejemplos = [], []
        for tc_id, lst in porTc.items():
            if len({_norm_titulo(t) for _, t, _ in lst}) > 1:
                distintos_tc.append(tc_id)
                if len(ejemplos) < 3:
                    ejemplos.append(f'{tc_id}: ' + ' / '.join(f'"{t}" ({_recorte(sec, 30)})' for sec, t, _ in lst[:3]))
        if not distintos_tc:
            return []
        return [_h('titulo-tc-distinto-en-documento', 'MENOR', [d.etiqueta],
                   f'{len(distintos_tc)} TC: {_unir(distintos_tc, 30)}', _unir(ejemplos, 3),
                   'el mismo título en el cuerpo, la tabla resumen y la matriz',
                   f'En {d.etiqueta}, {len(distintos_tc)} TC se llaman de formas distintas según la sección '
                   f'(por ejemplo {ejemplos[0]}). Dejá el mismo título en el cuerpo, la tabla resumen y la matriz.')]
    out = _por_documento('título del TC', paquete, ctx, por_doc, tipos=None)
    for tp, ti in PAR_PROTOCOLO_INFORME:
        for dp in (d for d in paquete if d.tipo == tp):
            for di in (d for d in paquete if d.tipo == ti):
                a, b = canon.get(dp.etiqueta, {}), canon.get(di.etiqueta, {})
                dif = [tc for tc in a if tc in b and _norm_titulo(a[tc]) != _norm_titulo(b[tc])]
                if dif:
                    ej = [f'{tc}: "{a[tc]}" / "{b[tc]}"' for tc in dif[:3]]
                    out.append(_h('titulo-tc-distinto-protocolo-informe', 'MENOR', [dp.etiqueta, di.etiqueta],
                                  f'{len(dif)} TC: {_unir(dif, 30)}', _unir(ej, 3),
                                  'el mismo título en protocolo e informe',
                                  f'{len(dif)} TC se llaman distinto en {dp.etiqueta} y en {di.etiqueta} '
                                  f'(por ejemplo {ej[0]}). El informe tiene que copiar el título del protocolo aprobado.'))
    return out


# ── 6. Formato del ID de hallazgo ─────────────────────────────────────────────

_RE_ID_HALLAZGO = re.compile(r'(?<![A-Za-z0-9-])(NC|OBS|GAP)-(\d{1,4})((?:-[A-Z]{2,4}){0,1}(?:-\d{4}){0,1})(?![A-Za-z0-9])')


def _forma(sufijo: str) -> str:
    return {'': 'sin fase ni año (ej. NC-001)'}.get(sufijo) or (
        'con fase y año (ej. NC-001-IQ-2026)' if re.fullmatch(r'-[A-Z]{2,4}-\d{4}', sufijo) else
        'con fase (ej. OBS-001-OQ)' if re.fullmatch(r'-[A-Z]{2,4}', sufijo) else 'con año')


def verificar_formato_id_hallazgo(paquete: list, ctx: _Contexto) -> list:
    formas: dict = {}   # prefijo -> forma -> {'docs': {}, 'ej': []}

    def por_doc(d):
        for ruta, t in _textos(d, ctx):
            for m in _buscar(_RE_ID_HALLAZGO, t):
                f = formas.setdefault(m.group(1), {}).setdefault(_forma(m.group(3)), {'docs': Counter(), 'ej': []})
                f['docs'][d.etiqueta] += 1
                if m.group(0) not in f['ej']:
                    f['ej'].append(m.group(0))
        return []
    _por_documento('formato de ID de hallazgo', paquete, ctx, por_doc)
    out = []
    for pref, porforma in formas.items():
        if len(porforma) < 2:
            continue
        detalle = [f'{forma}: {", ".join(v["ej"][:3])} (en {", ".join(list(v["docs"])[:4])})' for forma, v in porforma.items()]
        docs = list(dict.fromkeys(x for v in porforma.values() for x in v['docs']))
        out.append(_h('id-hallazgo-formato-mezclado', 'MENOR', docs, f'IDs {pref}-…', ' | '.join(detalle),
                      'un solo formato de ID en todo el paquete',
                      f'Los hallazgos {pref} se escriben con formatos distintos en el paquete ({' | '.join(detalle)}). '
                      'Elegí un solo formato y usalo en todos los documentos.'))
    return out


# ── 7. Resultados de TC que suman ─────────────────────────────────────────────

def _estado(v: Any) -> str:
    s = ' '.join(str(v or '')[:100].split()).upper()
    for a, b in (('Á', 'A'), ('É', 'E'), ('Í', 'I'), ('Ó', 'O'), ('Ú', 'U')):
        s = s.replace(a, b)
    if s in ('PASS', 'PASA', 'OK', 'CUMPLE'):
        return 'PASS'
    if s.startswith(('PASS CON', 'PASA CON')) or s in ('OBS', 'OBSERVACION', 'OBSERVACIONES'):
        return 'OBS'
    if s in ('FAIL', 'NO PASA', 'FALLA', 'NO CUMPLE'):
        return 'FAIL'
    if s in ('NA', 'N/A', 'NO APLICA'):
        return 'NA'
    return 'PEND' if s in ('', '-', '--', 'PENDIENTE') else 'OTRO'


_RE_DECLARADO = re.compile(r'(?<![\d.,])(\d{1,5})\s{0,3}(PASS|FAIL|OBS|N/?A)\b', re.I)
_RE_NIVEL = re.compile(r'(?<![\d.,])(\d{1,5})\s{0,3}(CR[IÍ]TICO|ALTO|MEDIO|BAJO|B[AÁ]SICO|NF)\b', re.I)
_RE_TOTAL = re.compile(r'(?<![\d.,])(\d{1,5})\s{0,3}(?:/|de)\s{0,3}(\d{1,5})(?![\d])', re.I)
_NIVEL_DE_PROFUNDIDAD = {'EXHAUSTIVA': 'ALTO', 'ESTANDAR': 'MEDIO', 'BASICA': 'BAJO', 'CRITICO': 'CRITICO',
                         'ALTO': 'ALTO', 'MEDIO': 'MEDIO', 'BAJO': 'BAJO', 'BASICO': 'BAJO'}


def _sin_tildes(s: str) -> str:
    for a, b in (('Á', 'A'), ('É', 'E'), ('Í', 'I'), ('Ó', 'O'), ('Ú', 'U'), ('á', 'a'), ('é', 'e'), ('í', 'i'),
                 ('ó', 'o'), ('ú', 'u')):
        s = s.replace(a, b)
    return s.upper()


def _declarados(doc: _Doc) -> list:
    """[(ubicacion, texto)] de lo que el documento declara de resultados/totales: extras y tabla-info."""
    out = []
    for k, v in _dict(_dict(doc.data.get('document')).get('extras')).items():
        if isinstance(v, str):
            out.append((f'document.extras["{_recorte(k, 40)}"]', str(k), v[:_MAX_TEXTO]))
    for i, s in enumerate(_lista(doc.data.get('secciones'))):
        s = _dict(s)
        if s.get('tipo') == 'tabla-info':
            for j, f in enumerate(_lista(s.get('filas'))):
                f = _dict(f)
                if isinstance(f.get('valor'), str):
                    out.append((f'secciones[{i}].filas[{j}]', str(f.get('campo', '')), f['valor'][:_MAX_TEXTO]))
    return out


def _cuenta(estados: list) -> dict:
    c = Counter(estados)
    return {k: c.get(k, 0) for k in ('PASS', 'FAIL', 'OBS', 'NA')}


def _lectura_informe(d: _Doc) -> dict:
    matriz, detalle, resumen = {}, {}, []
    for i, tit, tipo_s, j, tc in _tcs_de(d, ('matriz-tc', 'tabla-test-case', 'prefijo')):
        tid = _tid(tc)
        if tipo_s == 'matriz-tc':
            matriz[tid] = _estado(tc.get('estado'))
        elif tipo_s == 'tabla-test-case':
            detalle[tid] = _estado(tc.get('estado'))
    for s in _lista(d.data.get('secciones')):
        s = _dict(s)
        if str(s.get('tipo', '')).startswith('resumen-ejecucion'):
            resumen.extend(_estado(_dict(tc).get('estado')) for tc in _lista(s.get('tcs')) if isinstance(tc, dict))
    return {'matriz': matriz, 'detalle': detalle, 'resumen': resumen}


def _resultados_informe(d: _Doc) -> list:
    out = []
    lec = _lectura_informe(d)
    matriz, detalle, resumen = lec['matriz'], lec['detalle'], lec['resumen']
    base = matriz or detalle
    if not base:
        return out
    dif = [f'{t}: {matriz[t]} en la matriz y {detalle[t]} en el detalle' for t in matriz
           if t in detalle and matriz[t] != detalle[t]]
    if dif:
        out.append(_h('resultado-tc-distinto-entre-secciones', 'MAYOR', [d.etiqueta], _unir([x.split(':')[0] for x in dif]),
                      _unir(dif, 5), 'el mismo resultado en la matriz y en el detalle',
                      f'En {d.etiqueta} hay TC con resultado distinto entre la matriz y el detalle ({_unir(dif, 5)}). '
                      'Los pasos, la matriz y el resumen tienen que decir lo mismo.'))
    real = _cuenta(list(base.values()))
    if resumen and (len(resumen) != len(base) or _cuenta(resumen) != real):
        out.append(_h('resumen-resultados-no-suma', 'MAYOR', [d.etiqueta], 'sección de resumen de ejecución',
                      f'resumen: {_cuenta(resumen)} ({len(resumen)} TC)', f'matriz: {real} ({len(base)} TC)',
                      f'En {d.etiqueta} el resumen de ejecución no coincide con la matriz: el resumen cuenta '
                      f'{len(resumen)} TC ({_fmt(_cuenta(resumen))}) y la matriz {len(base)} ({_fmt(real)}).'))
    for ubic, campo, valor in _declarados(d):
        norm = _sin_tildes(campo)
        if 'RESULTADO' in norm:
            dec = {}
            for m in _buscar(_RE_DECLARADO, valor):
                dec[m.group(2).upper().replace('/', '')] = int(m.group(1))
            malos = [f'{k}: declara {dec[k]} y hay {real[k]}' for k in dec if dec[k] != real[k]]
            if malos:
                out.append(_h('resultado-declarado-no-coincide', 'MAYOR', [d.etiqueta], ubic,
                              f'"{_recorte(valor, 90)}"', _fmt(real),
                              f'En {d.etiqueta} el resultado declarado no coincide con la matriz de TC '
                              f'({_unir(malos, 4)}). Corregí el total declarado o el resultado del TC.'))
        if 'TOTAL' in norm and 'TC' in norm:
            m = next(_buscar(_RE_TOTAL, valor), None)
            if m and int(m.group(2)) != len(base):
                out.append(_h('total-tc-declarado-no-coincide', 'MAYOR', [d.etiqueta], ubic, f'"{_recorte(valor, 90)}"',
                              f'{len(base)} TC', f'En {d.etiqueta} se declaran {m.group(2)} TC, pero la matriz '
                              f'tiene {len(base)}. Corregí el total.'))
    return out


def _fmt(c: dict) -> str:
    return ' / '.join(f'{v} {k}' for k, v in c.items())


def _niveles_protocolo(d: _Doc) -> list:
    tcs = {}
    for _, _, tipo_s, _, tc in _tcs_de(d, ('matriz-tc', 'tabla-test-case')):
        tcs.setdefault(_tid(tc), tc)
    if not tcs:
        return []
    out = []
    reales = Counter()
    for tc in tcs.values():
        nivel = _sin_tildes(_txt(tc.get('nivel') or tc.get('profundidad') or '', 40))
        if nivel:
            reales[_NIVEL_DE_PROFUNDIDAD.get(nivel, nivel)] += 1
    for ubic, campo, valor in _declarados(d):
        if 'TOTAL' not in _sin_tildes(campo) or 'TC' not in _sin_tildes(campo):
            continue
        dec: Counter = Counter()
        for m in _buscar(_RE_NIVEL, valor):
            dec[_NIVEL_DE_PROFUNDIDAD.get(_sin_tildes(m.group(2)), _sin_tildes(m.group(2)))] += int(m.group(1))
        if not dec:
            continue
        problemas = []
        suma = sum(dec.values())
        if suma != len(tcs):
            problemas.append(f'los niveles suman {suma} y hay {len(tcs)} TC')
        if 'NF' not in dec and reales and sum(reales.values()) == len(tcs):
            problemas += [f'{k}: declara {dec[k]} y hay {reales.get(k, 0)}' for k in dec if dec[k] != reales.get(k, 0)]
        if problemas:
            out.append(_h('conteo-por-nivel-no-suma', 'MAYOR', [d.etiqueta], ubic, f'"{_recorte(valor, 90)}"',
                          f'{len(tcs)} TC ({_fmt(dict(reales))})',
                          f'En {d.etiqueta} el conteo por nivel de riesgo no coincide con los TC ({_unir(problemas, 4)}). '
                          'Corregí los números declarados.'))
    return out


_CLAVES_KPI = ('pass', 'fail', 'obs', 'na')


def _kpis_de(d: _Doc) -> list:
    """[(ubicacion, dict)] de los indicadores de resultados de los reportes de liberacion y del VSR."""
    out = []
    for i, s in enumerate(_lista(d.data.get('secciones'))):
        s = _dict(s)
        k = s.get('kpis')
        if isinstance(k, dict) and 'totalTcsEjecutados' in k:
            out.append((f'secciones[{i}].kpis', k))
        st = s.get('statsResumen')
        if isinstance(st, dict) and 'totalTcs' in st:
            out.append((f'secciones[{i}].statsResumen', {'totalTcsEjecutados': st.get('totalTcs')}))
    return out


def _entero(v: Any) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10**9 else None


def verificar_resultados(paquete: list, ctx: _Contexto) -> list:
    out = _por_documento('resultados de TC', paquete, ctx, _resultados_informe, tipos=INFORMES)
    out += _por_documento('conteo por nivel de riesgo', paquete, ctx, _niveles_protocolo, tipos=PROTOCOLOS)
    reales = []
    for d in paquete:
        if d.tipo in INFORMES:
            try:
                lec = _lectura_informe(d)
                base = lec['matriz'] or lec['detalle']
                if base:
                    reales.append(_cuenta(list(base.values())))
            except Exception:  # noqa: BLE001
                pass
    combos = []
    for n in range(1, len(reales) + 1):
        for c in itertools.combinations(reales, n):
            suma = {k: sum(x[k.upper()] for x in c) for k in _CLAVES_KPI}
            combos.append(suma)

    def kpis(d):
        res = []
        for ubic, k in _kpis_de(d):
            total = _entero(k.get('totalTcsEjecutados'))
            vals = {c: _entero(k.get(c)) for c in _CLAVES_KPI}
            if total is not None and all(v is not None for v in vals.values()):
                if sum(vals.values()) != total:
                    res.append(_h('kpi-resultados-no-suma', 'MAYOR', [d.etiqueta], ubic,
                                  f'{_fmt({c.upper(): vals[c] for c in _CLAVES_KPI})} y {total} TC ejecutados',
                                  'que los resultados sumen el total de TC ejecutados',
                                  f'En {d.etiqueta} los resultados (PASS, FAIL, OBS, N/A) suman {sum(vals.values())} y '
                                  f'el total de TC ejecutados dice {total}. Corregí los indicadores.'))
                    continue
            if combos and total is not None:
                ok = False
                for c in combos:
                    if sum(c.values()) != total:
                        continue
                    if all(vals[x] is None or vals[x] == c[x] for x in _CLAVES_KPI):
                        ok = True
                        break
                if not ok:
                    res.append(_h('kpi-no-coincide-con-informes', 'MAYOR', [d.etiqueta], ubic,
                                  f'{total} TC ejecutados' + (f', {_fmt({c.upper(): vals[c] for c in _CLAVES_KPI})}'
                                                              if all(v is not None for v in vals.values()) else ''),
                                  'totales que coincidan con los informes de ejecución del paquete',
                                  f'En {d.etiqueta} los indicadores de TC ejecutados no coinciden con ninguna '
                                  'combinación de los informes de ejecución del paquete. Revisá los números.'))
        return res
    out += _por_documento('indicadores de resultados', paquete, ctx, kpis,
                          tipos=('riq', 'roq', 'rpq', 'vsr'))
    return out


# ── Vinculos reales URS <-> TC (compartido por cobertura y MTR) ───────────────

def _vinculos(paquete: list) -> dict:
    """{tcId: {'urs': set, 'estado': set}} desde protocolos e informes; los informes aportan el resultado."""
    tcs: dict = {}
    for d in paquete:
        if d.tipo in PROTOCOLOS:
            for tc in _extract_tcs_from_protocol(d.data, d.tipo):
                t = tcs.setdefault(tc['tcId'], {'urs': set(), 'estado': set()})
                t['urs'].update(tc['ursVinculados'])
        elif d.tipo in INFORMES:
            for _, _, tipo_s, _, tc in _tcs_de(d, ('matriz-tc', 'tabla-test-case')):
                t = tcs.setdefault(_tid(tc), {'urs': set(), 'estado': set()})
                urs = tc.get('ursVinculados')
                if isinstance(urs, list):
                    t['urs'].update(ident.leer_referencias(urs, ident.FAMILIAS_URS))
                if tipo_s == 'matriz-tc':
                    t['estado'].add(_estado(tc.get('estado')))
    return tcs


def _tcs_de_celda(celda: str) -> set:
    """TC que cita una celda de la MTR (ids canonicos; 'TC-OQ-014 a 016' se expande)."""
    return {i.canonico for i in ident.extraer(celda[:2000], ident.FAMILIAS_TC, rangos=True) if i.legible}


# ── 8. Cobertura ──────────────────────────────────────────────────────────────

# Solo los documentos que informan lo logrado: en el VP, el URS y los protocolos "100 %" es un criterio a cumplir.
TIPOS_QUE_INFORMAN_COBERTURA = ('mtr',) + CON_RESULTADOS[:-1] + ('ncr',)
_RE_CIEN = re.compile(r'(?<![\d.,])100\s{0,2}(?:%|por\s{1,3}ciento)', re.I)
# Resultados que dejan a un requisito «verificado». Un requisito cuyo UNICO caso es OBS (PASS con observaciones) hoy NO lo
# esta (lo exige test_cobertura_100_con_urs_sin_tc_y_con_tc_observado, desde ffec09e); para contarlo como verificado basta con
# agregar 'OBS' aca y actualizar esa prueba.
_APROBADOS = ('PASS',)
_RE_ALCANCE_URS = re.compile(r'\bURS\b|requerimiento|requisito', re.I)


def verificar_cobertura(paquete: list, ctx: _Contexto) -> list:
    afirmaciones = []   # (doc, [ubicaciones])
    for d in paquete:
        if d.tipo not in TIPOS_QUE_INFORMAN_COBERTURA:
            continue
        try:
            ubics = []
            for ruta, t in _textos(d, ctx):
                for m in _buscar(_RE_CIEN, t):
                    ventana = t[max(0, m.start() - 100): m.end() + 100]
                    if _RE_ALCANCE_URS.search(ventana):
                        ubics.append(_ubic(d, ruta))
                        break
            if ubics:
                afirmaciones.append((d, ubics))
        except Exception as e:  # noqa: BLE001
            ctx.notas.append(f'Se salteó la verificación "cobertura" para {d.etiqueta}: forma inesperada ({type(e).__name__}).')
    if not afirmaciones:
        return []
    urs_ids = []
    for d in paquete:
        if d.tipo == 'urs':
            try:
                urs_ids += [r['ursId'] for r in _extract_urs_rows(d.data)]
            except Exception:  # noqa: BLE001
                ctx.notas.append(f'Se salteó la lectura de requisitos de {d.etiqueta}: forma inesperada.')
    mtr = {}
    diferidos = set()   # requisitos que la MTR marca como diferidos
    for d in paquete:
        if d.tipo == 'mtr':
            try:
                for u, v in _mtr_declaraciones(d.data).items():
                    if 'diferido' in v:
                        diferidos.add(u)
                for r in _extract_mtr_rows(d.data):
                    mtr.setdefault(r['ursId'], set()).update(
                        _tcs_de_celda(r['tcIQ']) | _tcs_de_celda(r['tcOQ']) | _tcs_de_celda(r['tcPQ']))
            except Exception:  # noqa: BLE001
                ctx.notas.append(f'Se salteó la lectura de la matriz de {d.etiqueta}: forma inesperada.')
    # Los requisitos que el URS declara fuera del alcance (alcance.py) no cuentan: el 100 % es de los que estan en alcance.
    try:
        fuera = alc.excluidos_de_documentos([d.data for d in paquete if d.tipo == 'urs'])
    except Exception:  # noqa: BLE001
        fuera = {}
    universo = [u for u in dict.fromkeys(urs_ids or list(mtr)) if u not in fuera]
    if not universo:
        ctx.notas.append('No se pudo verificar la cobertura declarada: el paquete no tiene requisitos URS ni matriz de trazabilidad.')
        return []
    tcs = _vinculos(paquete)
    hay_resultados = any(t['estado'] for t in tcs.values())
    motivos = {}
    for u in universo:
        ligados = {tid for tid, t in tcs.items() if u in t['urs']} | mtr.get(u, set())
        if not ligados:
            motivos[u] = 'sin ningún TC'
            continue
        if u in diferidos:
            motivos[u] = 'marcado como diferido'
            continue
        if not hay_resultados:
            continue
        # Un requisito con al menos un caso aprobado (PASS) esta verificado, aunque tenga ademas casos N/A, observados o
        # fallidos: lo que no se verifico es lo que queda SIN ningun caso aprobado.
        if any(estado in _APROBADOS for tid in ligados for estado in tcs.get(tid, {'estado': set()})['estado']):
            continue
        por_estado = {'FAIL': [], 'OBS': [], 'NA': []}
        for tid in sorted(ligados):
            for e in tcs.get(tid, {'estado': set()})['estado']:
                if e in por_estado:
                    por_estado[e].append(tid)
        partes = [f'{n} {_unir(l, 2)}' for n, l in (('con TC N/A', por_estado['NA']),
                                                    ('con TC observado', por_estado['OBS']),
                                                    ('con TC fallido', por_estado['FAIL'])) if l]
        if partes:
            motivos[u] = ', '.join(partes)
    out = []
    n_ok = len(universo) - len(motivos)
    esperado = f'{n_ok} de {len(universo)} URS verificados'
    for d, ubics in afirmaciones:
        if not motivos:
            continue
        dif = [f'{u} ({m})' for u, m in motivos.items()]
        out.append(_h('cobertura-100-con-diferidos', 'MAYOR', [d.etiqueta], _unir(ubics, _MAX_UBICACIONES),
                      f'100 % declarado; {len(motivos)} URS diferidos u observados', esperado,
                      f'En {d.etiqueta} se declara una cobertura del 100 %, pero hay {len(motivos)} URS que no están '
                      f'verificados del todo: {_unir(dif, 8)}. Escribilo como "{esperado}" y nombrá los diferidos.'))
    return out


# ── 9. MTR contra los vinculos reales ─────────────────────────────────────────

def verificar_mtr(paquete: list, ctx: _Contexto) -> list:
    tcs = _vinculos(paquete)
    if not tcs:
        return []
    fases = {tid.split('-')[1] for tid in tcs}

    def por_doc(d):
        filas = _extract_mtr_rows(d.data)
        if not filas:
            return []
        fila_de: dict = {}
        for r in filas:
            fila_de.setdefault(r['ursId'], set()).update(
                _tcs_de_celda(r['tcIQ']) | _tcs_de_celda(r['tcOQ']) | _tcs_de_celda(r['tcPQ']))
        inexistentes, sin_vinculo, omitidos = [], [], []
        for u, citados in fila_de.items():
            for tid in sorted(citados):
                if tid.split('-')[1] not in fases:
                    continue
                if tid not in tcs:
                    inexistentes.append(f'{u} cita {tid}')
                elif tcs[tid]['urs'] and u not in tcs[tid]['urs']:
                    sin_vinculo.append(f'{u} cita {tid}, pero {tid} no está vinculado a {u}')
        for tid, t in tcs.items():
            for u in sorted(t['urs']):
                if u in fila_de and tid not in fila_de[u]:
                    omitidos.append(f'{tid} está vinculado a {u}, pero la fila de {u} no lo lista')
        out = []
        if inexistentes:
            out.append(_h('mtr-cita-tc-inexistente', 'MAYOR', [d.etiqueta], _unir([x.split(' cita ')[0] for x in inexistentes], 5),
                          _unir(inexistentes, 5), 'TC que existan en los protocolos',
                          f'La matriz {d.etiqueta} cita TC que no existen en ningún protocolo del paquete '
                          f'({_unir(inexistentes, 5)}). Corregí la matriz o agregá el TC.'))
        if sin_vinculo:
            out.append(_h('mtr-tc-sin-vinculo', 'MAYOR', [d.etiqueta], 'matriz de trazabilidad', _unir(sin_vinculo, 5),
                          'que cada TC citado esté vinculado a ese URS',
                          f'En {d.etiqueta} hay TC citados para un URS con el que el TC no está vinculado '
                          f'({_unir(sin_vinculo, 5)}). Alineá el vínculo del TC con la matriz.'))
        if omitidos:
            out.append(_h('mtr-omite-vinculo-de-tc', 'MENOR', [d.etiqueta], 'matriz de trazabilidad', _unir(omitidos, 5),
                          'que la fila de cada URS liste los TC que lo verifican',
                          f'En {d.etiqueta} faltan TC que sí están vinculados al URS ({_unir(omitidos, 5)}). '
                          'Agregalos a la fila o quitá el vínculo del TC.'))
        return out
    return _por_documento('MTR contra vínculos reales', paquete, ctx, por_doc, tipos=('mtr',))


# ── 10. Orden de las fechas de aprobacion ─────────────────────────────────────

# Segun la seccion 5 de la guia: cada documento se aprueba despues de los que cita y antes de los que lo usan.
# Los que comparten numero no tienen orden entre si. FRS, DS, NCR y MTR (que la guia usa dos veces) no se ordenan.
RANGO_APROBACION = {'hlra': 1, 'vp': 2, 'urs': 3, 'ra': 4, 'ira': 4, 'rrm': 5, 'piq': 6, 'iiq': 7, 'riq': 8,
                    'poq': 9, 'ioq': 10, 'roq': 11, 'vsr': 12}
# La guia no ubica los documentos de PQ (el paquete modelo no tiene PQ): solo se ordenan entre si y antes del VSR.
RANGO_APROBACION_PQ = {'ppq': 1, 'ipq': 2, 'rpq': 3, 'vsr': 4}
_RE_FECHA = re.compile(r'^\s{0,5}(\d{1,2})\s{0,3}[/.-]\s{0,3}(\d{1,2})\s{0,3}[/.-]\s{0,3}(\d{4})\s{0,5}$')
_RE_FECHA_ISO = re.compile(r'^\s{0,5}(\d{4})-(\d{2})-(\d{2})(?:[T ].{0,30})?$')
_RE_VERSION_1 = re.compile(r'^\s{0,3}v?\.?\s{0,2}1(?:\.0{1,3})?\s{0,3}$', re.I)


def _fecha(s: Any) -> Optional[date]:
    t = str(s if s is not None else '')[:60]
    m = _RE_FECHA.match(t)
    try:
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = _RE_FECHA_ISO.match(t)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return None


def verificar_orden_fechas(paquete: list, ctx: _Contexto) -> list:
    out = []
    fechas = []   # (rango, doc, fecha)
    for d in paquete:
        if d.tipo not in RANGO_APROBACION and d.tipo not in RANGO_APROBACION_PQ:
            continue
        try:
            ver = _txt(_dict(d.data.get('document')).get('version'), 20)
            if ver and not _RE_VERSION_1.match(ver):
                ctx.notas.append(f'No se verificó el orden de aprobación de {d.etiqueta}: es la versión {ver} y la '
                                 'regla vale para la primera aprobación (versión 1.0).')
                continue
            ok, incompletas = [], []
            for i, fila in enumerate(_lista(d.data.get('matrizAprobaciones'))):
                crudo = _dict(fila).get('fecha')
                if _txt(crudo, 60).lower() in _VACIO:
                    continue
                f = _fecha(crudo)
                (ok if f else incompletas).append(f if f else _txt(crudo, 40))
            if incompletas:
                out.append(_h('fecha-aprobacion-incompleta', 'INFO', [d.etiqueta], 'matrizAprobaciones[].fecha',
                              _unir(incompletas, 4), 'fecha completa (día/mes/año)',
                              f'En {d.etiqueta} hay fechas de aprobación sin día, mes o año completos '
                              f'({_unir(incompletas, 4)}): no se puede verificar el orden de aprobación de ese documento.'))
                continue
            if ok:
                fechas.append((0, d, max(ok)))
        except Exception as e:  # noqa: BLE001
            ctx.notas.append(f'Se salteó la verificación "orden de fechas" para {d.etiqueta}: forma inesperada ({type(e).__name__}).')
    vistos = set()
    for cadena in (RANGO_APROBACION, RANGO_APROBACION_PQ):
        previo: Optional[tuple] = None   # (fecha maxima de los rangos anteriores, doc)
        tramo = sorted(((cadena[d.tipo], d, f) for _, d, f in fechas if d.tipo in cadena), key=lambda x: x[0])
        for _rango, grupo in itertools.groupby(tramo, key=lambda x: x[0]):
            grupo = list(grupo)
            for _, d, f in grupo:
                if previo and f < previo[0] and (d.etiqueta, previo[1].etiqueta) not in vistos:
                    vistos.add((d.etiqueta, previo[1].etiqueta))
                    out.append(_h('orden-aprobacion-invertido', 'MAYOR', [d.etiqueta, previo[1].etiqueta],
                                  'matrizAprobaciones[].fecha', f'{d.etiqueta}: {f.strftime("%d/%m/%Y")}; '
                                  f'{previo[1].etiqueta}: {previo[0].strftime("%d/%m/%Y")}',
                                  f'{d.etiqueta} aprobado el mismo día o después que {previo[1].etiqueta}',
                                  f'{d.etiqueta} se aprobó el {f.strftime("%d/%m/%Y")}, antes que {previo[1].etiqueta} '
                                  f'({previo[0].strftime("%d/%m/%Y")}). Según la guía, cada documento se aprueba después '
                                  'de los que cita y antes de los que lo usan. Revisá las fechas.'))
            for _, d, f in grupo:
                if previo is None or f > previo[0]:
                    previo = (f, d)
    return out


# ── Punto de entrada ──────────────────────────────────────────────────────────

# ── Campos segun el esquema del tipo (solo aviso) ─────────────────────────────

def verificar_campos_segun_esquema(paquete: list, ctx: _Contexto) -> list:
    """Campos obligatorios que faltan o estan vacios, y campos de un tipo que el esquema no admite, segun el esquema
    de cada tipo de documento (esquemas.py). Severidad MENOR y sin penalizacion de nota. Un tipo sin esquema no se
    verifica (se lee como siempre)."""
    sin_esquema: list = []

    def por_doc(d):
        vista = leer(d.data, d.tipo)
        if vista.sin_esquema:
            if d.tipo not in sin_esquema:
                sin_esquema.append(d.tipo)
            return []
        grupos: dict = {}
        for p in vista.problemas:
            grupos.setdefault((p.tipo, p.lista, p.campo, p.clave, p.encontrado), []).append(p)
        out = []
        for (tipo, lista, campo, clave, encontrado), ps in grupos.items():
            ejemplos = _unir([p.id_crudo or p.ruta for p in ps], 5)
            ubic = _unir([_ubic(d, p.ruta) for p in ps], _MAX_UBICACIONES)
            n = len(ps)
            if tipo == FALTANTE:
                estado = 'no lo tienen' if encontrado == 'falta' else 'lo tienen vacío'
                msg = (f'En {d.etiqueta}, {n} registro(s) de "{lista}" {estado}: falta el campo obligatorio "{clave}" '
                       f'({ejemplos}). Completalo.')
                out.append(_h(tipo, 'MENOR', [d.etiqueta], ubic, 'falta' if encontrado == 'falta' else 'vacío',
                              f'{clave} ({ps[0].esperado})', msg))
            else:
                msg = (f'En {d.etiqueta}, el campo "{clave}" de {n} registro(s) de "{lista}" es de tipo {encontrado} '
                       f'y se esperaba {ps[0].esperado} ({ejemplos}). Corregilo.')
                out.append(_h(tipo, 'MENOR', [d.etiqueta], ubic, encontrado, f'{clave} ({ps[0].esperado})', msg))
        return out
    out = _por_documento('campos segun el esquema', paquete, ctx, por_doc)
    if sin_esquema:
        ctx.notas.append('No hay esquema para ' + _unir([f'"{_txt(t, 30)}"' for t in sin_esquema], 5) +
                         ': no se verificaron sus campos y el motor no lee sus listas.')
    return out


def verificar_autoverificacion(paquete: list, ctx: _Contexto) -> list:
    """Las comprobaciones genericas de autoverificacion.py (estructura, numeracion, ids con formato, referencias, normas, frases) como AVISOS
    de cada documento. Los redactores las usan para frenar el guardado; por la via general solo avisan y no bajan la nota."""
    por_tipo = {d.tipo.upper(): d.data for d in paquete}
    universo = set()
    for d in paquete:
        try:
            universo |= {i.upper() for i, _c, _k in autoverif.ids_definidos(d.data)}
        except Exception:  # noqa: BLE001
            continue

    def por_doc(d):
        grupos: dict = {}
        for h in autoverif.verificar_documento(d.data, documentos=por_tipo, universo=universo):
            grupos.setdefault(h['codigo'], []).append(h['donde'])
        # Hallazgos que la persona decidio guardar igual al redactar: saltear es una decision registrada, no un silencio.
        aceptados = d.data.get('autoverificacion_aceptada') if isinstance(d.data, dict) else None
        aceptados = [x for x in (aceptados if isinstance(aceptados, list) else []) if isinstance(x, dict)
                     and isinstance(x.get('codigo'), str) and re.fullmatch(r'[a-z][a-z0-9_]{0,60}', x['codigo'])][:50]
        extra = []
        if aceptados:
            cods = sorted({x['codigo'] for x in aceptados})
            ubic = _unir([str(x.get('donde'))[:40] for x in aceptados], _MAX_UBICACIONES)
            extra.append(_h('autoverificacion_aceptada', 'INFO', [d.etiqueta], ubic, f'{len(aceptados)} aceptado(s)', 'Sin inconsistencias',
                            f'En {d.etiqueta} se guardó igual, por decisión de la persona, con {len(aceptados)} inconsistencia(s) de autoverificación '
                            f'({", ".join(cods[:8])}; en {_unir([str(x.get("donde"))[:40] for x in aceptados], 5)}). Revisalas antes de aprobar.'))
        return extra + [_h('autoverificacion_' + cod, 'INFO', [d.etiqueta], _unir(sorted(set(ds)), _MAX_UBICACIONES), f'{len(ds)} vez/veces',
                   'Sin este problema', f'En {d.etiqueta}: {autoverif.DESCRIPCIONES.get(cod, cod)} ({len(ds)} vez/veces; en {_unir(sorted(set(ds)), 5)}). '
                   'Revisalo antes de aprobar.') for cod, ds in grupos.items()]
    try:
        return _por_documento('autoverificacion generica', paquete, ctx, por_doc)
    finally:
        autoverif.vaciar_memo()


VERIFICACIONES = (
    ('version y categoria GAMP', verificar_version_y_gamp),
    ('citas normativas', verificar_citas),
    ('citas de ANMAT contra el catálogo', verificar_citas_anmat),
    ('restos de plantilla', verificar_restos_plantilla),
    ('titulo del TC', verificar_titulos_tc),
    ('formato de ID de hallazgo', verificar_formato_id_hallazgo),
    ('resultados de TC', verificar_resultados),
    ('cobertura', verificar_cobertura),
    ('MTR contra vinculos', verificar_mtr),
    ('orden de fechas', verificar_orden_fechas),
    ('campos segun el esquema', verificar_campos_segun_esquema),
    ('autoverificacion generica', verificar_autoverificacion),
)

NO_VERIFICADO = (
    'Parámetros técnicos (intentos de bloqueo, tiempos, base de datos, navegadores) iguales en todos los documentos.',
    'Que las secciones citadas ("HLRA §6.3") existan en el documento citado.',
    'Que la versión citada de otro documento ("PIQ v1.0") sea la vigente.',
    'Que la fecha de cada TC coincida con la de su evidencia.',
    'Que un TC en PASS no tenga pasos que digan lo contrario.',
    'Que las citas normativas con número de sección de GAMP 5 e ICH Q9 sean correctas (solo se avisa para cotejar).',
)


def penalizacion(hallazgos: list) -> int:
    return min(TOPE_PENALIZACION_NOTA,
               sum(PENALIZACION_NOTA.get(h.severidad, 0) for h in hallazgos if h.tipo not in SIN_PENALIZACION))


def verificar(documents: Any) -> dict:
    """Corre todas las verificaciones. Nunca lanza. Devuelve {hallazgos, notas, alcance, penalizacion}."""
    ctx = _Contexto()
    hallazgos: list = []
    try:
        paquete = armar_paquete(documents)
    except Exception as e:  # noqa: BLE001
        return {'hallazgos': [], 'notas': [f'No se pudo leer el paquete para la coherencia ({type(e).__name__}).'],
                'alcance': {'verificado': [], 'noVerificado': list(NO_VERIFICADO)}, 'penalizacion': 0}
    verificadas = []
    for nombre, fn in VERIFICACIONES:
        try:
            hallazgos.extend(fn(paquete, ctx))
            verificadas.append(nombre)
        except Exception as e:  # noqa: BLE001 - una verificacion rota no tira las demas
            ctx.notas.append(f'Se salteó la verificación "{nombre}": falló ({type(e).__name__}).')
    if ctx.recortado:
        ctx.notas.append('Algunos textos eran muy largos y se revisaron solo en parte.')
    return {'hallazgos': [h.model_dump() for h in hallazgos], 'notas': ctx.notas,
            'alcance': {'verificado': verificadas, 'noVerificado': list(NO_VERIFICADO)},
            'penalizacion': penalizacion(hallazgos)}
