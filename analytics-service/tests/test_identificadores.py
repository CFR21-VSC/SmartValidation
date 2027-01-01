"""Lector unico de identificadores (app/identificadores.py): formato canonico, normalizacion, extraccion,
clasificacion, mal formados y entradas hostiles. Datos ficticios."""
import time

import pytest

from app import identificadores as ident

TOPE_S = 2.0

CANONICOS = ['URS-001', 'URS-NF-001', 'RA-007', 'TC-IQ-001', 'TC-OQ-019', 'TC-PQ-001', 'FRS-023', 'FRS-IF-004', 'COMP-001',
             'COMP-SW-01', 'COMP-INF-02', 'COMP-SEC-100']
FAMILIA_DE = dict(zip(CANONICOS, ['URS', 'URS-NF', 'RA', 'TC-IQ', 'TC-OQ', 'TC-PQ', 'FRS', 'FRS-IF', 'COMP',
                                  'COMP-SW', 'COMP-INF', 'COMP-SEC']))


# ── Formato canonico ─────────────────────────────────────────────────────────

@pytest.mark.parametrize('texto', CANONICOS)
def test_los_formatos_canonicos(texto):
    i = ident.identificar(texto)
    assert i is not None and i.exacto and i.canonico == texto and i.familia == FAMILIA_DE[texto]
    assert ident.PATRONES_CANONICOS[i.familia].match(texto)


def test_cuatro_digitos_es_canonico_si_no_tiene_ceros_de_mas():
    assert ident.identificar('URS-1000').exacto
    assert not ident.identificar('URS-0001').exacto
    assert ident.identificar('URS-0001').canonico == 'URS-001'


@pytest.mark.parametrize('crudo, canon', [
    ('urs-001', 'URS-001'),
    ('Urs-001', 'URS-001'),
    ('URS-1', 'URS-001'),
    ('URS-01', 'URS-001'),
    ('URS 003', 'URS-003'),
    ('URS_003', 'URS-003'),
    ('URS003', 'URS-003'),
    ('  URS-003  ', 'URS-003'),
    ('URS–003', 'URS-003'),            # guion medio
    ('URS—003', 'URS-003'),            # guion largo
    ('URS‑003', 'URS-003'),            # guion que no separa
    ('URS−003', 'URS-003'),            # signo menos
    ('URS 003', 'URS-003'),            # espacio duro
    ('URS-​003', 'URS-003'),           # espacio de ancho cero
    ('urs - nf - 7', 'URS-NF-007'),
    ('URS-NF 7', 'URS-NF-007'),
    ('tc-oq-19', 'TC-OQ-019'),
    ('TC OQ 19', 'TC-OQ-019'),
    ('tc_iq_1', 'TC-IQ-001'),
    ('frs if 4', 'FRS-IF-004'),
    ('comp-1', 'COMP-001'),
    ('ra-7', 'RA-007'),
])
def test_normalizacion(crudo, canon):
    i = ident.identificar(crudo)
    assert i is not None and i.canonico == canon and not i.exacto
    assert ident.normalizar(crudo) == canon


@pytest.mark.parametrize('texto', ['', None, 42, 'hola', 'URS', 'URS-', 'URS-001b', 'URS-001 a URS-005', 'XRS-001',
                                   'URS-1234567890', 'COMP-XX-01', 'NC-001', 'TC-XX-001', 'TC-001', 'URS--NF-001-x'])
def test_lo_que_no_es_un_id_legible(texto):
    assert ident.identificar(texto) is None
    assert ident.normalizar(texto) is None


def test_celda_con_texto_dict():
    assert ident.identificar({'text': ' urs-4 '}).canonico == 'URS-004'
    assert ident.normalizar({'text': 'RA-002'}) == 'RA-002'
    assert ident.normalizar({'otro': 'RA-002'}) is None


def test_parece_id_detecta_lo_ilegible():
    assert ident.parece_id('URS-001 a URS-005') == 'URS'
    assert ident.parece_id('urs-001b') == 'URS'
    assert ident.parece_id('TC OQ 3 lo que sea') == 'TC-OQ'
    assert ident.parece_id('Descripcion del requisito') is None
    assert ident.parece_id('URS') is None
    assert ident.parece_id(None) is None


def test_prefijo_de():
    assert ident.prefijo_de('COMP-SW-01') == 'COMP-SW'
    assert ident.prefijo_de('comp-001') == 'COMP'
    assert ident.prefijo_de('COMPONENTE') is None
    assert ident.prefijo_de('URS-NF-9') == 'URS-NF'


def test_clasificar_por_tipo():
    r = ident.clasificar(['URS-001', 'ra-2', 'TC-OQ-003', 'texto', 'URS-NF-001', 'URS-001b', None])
    assert r['URS'] == ['URS-001']
    assert r['RA'] == ['RA-002']
    assert r['TC-OQ'] == ['TC-OQ-003']
    assert r['URS-NF'] == ['URS-NF-001']
    assert r['ilegibles'] == ['URS-001b']


# ── Extraccion de un texto ───────────────────────────────────────────────────

def test_extraer_varios_ids_de_un_texto():
    t = 'Ver URS-001, URS-NF-002 | RA-003; TC-OQ-004 y TC-IQ-005 / TC-PQ-006. FRS-007 FRS-IF-008 COMP-009'
    assert [i.canonico for i in ident.extraer(t)] == [
        'URS-001', 'URS-NF-002', 'RA-003', 'TC-OQ-004', 'TC-IQ-005', 'TC-PQ-006', 'FRS-007', 'FRS-IF-008', 'COMP-009']
    assert all(i.exacto for i in ident.extraer(t))


def test_extraer_filtra_por_familia():
    t = 'URS-001 URS-NF-002 RA-003'
    assert [i.canonico for i in ident.extraer(t, familias=('URS', 'URS-NF'))] == ['URS-001', 'URS-NF-002']
    assert [i.canonico for i in ident.extraer(t, familias=('RA',))] == ['RA-003']


def test_extraer_no_toma_ids_pegados_a_otras_letras():
    assert ident.extraer('PRA-001 ARA-002 XURS-003') == []
    assert ident.extraer('para 5 y era 7 y ra 3') == []          # prefijo en minuscula sin guion: no es un id
    assert [i.canonico for i in ident.extraer('RA 3')] == ['RA-003']   # en mayuscula si


def test_extraer_marca_lo_no_canonico_y_lo_ilegible():
    r = ident.extraer('urs-002 y URS 3 y URS-001b y TC-OQ-0000000000001')
    assert [(i.canonico, i.exacto) for i in r] == [('URS-002', False), ('URS-003', False), (None, False), (None, False)]
    assert [i.crudo for i in ident.mal_formados('urs-002 y URS-004 y URS-001b')] == ['urs-002', 'URS-001b']


def test_leer_referencias_de_texto_lista_y_celda():
    assert ident.leer_referencias('URS-001, urs-2 | URS-001', familias=('URS', 'URS-NF')) == ['URS-001', 'URS-002']
    assert ident.leer_referencias(['URS-003', 'N/A', {'text': 'URS-NF-004'}], familias=('URS', 'URS-NF')) == ['URS-003', 'URS-NF-004']
    assert ident.leer_referencias(None) == []
    assert ident.leer_referencias(12) == []
    assert ident.leer_referencias('RA-001', familias=('URS',)) == []


def test_extraer_rangos():
    t = 'TC-OQ-014 a 016; TC-IQ-002 | TC-IQ-004 al TC-IQ-005'
    assert [i.canonico for i in ident.extraer(t, rangos=True)] == [
        'TC-OQ-014', 'TC-OQ-015', 'TC-OQ-016', 'TC-IQ-002', 'TC-IQ-004', 'TC-IQ-005']
    # un rango disparatado o invertido no se expande
    assert [i.canonico for i in ident.extraer('TC-OQ-014 a 900', rangos=True)] == ['TC-OQ-014']
    assert [i.canonico for i in ident.extraer('TC-OQ-014 a 010', rangos=True)] == ['TC-OQ-014']
    # sin pedir rangos, no se expanden
    assert [i.canonico for i in ident.extraer('TC-OQ-014 a 016')] == ['TC-OQ-014']


def test_extraer_pone_tope_a_la_cantidad():
    t = ' '.join(f'URS-{n:03d}' for n in range(1, 5000))
    assert len(ident.extraer(t)) == ident.MAX_IDS_POR_TEXTO


# ── Hostiles: ninguno cuelga ni lanza ────────────────────────────────────────

GRANDE = 2_000_000


def _medir(fn):
    t0 = time.perf_counter()
    r = fn()
    return r, time.perf_counter() - t0


@pytest.mark.parametrize('texto', [
    'URS' + '-' * GRANDE,
    'URS' + '-' * GRANDE + '001',
    'URS-' + '0' * GRANDE,
    'URS-' + '1' * GRANDE + 'b',
    'URS ' * (GRANDE // 4),
    'URS-NF ' * (GRANDE // 7),
    'TC-' * (GRANDE // 3),
    'TC-OQ-' * (GRANDE // 6),
    'RA ' + ' ' * GRANDE + '1',
    ('URS-001, ' * (GRANDE // 9)),
    '—' * GRANDE,
    '​' * GRANDE,
    'URS​' * (GRANDE // 4),
    '\ud800' * 1000 + 'URS-001',          # sustituto suelto (unicode invalido)
    'ＵＲＳ-００１' * 1000,   # caracteres de ancho completo
    'TC-OQ-014 a ' * (GRANDE // 12),
    '\x00' * 100000 + 'URS-001',
], ids=['guiones', 'guiones-001', 'ceros', 'unos-b', 'URS-espacio', 'URS-NF-espacio', 'TC-guion', 'TC-OQ-guion',
        'RA-espacios', 'lista', 'guion-largo', 'ancho-cero', 'URS-ancho-cero', 'sustituto', 'ancho-completo',
        'rangos', 'nulos'])
def test_textos_hostiles_terminan_rapido_y_sin_lanzar(texto):
    for fn in (lambda: ident.extraer(texto), lambda: ident.extraer(texto, rangos=True),
               lambda: ident.mal_formados(texto), lambda: ident.leer_referencias(texto),
               lambda: ident.identificar(texto), lambda: ident.parece_id(texto), lambda: ident.normalizar(texto),
               lambda: ident.prefijo_de(texto), lambda: ident.clasificar([texto])):
        _, dt = _medir(fn)
        assert dt < TOPE_S, f'tardo {dt:.2f} s'


def test_ancho_completo_se_lee_como_normal():
    assert ident.normalizar('ＵＲＳ-００１') == 'URS-001'
    assert not ident.identificar('ＵＲＳ-００１').exacto


def test_entradas_que_no_son_texto_no_lanzan():
    for v in (None, 1, 2.5, True, [], {}, object(), b'URS-001', ('URS-001',), float('nan')):
        ident.identificar(v)
        ident.parece_id(v)
        ident.normalizar(v)
        ident.extraer(v)
        ident.leer_referencias(v)
        ident.clasificar([v])
