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
            'ec-arcsa-de-008-2018'} <= set(ids)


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


def test_peru_y_las_internacionales_no_inventan_puntos(cat):
    assert not normativa.norma('pe-ds021-2018-sa').get('puntos')
    for i in ('eu-gmp-anexo11-2011', 'pics-pe009-anexo11', 'us-fda-21cfr11', 'ispe-gamp5', 'ich-q9',
              'oms-trs1019-anexo3-ap5', 'oms-trs1033-anexo4', 'ops-remite-oms', 'cl-isp-nt127', 'ec-arcsa-de-008-2018'):
        assert not normativa.norma(i).get('puntos'), i


def test_las_regionales_sin_verificar_estan_marcadas(cat):
    for i in ('br-anvisa-in134-2022', 'mx-cofepris-nom059-2015', 'co-res1160-2016', 'pe-ds021-2018-sa',
              'pics-pe009-anexo11', 'oms-trs1019-anexo3-ap5', 'oms-trs1033-anexo4', 'ops-remite-oms', 'cl-isp-nt127',
              'ec-arcsa-de-008-2018'):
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
