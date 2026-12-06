"""Riesgos y alcance: un riesgo cuyos UNICOS requisitos estan fuera del alcance de esta version no es hueco ni cuenta como
«mitigado»: sale del universo de riesgos y se informa aparte (cantidad e ids). Un riesgo ligado a algun requisito en alcance sigue
contando. Si el RA marca el riesgo fuera del alcance mientras algun requisito sigue en alcance (o al reves), se avisa. Datos ficticios."""
from app import coherence_pack, tracer
from helpers import urs_doc, proto_doc, tc
from test_alcance import urs_con_excluidos

FUERA = 'fuera-del-alcance'


def ra(filas):
    """filas: (id, urs, extra)."""
    return {'secciones': [{'tipo': 'tabla', 'filas': [dict({'id': i, 'urs': u, 'S': 3, 'P': 2, 'D': 2}, **e) for (i, u, e) in filas]}]}


def docs_base(riesgos, tcs):
    return {'urs': urs_con_excluidos(['URS-001', 'URS-002'], ['URS-003', 'URS-004']), 'ra': ra(riesgos), 'poq': proto_doc(tcs)}


def test_riesgo_solo_de_requisitos_excluidos_no_cuenta_ni_como_mitigado_ni_como_hueco():
    d = docs_base([('RA-001', 'URS-001', {}), ('RA-002', 'URS-003', {'alcance': FUERA}), ('RA-003', 'URS-001, URS-003', {})],
                  [tc('TC-OQ-001', ['URS-001'], ra='RA-001'), tc('TC-OQ-002', ['URS-002'], ra='RA-003')])
    r = tracer.analyze(d, None)
    s = r['stats']
    assert (s.risksTotal, s.risksMitigated, s.unmitigatedRisks) == (2, 2, [])
    assert r['riesgosFueraDeAlcance'] == {'cantidad': 1, 'ids': ['RA-002']}
    assert '2 riesgos mitigados' in r['summary'] and '1 riesgos fuera del alcance' in r['summary']


def test_el_riesgo_excluido_con_un_caso_tampoco_cuenta_como_mitigado():
    d = docs_base([('RA-001', 'URS-001', {}), ('RA-002', 'URS-003', {})],
                  [tc('TC-OQ-001', ['URS-001'], ra='RA-001'), tc('TC-OQ-002', ['URS-002'], ra='RA-002')])
    r = tracer.analyze(d, None)
    assert (r['stats'].risksTotal, r['stats'].risksMitigated) == (1, 1)
    assert r['riesgosFueraDeAlcance']['ids'] == ['RA-002']


def test_riesgo_ligado_a_un_requisito_en_alcance_sin_caso_sigue_siendo_hueco():
    d = docs_base([('RA-001', 'URS-001', {}), ('RA-003', 'URS-001, URS-003', {})], [tc('TC-OQ-001', ['URS-001'], ra='RA-001')])
    r = tracer.analyze(d, None)
    assert r['stats'].unmitigatedRisks == ['RA-003'] and r['stats'].risksTotal == 2 and r['riesgosFueraDeAlcance']['cantidad'] == 0


def test_riesgo_sin_requisitos_declarados_cuenta_como_siempre():
    d = docs_base([('RA-001', '', {})], [])
    r = tracer.analyze(d, None)
    assert r['stats'].unmitigatedRisks == ['RA-001'] and r['riesgosFueraDeAlcance']['cantidad'] == 0


def test_sin_excluidos_nada_cambia():
    r = tracer.analyze({'urs': urs_doc(['URS-001']), 'ra': ra([('RA-001', 'URS-001', {})]), 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'], ra='RA-001')])}, None)
    assert (r['stats'].risksTotal, r['stats'].risksMitigated) == (1, 1) and r['riesgosFueraDeAlcance'] == {'cantidad': 0, 'ids': []}
    assert '1 riesgos mitigados' in r['summary'] and 'fuera del alcance' not in r['summary']


def _textos(r):
    return ' | '.join(c.issue for c in r['coherence'])


def test_el_ra_marca_fuera_del_alcance_pero_un_requisito_sigue_en_alcance_avisa():
    d = docs_base([('RA-001', 'URS-001', {'alcance': FUERA})], [tc('TC-OQ-001', ['URS-001'], ra='RA-001')])
    r = tracer.analyze(d, None)
    t = _textos(r)
    assert 'RA-001' in t and 'URS-001' in t and 'en alcance' in t
    # la declaracion del RA no saca el riesgo del universo: el que decide es el URS
    assert r['stats'].risksTotal == 1


def test_todos_los_requisitos_excluidos_pero_el_ra_no_lo_marca_avisa():
    d = docs_base([('RA-002', 'URS-003', {})], [])
    t = _textos(tracer.analyze(d, None))
    assert 'RA-002' in t and 'URS-003' in t and FUERA in t


def test_ra_y_urs_coinciden_no_avisa():
    d = docs_base([('RA-002', 'URS-003', {'alcance': FUERA}), ('RA-001', 'URS-001', {})], [tc('TC-OQ-001', ['URS-001'], ra='RA-001')])
    assert 'RA-00' not in _textos(tracer.analyze(d, None))


def test_el_pack_expone_los_riesgos_fuera_del_alcance_y_no_los_pide_sin_caso():
    docs = {'URS': urs_con_excluidos(['URS-001', 'URS-002'], ['URS-003']), 'RA': ra([('RA-001', 'URS-001', {}), ('RA-002', 'URS-003', {})]),
            'POQ': proto_doc([tc('TC-OQ-001', ['URS-001'], ra='RA-001')])}
    p = coherence_pack.build_coherence_pack(docs, 'p', 'MTR')
    assert p['validReferenceIds']['outOfScopeRaIds'] == ['RA-002'] and p['coverage']['raOutOfScope'] == ['RA-002']
    assert p['coverage']['raWithoutTc'] == []
    assert 'RA-002' in p['validReferenceIds']['allRaIds']          # sigue siendo un id valido (la secuencia no se rompe)
    assert coherence_pack.build_coherence_pack({'URS': urs_doc(['URS-001'])}, 'p', 'MTR')['coverage']['raOutOfScope'] == []
