"""Escala de riesgo unica para IRA, HLRA y EVRA: los documentos existentes (v1) no cambian.

Las reglas v1 estan reescritas aca de forma independiente (no importan nada del motor) para fijar
lo que declaran HOY los documentos de ejemplo. Si el motor las cambia por error, estas pruebas fallan.
"""
import json
import os

import pytest

from app import tracer, coherence_pack as cp, cascade_checker as cc
from helpers import proto_doc

_FIX = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     '..', '..', 'SMART_Validation', 'tests', 'fixtures'))


def _cargar(nombre):
    with open(os.path.join(_FIX, nombre), encoding='utf-8') as fh:
        return json.load(fh)


def _fixtures():
    docs = {}
    for n in os.listdir(_FIX):
        if n.endswith('-drp-sis-001.json'):
            docs[n.split('-')[0]] = _cargar(n)
    return docs


# ── Reglas v1 de referencia (las de hoy) ─────────────────────────────────────

def _ira_v1(p, g, i):
    n = p * g * i
    return n, ('BAJO' if n <= 4 else 'MEDIO' if n <= 8 else 'ALTO')


def _iro_v1(valores):
    n = 1
    for v in valores:
        n *= v
    return n, ('BAJO' if n <= 50 else 'MEDIO' if n <= 200 else 'ALTO')


_MATRIZ_EVRA_V1 = {   # (probabilidad, severidad) -> riesgo
    ('Alta', 'Baja'): 'Medio', ('Alta', 'Media'): 'Alto', ('Alta', 'Alta'): 'Alto',
    ('Media', 'Baja'): 'Bajo', ('Media', 'Media'): 'Medio', ('Media', 'Alta'): 'Alto',
    ('Baja', 'Baja'): 'Bajo', ('Baja', 'Media'): 'Bajo', ('Baja', 'Alta'): 'Medio',
}


def _filas_componentes(ira):
    return [f for s in ira['secciones'] if s['tipo'] == 'tabla-componentes-ira'
            for f in s['filas'] if 'id' in f]


# ── v1 intacto: lo que declaran los documentos de ejemplo ────────────────────

def test_ira_v1_fixture_indices_y_profundidad():
    ira, piq = _cargar('ira-drp-sis-001.json'), _cargar('piq-drp-sis-001.json')
    comps = {f['id']: _ira_v1(f['P'], f['G'], f['I']) for f in _filas_componentes(ira)}
    alcance = [f for s in ira['secciones'] if s['tipo'] == 'tabla-alcance-piq' for f in s['filas']]
    assert len(comps) == 16 and len(alcance) == 12
    for f in alcance:
        assert comps[f['compId']][0] == f['ira']
    prof = {'BAJO': 'Básica', 'MEDIO': 'Estándar', 'ALTO': 'Exhaustiva'}
    for s in piq['secciones']:
        for t in s.get('tcs', []):
            if t.get('raScore') is None:
                continue
            ind, niv = comps[t['componente']]
            assert t['raScore'] == ind, t['tcId']
            assert t['profundidad'] == prof[niv], t['tcId']


def test_hlra_v1_fixture_iro_y_nivel():
    h = _cargar('hlra-drp-sis-001.json')
    fac = next(s for s in h['secciones'] if s['tipo'] == 'formula-rai')['factores']
    caja = next(s for s in h['secciones'] if s['tipo'] == 'box-resultado-rai')
    iro, niv = _iro_v1([f['valor'] for f in fac])
    assert (iro, niv) == (32, 'BAJO') and caja['nivel'].upper() == 'BAJO'
    assert caja['calculo'].rstrip().endswith('= 32')
    assert cc._iro_from_factores(h) == 32


def test_evra_v1_fixture_matriz():
    e = _cargar('evra-planilla-estabilidad.json')
    riesgos = next(s for s in e['secciones'] if s['tipo'] == 'tabla-riesgos')['riesgos']
    assert len(riesgos) == 8
    for r in riesgos:
        assert _MATRIZ_EVRA_V1[(r['probabilidad'], r['severidad'])] == r['riesgoInherente'], r['id']


def test_motor_sobre_los_ejemplos_no_agrega_falsas_alarmas():
    docs = _fixtures()
    res = tracer.analyze(docs, None)
    assert res['blocking'] == []
    # Las 55 advertencias de raScore de OQ/PQ ya conocidas, mas 17 requisitos en alcance que la matriz del RA de ejemplo no
    # traza a ningun riesgo (13 funcionales MAYOR y 4 no funcionales MENOR): hallazgo real del modelo, no falsa alarma.
    sin_riesgo = [c for c in res['coherence'] if c.docType == 'RA' and 'sin riesgo en el RA' in c.issue]
    assert len(sin_riesgo) == 17 and sorted(c.severity for c in sin_riesgo) == ['MAYOR'] * 13 + ['MENOR'] * 4
    resto = [c for c in res['coherence'] if c not in sin_riesgo]
    assert len(resto) == 55
    assert all(c.tcId and '-IQ-' not in c.tcId for c in resto)
    assert len(cc.check_cascade(docs)) == 6
    assert not any('IRO' in i.issue for i in cc.check_cascade(docs))
    pack = cp.build_coherence_pack(docs, 'p', 'PIQ')
    assert pack['isClean'] is True and pack['blockingIssues'] == []


# ══════════════════════════════════════════════════════════════════════════════
# Escala unica v2 para IRA, HLRA y EVRA
# ══════════════════════════════════════════════════════════════════════════════
from app.riesgo import (clasificar_riesgo, componentes_ira, leer_hlra, riesgos_evra, nivel_declarado,
                        riesgos_fuera_de_escala)

# Casos borde de la escala: [S, P, D, indice, nivel]. Los mismos para los tres documentos.
BORDES_V2 = [
    (2, 2, 2, 8, 'BAJO'), (3, 3, 1, 9, 'MEDIO'),          # 8 / 9
    (3, 3, 2, 18, 'MEDIO'), (5, 2, 2, 20, 'ALTO'),        # 18 / 20
    (5, 1, 1, 5, 'MEDIO'), (5, 1, 2, 10, 'MEDIO'),        # S = 5 nunca BAJO
    (4, 1, 2, 8, 'BAJO'), (5, 3, 3, 45, 'ALTO'), (1, 1, 1, 1, 'BAJO'),
]


def ira_doc(filas, escala=None):
    doc = {'document': {'escalaRiesgo': escala} if escala else {},
           'secciones': [{'tipo': 'tabla-componentes-ira', 'filas': [{'subheader': 'SOFTWARE'}] + filas}]}
    return doc


def comp(cid, **kw):
    return {'id': cid, 'tipo': 'Software', 'componente': 'C', **kw}


def hlra_doc(escala, factores, nivel=None):
    doc = {'document': {'escalaRiesgo': escala} if escala else {},
           'secciones': [{'tipo': 'formula-rai', 'factores': factores},
                         {'tipo': 'box-resultado-rai', 'nivel': nivel or ''}]}
    return doc


def spd(s, p, d):
    return [{'var': 'S', 'valor': s}, {'var': 'P', 'valor': p}, {'var': 'D', 'valor': d}]


def evra_doc(escala, riesgos):
    return {'document': {'escalaRiesgo': escala} if escala else {},
            'secciones': [{'tipo': 'tabla-riesgos', 'riesgos': riesgos}]}


# ── IRA ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('s,p,d,indice,nivel', BORDES_V2)
def test_ira_v2_bordes(s, p, d, indice, nivel):
    c = componentes_ira(ira_doc([comp('COMP-SW-01', S=s, P=p, D=d)], 'v2'))['COMP-SW-01']
    assert (c['indice'], c['nivel'], c['fueraDeRango']) == (indice, nivel, [])
    # y es exactamente la misma funcion que usa el RA
    assert c['nivel'] == clasificar_riesgo(s, p, d, 'v2')['nivel']


@pytest.mark.parametrize('p,g,i,indice,nivel', [
    (1, 2, 2, 4, 'BAJO'), (1, 1, 5, None, None),
    (1, 1, 3, 3, 'BAJO'), (1, 2, 3, 6, 'MEDIO'), (2, 2, 2, 8, 'MEDIO'), (3, 2, 2, 12, 'ALTO'),
    (2, 2, 3, 12, 'ALTO'), (3, 3, 3, 27, 'ALTO'), (1, 1, 1, 1, 'BAJO'), (2, 2, 1, 4, 'BAJO'), (1, 3, 2, 6, 'MEDIO'),
])
def test_ira_v1_intacto(p, g, i, indice, nivel):
    c = componentes_ira(ira_doc([comp('COMP-SW-01', P=p, G=g, I=i)]))['COMP-SW-01']
    assert (c['indice'], c['nivel']) == (indice, nivel)


def test_ira_v1_corte_4_5_y_8_9_de_toda_la_escala():
    for p in (1, 2, 3):
        for g in (1, 2, 3):
            for i in (1, 2, 3):
                c = componentes_ira(ira_doc([comp('COMP-SW-01', P=p, G=g, I=i)]))['COMP-SW-01']
                assert c['nivel'] == _ira_v1(p, g, i)[1]


@pytest.mark.parametrize('fila,esc', [
    ({'S': 6, 'P': 1, 'D': 1}, 'v2'), ({'S': 3, 'P': 4, 'D': 1}, 'v2'), ({'S': 3, 'P': 1}, 'v2'),
    ({'P': 1, 'G': 4, 'I': 1}, None), ({'P': 1, 'G': 1}, None), ({'S': 5, 'P': 1, 'D': 1}, None),
])
def test_ira_fuera_de_escala_bloquea(fila, esc):
    doc = ira_doc([comp('COMP-SW-01', **fila)], esc)
    res = tracer.analyze({'ira': doc}, None)
    assert [b['tipo'] for b in res['blocking']] == ['riesgo_fuera_de_escala'] * len(res['blocking']) and res['blocking']
    assert all(b['documento'] == 'IRA' and b['valor'].startswith('COMP-SW-01') for b in res['blocking'])
    pack = cp.build_coherence_pack({'IRA': doc}, 'p', 'PIQ')
    assert pack['isClean'] is False and any(b['tipo'] == 'riesgo_fuera_de_escala' for b in pack['blockingIssues'])


def _piq(tcs):
    return proto_doc(tcs)


def _tc_iq(tc_id, comp_id, ra_score, prof):
    return {'tcId': tc_id, 'componente': comp_id, 'raScore': ra_score, 'profundidad': prof, 'ursVinculados': []}


def test_iq_v2_consistente_no_avisa():
    ira = ira_doc([comp('COMP-SW-01', S=5, P=2, D=2), comp('COMP-SW-02', S=3, P=3, D=1), comp('COMP-SW-03', S=2, P=2, D=2)], 'v2')
    piq = _piq([_tc_iq('TC-IQ-001', 'COMP-SW-01', 20, 'Exhaustiva'), _tc_iq('TC-IQ-002', 'COMP-SW-02', 9, 'Estándar'),
                _tc_iq('TC-IQ-003', 'COMP-SW-03', 8, 'Básica')])
    assert tracer.analyze({'ira': ira, 'piq': piq}, None)['coherence'] == []


def test_iq_v2_raScore_distinto_del_indice_del_componente():
    ira = ira_doc([comp('COMP-SW-01', S=5, P=2, D=2)], 'v2')
    piq = _piq([_tc_iq('TC-IQ-001', 'COMP-SW-01', 27, 'Exhaustiva')])
    co = tracer.analyze({'ira': ira, 'piq': piq}, None)['coherence']
    assert len(co) == 1 and co[0].severity == 'MENOR' and '27' in co[0].issue and '20' in co[0].issue


def test_iq_v1_raScore_distinto_del_indice_del_componente():
    ira = ira_doc([comp('COMP-SW-01', P=3, G=3, I=3)])
    piq = _piq([_tc_iq('TC-IQ-001', 'COMP-SW-01', 18, 'Exhaustiva')])
    co = tracer.analyze({'ira': ira, 'piq': piq}, None)['coherence']
    assert len(co) == 1 and co[0].severity == 'MENOR' and 'escala v1' in co[0].issue


@pytest.mark.parametrize('escala,comp_kw,ra_score,prof,hay', [
    ('v2', {'S': 5, 'P': 2, 'D': 2}, 20, 'Estándar', True),     # ALTO con prueba Estandar
    ('v2', {'S': 3, 'P': 3, 'D': 1}, 9, 'Básica', True),        # MEDIO con prueba Basica
    ('v2', {'S': 5, 'P': 1, 'D': 1}, 5, 'Básica', True),        # S=5 con indice 5: MEDIO, no BAJO
    ('v2', {'S': 3, 'P': 3, 'D': 1}, 9, 'Exhaustiva', False),   # mas profundidad no es defecto
    (None, {'P': 3, 'G': 3, 'I': 1}, 9, 'Estándar', True),      # v1: 9 es ALTO
    (None, {'P': 2, 'G': 2, 'I': 2}, 8, 'Estándar', False),     # v1: 8 es MEDIO
])
def test_iq_profundidad_por_nivel_del_componente(escala, comp_kw, ra_score, prof, hay):
    ira = ira_doc([comp('COMP-SW-01', **comp_kw)], escala)
    piq = _piq([_tc_iq('TC-IQ-001', 'COMP-SW-01', ra_score, prof)])
    co = tracer.analyze({'ira': ira, 'piq': piq}, None)['coherence']
    assert bool(co) is hay
    if hay:
        assert co[0].severity == 'MAYOR' and 'insuficiente' in co[0].issue


def test_cascada_piq_con_otra_escala_que_el_ira():
    ira = {'document': {'escalaRiesgo': 'v2'}, 'secciones': []}
    assert any('Escala de riesgo diferente' in i.issue for i in cc._check_ira_piq(ira, {'document': {}, 'secciones': []}))
    piq = {'document': {'escalaRiesgo': 'v2'}, 'secciones': []}
    assert not any('Escala' in i.issue for i in cc._check_ira_piq(ira, piq))
    assert not any('Escala' in i.issue for i in cc._check_ira_piq({'secciones': []}, {'secciones': []}))   # ambos v1


# ── HLRA ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('s,p,d,indice,nivel', BORDES_V2)
def test_hlra_v2_bordes(s, p, d, indice, nivel):
    r = leer_hlra(hlra_doc('v2', spd(s, p, d)))
    assert (r['indice'], r['nivel'], r['fueraDeRango']) == (indice, nivel, [])
    assert r['nivel'] == clasificar_riesgo(s, p, d, 'v2')['nivel']


def test_hlra_v2_ignora_las_entradas_descriptivas_y_el_orden():
    doc = hlra_doc('v2', [{'var': 'D', 'valor': 2}, {'var': 'S', 'valor': 4}, {'var': 'P', 'valor': 2}])
    doc['secciones'][0]['entradas'] = [{'factor': 'GAMP', 'nivel': 'Alto', 'valor': 3}]
    assert leer_hlra(doc)['indice'] == 16
    assert cc._iro_from_factores(doc) == 16


@pytest.mark.parametrize('valores,iro,nivel', [
    ([1, 1, 1, 1, 1, 1], 1, 'BAJO'), ([2, 1, 2, 2, 2, 2], 32, 'BAJO'), ([2, 2, 2, 2, 2, 2], 64, 'MEDIO'),
    ([3, 3, 3, 3, 1, 2], 162, 'MEDIO'), ([3, 3, 3, 3, 3, 1], 243, 'ALTO'), ([3, 3, 3, 3, 2, 1], 162, 'MEDIO'),
    ([2, 2, 2, 2, 3, 1], 48, 'BAJO'), ([3, 3, 3, 2, 2, 2], 216, 'ALTO'), ([1, 1, 1, 1, 1, 3], 3, 'BAJO'),
    ([3, 3, 3, 2, 1, 1], 54, 'MEDIO'), ([3, 3, 3, 3, 3, 3], 729, 'ALTO'),
])
def test_hlra_v1_intacto(valores, iro, nivel):
    r = leer_hlra(hlra_doc(None, [{'var': 'x', 'valor': v} for v in valores]))
    assert (r['indice'], r['nivel']) == (iro, nivel) == (_iro_v1(valores)[0], _iro_v1(valores)[1])


def test_hlra_v1_declarado_inconsistente_no_genera_alarma():
    # En documentos anteriores el nivel escrito a mano ("Bajo-Medio" para 32) no se contrasta.
    doc = hlra_doc(None, [{'var': 'x', 'valor': v} for v in (2, 1, 2, 2, 2, 2)], 'BAJO-MEDIO')
    assert tracer.analyze({'hlra': doc}, None)['coherence'] == []


def test_hlra_v2_nivel_declarado_distinto_avisa():
    doc = hlra_doc('v2', spd(3, 3, 2), 'ALTO')               # 18 = MEDIO
    co = tracer.analyze({'hlra': doc}, None)['coherence']
    assert len(co) == 1 and co[0].docType == 'HLRA' and 'MEDIO' in co[0].issue
    assert tracer.analyze({'hlra': hlra_doc('v2', spd(3, 3, 2), 'Medio')}, None)['coherence'] == []


@pytest.mark.parametrize('factores,esc', [
    (spd(6, 1, 1), 'v2'), (spd(1, 4, 1), 'v2'), ([{'var': 'S', 'valor': 3}, {'var': 'P', 'valor': 1}], 'v2'),
    ([{'var': 'x', 'valor': 4}] + [{'var': 'x', 'valor': 1}] * 5, None), (spd(5, 1, 1), None),
])
def test_hlra_fuera_de_escala_bloquea(factores, esc):
    doc = hlra_doc(esc, factores)
    res = tracer.analyze({'hlra': doc}, None)
    assert res['blocking'] and all(b['tipo'] == 'riesgo_fuera_de_escala' and b['documento'] == 'HLRA' for b in res['blocking'])
    assert cp.build_coherence_pack({'HLRA': doc}, 'p', 'RA')['isClean'] is False


def test_hlra_cascada_iro_v2_se_compara_con_el_vp():
    hlra = hlra_doc('v2', spd(3, 3, 2))
    vp = {'secciones': [{'filas': [{'campo': 'IRO Calculado', 'valor': 'IRO 16 nivel MEDIO'}]}]}
    assert any('IRO inconsistente' in i.issue for i in cc._check_hlra_vp(hlra, vp, {}))
    vp['secciones'][0]['filas'][0]['valor'] = 'IRO 18 nivel MEDIO'
    assert not any('IRO inconsistente' in i.issue for i in cc._check_hlra_vp(hlra, vp, {}))


# ── EVRA ─────────────────────────────────────────────────────────────────────

def r2(rid='R-001', s=3, p=2, d=2, pr=None, dr=None, ri=None, rr=None):
    out = {'id': rid, 'severidad': s, 'probabilidad': p, 'detectabilidad': d}
    if pr is not None:
        out['probabilidadResidual'] = pr
    if dr is not None:
        out['detectabilidadResidual'] = dr
    if ri is not None:
        out['riesgoInherente'] = ri
    if rr is not None:
        out['riesgoResidual'] = rr
    return out


@pytest.mark.parametrize('s,p,d,indice,nivel', BORDES_V2)
def test_evra_v2_bordes(s, p, d, indice, nivel):
    r = riesgos_evra(evra_doc('v2', [r2(s=s, p=p, d=d)]))['R-001']
    assert (r['inherente']['indice'], r['inherente']['nivel'], r['fueraDeRango']) == (indice, nivel, [])
    assert r['inherente']['nivel'] == clasificar_riesgo(s, p, d, 'v2')['nivel']


def test_evra_v2_residual_no_reduce_la_severidad():
    r = riesgos_evra(evra_doc('v2', [r2(s=5, p=3, d=3, pr=1, dr=1)]))['R-001']
    assert r['inherente']['nivel'] == 'ALTO'
    assert (r['residual']['indice'], r['residual']['nivel']) == (5, 'MEDIO')     # S sigue siendo 5: nunca BAJO


@pytest.mark.parametrize('p,s,esperado', [
    ('Alta', 'Baja', 'MEDIO'), ('Alta', 'Media', 'ALTO'), ('Alta', 'Alta', 'ALTO'),
    ('Media', 'Baja', 'BAJO'), ('Media', 'Media', 'MEDIO'), ('Media', 'Alta', 'ALTO'),
    ('Baja', 'Baja', 'BAJO'), ('Baja', 'Media', 'BAJO'), ('Baja', 'Alta', 'MEDIO'),
    (' alta ', 'MEDIA', 'ALTO'),
])
def test_evra_v1_matriz_intacta(p, s, esperado):
    r = riesgos_evra(evra_doc(None, [{'id': 'R-001', 'probabilidad': p, 'severidad': s}]))['R-001']
    assert r['inherente']['nivel'] == esperado and r['fueraDeRango'] == []


def test_evra_v1_fixture_completo_sin_alarmas():
    e = _cargar('evra-planilla-estabilidad.json')
    r = riesgos_evra(e)
    assert len(r) == 8 and all(not x['fueraDeRango'] for x in r.values())
    assert all(nivel_declarado(x['declaradoInherente']) == x['inherente']['nivel'] for x in r.values())
    res = tracer.analyze({'evra': e}, None)
    assert res['blocking'] == [] and res['coherence'] == []


@pytest.mark.parametrize('riesgo,esc', [
    (r2(s=6), 'v2'), (r2(p=0), 'v2'), (r2(d=4), 'v2'), ({'id': 'R-001', 'severidad': 3, 'probabilidad': 2}, 'v2'),
    (r2(pr=4), 'v2'),
    ({'id': 'R-001', 'probabilidad': 'Muy alta', 'severidad': 'Alta'}, None), ({'id': 'R-001', 'probabilidad': 'Alta'}, None),
])
def test_evra_fuera_de_escala_bloquea(riesgo, esc):
    doc = evra_doc(esc, [riesgo])
    res = tracer.analyze({'evra': doc}, None)
    assert res['blocking'] and all(b['documento'] == 'EVRA' and b['valor'].startswith('R-001') for b in res['blocking'])
    assert cp.build_coherence_pack({'EVRA': doc}, 'p', 'EVPROT')['isClean'] is False


def test_evra_v2_nivel_declarado_distinto_y_residual_mayor():
    doc = evra_doc('v2', [r2(s=3, p=3, d=2, ri='ALTO', pr=1, dr=1, rr='BAJO')])     # 18 = MEDIO; residual 3 BAJO
    co = tracer.analyze({'evra': doc}, None)['coherence']
    assert [c.docType for c in co] == ['EVRA'] and 'inherente' in co[0].issue and co[0].severity == 'MAYOR'
    ok = evra_doc('v2', [r2(s=3, p=3, d=2, ri='MEDIO', pr=1, dr=1, rr='BAJO')])
    assert tracer.analyze({'evra': ok}, None)['coherence'] == []
    peor = evra_doc('v2', [r2(s=3, p=1, d=1, pr=3, dr=3)])
    co = tracer.analyze({'evra': peor}, None)['coherence']
    assert len(co) == 1 and 'residual' in co[0].issue


# ── Context Pack ─────────────────────────────────────────────────────────────

def test_pack_informa_la_escala_de_cada_documento_y_la_que_debe_declarar_el_siguiente():
    docs = {'RA': {'document': {'escalaRiesgo': 'v2'}, 'secciones': []},
            'IRA': ira_doc([comp('COMP-SW-01', S=3, P=2, D=2)], 'v2'),
            'HLRA': {'secciones': []}}
    pack = cp.build_coherence_pack(docs, 'p', 'PIQ')
    assert pack['riskScales'] == {'RA': 'v2', 'IRA': 'v2', 'HLRA': 'v1'}
    assert pack['generationConstraints']['escalaRiesgo'] == 'v2'
    assert cp.build_coherence_pack({'IRA': {'secciones': []}}, 'p', 'PIQ')['generationConstraints']['escalaRiesgo'] == 'v1'
    for nuevo in ('RA', 'IRA', 'HLRA', 'EVRA'):
        assert cp.build_coherence_pack(docs, 'p', nuevo)['generationConstraints']['escalaRiesgo'] == 'v2'


def test_ejemplos_siguen_limpios_con_la_escala_unificada():
    docs = _fixtures()
    pack = cp.build_coherence_pack(docs, 'p', 'PIQ')
    assert pack['isClean'] is True and pack['riskScales'] == {'RA': 'v1', 'IRA': 'v1', 'HLRA': 'v1'}
    assert pack['generationConstraints']['escalaRiesgo'] == 'v1'
