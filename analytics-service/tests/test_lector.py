"""Esquemas por tipo (esquemas.py) y lector `leer(documento, tipo)` (lector.py): lectura campo por campo."""
import pytest

from app import esquemas, lector
from app.esquemas import ESQUEMAS, esquema_de
from app.lector import FALTANTE, TIPO_INCORRECTO, leer

TIPOS_CON_GENERADOR = ('URS', 'FRS', 'DS', 'RA', 'IRA', 'HLRA', 'VP', 'RRM', 'MTR', 'PIQ', 'POQ', 'PPQ', 'IIQ', 'IOQ',
                       'IPQ', 'RIQ', 'ROQ', 'RPQ', 'NCR', 'VSR', 'EVRA', 'EVPROT', 'EVIR')


def test_hay_esquema_de_cada_tipo_con_generador():
    assert set(TIPOS_CON_GENERADOR) <= set(ESQUEMAS)


def test_cada_esquema_apunta_a_un_generador_que_existe():
    import os
    carpeta = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'SMART_Validation', 'claude-desktop-skills')
    for e in ESQUEMAS.values():
        assert os.path.isfile(os.path.join(carpeta, e.generador)), e.generador


def test_los_esquemas_son_coherentes():
    for e in ESQUEMAS.values():
        for lista in e.listas:
            assert lista.campo(lista.id) is not None, (e.tipo, lista.nombre)
            for c in lista.campos:
                assert c.tipo in ('texto', 'entero', 'numero', 'ids', 'lista-texto', 'lista-objetos', 'objeto', 'booleano')
                assert set(c.formas) <= {'objeto', 'fila'}
                if 'fila' in lista.formas and 'fila' in c.formas and c.nombre == lista.id:
                    assert c.col is not None, (e.tipo, lista.nombre)


@pytest.mark.parametrize('tipo', ['urs', 'URS', 'urs-2', 'Urs', 'piq-mod1', 'POQ'])
def test_esquema_de_acepta_mayusculas_y_repetidos(tipo):
    assert esquema_de(tipo) is not None


@pytest.mark.parametrize('tipo', ['aex', 'AEX', 'zzz', '', None, 5])
def test_tipo_sin_esquema(tipo):
    assert esquema_de(tipo) is None
    v = leer({'secciones': [{'filas': [['URS-001']]}]}, tipo)
    assert v.sin_esquema and v.listas == {} and v.problemas == []


def test_fixtures_se_leen_con_su_esquema(docs_min):
    assert len(leer(docs_min['urs'], 'urs').registros('requisitos')) == 55
    assert len(leer(docs_min['ra'], 'ra').registros('riesgos')) == 24
    assert len(leer(docs_min['mtr'], 'mtr').registros('filas')) == 55
    assert len(leer(docs_min['piq'], 'piq').registros('tcs')) == 30
    assert len(leer(docs_min['ira'], 'ira').registros('componentes')) == 16


def _urs(*filas, columnas=None):
    sec = {'tipo': 'tabla', 'filas': list(filas)}
    if columnas:
        sec['columnas'] = columnas
    return {'secciones': [sec]}


def test_requisito_en_fila_lee_cada_campo():
    v = leer(_urs(['URS-001', 'SOP 1', 'Debe loguear', 'M', 'ALTO']), 'urs')
    r = v.registros('requisitos')[0]
    assert (r.canonico, r.texto('fuente'), r.texto('descripcion'), r.texto('tipo'), r.texto('criticidad')) == \
        ('URS-001', 'SOP 1', 'Debe loguear', 'M', 'ALTO')
    assert v.problemas == []


def test_descripcion_sigue_al_encabezado_y_cae_a_la_columna_2():
    v = leer(_urs(['URS-001', 'SOP', 'x', 'M', 'A', 'Texto largo'],
                  columnas=['URS-ID', 'Fuente', 'Algo', 'Tipo', 'Crit', 'Requisito']), 'urs')
    assert v.registros('requisitos')[0].texto('descripcion') == 'Texto largo'
    v = leer(_urs(['URS-001', 'SOP 1']), 'urs')    # fila corta: cae a la columna 1
    assert v.registros('requisitos')[0].texto('descripcion') == 'SOP 1'


def test_alias_historicos_de_los_campos():
    # alias: ursId (URS en forma de objeto), ursVinculados en el RA, ursId/raId/nivelPrueba en un TC
    v = leer(_urs({'ursId': 'urs 2'}), 'urs')
    assert v.registros('requisitos')[0].canonico == 'URS-002'
    ra = {'secciones': [{'filas': [{'id': 'RA-001', 'ursVinculados': 'URS-001', 'S': 1, 'P': 1, 'D': 1}]}]}
    assert leer(ra, 'ra').registros('riesgos')[0].valor('urs') == 'URS-001'
    tc = {'secciones': [{'tipo': 'tabla-test-case', 'tcs': [{'tcId': 'TC-OQ-001', 'ursId': 'URS-001', 'raId': 'RA-001',
                                                              'nivelPrueba': 'ALTO'}]}]}
    r = leer(tc, 'poq').registros('tcs')[0]
    assert (r.valor('ursVinculados'), r.texto('raVinculado'), r.texto('nivel')) == ('URS-001', 'RA-001', 'ALTO')


def test_la_primera_clave_presente_gana_aunque_este_vacia():
    tc = {'secciones': [{'tcs': [{'tcId': 'TC-IQ-001', 'profundidad': '', 'nivel': 'ALTO'}]}]}
    assert leer(tc, 'piq').registros('tcs')[0].texto('nivel') == ''


def test_subheader_y_filas_que_no_son_registros_se_saltean():
    v = leer(_urs({'subheader': 'MODULO A'}, ['URS-001', 's', 'd', 'M', 'A'], ['Campo', 'Valor'], [], 'texto', None), 'urs')
    assert [r.canonico for r in v.registros('requisitos')] == ['URS-001']


def test_un_id_mal_escrito_se_lee_y_uno_ilegible_se_conserva_como_candidato():
    v = leer(_urs(['urs-2', 's', 'd', 'M', 'A'], ['URS-001b', 's', 'd', 'M', 'A']), 'urs')
    a, b = v.registros('requisitos')
    assert a.canonico == 'URS-002' and not a.id.exacto
    assert b.id is None and b.familia == 'URS' and b.id_crudo == 'URS-001b'


# ── Problemas (campo obligatorio faltante / de tipo incorrecto) ──────────────

def _tc_oq(**campos):
    base = {'tcId': 'TC-OQ-001', 'titulo': 't', 'tipoTC': 'POSITIVO', 'grupo': 'g', 'raScore': 20, 'nivel': 'ALTO',
            'ursVinculados': ['URS-001'], 'raVinculado': 'RA-001', 'objetivo': 'o',
            'procedimiento': [{'paso': 1}], 'criterioAceptacion': 'c'}
    base.update(campos)
    base = {k: v for k, v in base.items() if v != '__quitar__'}
    return {'secciones': [{'tipo': 'tabla-test-case', 'tcs': [base]}]}


def _problemas(doc, tipo='poq'):
    return sorted((p.tipo, p.campo, p.encontrado) for p in leer(doc, tipo).problemas)


def test_un_tc_completo_no_tiene_problemas():
    assert _problemas(_tc_oq()) == []


def test_campo_obligatorio_faltante_o_vacio():
    assert _problemas(_tc_oq(grupo='__quitar__')) == [(FALTANTE, 'grupo', 'falta')]
    assert _problemas(_tc_oq(objetivo='  ')) == [(FALTANTE, 'objetivo', 'vacio')]
    assert _problemas(_tc_oq(ursVinculados=[])) == [(FALTANTE, 'ursVinculados', 'vacio')]
    assert _problemas(_tc_oq(nivel='__quitar__')) == [(FALTANTE, 'nivel', 'falta')]


def test_campo_obligatorio_solo_cuenta_en_su_seccion():
    doc = {'secciones': [{'tipo': 'resumen-ejecucion-oq', 'tcs': [{'tcId': 'TC-OQ-001'}]}]}
    assert _problemas(doc) == []     # el resumen no lleva titulo, grupo, etc.


def test_campo_de_tipo_incorrecto():
    assert _problemas(_tc_oq(ursVinculados={'a': 1})) == [(TIPO_INCORRECTO, 'ursVinculados', 'objeto')]
    assert _problemas(_tc_oq(raScore=[20])) == [(TIPO_INCORRECTO, 'raScore', 'lista')]
    assert _problemas(_tc_oq(procedimiento='paso 1')) == [(TIPO_INCORRECTO, 'procedimiento', 'texto')]
    assert _problemas(_tc_oq(titulo=True)) == [(TIPO_INCORRECTO, 'titulo', 'booleano')]


def test_formas_historicas_validas_no_son_problema():
    # ursVinculados como texto, raScore numerico como cadena, nivel con alias: formas que el motor ya acepta
    assert _problemas(_tc_oq(ursVinculados='URS-001, URS-002', raScore='20')) == []
    assert _problemas(_tc_oq(raScore=None)) == []


def test_escala_condiciona_los_campos_de_riesgo():
    base = {'id': 'COMP-001', 'tipo': 'Software', 'componente': 'App', 'descripcion': 'd', 'P': 2}
    v2 = {'document': {'escalaRiesgo': 'v2'}, 'secciones': [{'tipo': 'tabla-componentes-ira', 'filas': [dict(base, S=3)]}]}
    v1 = {'secciones': [{'tipo': 'tabla-componentes-ira', 'filas': [dict(base, G=2, I=2)]}]}
    assert _problemas(v2, 'ira') == [(FALTANTE, 'D', 'falta')]
    assert _problemas(v1, 'ira') == []


def test_fila_de_seccion_propia_sin_id_tambien_se_verifica():
    doc = {'secciones': [{'tipo': 'tabla-trazabilidad', 'filas': [{'descripcion': 'x', 'criticidad': 'ALTO'}]}]}
    ids = [(p.campo, p.encontrado) for p in leer(doc, 'mtr').problemas]
    assert ('ursId', 'falta') in ids


# ── Hostiles: nada lanza ──────────────────────────────────────────────────────

HOSTILES = [None, 5, 'texto', [], [1, 2], {}, {'secciones': 'x'}, {'secciones': [1, None, 'a', [], {}]},
            {'secciones': [{'filas': 'x', 'tcs': 5, 'riesgos': {}, 'factores': None, 'tipo': ['a']}]},
            {'secciones': [{'filas': [None, 1, 'x', [], {}, [None], [[]], [{'text': None}], {'subheader': None}]}]},
            {'secciones': [{'tcs': [None, 1, 'x', [], {'tcId': None}, {'tcId': ['TC-OQ-001']}, {'tcId': 'x' * 10000}]}]},
            {'secciones': [{'columnas': 'abc', 'filas': [['URS-001', 1, 2]]}]},
            {'secciones': [{'columnas': [None, 5, {'text': None}], 'filas': [['URS-001']]}]},
            {'document': 'x', 'secciones': [{'tipo': 'tabla-componentes-ira', 'filas': [{'id': 'COMP-001', 'S': {}}]}]}]


@pytest.mark.parametrize('doc', HOSTILES)
@pytest.mark.parametrize('tipo', sorted(ESQUEMAS) + ['aex', None, 7])
def test_leer_nunca_lanza(doc, tipo):
    v = leer(doc, tipo)
    assert isinstance(v.problemas, list)


def test_tope_de_problemas():
    doc = {'secciones': [{'tipo': 'tabla-test-case', 'tcs': [{'tcId': f'TC-OQ-{i:03d}'} for i in range(1, 3000)]}]}
    assert len(leer(doc, 'poq').problemas) <= lector._MAX_PROBLEMAS
