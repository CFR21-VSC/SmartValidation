"""Escala de riesgo unica (v1 y v2): clasificar_riesgo y su uso en tracer y coherence_pack."""
import pytest

from app import tracer, coherence_pack as cp
from app.riesgo import clasificar_riesgo, escala_de_ra, nivel_de_texto
from helpers import urs_doc, ra_doc, proto_doc, tc


def _nivel(s, p, d, esc):
    return clasificar_riesgo(s, p, d, esc)['nivel']


# ── Tabla de casos borde ─────────────────────────────────────────────────────

@pytest.mark.parametrize('s,p,d,esc,indice,nivel', [
    # v1: 1-6 BAJO, 7-14 MEDIO, 15-27 ALTO
    (1, 1, 1, 'v1', 1, 'BAJO'),
    (3, 2, 1, 'v1', 6, 'BAJO'),
    (2, 2, 2, 'v1', 8, 'MEDIO'),
    (1, 2, 3, 'v1', 6, 'BAJO'),
    (3, 2, 2, 'v1', 12, 'MEDIO'),
    (3, 3, 2, 'v1', 18, 'ALTO'),
    (3, 3, 3, 'v1', 27, 'ALTO'),
    # v2: BAJO 1-8, MEDIO 9-18, ALTO 20-45
    (1, 1, 1, 'v2', 1, 'BAJO'),
    (2, 2, 2, 'v2', 8, 'BAJO'),          # 8 / 9
    (3, 3, 1, 'v2', 9, 'MEDIO'),
    (3, 3, 2, 'v2', 18, 'MEDIO'),        # 18 / 20
    (5, 2, 2, 'v2', 20, 'ALTO'),
    (4, 3, 3, 'v2', 36, 'ALTO'),
    (5, 3, 3, 'v2', 45, 'ALTO'),
    (5, 1, 1, 'v2', 5, 'MEDIO'),         # S=5 con indice bajo: minimo MEDIO
    (5, 1, 2, 'v2', 10, 'MEDIO'),
    (4, 1, 2, 'v2', 8, 'BAJO'),          # S=4 con indice 8 sigue BAJO
])
def test_clasificacion(s, p, d, esc, indice, nivel):
    r = clasificar_riesgo(s, p, d, esc)
    assert (r['indice'], r['nivel'], r['fuera_de_rango']) == (indice, nivel, [])


def test_v2_no_alcanza_el_19():
    indices = {a * b * c for a in range(1, 6) for b in range(1, 4) for c in range(1, 4)}
    assert 19 not in indices and max(indices) == 45


def test_escala_por_defecto_es_v1():
    assert clasificar_riesgo(3, 2, 2)['nivel'] == 'MEDIO'


@pytest.mark.parametrize('s,p,d,esc', [
    (4, 1, 1, 'v1'),       # S=4 no existe en v1
    (6, 1, 1, 'v2'),       # S=6
    (0, 1, 1, 'v2'),
    (1, 4, 1, 'v2'),
    (1, 1, 4, 'v1'),
    ('Alta', 1, 1, 'v2'),
    (None, 1, 1, 'v1'),
    (2.5, 1, 1, 'v2'),
])
def test_fuera_de_rango(s, p, d, esc):
    r = clasificar_riesgo(s, p, d, esc)
    assert r['nivel'] is None and r['indice'] is None and r['fuera_de_rango']


def test_valores_como_texto_numerico_se_aceptan():
    assert clasificar_riesgo('5', '1', '1', 'v2')['nivel'] == 'MEDIO'


def test_deteccion_de_escala_en_el_ra(docs_min):
    assert escala_de_ra(docs_min['ra']) == ('v1', False)            # fixture sin campo
    assert escala_de_ra({'document': {'escalaRiesgo': 'v2'}}) == ('v2', False)
    assert escala_de_ra({'document': {'escalaRiesgo': ' V2 '}}) == ('v2', False)
    assert escala_de_ra({'document': {'escalaRiesgo': 'v3'}}) == ('v1', True)


def test_nivel_de_texto():
    assert nivel_de_texto('CRÍTICO') == 'ALTO' and nivel_de_texto('Exhaustiva') == 'ALTO'
    assert nivel_de_texto('Estándar') == 'MEDIO' and nivel_de_texto('Básica') == 'BAJO'
    assert nivel_de_texto('') is None


# ── Uso en el motor ──────────────────────────────────────────────────────────

def _ra_v2(riesgos):
    d = ra_doc(riesgos)
    d['document'] = {'escalaRiesgo': 'v2'}
    return d


def test_tracer_clasifica_segun_la_escala_declarada():
    r1 = tracer._extract_ra_risks(ra_doc([('RA-001', 'URS-001', 3, 3, 2)]))
    r2 = tracer._extract_ra_risks(_ra_v2([('RA-001', 'URS-001', 3, 3, 2)]))
    assert (r1['RA-001']['score'], r1['RA-001']['indice']) == ('ALTO', 18)
    assert (r2['RA-001']['score'], r2['RA-001']['indice']) == ('MEDIO', 18)


def test_profundidad_exigida_por_nivel_v2():
    # RA-001 (5,2,2)=20 ALTO en v2 exige Exhaustiva; un TC "Estándar" es insuficiente, uno "Exhaustiva" no.
    docs = {'urs': urs_doc(['URS-001']), 'ra': _ra_v2([('RA-001', 'URS-001', 5, 2, 2)]),
            'poq': proto_doc([tc('TC-OQ-001', ['URS-001'], 'RA-001', 'Estándar')])}
    c = tracer.analyze(docs, None)['coherence']
    assert any('insuficiente' in x.issue and 'Exhaustiva' in x.issue and 'RA-001 (ALTO)' in x.issue for x in c)
    docs['poq'] = proto_doc([tc('TC-OQ-001', ['URS-001'], 'RA-001', 'Exhaustiva')])
    assert not any('insuficiente' in x.issue for x in tracer.analyze(docs, None)['coherence'])


def test_el_mismo_riesgo_en_v1_y_v2_exige_distinta_profundidad():
    # (3,3,2)=18: ALTO en v1, MEDIO en v2. Un TC "Estándar" alcanza solo en v2.
    for esc, hay_alarma in (('v1', True), ('v2', False)):
        ra = ra_doc([('RA-001', 'URS-001', 3, 3, 2)])
        if esc == 'v2':
            ra['document'] = {'escalaRiesgo': 'v2'}
        docs = {'urs': urs_doc(['URS-001']), 'ra': ra,
                'poq': proto_doc([tc('TC-OQ-001', ['URS-001'], 'RA-001', 'Estándar')])}
        c = tracer.analyze(docs, None)['coherence']
        assert any('insuficiente' in x.issue for x in c) is hay_alarma, esc


def test_riesgo_fuera_de_escala_va_a_blocking_en_analyze_y_en_el_pack():
    ra = ra_doc([('RA-001', 'URS-001', 5, 1, 1), ('RA-002', 'URS-001', 2, 1, 1)])   # S=5 no existe en v1
    docs = {'urs': urs_doc(['URS-001']), 'ra': ra}
    b = tracer.analyze(docs, None)['blocking']
    assert [x['tipo'] for x in b] == ['riesgo_fuera_de_escala'] and b[0]['valor'].startswith('RA-001')
    p = cp.build_coherence_pack({k.upper(): v for k, v in docs.items()}, 'P', 'POQ')
    assert p['isClean'] is False
    assert [x['tipo'] for x in p['blockingIssues']] == ['riesgo_fuera_de_escala']
    assert 'S=5' in p['blockingIssues'][0]['valor']


def test_mismo_s5_es_valido_en_v2():
    docs = {'URS': urs_doc(['URS-001']), 'RA': _ra_v2([('RA-001', 'URS-001', 5, 1, 1)])}
    p = cp.build_coherence_pack(docs, 'P', 'POQ')
    assert p['blockingIssues'] == [] and p['isClean'] is True


def test_raScore_inconsistente_es_advertencia_no_bloqueante():
    docs = {'urs': urs_doc(['URS-001']), 'ra': ra_doc([('RA-001', 'URS-001', 3, 2, 2)]),
            'poq': proto_doc([{'tcId': 'TC-OQ-001', 'ursVinculados': ['URS-001'], 'raVinculado': 'RA-001',
                               'raScore': 27, 'nivel': 'ALTO'}])}
    r = tracer.analyze(docs, None)
    avisos = [c for c in r['coherence'] if 'raScore' in c.issue]
    assert len(avisos) == 1 and '27' in avisos[0].issue and '12' in avisos[0].issue and avisos[0].severity == 'MENOR'
    assert r['blocking'] == []
    docs['poq']['secciones'][0]['tcs'][0]['raScore'] = 12
    assert not [c for c in tracer.analyze(docs, None)['coherence'] if 'raScore' in c.issue]


def test_s5_con_indice_bajo_exige_nivel_medio_en_el_motor():
    r = tracer._extract_ra_risks(_ra_v2([('RA-001', 'URS-001', 5, 1, 1)]))
    assert r['RA-001']['score'] == 'MEDIO'
