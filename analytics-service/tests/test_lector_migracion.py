"""Diferencias de conducta de la migracion de tracer.py a la vista del lector (paso 3.3).

Con los fixtures y los casos dorados la salida del motor no cambia (tests/comparar_volcado.py); estas pruebas fijan
las unicas diferencias, cada una un error de lectura del codigo anterior.
"""
from app import coherencia_paquete, motor, tracer
from helpers import mtr_doc, proto_doc, tc, urs_doc


def _analizar(documents):
    estado, r = motor.responder('POST', '/analyze', {'projectId': 'P', 'documents': documents})
    assert estado == 200
    return r


def test_tracer_lee_un_urs_escrito_como_objeto():
    """Antes: el tracer ignoraba las filas-objeto del URS (el pack si las contaba): un requisito escrito como
    objeto no aparecia en la matriz ni como hueco. Ahora los dos lo leen."""
    doc = {'secciones': [{'tipo': 'tabla', 'filas': [{'ursId': 'URS-001'}, {'id': 'URS-002'}]}]}
    assert [r['ursId'] for r in tracer._extract_urs_rows(doc)] == ['URS-001', 'URS-002']
    r = _analizar({'urs': doc})
    assert [m['ursId'] for m in r['matrix']] == ['URS-001', 'URS-002']


def test_tracer_lee_ursVinculados_de_un_riesgo():
    """Antes: el RA con `ursVinculados` (alias que el pack ya aceptaba) quedaba sin URS en el tracer."""
    doc = {'secciones': [{'tipo': 'tabla-fmea', 'filas': [
        {'id': 'RA-001', 'ursVinculados': 'URS-001', 'S': 3, 'P': 2, 'D': 2}]}]}
    assert tracer._extract_ra_risks(doc)['RA-001']['ursIds'] == ['URS-001']


def test_mtr_con_celdas_nulas_no_cuenta_como_cubierta():
    """Antes: `tcOq: null` se leia como el texto "None" y la MTR daba el URS por cubierto."""
    mtr = {'secciones': [{'tipo': 'tabla-trazabilidad', 'filas': [{'ursId': 'URS-001', 'tcIq': None, 'tcOq': None}]}]}
    filas = tracer._extract_mtr_rows(mtr)
    assert filas == [{'ursId': 'URS-001', 'tcIQ': '—', 'tcOQ': '—', 'tcPQ': '—'}]
    r = _analizar({'urs': urs_doc(['URS-001']), 'mtr': mtr})
    assert r['traceability']['orphanedURS'] == ['URS-001']
    assert 'None' not in ' '.join(g['description'] for g in r['gaps'])


def test_la_verificacion_de_la_mtr_corre_aunque_otro_documento_este_roto():
    """Antes: con un documento de forma imposible, `verificar_mtr` fallaba (AttributeError) y se salteaba."""
    docs = {'mtr': mtr_doc([('URS-001', '—', 'TC-OQ-009', '—')]), 'poq': proto_doc([tc('TC-OQ-001', ['URS-001'])]),
            'piq': {'secciones': [None, 5, {'tcs': 'x'}, {'filas': 'x'}]}}
    v = coherencia_paquete.verificar(docs)
    assert 'MTR contra vinculos' in v['alcance']['verificado']
    assert any(h['tipo'] == 'mtr-cita-tc-inexistente' for h in v['hallazgos'])


def test_la_lectura_de_un_tc_de_iq_conserva_su_componente():
    docs = {'ira': {'document': {'escalaRiesgo': 'v2'}, 'secciones': [{'tipo': 'tabla-componentes-ira', 'filas': [
        {'id': 'COMP-001', 'S': 3, 'P': 2, 'D': 2}]}]},
        'piq': {'secciones': [{'tipo': 'tabla-test-case', 'tcs': [
            {'tcId': 'TC-IQ-001', 'componente': 'COMP-001', 'nivel': 'BAJO', 'raScore': 99}]}]}}
    r = _analizar(docs)
    assert any('raScore 99' in c['issue'] and 'COMP-001' in c['issue'] for c in r['coherenceIssues'])


# ── coherence_pack: misma lectura que antes, ahora con la vista (sin diferencias de conducta) ─────────────────

def _pack(documents, para=''):
    estado, r = motor.responder('POST', '/coherence-pack', {'projectId': 'P', 'documents': documents, 'generatingFor': para})
    assert estado == 200
    return r


def test_pack_lee_las_formas_historicas_de_cada_lista():
    docs = {
        'URS': {'secciones': [{'filas': [['URS-001', 's', 'd', 'M', 'A'], {'ursId': 'URS-002'}, {'id': 'URS-NF-001'}]}]},
        'FRS': {'secciones': [{'filas': [['FRS-001'], {'frsId': 'FRS-002'}, {'id': 'FRS-IF-001'}]}]},
        'RA': {'secciones': [{'filas': [{'id': 'RA-001', 'ursVinculados': 'URS-001'}, ['RA-002', 'URS-002 | URS-001', 'ALTO'],
                                         ['RA-003']]}]},
        'IRA': {'secciones': [{'filas': [{'id': 'COMP-001'}, ['COMP-002']]}]},
        'POQ': {'secciones': [{'tcs': [{'tcId': 'tc-oq-1', 'ursId': 'urs 1', 'raId': 'ra-1'}]}]},
    }
    p = _pack(docs)
    inv = p['idInventory']
    assert inv['URS']['existing'] == ['URS-001', 'URS-002'] and inv['URS-NF']['existing'] == ['URS-NF-001']
    assert inv['FRS']['existing'] == ['FRS-001', 'FRS-002'] and inv['FRS-IF']['existing'] == ['FRS-IF-001']
    assert inv['RA']['existing'] == ['RA-001', 'RA-002', 'RA-003']
    assert inv['COMP']['existing'] == ['COMP-001', 'COMP-002']
    assert p['validReferenceIds']['raUrsLinks'] == {'RA-001': ['URS-001'], 'RA-002': ['URS-002', 'URS-001']}
    assert p['coverage']['ursWithOQ'] == ['URS-001'] and p['coverage']['raWithTc'] == ['RA-001']
    assert {w['raw'] for w in p['idWarnings']} == {'tc-oq-1'}


def test_pack_toma_los_riesgos_del_hlra_como_hasta_ahora():
    p = _pack({'HLRA': {'secciones': [{'filas': [['RA-001', 'x']]}]}})
    assert p['idInventory']['RA']['existing'] == ['RA-001']
