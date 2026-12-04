"""Paso 3.2 (1): un documento con forma imposible se saltea; el resto se analiza. Datos ficticios."""
import pytest

from app import motor, tracer
from app.cascade_checker import check_cascade
from app.coherence_pack import build_coherence_pack
from app.documentos import sanear
from helpers import proto_doc, ra_doc, tc, urs_doc

ROTOS = {'urs': 'esto no es un documento', 'ra': None, 'mtr': 42, 'poq': {'secciones': 'texto'},
         'piq': {'secciones': [None, 5, {'tcs': 'x'}, {'filas': 'x'}, {'tcs': [None, 3]}]}, 'vp': [1, 2, 3],
         'hlra': {'package': [], 'document': 'x', 'secciones': [{'filas': 7, 'bloques': 3, 'items': 'x', 'riesgos': 4}]},
         'ira': {'secciones': [{'filas': [None, 4, 'x']}]}, 'evra': {'secciones': [{'tipo': 'tabla-riesgos', 'riesgos': 9}]}}


def test_sanear_descarta_lo_que_no_es_documento_y_lo_anota():
    limpio, omitidos = sanear(ROTOS)
    assert 'urs' not in limpio and 'vp' not in limpio and 'mtr' not in limpio
    assert sorted(omitidos) == ['mtr', 'urs', 'vp']      # None y {} cuentan como ausentes, sin aviso
    assert limpio['poq']['secciones'] == []


@pytest.mark.parametrize('fn', [
    lambda d: tracer.analyze(d, None), check_cascade, lambda d: build_coherence_pack(d, 'p', 'URS'),
    lambda d: build_coherence_pack(d, 'p', 'POQ'),
], ids=['tracer', 'cascada', 'pack-urs', 'pack-poq'])
def test_los_modulos_no_caen_con_documentos_rotos(fn):
    fn(ROTOS)
    fn({k.upper(): v for k, v in ROTOS.items()})


def test_un_documento_roto_no_pierde_el_analisis_de_los_buenos():
    docs = {'urs': urs_doc(['URS-001', 'URS-002']), 'ra': [1, 2], 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'])])}
    r = tracer.analyze(docs, None)
    assert r['stats'].orphanedURS == ['URS-002']
    p = build_coherence_pack(docs, 'p', '')
    assert p['idInventory']['URS']['existing'] == ['URS-001', 'URS-002']


def test_motor_anota_el_documento_salteado_en_las_notas_existentes():
    est, r = motor.responder('POST', '/analyze', {'projectId': 'p', 'documents': {
        'urs': urs_doc(['URS-001']), 'ra': [1, 2], 'vp': 'texto'}})
    assert est == 200
    notas = r['coherenciaPaquete']['notas']
    assert any('"ra"' in n and 'salte' in n for n in notas) and any('vp' in n for n in notas)
    est, _ = motor.responder('POST', '/coherence-pack', {'projectId': 'p', 'documents': ROTOS})
    assert est == 200


def test_documento_valido_no_cambia_ni_anota():
    docs = {'urs': urs_doc(['URS-001']), 'ra': ra_doc([('RA-001', 'URS-001', 1, 1, 1)])}
    assert sanear(docs)[1] == []
    est, r = motor.responder('POST', '/analyze', {'projectId': 'p', 'documents': docs})
    assert not any('salte' in n for n in r['coherenciaPaquete']['notas'])
