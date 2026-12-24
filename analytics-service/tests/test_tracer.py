"""Caracterizacion de app/tracer.py (matriz URS-RA-TC, huecos, estado).

Las pruebas con xfail(strict=True) documentan un comportamiento equivocado conocido: cuando
el arreglo correspondiente entra, pasan a XPASS y la prueba falla hasta que se quita la marca.
"""
import pytest

from app import tracer
from helpers import urs_doc, ra_doc, proto_doc, tc, mtr_doc


def _basico(urs_ids, tcs, riesgos=(), mtr=None):
    docs = {'urs': urs_doc(urs_ids), 'poq': proto_doc(tcs)}
    if riesgos:
        docs['ra'] = ra_doc(riesgos)
    if mtr is not None:
        docs['mtr'] = mtr
    return docs


# ── Fixtures drp-sis-001 (documentos de ejemplo) ─────────────────────────────

def test_fixtures_cobertura_y_riesgos(docs_min):
    r = tracer.analyze(docs_min, None)
    s = r['stats']
    assert (s.ursTotal, s.ursWithTC, s.ursCoverage) == (55, 55, 100.0)
    assert (s.risksTotal, s.risksMitigated) == (24, 24)
    assert s.tcByPhase == {'IQ': 15, 'OQ': 47, 'PQ': 8}
    assert s.orphanedURS == []
    assert r['gaps'] == []
    assert len(r['matrix']) == 55


def test_fixtures_v1_sin_falsas_alarmas_de_profundidad(docs_min):
    # El RA de ejemplo es v1 (1-6 BAJO, 7-14 MEDIO, 15-27 ALTO): ya no hay "profundidad insuficiente".
    r = tracer.analyze(docs_min, None)
    assert [c for c in r['coherence'] if 'profundidad' in c.issue] == []
    assert r['blocking'] == []


def test_fixtures_raScore_de_los_tc_no_coincide_con_el_ra(docs_min):
    # Inconsistencia real del ejemplo: TC-OQ-001 declara raScore 27 y RA-001 vale 3x2x2 = 12.
    r = tracer.analyze(docs_min, None)
    avisos = {c.tcId: c for c in r['coherence'] if 'raScore' in c.issue}
    assert 'TC-OQ-001' in avisos and avisos['TC-OQ-001'].severity == 'MENOR'
    assert 'raScore 27' in avisos['TC-OQ-001'].issue and 'S×P×D = 12' in avisos['TC-OQ-001'].issue


def test_fixtures_matriz_primera_fila(docs_min):
    row = tracer.analyze(docs_min, None)['matrix'][0]
    assert row.ursId == 'URS-001'
    assert row.tcIQ == ['TC-IQ-014'] and row.tcOQ == ['TC-OQ-001'] and row.tcPQ == []
    assert row.covered and row.covIQ and row.covOQ and not row.covPQ


# ── A1: estado del analisis ──────────────────────────────────────────────────

def test_estado_urs_funcional_sin_tc_es_gaps_found():
    r = tracer.analyze(_basico(['URS-001', 'URS-002'], [tc('TC-OQ-001', ['URS-001'])]), None)
    assert r['stats'].orphanedURS == ['URS-002']
    assert r['status'] == 'GAPS_FOUND'


def test_estado_riesgo_critico_sin_mitigar_es_gaps_found():
    docs = _basico(['URS-001'], [tc('TC-OQ-001', ['URS-001'])], riesgos=[('RA-001', 'URS-001', 3, 3, 2)])
    r = tracer.analyze(docs, None)
    assert r['stats'].unmitigatedRisks == ['RA-001']
    assert r['status'] == 'GAPS_FOUND'


def test_estado_todo_cubierto_es_ok():
    docs = _basico(['URS-001', 'URS-002'],
                   [tc('TC-OQ-001', ['URS-001', 'URS-002'], 'RA-001')],
                   riesgos=[('RA-001', 'URS-001, URS-002', 1, 1, 1)])
    r = tracer.analyze(docs, None)
    assert r['gaps'] == [] and r['coherence'] == []
    assert r['status'] == 'OK'


def test_estado_solo_urs_no_funcional_sin_tc_es_warnings():
    r = tracer.analyze(_basico(['URS-001', 'URS-NF-001'], [tc('TC-OQ-001', ['URS-001'])]), None)
    assert r['stats'].orphanedURS == ['URS-NF-001']
    assert r['status'] == 'WARNINGS'


def test_estado_riesgo_bajo_sin_mitigar_es_warnings():
    docs = _basico(['URS-001'], [tc('TC-OQ-001', ['URS-001'])], riesgos=[('RA-001', 'URS-001', 1, 1, 1)])
    r = tracer.analyze(docs, None)
    assert r['stats'].unmitigatedRisks == ['RA-001']
    assert r['status'] == 'WARNINGS'


# ── A2: contrato de mayusculas/minusculas y "sin datos" ──────────────────────

def test_claves_en_mayuscula_dan_el_mismo_resultado(docs_min, docs_may):
    a = tracer.analyze(docs_min, None)
    b = tracer.analyze(docs_may, None)
    assert b['stats'] == a['stats']
    assert b['status'] == a['status'] and b['score'] == a['score']


def test_sin_ningun_documento_reconocido_dice_sin_datos():
    r = tracer.analyze({'xyz': {'secciones': []}}, None)
    assert r['status'] == 'NO_DATA'
    assert r['stats'].ursCoverage != 100.0
    assert 'sin datos' in r['summary'].lower() or 'no se' in r['summary'].lower()


def test_documentos_vacios_dicen_sin_datos():
    r = tracer.analyze({}, None)
    assert r['status'] == 'NO_DATA'
    assert r['stats'].ursTotal == 0 and r['stats'].ursCoverage != 100.0


def test_urs_presente_pero_sin_requisitos_reconocibles_dice_sin_datos():
    r = tracer.analyze({'urs': {'secciones': [{'filas': [['texto', 'otro']]}]}}, None)
    assert r['status'] == 'NO_DATA'


# ── D (M3): descripcion de la matriz ─────────────────────────────────────────

def test_matriz_trae_el_texto_del_requisito():
    docs = {'urs': urs_doc(['URS-001'], {'URS-001': 'El sistema deberá registrar cada acceso'})}
    row = tracer.analyze(docs, None)['matrix'][0]
    assert row.description == 'El sistema deberá registrar cada acceso'


def test_matriz_descripcion_con_fixtures_no_es_la_referencia(docs_min):
    row = tracer.analyze(docs_min, None)['matrix'][0]
    assert 'SOP' not in row.description and 'MAN §' not in row.description
    assert len(row.description) > 20


def test_matriz_descripcion_sin_encabezados_usa_la_tercera_columna():
    doc = {'secciones': [{'filas': [['URS-001', 'REF-1', 'Texto del requisito', 'M', 'ALTA']]}]}
    assert tracer._extract_urs_rows(doc)[0]['description'] == 'Texto del requisito'


# ── Comportamientos equivocados conocidos, fuera de esta etapa ───────────────

@pytest.mark.xfail(strict=True, reason='M2: la MTR se acepta sin comprobar que el TC citado exista en un protocolo')
def test_mtr_con_tc_inexistente_no_cuenta_como_cubierto():
    docs = {'urs': urs_doc(['URS-001']), 'mtr': mtr_doc([('URS-001', '—', 'TC-OQ-999', '—')])}
    assert tracer.analyze(docs, None)['stats'].ursWithTC == 0


@pytest.mark.xfail(strict=True, reason='M1: raVinculado con varios RA en un solo campo se compara completo')
def test_ra_multiple_en_un_tc_mitiga_a_ambos():
    docs = _basico(['URS-001'], [tc('TC-OQ-001', ['URS-001'], 'RA-001, RA-002')],
                   riesgos=[('RA-001', 'URS-001', 1, 1, 1), ('RA-002', 'URS-001', 1, 1, 1)])
    assert tracer.analyze(docs, None)['stats'].unmitigatedRisks == []


def test_riesgo_con_texto_en_sps_no_tumba_el_analisis():
    # B1: antes tiraba ValueError. Ahora se informa como riesgo fuera de escala.
    docs = _basico(['URS-001'], [tc('TC-OQ-001', ['URS-001'])], riesgos=[('RA-001', 'URS-001', 'Alta', 2, 2)])
    r = tracer.analyze(docs, None)
    assert [b['tipo'] for b in r['blocking']] == ['riesgo_fuera_de_escala']
    assert 'RA-001' in r['blocking'][0]['valor'] and 'Alta' in r['blocking'][0]['valor']


# ── T1: requisito en alcance sin riesgo en el RA ─────────────────────────────

def _avisos_sin_riesgo(docs):
    r = tracer.analyze(docs, None)
    return [c for c in r['coherence'] if c.docType == 'RA' and 'sin riesgo' in c.issue]


def _ra_con_exclusiones(riesgos, exclusiones):
    doc = ra_doc(riesgos)
    doc['secciones'].append({'tipo': 'tabla', 'exclusionesRiesgo': True,
                             'columnas': ['URS', 'Motivo'], 'filas': [[u, m] for (u, m) in exclusiones]})
    return doc


def test_urs_sin_riesgo_avisa_mayor():
    docs = _basico(['URS-001', 'URS-002'], [], riesgos=[('RA-001', 'URS-001', 2, 2, 2)])
    avisos = _avisos_sin_riesgo(docs)
    assert len(avisos) == 1 and 'URS-002' in avisos[0].issue and avisos[0].severity == 'MAYOR'


def test_urs_nf_sin_riesgo_es_menor():
    docs = _basico(['URS-001', 'URS-NF-001'], [], riesgos=[('RA-001', 'URS-001', 2, 2, 2)])
    avisos = _avisos_sin_riesgo(docs)
    assert len(avisos) == 1 and 'URS-NF-001' in avisos[0].issue and avisos[0].severity == 'MENOR'


def test_exclusion_con_motivo_no_avisa():
    docs = _basico(['URS-001', 'URS-002'], [])
    docs['ra'] = _ra_con_exclusiones([('RA-001', 'URS-001', 2, 2, 2)], [('URS-002', 'Sin impacto en el producto.')])
    assert _avisos_sin_riesgo(docs) == []
    assert tracer.exclusiones_de_ra(docs['ra']) == {'URS-002'}


def _tabla_excl(columnas, filas):
    t = {'tipo': 'tabla', 'exclusionesRiesgo': True, 'filas': filas}
    if columnas is not None:
        t['columnas'] = columnas
    return {'secciones': [t]}


def test_exclusiones_con_numero_primero_leen_la_columna_urs():
    doc = _tabla_excl(['N.º', 'URS', 'Motivo'], [['1', 'URS-002', 'Sin impacto.'], [{'text': '2'}, {'text': 'URS-NF-001'}, {'text': 'Se evalua en el IRA'}]])
    assert tracer.exclusiones_de_ra(doc) == {'URS-002', 'URS-NF-001'}


def test_exclusiones_sin_encabezado_usan_la_celda_con_forma_de_id():
    doc = _tabla_excl(None, [['1', 'URS-002', 'Sin impacto.'], ['URS-003', 'Otro motivo']])
    assert tracer.exclusiones_de_ra(doc) == {'URS-002', 'URS-003'}


def test_exclusion_sin_motivo_no_cuenta():
    doc = _tabla_excl(['N.º', 'URS', 'Motivo'], [['1', 'URS-002', ''], ['2', 'URS-003', '   '], ['3', 'URS-004', 'Motivo escrito']])
    assert tracer.exclusiones_de_ra(doc) == {'URS-004'}
    assert tracer.exclusiones_de_ra(_tabla_excl(None, [['URS-002'], ['1', 'URS-003', ' ']])) == set()
    docs = _basico(['URS-001', 'URS-002'], [])
    docs['ra'] = _ra_con_exclusiones([('RA-001', 'URS-001', 2, 2, 2)], [('URS-002', '')])
    assert len(_avisos_sin_riesgo(docs)) == 1


def test_exclusion_con_el_numero_primero_en_el_documento_completo_no_avisa():
    docs = _basico(['URS-001', 'URS-002'], [])
    docs['ra'] = ra_doc([('RA-001', 'URS-001', 2, 2, 2)])
    docs['ra']['secciones'].append(_tabla_excl(['N.º', 'URS', 'Motivo'], [['1', 'URS-002', 'Sin impacto.']])['secciones'][0])
    assert _avisos_sin_riesgo(docs) == []


def test_exclusiones_de_ra_nunca_lanza():
    assert tracer.exclusiones_de_ra(None) == set()
    assert tracer.exclusiones_de_ra({'secciones': 'x'}) == set()
    assert tracer.exclusiones_de_ra({'secciones': [{'tipo': 'tabla', 'exclusionesRiesgo': True, 'filas': 5}]}) == set()


def test_fuera_de_alcance_no_avisa():
    urs = urs_doc(['URS-001', 'URS-002'])
    urs['secciones'].append({'tipo': 'tabla', 'alcanceRequisitos': 'fuera-del-alcance',
                             'columnas': ['URS-ID', 'Fuente', 'El sistema DEBERÁ...', 'Tipo', 'Criticidad'],
                             'filas': [['URS-003', 'SOP-PRUEBA 1.1', 'Requisito fuera', 'M', 'BAJA']]})
    docs = {'urs': urs, 'ra': ra_doc([('RA-001', 'URS-001', 2, 2, 2)])}
    avisos = _avisos_sin_riesgo(docs)
    assert len(avisos) == 1 and 'URS-002' in avisos[0].issue and 'URS-003' not in avisos[0].issue


def _avisos_ra_sin_vinculo(docs):
    return [c for c in tracer.analyze(docs, None)['coherence'] if c.docType == 'RA' and 'no vincula' in c.issue]


def test_ra_que_no_traza_ningun_requisito_avisa_una_sola_vez():
    docs = _basico(['URS-001', 'URS-002', 'URS-003'], [], riesgos=[('RA-001', '', 2, 2, 2), ('RA-002', '', 1, 1, 1)])
    avisos = _avisos_ra_sin_vinculo(docs)
    assert len(avisos) == 1 and avisos[0].severity == 'MENOR'
    assert _avisos_sin_riesgo(docs) == []           # no uno por requisito


def test_ra_que_traza_algun_requisito_no_da_el_aviso_unico():
    docs = _basico(['URS-001', 'URS-002'], [], riesgos=[('RA-001', 'URS-001', 2, 2, 2)])
    assert _avisos_ra_sin_vinculo(docs) == [] and len(_avisos_sin_riesgo(docs)) == 1


def test_sin_requisitos_o_sin_ra_no_da_el_aviso_unico():
    assert _avisos_ra_sin_vinculo(_basico(['URS-001'], [])) == []
    assert _avisos_ra_sin_vinculo({'urs': urs_doc([])}) == []


def test_sin_ra_no_avisa():
    assert _avisos_sin_riesgo(_basico(['URS-001', 'URS-002'], [])) == []


def test_id_de_riesgo_repetido_no_borra_los_requisitos_de_la_primera_fila():
    # RA-002 aparece dos veces (id duplicado, se informa aparte): los requisitos de ambas filas tienen riesgo.
    docs = _basico(['URS-001', 'URS-002', 'URS-003'], [],
                   riesgos=[('RA-001', 'URS-001', 1, 1, 1), ('RA-002', 'URS-002', 1, 1, 1), ('RA-002', 'URS-003', 1, 1, 1)])
    assert _avisos_sin_riesgo(docs) == []
    assert tracer.urs_con_riesgo(docs['ra']) == {'URS-001', 'URS-002', 'URS-003'}


def test_urs_con_riesgo_nunca_lanza():
    for malo in (None, 'x', 5, [], {'secciones': 'x'}, {'secciones': [None, 3, {'tipo': 'tabla', 'filas': 'x'}]}):
        assert tracer.urs_con_riesgo(malo) == set()
