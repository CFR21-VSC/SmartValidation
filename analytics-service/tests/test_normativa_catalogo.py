"""Catalogo normativo (SMART_Validation/js/normativa-catalogo.json) y su lector (app/normativa.py)."""
import json

import pytest

from app import normativa
from app import reg_matrix

SIN_NUMERALES = ('5', '6', '9', '10', '11', '13', '15', '16', '17')


@pytest.fixture(scope='module')
def cat():
    return normativa.catalogo()


def test_el_catalogo_es_json_valido_y_tiene_las_normas_pedidas(cat):
    ids = [n['id'] for n in cat['normas']]
    assert len(ids) == len(set(ids)), 'ids repetidos'
    assert {'ar-anmat-4159-anexo6', 'br-anvisa-in134-2022', 'mx-cofepris-nom059-2015', 'co-res1160-2016',
            'pe-ds021-2018-sa', 'eu-gmp-anexo11-2011', 'pics-pe009-anexo11', 'us-fda-21cfr11', 'ispe-gamp5',
            'ich-q9', 'oms-trs1019-anexo3-ap5', 'oms-trs1033-anexo4', 'ops-remite-oms', 'cl-isp-nt127',
            'ec-arcsa-de-008-2018', 'pics-pi011-3'} <= set(ids)


def test_campos_estados_y_grupos_validos(cat):
    for n in cat['normas']:
        for campo in ('id', 'grupo', 'entidad', 'citaCorta', 'citaLarga', 'estado'):
            assert isinstance(n.get(campo), str) and n[campo].strip(), (n.get('id'), campo)
        assert n['estado'] in ('confirmada', 'a_confirmar')
        assert n['grupo'] in cat['grupos']
        for pt in n.get('puntos', []):
            assert pt['punto'] and pt['titulo']


def test_anmat_confirmada_con_17_puntos_y_nombre_oficial(cat):
    a = normativa.norma('ar-anmat-4159-anexo6')
    assert a['estado'] == 'confirmada'
    assert [p['punto'] for p in a['puntos']] == [str(i) for i in range(1, 18)]
    assert 'Anexo 6' in a['citaCorta'] and 'Sistemas Informatizados' in a['citaCorta']
    for malo in ('Anexo VI', 'Informáticos'):
        assert malo not in json.dumps(a, ensure_ascii=False)


def test_anmat_puntos_sin_numerales(cat):
    por_punto = {p['punto']: p for p in normativa.norma('ar-anmat-4159-anexo6')['puntos']}
    for n in SIN_NUMERALES:
        assert por_punto[n]['numerales'] == [], n
    assert por_punto['3']['numerales'] == ['3.1', '3.2', '3.3', '3.4', '3.5']
    assert por_punto['4']['numerales'][-1] == '4.9' and len(por_punto['4']['numerales']) == 9
    assert por_punto['7']['numerales'] == ['7.1', '7.2'] and por_punto['8']['numerales'] == ['8.1', '8.2']
    assert por_punto['12']['numerales'] == ['12.1', '12.2', '12.3', '12.4']
    assert por_punto['14']['numerales'] == ['14.1'] and por_punto['14']['incisos'] == ['a', 'b', 'c']


def test_sin_puntos_donde_no_hay_nada_verificado(cat):
    for i in ('pics-pe009-anexo11', 'ops-remite-oms', 'cl-isp-nt127', 'ec-arcsa-de-008-2018'):
        assert not normativa.norma(i).get('puntos'), i
    assert 'sin numeral propio' in normativa.norma('ec-arcsa-de-008-2018')['nota'].lower()


def test_estados_de_las_internacionales_cargadas(cat):
    for i in ('eu-gmp-anexo11-2011', 'us-fda-21cfr11', 'ich-q9', 'ispe-gamp5', 'pics-pi011-3',
              'oms-trs1019-anexo3-ap5', 'oms-trs1033-anexo4'):
        assert normativa.norma(i)['estado'] == 'confirmada', i
        assert normativa.norma(i)['puntos'], i
    # Peru se leyo por reconocimiento de texto: queda a confirmar, con puntos
    pe = normativa.norma('pe-ds021-2018-sa')
    assert pe['estado'] == 'a_confirmar' and pe['puntos'] and 'OCR' in pe['nota']


def _num(i):
    return [n for p in normativa.norma(i)['puntos'] for n in p.get('numerales', [])]


def test_estructuras_verificadas_anexo11_part11_ich_pics():
    eu = {p['punto']: p for p in normativa.norma('eu-gmp-anexo11-2011')['puntos']}
    assert list(eu) == ['Principle'] + [str(i) for i in range(1, 18)]
    assert eu['4']['numerales'] == [f'4.{i}' for i in range(1, 9)]
    assert eu['3']['numerales'] == ['3.1', '3.2', '3.3', '3.4'] and eu['12']['numerales'] == ['12.1', '12.2', '12.3', '12.4']
    assert eu['9']['titulo'] == 'Audit Trails' and eu['14']['incisos'] == ['a', 'b', 'c']
    assert not normativa.punto_existe('eu-gmp-anexo11-2011', '4.9')
    cfr = [p['punto'] for p in normativa.norma('us-fda-21cfr11')['puntos']]
    assert cfr == ['11.1', '11.2', '11.3', '11.10', '11.30', '11.50', '11.70', '11.100', '11.200', '11.300']
    assert normativa.punto_existe('us-fda-21cfr11', '11.10(k)(2)') and not normativa.punto_existe('us-fda-21cfr11', '11.10(l)')
    ich = {p['punto']: p for p in normativa.norma('ich-q9')['puntos']}
    assert ich['4']['numerales'] == [f'4.{i}' for i in range(1, 7)] and ich['5']['numerales'] == ['5.1', '5.2', '5.3']
    assert not normativa.punto_existe('ich-q9', '5.4')
    pics = normativa.norma('pics-pi011-3')
    assert [p['punto'] for p in pics['puntos']] == [str(i) for i in range(1, 30)] and pics['estado'] == 'confirmada'
    assert normativa.punto_existe('pics-pi011-3', '19.5') and not normativa.punto_existe('pics-pi011-3', '30')
    assert normativa.texto_punto('pics-pi011-3', '20').startswith('Data changes')


def test_estructuras_verificadas_oms_gamp_peru():
    assert [p['punto'] for p in normativa.norma('oms-trs1019-anexo3-ap5')['puntos']][:14] == [str(i) for i in range(1, 15)]
    assert len(_num('oms-trs1033-anexo4')) == 19 and normativa.punto_existe('oms-trs1033-anexo4', '11.19')
    g = normativa.norma('ispe-gamp5')
    assert not [p for p in g['puntos'] if p['punto'] == '9']          # no existe un capitulo 9
    assert normativa.texto_punto('ispe-gamp5', 'M4') == 'Categories of Software and Hardware'
    assert normativa.texto_punto('ispe-gamp5', '8.5') == 'Using Efficient Testing Practices'
    assert not normativa.punto_existe('ispe-gamp5', '5.4')
    assert normativa.punto_existe('pe-ds021-2018-sa', '5.66') and not normativa.punto_existe('pe-ds021-2018-sa', '5.100')


def test_las_regionales_sin_verificar_estan_marcadas(cat):
    for i in ('br-anvisa-in134-2022', 'mx-cofepris-nom059-2015', 'co-res1160-2016', 'pe-ds021-2018-sa',
              'pics-pe009-anexo11', 'ops-remite-oms', 'cl-isp-nt127', 'ec-arcsa-de-008-2018'):
        assert normativa.norma(i)['estado'] == 'a_confirmar', i


def test_punto_existe_distingue_puntos_y_numerales():
    ok = normativa.punto_anmat_existe
    for v in ('1', '9', '17', '4.9', '7.1', '14.1', '12.4', '3.5'):
        assert ok(v), v
    for v in ('0', '18', '9.1', '5.1', '4.10', '1.2', '14.2', '12.5', '', 'x'):
        assert not ok(v), v


def test_reg_matrix_cita_anmat_desde_el_catalogo_y_con_puntos_que_existen():
    cita = normativa.norma('ar-anmat-4159-anexo6')['citaCorta']
    filas = [r for r in reg_matrix.build_reg_matrix({}) if r.regulation == cita]
    assert len(filas) == 16
    for r in filas:
        assert r.article.startswith('Punto ') or r.article == 'Principio', r.article
        clave = r.article.split()[1].split()[0] if r.article.startswith('Punto ') else None
        if clave:
            assert normativa.punto_anmat_existe(clave), r.article
    # no queda ninguna cita vieja de ANMAT en la matriz
    for r in reg_matrix.build_reg_matrix({}):
        assert 'Anexo VI' not in r.regulation + r.article


def test_version_y_equivalencia_presunta():
    eu = normativa.norma('eu-gmp-anexo11-2011')
    assert eu['version'] == '2011'
    for i in ('eu-gmp-anexo11-2011', 'pics-pe009-anexo11'):
        eq = normativa.norma(i)['equivaleA']
        assert eq['estado'] == 'presunto' and normativa.norma(eq['id'])  # apunta a una entrada que existe


IDS_INTERNACIONALES = ('eu-gmp-anexo11-2011', 'us-fda-21cfr11', 'ich-q9', 'ispe-gamp5', 'pics-pi011-3')


def test_reg_matrix_internacional_cita_solo_puntos_que_existen_en_el_catalogo():
    filas = [r for r in reg_matrix._REQS if 'norma' in r]
    assert {r['norma'] for r in filas} == set(IDS_INTERNACIONALES)
    assert len(filas) == 47
    for r in filas:
        assert r['puntos'] or r.get('sin_numeral'), r['requirement']
        for p in r['puntos']:
            assert normativa.punto_existe(r['norma'], p), (r['norma'], p)
        assert r['regulation'] == normativa.cita(r['norma'])
    # la salida publica usa el nombre del catalogo y ninguna cita vieja
    for r in reg_matrix.build_reg_matrix({}):
        for viejo in ('Ch. ', 'Cap. 9', '§5.4', 'GAMP 5 2da', 'ICH Q9 R1', 'Annex 11'):
            assert viejo not in r.regulation + r.article, (r.regulation, r.article)


def test_reg_matrix_citas_corregidas_y_forma_de_salida():
    por_art = {}
    for r in reg_matrix.build_reg_matrix({}):
        por_art.setdefault(r.regulation, []).append(r.article)
    eu = por_art['EU GMP Anexo 11 (versión 2011)']
    assert len(eu) == 13 and any(a.startswith('Punto 4.7') for a in eu) and any(a.startswith('Punto 4.6') for a in eu)
    assert not any(a.startswith(('Punto 4.3', 'Punto 4.4')) for a in eu)
    assert sorted(por_art['ICH Q9(R1)']) == sorted(
        ['Sección 4 — General Quality Risk Management Process'] +
        ['Sección 4.3 — Risk Assessment (incluye identificación, análisis y evaluación del riesgo)'] * 2 +
        ['Sección 4.4 — Risk Control', 'Sección 4.6 — Risk Review', 'Sección 4.5 — Risk Communication'])
    assert len(por_art['PIC/S PI 011-3 (Good Practices for Computerised Systems in Regulated GXP Environments)']) == 9
    assert len(por_art['21 CFR Part 11']) == 10 and '§11.10(e)' in por_art['21 CFR Part 11']
    assert len(por_art['ISPE GAMP 5 (2.ª edición)']) == 9
    assert any(a.startswith('Sin numeral') for a in por_art['ISPE GAMP 5 (2.ª edición)'])
    # misma forma de salida de siempre
    r0 = reg_matrix.build_reg_matrix({'urs': {'x': 1}})[0]
    assert set(r0.model_dump()) == {'regulation', 'article', 'requirement', 'docsRequired', 'docsAny', 'docsPresent',
                                    'satisfied', 'severity', 'gap'}


def test_reg_matrix_textos_sin_afirmaciones_que_la_norma_no_hace():
    todo = ' '.join(r.requirement + ' ' + r.gap for r in reg_matrix.build_reg_matrix({}))
    for malo in ('483', 'ALCOA', 'revisión de código', 'valor anterior', 'más inspeccionado', 'valores anterior'):
        assert malo not in todo, malo
    sin = reg_matrix.build_reg_matrix({})
    ref = {r.article: r for r in sin if r.regulation == '21 CFR Part 11'}
    assert 'sin ocultar datos previos' in ref['§11.10(e)'].requirement
    assert 'secuencia permitida' in ref['§11.10(f)'].requirement
