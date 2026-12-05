"""Requisitos «fuera del alcance de esta version» (app/alcance.py): excluidos del denominador de cobertura, informados
aparte, contrastados entre URS y MTR, y sin posibilidad de esconder un requisito con una palabra suelta. Datos ficticios."""
import pytest

from app import alcance, coherence_pack, tracer
from helpers import urs_doc, proto_doc, tc, mtr_doc
from test_coherencia_paquete import _cobertura, _informe, _urs, correr, doc, matriz, texto
from test_coherencia_paquete import tc as tc_paq

FUERA = 'fuera-del-alcance'


def urs_con_excluidos(en_alcance, excluidos, marca=FUERA, tipo='tabla'):
    """URS con una tabla de requisitos en alcance y otra, marcada, con los excluidos."""
    d = urs_doc(en_alcance)
    ex = urs_doc(excluidos)['secciones'][0]
    ex['titulo'] = 'REQUISITOS FUERA DEL ALCANCE DE ESTA VERSIÓN'
    ex['tipo'] = tipo
    if marca is not None:
        ex['alcanceRequisitos'] = marca
    d['secciones'].append(ex)
    return d


def mtr_obj(filas):
    return {'secciones': [{'tipo': 'tabla-trazabilidad', 'filas': filas}]}


def fila(u, oq='—', **extra):
    return dict({'ursId': u, 'tcIq': '—', 'tcOq': oq, 'tcPq': '—'}, **extra)


def textos(r):
    return ' | '.join(c.issue for c in r['coherence'])


# ── lectura de la declaracion ─────────────────────────────────────────────────

def test_la_marca_de_seccion_excluye_solo_los_requisitos_de_esa_tabla():
    d = urs_con_excluidos(['URS-001', 'URS-002'], ['URS-003', 'URS-NF-001'])
    assert sorted(alcance.excluidos_de_urs(d)) == ['URS-003', 'URS-NF-001']


@pytest.mark.parametrize('marca', [None, True, 'si', 'fuera', 'Fuera del alcance de esta version', ''])
def test_sin_la_marca_exacta_nada_se_excluye(marca):
    assert alcance.excluidos_de_urs(urs_con_excluidos(['URS-001'], ['URS-002'], marca=marca)) == {}


def test_la_marca_en_una_seccion_que_no_es_tabla_no_excluye():
    assert alcance.excluidos_de_urs(urs_con_excluidos(['URS-001'], ['URS-002'], tipo='texto')) == {}


def test_un_id_que_tambien_esta_en_alcance_no_se_excluye():
    assert alcance.excluidos_de_urs(urs_con_excluidos(['URS-001', 'URS-002'], ['URS-002'])) == {}


def test_texto_fuera_del_alcance_en_la_descripcion_no_excluye():
    d = urs_doc(['URS-001', 'URS-002'], desc={'URS-002': 'El sistema DEBERA ... (fuera del alcance de esta version)'})
    assert alcance.excluidos_de_urs(d) == {}
    r = tracer.analyze({'urs': d, 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'])])}, None)
    assert r['stats'].orphanedURS == ['URS-002'] and r['stats'].ursTotal == 2


# ── tracer ────────────────────────────────────────────────────────────────────

def test_excluido_no_es_hueco_ni_huerfano_ni_entra_al_denominador():
    docs = {'urs': urs_con_excluidos(['URS-001', 'URS-002'], ['URS-003', 'URS-NF-001']),
            'poq': proto_doc([tc('TC-OQ-001', ['URS-001']), tc('TC-OQ-002', ['URS-002'])])}
    r = tracer.analyze(docs, None)
    s = r['stats']
    assert (s.ursTotal, s.ursWithTC, s.ursCoverage, s.orphanedURS) == (2, 2, 100.0, [])
    assert r['gaps'] == [] and r['status'] == 'OK'
    assert r['fueraDeAlcance'] == {'cantidad': 2, 'ids': ['URS-003', 'URS-NF-001']}
    assert [m.ursId for m in r['matrix']] == ['URS-001', 'URS-002']


def test_sin_excluidos_el_resultado_informa_cero():
    r = tracer.analyze({'urs': urs_doc(['URS-001']), 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'])])}, None)
    assert r['fueraDeAlcance'] == {'cantidad': 0, 'ids': []}


def test_lo_en_alcance_sin_tc_sigue_siendo_hueco_aunque_haya_excluidos():
    docs = {'urs': urs_con_excluidos(['URS-001', 'URS-002'], ['URS-003']), 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'])])}
    r = tracer.analyze(docs, None)
    assert r['stats'].orphanedURS == ['URS-002'] and r['status'] == 'GAPS_FOUND'


def test_excluido_con_caso_asignado_en_protocolo_es_incoherencia():
    docs = {'urs': urs_con_excluidos(['URS-001'], ['URS-003']),
            'poq': proto_doc([tc('TC-OQ-001', ['URS-001']), tc('TC-OQ-002', ['URS-003'])])}
    r = tracer.analyze(docs, None)
    assert 'URS-003' in textos(r) and 'TC-OQ-002' in textos(r)
    assert r['stats'].ursTotal == 1 and r['gaps'] == []


def test_excluido_con_caso_asignado_en_la_mtr_es_incoherencia():
    docs = {'urs': urs_con_excluidos(['URS-001'], ['URS-003']), 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'])]),
            'mtr': mtr_obj([fila('URS-001', 'TC-OQ-001'), fila('URS-003', 'TC-OQ-001', alcance=FUERA)])}
    assert 'URS-003' in textos(tracer.analyze(docs, None))


def test_urs_excluye_y_la_mtr_lo_muestra_pendiente_avisa():
    docs = {'urs': urs_con_excluidos(['URS-001'], ['URS-003']), 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'])]),
            'mtr': mtr_obj([fila('URS-001', 'TC-OQ-001'), fila('URS-003', '—', fechaEjecucion='Pendiente')])}
    t = textos(tracer.analyze(docs, None))
    assert 'URS-003' in t and 'MTR' in t


def test_urs_y_mtr_consistentes_no_avisa():
    docs = {'urs': urs_con_excluidos(['URS-001'], ['URS-003']), 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'])]),
            'mtr': mtr_obj([fila('URS-001', 'TC-OQ-001'), fila('URS-003', '—', alcance=FUERA)])}
    r = tracer.analyze(docs, None)
    assert r['coherence'] == [] and r['status'] == 'OK'
    # y si la MTR directamente no lista al excluido, tampoco hay aviso
    docs['mtr'] = mtr_obj([fila('URS-001', 'TC-OQ-001')])
    assert tracer.analyze(docs, None)['coherence'] == []


def test_mtr_dice_fuera_del_alcance_pero_el_urs_no_lo_excluye_avisa_y_cuenta_como_hueco():
    docs = {'urs': urs_doc(['URS-001', 'URS-002']), 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'])]),
            'mtr': mtr_obj([fila('URS-001', 'TC-OQ-001'), fila('URS-002', '—', alcance=FUERA),
                            fila('URS-002', '—', fechaEjecucion='Fuera del alcance')])}
    r = tracer.analyze(docs, None)
    assert r['stats'].orphanedURS == ['URS-002'] and r['stats'].ursTotal == 2
    assert 'URS-002' in textos(r) and 'no lo excluye' in textos(r)


def test_la_marca_en_la_mtr_o_en_otro_documento_no_excluye():
    docs = {'urs': urs_doc(['URS-001', 'URS-002']), 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'])]),
            'vp': urs_con_excluidos([], ['URS-002'])}
    assert tracer.analyze(docs, None)['stats'].orphanedURS == ['URS-002']


# ── cobertura del 100 % declarada ─────────────────────────────────────────────

def test_cien_por_ciento_con_los_en_alcance_verificados_y_excluidos_sin_tc_no_avisa():
    mtr = doc('MTR-1', secciones=[texto('Cobertura de URS: 100 %.')])
    poq = doc('POQ-1', secciones=[matriz(tc_paq('TC-OQ-001', urs=['URS-001']))])
    ioq = _informe(['PASS'], fase='OQ', titulo='IOQ-1')
    ioq['secciones'][0]['tcs'][0]['ursVinculados'] = ['URS-001']
    urs = urs_con_excluidos(['URS-001'], ['URS-002'])
    assert _cobertura(correr(urs=urs, mtr=mtr, poq=poq, ioq=ioq)) == []


def test_cien_por_ciento_avisa_si_un_requisito_en_alcance_no_esta_verificado():
    mtr = doc('MTR-1', secciones=[texto('Cobertura de URS: 100 %.')])
    poq = doc('POQ-1', secciones=[matriz(tc_paq('TC-OQ-001', urs=['URS-001']))])
    urs = urs_con_excluidos(['URS-001', 'URS-003'], ['URS-002'])
    hs = _cobertura(correr(urs=urs, mtr=mtr, poq=poq))
    assert len(hs) == 1 and 'URS-003' in hs[0]['mensaje'] and 'URS-002' not in hs[0]['mensaje']
    assert hs[0]['esperado'] == '1 de 2 URS verificados'


def test_cien_por_ciento_avisa_si_la_mtr_marca_un_requisito_en_alcance_como_diferido():
    mtr = doc('MTR-1', secciones=[texto('Cobertura de URS: 100 %.'), {'tipo': 'tabla-trazabilidad', 'filas': [
        fila('URS-001', 'TC-OQ-001', fechaEjecucion='21/03/2026'), fila('URS-002', 'TC-OQ-002', fechaEjecucion='Diferido')]}])
    poq = doc('POQ-1', secciones=[matriz(tc_paq('TC-OQ-001', urs=['URS-001']), tc_paq('TC-OQ-002', urs=['URS-002']))])
    hs = _cobertura(correr(urs=_urs(['URS-001', 'URS-002']), mtr=mtr, poq=poq))
    assert len(hs) == 1 and 'URS-002 (marcado como diferido)' in hs[0]['mensaje']


def test_cien_por_ciento_con_un_diferido_que_esta_excluido_en_el_urs_no_avisa():
    mtr = doc('MTR-1', secciones=[texto('Cobertura de URS: 100 %.'), {'tipo': 'tabla-trazabilidad', 'filas': [
        fila('URS-001', 'TC-OQ-001'), fila('URS-002', '—', fechaEjecucion='Diferido', alcance=FUERA)]}])
    poq = doc('POQ-1', secciones=[matriz(tc_paq('TC-OQ-001', urs=['URS-001']))])
    assert _cobertura(correr(urs=urs_con_excluidos(['URS-001'], ['URS-002']), mtr=mtr, poq=poq)) == []


def test_cien_por_ciento_con_palabra_suelta_en_la_mtr_sigue_avisando():
    mtr = doc('MTR-1', secciones=[texto('Cobertura de URS: 100 %.'), {'tipo': 'tabla-trazabilidad', 'filas': [
        fila('URS-001', 'TC-OQ-001'), fila('URS-002', '—', fechaEjecucion='Fuera del alcance')]}])
    poq = doc('POQ-1', secciones=[matriz(tc_paq('TC-OQ-001', urs=['URS-001']))])
    assert len(_cobertura(correr(urs=_urs(['URS-001', 'URS-002']), mtr=mtr, poq=poq))) == 1


# ── context pack ──────────────────────────────────────────────────────────────

def test_el_pack_expone_los_excluidos_y_no_los_lista_como_sin_cobertura():
    docs = {'URS': urs_con_excluidos(['URS-001', 'URS-002'], ['URS-003']),
            'POQ': proto_doc([tc('TC-OQ-001', ['URS-001'])])}
    docs['POQ']['secciones'][0]['tcs'][0]['ursVinculados'] = ['URS-001', 'URS-002']
    p = coherence_pack.build_coherence_pack(docs, 'p', 'MTR')
    c = p['coverage']
    assert c['ursOutOfScope'] == ['URS-003']
    assert 'URS-003' not in c['ursWithoutIQ'] and 'URS-003' not in c['ursWithoutOQ'] and 'URS-003' not in c['ursWithoutPQ']
    assert 'URS-002' in c['ursWithoutIQ']
    # sigue siendo un id existente: la secuencia no tiene saltos y se puede citar en referencias
    assert 'URS-003' in p['validReferenceIds']['allUrsIds'] and p['sequenceGaps'] == [] and p['isClean']
    assert p['validReferenceIds']['outOfScopeUrsIds'] == ['URS-003']
    assert p['generationConstraints']['outOfScopeUrs'] == ['URS-003']


def test_el_pack_sin_excluidos_trae_listas_vacias():
    p = coherence_pack.build_coherence_pack({'URS': urs_doc(['URS-001'])}, 'p', 'MTR')
    assert p['coverage']['ursOutOfScope'] == [] and p['validReferenceIds']['outOfScopeUrsIds'] == []
