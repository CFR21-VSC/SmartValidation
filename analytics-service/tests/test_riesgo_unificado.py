"""Escala de riesgo unica para IRA, HLRA y EVRA: los documentos existentes (v1) no cambian.

Las reglas v1 estan reescritas aca de forma independiente (no importan nada del motor) para fijar
lo que declaran HOY los documentos de ejemplo. Si el motor las cambia por error, estas pruebas fallan.
"""
import json
import os

import pytest

from app import tracer, coherence_pack as cp, cascade_checker as cc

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
    assert len(res['coherence']) == 55          # las 55 advertencias de raScore de OQ/PQ ya conocidas
    assert all(c.tcId and '-IQ-' not in c.tcId for c in res['coherence'])
    assert len(cc.check_cascade(docs)) == 6
    assert not any('IRO' in i.issue for i in cc.check_cascade(docs))
    pack = cp.build_coherence_pack(docs, 'p', 'PIQ')
    assert pack['isClean'] is True and pack['blockingIssues'] == []
