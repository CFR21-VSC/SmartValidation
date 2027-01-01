"""Esquema de cada tipo de documento: donde vive cada lista de registros, cual es su identificador, que campos
lleva (obligatorios o no, de que tipo) y que nombres historicos de cada campo acepta el motor.

Es una tabla declarativa derivada de los generadores (SMART_Validation/claude-desktop-skills/<tipo>-generator.md) y
verificada contra los fixtures. Donde el generador y los fixtures no coinciden se anota en `DISCREPANCIAS` (no se
"arregla" ni uno ni otro). Los nombres historicos (`claves`) son los que hoy aceptan los modulos del motor: una
lectura nueva no puede rechazar un documento ya emitido.

El lector que usa esta tabla esta en `lector.py` (`leer(documento, tipo)`).
Este modulo es solo datos: no lee documentos y no lanza.

Tipos de campo (`tipo`):
  texto          cadena (o una celda `{"text": ...}`); un numero se acepta como texto
  entero         numero entero (o cadena con un entero, como lee `riesgo.py`)
  numero         numero (o cadena numerica); `null` vale como "no aplica"
  ids            lista de ids; se acepta tambien un texto con los ids (forma historica)
  lista-texto    lista de cadenas
  lista-objetos  lista de objetos
  booleano       verdadero o falso
  objeto         objeto
"""
from dataclasses import dataclass
from typing import Optional, Tuple, Union

from . import identificadores as ident

URS_ENCABEZADOS = ('deber', 'descrip', 'requisito', 'requerimiento')


@dataclass(frozen=True)
class Campo:
    nombre: str                                  # nombre normalizado (el que usa la vista)
    tipo: str = 'texto'
    obligatorio: Union[bool, Tuple[str, ...]] = False   # True, o los tipos de seccion en que es obligatorio
    claves: Tuple[str, ...] = ()                 # claves de un registro-objeto, en orden de lectura (la primera
                                                 # presente gana); vacio = [nombre]. La canonica es `canonica`.
    canonica: str = ''                           # clave que declara el generador (vacio = la primera de `claves`)
    col: Optional[int] = None                    # posicion en un registro-fila (lista de celdas); None = no existe
    col_respaldo: Optional[int] = None           # si la fila no llega a `col`, se lee esta
    encabezados: Tuple[str, ...] = ()            # si la tabla trae `columnas`, la columna cuyo encabezado contenga
                                                 # alguno de estos textos (y no sea la 0) reemplaza a `col`
    escala: str = ''                             # '' = siempre; 'v1'/'v2' = solo si el documento declara esa escala
    formas: Tuple[str, ...] = ('objeto', 'fila')  # formas de registro en que existe el campo

    def claves_de_lectura(self) -> Tuple[str, ...]:
        return self.claves or (self.nombre,)

    def clave_canonica(self) -> str:
        return self.canonica or self.claves_de_lectura()[0]


@dataclass(frozen=True)
class Lista:
    nombre: str
    contenedor: str = 'filas'                    # clave de la seccion que trae los registros ('' = la seccion misma)
    secciones: Optional[Tuple[str, ...]] = None  # tipos de seccion donde se lee (None = todas)
    formas: Tuple[str, ...] = ('objeto',)        # 'objeto' (dict), 'fila' (lista de celdas)
    id: str = 'id'                               # nombre (normalizado) del campo identificador
    familias: Tuple[str, ...] = ()               # familias de ids que son registros de esta lista
    propias: Tuple[str, ...] = ()                # secciones donde TODA fila es un registro (se verifican todas,
                                                 # tenga o no un id legible); en el resto solo las filas con id
    campos: Tuple[Campo, ...] = ()
    descripcion: str = ''

    def campo(self, nombre: str) -> Optional[Campo]:
        return next((c for c in self.campos if c.nombre == nombre), None)


@dataclass(frozen=True)
class Esquema:
    tipo: str
    generador: str
    listas: Tuple[Lista, ...] = ()
    nota: str = ''

    def lista(self, nombre: str) -> Optional[Lista]:
        return next((x for x in self.listas if x.nombre == nombre), None)


F_URS, F_TC = ident.FAMILIAS_URS, ident.FAMILIAS_TC
_OBJ, _FILA = 'objeto', 'fila'
_AMBAS = (_OBJ, _FILA)
_SEC_TC = ('matriz-tc', 'tabla-test-case')


# ── Casos de prueba ───────────────────────────────────────────────────────────

def _tcs(fase: str, informe: bool = False, nivel_canonico: str = 'nivel', extra: Tuple[Campo, ...] = ()) -> Lista:
    """Lista de casos de prueba de un protocolo o informe. `fase` = IQ / OQ / PQ."""
    solo_detalle = ('tabla-test-case',)
    base = [
        Campo('tcId', obligatorio=True),
        Campo('titulo', obligatorio=_SEC_TC),
        Campo('grupo', obligatorio=_SEC_TC),
        Campo('ursVinculados', 'ids', obligatorio=_SEC_TC, claves=('ursVinculados', 'ursId')),
        Campo('raVinculado', obligatorio=_SEC_TC, claves=('raVinculado', 'raId')),
        Campo('raScore', 'numero'),
        # el motor lee profundidad, nivel y nivelPrueba (en ese orden); cada generador declara una
        Campo('nivel', obligatorio=_SEC_TC, claves=('profundidad', 'nivel', 'nivelPrueba'), canonica=nivel_canonico),
        Campo('objetivo', obligatorio=solo_detalle),
    ]
    if fase == 'IQ':
        base.append(Campo('componente', obligatorio=_SEC_TC))
        base.append(Campo('componenteDesc', obligatorio=False))
    else:
        base.append(Campo('tipoTC', obligatorio=_SEC_TC))
    if informe:
        base.append(Campo('estado', obligatorio=_SEC_TC))
        base.append(Campo('ejecutor'))
        base.append(Campo('fechaEjecucion'))
        if fase == 'IQ':
            base.append(Campo('criterioObservado', obligatorio=solo_detalle,
                              claves=('criterioObservado', 'resultadoObservado')))
        else:
            base.append(Campo('criterioObservado', obligatorio=solo_detalle))
    elif fase == 'IQ':
        base.append(Campo('precondiciones', 'lista-texto'))
        base.append(Campo('criterios', 'lista-texto', obligatorio=solo_detalle))
        base.append(Campo('evidenciaEsperada', obligatorio=solo_detalle))
    else:
        base.append(Campo('precondiciones', 'lista-texto'))
        base.append(Campo('procedimiento', 'lista-objetos', obligatorio=solo_detalle))
        base.append(Campo('criterioAceptacion', obligatorio=solo_detalle))
    return Lista('tcs', contenedor='tcs', formas=(_OBJ,), id='tcId', familias=F_TC, propias=_SEC_TC,
                 campos=tuple(base) + extra,
                 descripcion='casos de prueba (matriz-tc y tabla-test-case de protocolos e informes)')


_RELEASE_LISTAS = (
    Lista('documentos', contenedor='documentos', secciones=('release-trazabilidad-cierre',), id='codigo',
          propias=('release-trazabilidad-cierre',),
          campos=(Campo('codigo', obligatorio=True), Campo('tipo', obligatorio=True), Campo('version', obligatorio=True),
                  Campo('estado', obligatorio=True), Campo('observacion')),
          descripcion='documentos base del cierre (puede venir vacia: el renderer la completa)'),
    Lista('condicionantes', contenedor='condicionantes', secciones=('release-condicionantes',), id='descripcion',
          propias=('release-condicionantes',),
          campos=(Campo('descripcion', obligatorio=True), Campo('responsable', obligatorio=True),
                  Campo('plazo', obligatorio=True), Campo('estado', obligatorio=True)),
          descripcion='condicionantes de la aprobacion (vacia si la aprobacion es plena)'),
)

# ── Tabla de esquemas ─────────────────────────────────────────────────────────

_URS = Esquema('URS', 'urs-generator.md', (
    Lista('requisitos', secciones=None, formas=_AMBAS, id='id', familias=F_URS,
          campos=(
              Campo('id', obligatorio=True, claves=('id', 'ursId'), col=0),
              Campo('fuente', obligatorio=True, col=1, formas=(_FILA,)),
              Campo('descripcion', obligatorio=True, col=2, col_respaldo=1, encabezados=URS_ENCABEZADOS, formas=(_FILA,)),
              Campo('tipo', obligatorio=True, col=3, formas=(_FILA,)),
              Campo('criticidad', obligatorio=True, col=4, formas=(_FILA,)),
          ),
          descripcion='filas de la tabla "URS-ID | Fuente | El sistema DEBERA... | Tipo | Criticidad" (listas de celdas)'),
))

_FRS = Esquema('FRS', 'frs-generator.md', (
    Lista('requisitos', secciones=None, formas=_AMBAS, id='id', familias=('FRS', 'FRS-IF'),
          campos=(
              Campo('id', obligatorio=True, claves=('id', 'frsId'), col=0),
              Campo('urs', obligatorio=True, col=1, formas=(_FILA,)),
              Campo('descripcion', obligatorio=True, col=2, formas=(_FILA,)),
              Campo('tipo', col=3, formas=(_FILA,)),
              Campo('criticidad', obligatorio=True, col=4, formas=(_FILA,)),
          ),
          descripcion='filas "FRS-ID | URS Origen | El sistema implementara... | Tipo | Criticidad" y las de interfaces FRS-IF'),
))

_RA = Esquema('RA', 'ra-generator.md', (
    Lista('riesgos', secciones=None, formas=_AMBAS, id='id', familias=('RA',), propias=('tabla-fmea',),
          campos=(
              Campo('id', obligatorio=True, col=0),
              Campo('urs', 'ids', obligatorio=True, claves=('urs', 'ursVinculados'), col=1),
              Campo('peligro', obligatorio=True),
              Campo('S', 'entero', obligatorio=True),
              Campo('P', 'entero', obligatorio=True),
              Campo('D', 'entero', obligatorio=True),
              Campo('control', obligatorio=True),
              Campo('RR', 'entero', obligatorio=True),
              Campo('nivel', col=-1, formas=(_FILA,)),      # solo en la fila-lista heredada: la ultima celda es el nivel
              Campo('alcance', formas=(_OBJ,)),            # 'fuera-del-alcance' si el RA declara el riesgo excluido (alcance.py)
              Campo('Pres', 'entero', formas=(_OBJ,)),      # probabilidad residual (opcional): RR = S x Pres x Dres
              Campo('Dres', 'entero', formas=(_OBJ,)),      # deteccion residual (opcional)
              Campo('mitigacion', formas=(_OBJ,)),          # mitigacion adicional de la fila (opcional)
          ),
          descripcion='filas de la matriz FMEA (objetos); la forma de lista de celdas es la heredada'),
))

_HLRA = Esquema('HLRA', 'hlra-generator.md', (
    Lista('riesgos', secciones=None, formas=_AMBAS, id='id', familias=('RA',),
          campos=(Campo('id', col=0), Campo('urs', 'ids', claves=('urs', 'ursVinculados'), col=1)),
          descripcion='el pack de coherencia toma del HLRA cualquier fila cuyo id sea de un riesgo (no hay lista propia)'),
    Lista('factores', contenedor='factores', secciones=('formula-rai',), id='var', propias=('formula-rai',),
          campos=(Campo('var', obligatorio=True), Campo('factor', obligatorio=True), Campo('descripcion', obligatorio=True),
                  Campo('escala', obligatorio=True), Campo('valor', 'entero', obligatorio=True)),
          descripcion='factores S, P, D del analisis de criticidad (IRO)'),
    Lista('brechas', contenedor='', secciones=('tarjeta-gap',), id='id', propias=('tarjeta-gap',),
          campos=(Campo('id', obligatorio=True), Campo('titulo', obligatorio=True), Campo('severidad', obligatorio=True),
                  Campo('severidadLabel'), Campo('norma', obligatorio=True), Campo('descripcion', obligatorio=True),
                  Campo('control', obligatorio=True), Campo('impacto')),
          descripcion='GAPs: cada tarjeta es una seccion'),
))

_IRA = Esquema('IRA', 'ira-generator.md', (
    Lista('componentes', secciones=None, formas=_AMBAS, id='id', familias=('COMP',) + ident.FAMILIAS_COMP,
          propias=('tabla-componentes-ira',),
          campos=(
              Campo('id', obligatorio=True, col=0),
              Campo('tipo', obligatorio=True),
              Campo('componente', obligatorio=True),
              Campo('descripcion', obligatorio=True),
              Campo('S', 'entero', obligatorio=True, escala='v2'),
              Campo('P', 'entero', obligatorio=True),
              Campo('D', 'entero', obligatorio=True, escala='v2'),
              Campo('G', 'entero', obligatorio=True, escala='v1'),
              Campo('I', 'entero', obligatorio=True, escala='v1'),
              Campo('Pres', 'entero'),                     # probabilidad y detectabilidad residuales
              Campo('Dres', 'entero'),
              Campo('tcIq'),
          ),
          descripcion='matriz de componentes; ids por categoria (COMP-SW-01, COMP-INF-01, COMP-SEC-01) o el heredado COMP-001'),
    Lista('alcance-piq', contenedor='filas', secciones=('tabla-alcance-piq',), id='compId', propias=('tabla-alcance-piq',),
          campos=(Campo('compId', obligatorio=True), Campo('componente', obligatorio=True), Campo('ira', 'entero', obligatorio=True),
                  Campo('verificacion', obligatorio=True), Campo('criterio', obligatorio=True), Campo('tcIq', obligatorio=True)),
          descripcion='componentes que se verifican en el IQ'),
))

_MTR = Esquema('MTR', 'mtr-generator.md', (
    Lista('filas', secciones=None, formas=_AMBAS, id='ursId', familias=F_URS, propias=('tabla-trazabilidad',),
          campos=(
              Campo('ursId', obligatorio=True, col=0),
              Campo('descripcion', obligatorio=('tabla-trazabilidad',)),
              Campo('criticidad', obligatorio=('tabla-trazabilidad',)),
              Campo('modulo', obligatorio=('tabla-trazabilidad',)),
              Campo('raId', obligatorio=('tabla-trazabilidad',)),
              Campo('tcIq', obligatorio=('tabla-trazabilidad',), claves=('tcIq', 'tcIQ'), col=2),
              Campo('tcOq', obligatorio=('tabla-trazabilidad',), claves=('tcOq', 'tcOQ'), col=3),
              Campo('tcPq', claves=('tcPq', 'tcPQ'), col=4),
              Campo('alcance', formas=(_OBJ,)),            # 'fuera-del-alcance' si la fila declara al requisito excluido (alcance.py)
              Campo('estado', formas=(_OBJ,)),
              Campo('fechaEjecucion', formas=(_OBJ,)),
          ),
          descripcion='una fila por requisito de la matriz de trazabilidad; "—" significa "no aplica"'),
))

_EVRA = Esquema('EVRA', 'evra-generator.md', (
    Lista('riesgos', contenedor='riesgos', secciones=('tabla-riesgos',), id='id', propias=('tabla-riesgos',),
          campos=(
              Campo('id', obligatorio=True),
              Campo('categoria', obligatorio=True),
              Campo('descripcion', obligatorio=True),
              Campo('causa', obligatorio=True),
              Campo('efectoGxP', obligatorio=True),
              Campo('severidad', 'entero', obligatorio=True, escala='v2'),
              Campo('probabilidad', 'entero', obligatorio=True, escala='v2'),
              Campo('severidad', 'texto', obligatorio=True, escala='v1'),       # v1: Baja / Media / Alta
              Campo('probabilidad', 'texto', obligatorio=True, escala='v1'),
              Campo('detectabilidad', 'entero', obligatorio=True, escala='v2'),
              Campo('riesgoInherente', obligatorio=True),
              Campo('control', obligatorio=True),
              Campo('probabilidadResidual', 'entero', obligatorio=True, escala='v2'),
              Campo('detectabilidadResidual', 'entero', obligatorio=True, escala='v2'),
              Campo('riesgoResidual', obligatorio=True),
          ),
          descripcion='riesgos de la planilla (escala v1: probabilidad x severidad en texto; v2: S x P x D numericos)'),
))

_EVPROT = Esquema('EVPROT', 'evprot-generator.md', (
    Lista('casos', contenedor='testCases', secciones=('tabla-test-cases',), id='id', propias=('tabla-test-cases',),
          campos=(Campo('id', obligatorio=True), Campo('descripcion', obligatorio=True), Campo('procedimiento', obligatorio=True),
                  Campo('entradas', obligatorio=True), Campo('resultadoEsperado', obligatorio=True),
                  Campo('resultadoReal'), Campo('resultado'), Campo('observaciones')),
          descripcion='casos de prueba de la planilla (ids TC-001, no TC-OQ-001); resultadoReal/resultado van vacios'),
))

_EVIR = Esquema('EVIR', 'evir-generator.md', (
    Lista('casos', contenedor='testCases', secciones=('tabla-resumen-pruebas',), id='id', propias=('tabla-resumen-pruebas',),
          campos=(Campo('id', obligatorio=True), Campo('descripcion', obligatorio=True),
                  Campo('resultadoEsperado', obligatorio=True), Campo('resultadoReal', obligatorio=True),
                  Campo('resultado', obligatorio=True), Campo('observaciones')),
          descripcion='resultados de ejecucion de la planilla'),
))

_RRM = Esquema('RRM', 'rrm-generator.md', (
    Lista('normas', secciones=('tabla-norma',), id='punto', propias=('tabla-norma',),
          campos=(Campo('punto', obligatorio=True), Campo('requisito', obligatorio=True), Campo('aplica', obligatorio=True),
                  Campo('estado', obligatorio=True), Campo('urs'), Campo('raRef'), Campo('tcOq'),
                  Campo('observaciones', obligatorio=True)),
          descripcion='puntos normativos; el generador pide al menos urs o raRef (no se verifica aca)'),
    Lista('brechas', contenedor='', secciones=('tarjeta-gap-rrm',), id='id', propias=('tarjeta-gap-rrm',),
          campos=(Campo('id', obligatorio=True), Campo('severidad', obligatorio=True), Campo('titulo', obligatorio=True),
                  Campo('norma', obligatorio=True), Campo('requisito', obligatorio=True), Campo('impacto', obligatorio=True),
                  Campo('descripcion', obligatorio=True)),
          descripcion='GAPs: cada tarjeta es una seccion'),
))

_NCR = Esquema('NCR', 'ncr-generator.md', (
    Lista('hallazgos', contenedor='hallazgos', secciones=('ncr-registro-hallazgos',), id='id', propias=('ncr-registro-hallazgos',),
          campos=(Campo('id', obligatorio=True), Campo('tipo', obligatorio=True), Campo('criticidad', obligatorio=True),
                  Campo('tcRef', obligatorio=True), Campo('docOrigen', obligatorio=True),
                  Campo('descripcion', obligatorio=True), Campo('fechaApertura', obligatorio=True),
                  Campo('limitacionAceptada', 'booleano'), Campo('justificacionLimitacion'), Campo('controlCompensatorio'))),
    Lista('analisis', contenedor='analisis', secciones=('ncr-analisis-causa',), id='ncId', propias=('ncr-analisis-causa',),
          campos=(Campo('ncId', obligatorio=True), Campo('tipoAnalisis', obligatorio=True),
                  Campo('porques', 'lista-texto', obligatorio=True), Campo('causaRaizIdentificada', obligatorio=True),
                  Campo('factorSistemico', 'booleano'), Campo('recurrente', 'booleano'), Campo('ncRecurrenteRef'), Campo('impactoScope'))),
    Lista('capas', contenedor='capas', secciones=('ncr-plan-capa',), id='ncId', propias=('ncr-plan-capa',),
          campos=(Campo('ncId', obligatorio=True), Campo('accionCorrectiva', obligatorio=True),
                  Campo('accionPreventiva', obligatorio=True), Campo('responsable', obligatorio=True),
                  Campo('fechaCompromiso', obligatorio=True), Campo('fechaCierre'), Campo('evidenciaCierre'),
                  Campo('verificadoPor'), Campo('estadoCapa', obligatorio=True))),
))

_VSR = Esquema('VSR', 'vsr-generator.md', (
    Lista('documentos', contenedor='documentos', secciones=('vsr-inventario-paquete',), id='codigo',
          propias=('vsr-inventario-paquete',),
          campos=(Campo('codigo', obligatorio=True), Campo('tipo', obligatorio=True), Campo('version', obligatorio=True),
                  Campo('estado', obligatorio=True), Campo('observacion'))),
    Lista('hallazgos', contenedor='hallazgos', secciones=('vsr-hallazgos-resumen',), id='id',
          propias=('vsr-hallazgos-resumen',),
          campos=(Campo('id', obligatorio=True), Campo('criticidad', obligatorio=True), Campo('severidad', obligatorio=True),
                  Campo('tcRef', obligatorio=True), Campo('descripcion', obligatorio=True), Campo('accion', obligatorio=True),
                  Campo('estado', obligatorio=True))),
))

ESQUEMAS = {e.tipo: e for e in (
    _URS, _FRS, _RA, _HLRA, _IRA, _MTR, _EVRA, _EVPROT, _EVIR, _RRM, _NCR, _VSR,
    Esquema('VP', 'vp-generator.md', (), 'Sin listas de registros: tablas de contenido que el motor no lee.'),
    Esquema('DS', 'ds-generator.md', (), 'Sin listas de registros: tablas de contenido que el motor no lee.'),
    Esquema('PIQ', 'piq-generator.md', (_tcs('IQ', nivel_canonico='profundidad'),)),
    Esquema('POQ', 'poq-generator.md', (_tcs('OQ'),)),
    Esquema('PPQ', 'ppq-generator.md', (_tcs('PQ'),)),
    Esquema('IIQ', 'iiq-generator.md', (_tcs('IQ', informe=True, nivel_canonico='profundidad'),)),
    Esquema('IOQ', 'ioq-generator.md', (_tcs('OQ', informe=True),)),
    Esquema('IPQ', 'ipq-generator.md', (_tcs('PQ', informe=True),)),
    Esquema('RIQ', 'riq-generator.md', _RELEASE_LISTAS),
    Esquema('ROQ', 'roq-generator.md', _RELEASE_LISTAS),
    Esquema('RPQ', 'rpq-generator.md', _RELEASE_LISTAS),
)}

# Lo que se observo al derivar la tabla: el generador y los fixtures no coinciden (no se arreglo ninguno de los dos).
DISCREPANCIAS = (
    ('IIQ', 'el generador pide `criterioObservado` en cada TC; el fixture IIQ usa `resultadoObservado` (nombre legado). '
            'El esquema acepta los dos.'),
    ('PIQ', 'el ejemplo del generador trae `nivel` y `profundidad` a la vez; el motor lee `profundidad` primero, luego '
            '`nivel` y luego `nivelPrueba`.'),
    ('EVPROT/EVIR', 'los casos de prueba se llaman `testCases`, con id `TC-001` (sin fase) y viven en secciones '
                    '`tabla-test-cases` / `tabla-resumen-pruebas`: no son los `tcs` de los protocolos.'),
)


def esquema_de(tipo) -> Optional[Esquema]:
    """Esquema de un tipo de documento (en mayuscula o minuscula, con o sin sufijo `-2`), o None si no tiene."""
    from .documentos import tipo_de_clave
    return ESQUEMAS.get(tipo_de_clave(tipo).upper().replace('_', '-')) if tipo is not None else None
