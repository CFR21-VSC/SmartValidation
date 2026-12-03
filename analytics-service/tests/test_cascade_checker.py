"""Caracterizacion de app/cascade_checker.py (coherencia entre documentos consecutivos)."""
import pytest

from app import cascade_checker as cc


def _doc(gamp=None, sistema=None, version=None, code=None):
    d = {'document': {}, 'package': {}, 'secciones': []}
    if gamp:
        d['document']['gampCategory'] = f'GAMP {gamp}'
    if code:
        d['document']['code'] = code
    if sistema:
        d['package']['systemName'] = sistema
    if version:
        d['package']['systemVersion'] = version
    return d


def _textos(issues):
    return [(i.fromDoc, i.toDoc, i.severity) for i in issues]


def test_fixtures_observaciones_actuales(docs_min):
    issues = cc.check_cascade(docs_min)
    pares = [(i.fromDoc, i.toDoc) for i in issues]
    assert pares == [('HLRA', 'VP'), ('HLRA', 'VP'), ('VP', 'URS'), ('VP', 'URS'), ('URS', 'RA'), ('URS', 'POQ')]
    assert any('45 requerimientos' in i.issue and 'tiene 55' in i.issue for i in issues)


def test_sin_documentos_no_hay_observaciones():
    assert cc.check_cascade({}) == []


def test_gamp_distinta_entre_hlra_y_vp_es_critica():
    issues = cc.check_cascade({'hlra': _doc(gamp=4), 'vp': _doc(gamp=5)})
    assert ('HLRA', 'VP', 'CRITICO') in _textos(issues)


def test_misma_gamp_no_genera_observacion():
    assert cc.check_cascade({'urs': _doc(gamp=4), 'ra': _doc(gamp=4)}) == []


def test_version_distinta_entre_vp_y_urs_es_mayor():
    issues = cc.check_cascade({'vp': _doc(version='1.0'), 'urs': _doc(version='2.0')})
    assert ('VP', 'URS', 'MAYOR') in _textos(issues)


@pytest.mark.xfail(strict=True, reason='A2: claves en MAYUSCULA se ignoran en silencio y devuelve "sin observaciones"')
def test_claves_en_mayuscula_dan_las_mismas_observaciones(docs_min, docs_may):
    a = cc.check_cascade(docs_min)
    b = cc.check_cascade(docs_may)
    assert [i.model_dump() for i in b] == [i.model_dump() for i in a]


@pytest.mark.xfail(strict=True, reason='A2: claves en MAYUSCULA se ignoran en silencio')
def test_gamp_distinta_con_claves_en_mayuscula():
    issues = cc.check_cascade({'HLRA': _doc(gamp=4), 'VP': _doc(gamp=5)})
    assert ('HLRA', 'VP', 'CRITICO') in _textos(issues)
