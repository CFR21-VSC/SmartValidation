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


def test_fixtures_observaciones_de_profundidad_dependen_del_umbral_actual(docs_min):
    # Comportamiento actual, NO validado por el dueno: las 8 observaciones salen del umbral
    # S*P*D >= 9 = CRITICO (hallazgo A3). Se fija para ver el efecto cuando se decida la escala.
    r = tracer.analyze(docs_min, None)
    assert sorted(c.tcId for c in r['coherence']) == [
        'TC-IQ-006', 'TC-OQ-011', 'TC-OQ-024', 'TC-OQ-025', 'TC-OQ-027', 'TC-OQ-039', 'TC-OQ-042', 'TC-OQ-044']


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
    docs = _basico(['URS-001'], [tc('TC-OQ-001', ['URS-001'])], riesgos=[('RA-001', 'URS-001', 3, 3, 1)])
    r = tracer.analyze(docs, None)
    assert r['stats'].unmitigatedRisks == ['RA-001']
    assert r['status'] == 'GAPS_FOUND'


@pytest.mark.xfail(strict=True, reason='A1: el estado sale siempre GAPS_FOUND (bool de un generador)')
def test_estado_todo_cubierto_es_ok():
    docs = _basico(['URS-001', 'URS-002'],
                   [tc('TC-OQ-001', ['URS-001', 'URS-002'], 'RA-001')],
                   riesgos=[('RA-001', 'URS-001', 1, 1, 1)])
    r = tracer.analyze(docs, None)
    assert r['gaps'] == [] and r['coherence'] == []
    assert r['status'] == 'OK'


@pytest.mark.xfail(strict=True, reason='A1: el estado sale siempre GAPS_FOUND (bool de un generador)')
def test_estado_solo_urs_no_funcional_sin_tc_es_warnings():
    r = tracer.analyze(_basico(['URS-001', 'URS-NF-001'], [tc('TC-OQ-001', ['URS-001'])]), None)
    assert r['stats'].orphanedURS == ['URS-NF-001']
    assert r['status'] == 'WARNINGS'


@pytest.mark.xfail(strict=True, reason='A1: el estado sale siempre GAPS_FOUND (bool de un generador)')
def test_estado_riesgo_bajo_sin_mitigar_es_warnings():
    docs = _basico(['URS-001'], [tc('TC-OQ-001', ['URS-001'])], riesgos=[('RA-001', 'URS-001', 1, 1, 1)])
    r = tracer.analyze(docs, None)
    assert r['stats'].unmitigatedRisks == ['RA-001']
    assert r['status'] == 'WARNINGS'


# ── A2: contrato de mayusculas/minusculas y "sin datos" ──────────────────────

@pytest.mark.xfail(strict=True, reason="A2: contrato de mayusculas/minusculas y falta de aviso de 'sin datos' (0 de 0 = 100 %)")
def test_claves_en_mayuscula_dan_el_mismo_resultado(docs_min, docs_may):
    a = tracer.analyze(docs_min, None)
    b = tracer.analyze(docs_may, None)
    assert b['stats'] == a['stats']
    assert b['status'] == a['status'] and b['score'] == a['score']


@pytest.mark.xfail(strict=True, reason="A2: contrato de mayusculas/minusculas y falta de aviso de 'sin datos' (0 de 0 = 100 %)")
def test_sin_ningun_documento_reconocido_dice_sin_datos():
    r = tracer.analyze({'xyz': {'secciones': []}}, None)
    assert r['status'] == 'NO_DATA'
    assert r['stats'].ursCoverage != 100.0
    assert 'sin datos' in r['summary'].lower() or 'no se' in r['summary'].lower()


@pytest.mark.xfail(strict=True, reason="A2: contrato de mayusculas/minusculas y falta de aviso de 'sin datos' (0 de 0 = 100 %)")
def test_documentos_vacios_dicen_sin_datos():
    r = tracer.analyze({}, None)
    assert r['status'] == 'NO_DATA'
    assert r['stats'].ursTotal == 0 and r['stats'].ursCoverage != 100.0


@pytest.mark.xfail(strict=True, reason="A2: contrato de mayusculas/minusculas y falta de aviso de 'sin datos' (0 de 0 = 100 %)")
def test_urs_presente_pero_sin_requisitos_reconocibles_dice_sin_datos():
    r = tracer.analyze({'urs': {'secciones': [{'filas': [['texto', 'otro']]}]}}, None)
    assert r['status'] == 'NO_DATA'


# ── D (M3): descripcion de la matriz ─────────────────────────────────────────

@pytest.mark.xfail(strict=True, reason='M3: la descripcion de la matriz trae la referencia al procedimiento, no el texto')
def test_matriz_trae_el_texto_del_requisito():
    docs = {'urs': urs_doc(['URS-001'], {'URS-001': 'El sistema deberá registrar cada acceso'})}
    row = tracer.analyze(docs, None)['matrix'][0]
    assert row.description == 'El sistema deberá registrar cada acceso'


@pytest.mark.xfail(strict=True, reason='M3: la descripcion de la matriz trae la referencia al procedimiento, no el texto')
def test_matriz_descripcion_con_fixtures_no_es_la_referencia(docs_min):
    row = tracer.analyze(docs_min, None)['matrix'][0]
    assert 'SOP' not in row.description and 'MAN §' not in row.description
    assert len(row.description) > 20


@pytest.mark.xfail(strict=True, reason='M3: la descripcion de la matriz trae la referencia al procedimiento, no el texto')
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


@pytest.mark.xfail(strict=True, raises=ValueError, reason='B1: S/P/D no numerico tira ValueError y tumba toda la llamada')
def test_riesgo_con_texto_en_sps_no_tumba_el_analisis():
    docs = _basico(['URS-001'], [tc('TC-OQ-001', ['URS-001'])], riesgos=[('RA-001', 'URS-001', 'Alta', 2, 2)])
    tracer.analyze(docs, None)
