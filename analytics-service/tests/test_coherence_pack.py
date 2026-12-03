"""Caracterizacion de app/coherence_pack.py (inventario de ids, proximos ids, restricciones por tipo)."""
import pytest

from app import coherence_pack as cp
from helpers import urs_doc, ra_doc, proto_doc, tc


def _pack(docs, para=''):
    return cp.build_coherence_pack(docs, 'PRJ-TEST', para)


# ── Fixtures drp-sis-001 ─────────────────────────────────────────────────────

def test_fixtures_inventario_y_proximos_ids(docs_may):
    p = _pack(docs_may)
    inv = p['idInventory']
    esperado = {'URS': (50, 'URS-051'), 'URS-NF': (5, 'URS-NF-006'), 'RA': (24, 'RA-025'),
                'TC-IQ': (15, 'TC-IQ-016'), 'TC-OQ': (47, 'TC-OQ-048'), 'TC-PQ': (8, 'TC-PQ-009'),
                'FRS': (0, 'FRS-001'), 'FRS-IF': (0, 'FRS-IF-001')}
    for pref, (n, nxt) in esperado.items():
        assert (inv[pref]['count'], inv[pref]['nextId']) == (n, nxt), pref
        assert inv[pref]['gaps'] == [] and inv[pref]['duplicates'] == []
    assert p['isClean'] is True
    assert p['sequenceGaps'] == [] and p['referenceErrors'] == []


def test_fixtures_cobertura(docs_may):
    c = _pack(docs_may)['coverage']
    assert (len(c['ursWithIQ']), len(c['ursWithoutIQ'])) == (20, 35)
    assert (len(c['ursWithOQ']), len(c['ursWithoutOQ'])) == (54, 1)
    assert (len(c['ursWithPQ']), len(c['ursWithoutPQ'])) == (16, 39)
    assert (len(c['raWithTc']), c['raWithoutTc']) == (24, [])


def test_fixtures_ira_con_compid_no_se_inventaria_hoy(docs_may):
    # M6 (formato COMP sin decidir): el IRA de ejemplo usa compId "COMP-SW-01"; hoy el inventario queda vacio.
    inv = _pack(docs_may)['idInventory']['COMP']
    assert inv['count'] == 0 and inv['nextId'] == 'COMP-001'


# ── Secuencias con entradas minimas ──────────────────────────────────────────

def test_saltos_y_proximo_id():
    p = _pack({'URS': urs_doc(['URS-001', 'URS-003'])})
    inv = p['idInventory']['URS']
    assert inv['gaps'] == ['URS-002'] and inv['nextId'] == 'URS-004'
    assert p['isClean'] is False
    assert p['sequenceGaps'][0]['prefix'] == 'URS'


def test_duplicados_exactos():
    p = _pack({'URS': urs_doc(['URS-001', 'URS-002', 'URS-002'])})
    assert p['idInventory']['URS']['duplicates'] == ['URS-002']
    assert p['isClean'] is False


def test_referencia_a_urs_inexistente():
    docs = {'URS': urs_doc(['URS-001']), 'POQ': proto_doc([tc('TC-OQ-001', ['URS-001', 'URS-009'])])}
    errores = _pack(docs)['referenceErrors']
    assert any('URS-009' in e['issue'] for e in errores)


def test_cobertura_por_fase_y_ra():
    docs = {'URS': urs_doc(['URS-001', 'URS-002']),
            'RA': ra_doc([('RA-001', 'URS-001', 1, 1, 1)]),
            'POQ': proto_doc([tc('TC-OQ-001', ['URS-001'], 'RA-001')])}
    c = _pack(docs)['coverage']
    assert c['ursWithOQ'] == ['URS-001'] and c['ursWithoutOQ'] == ['URS-002']
    assert c['ursWithoutIQ'] == ['URS-001', 'URS-002']
    assert c['raWithTc'] == ['RA-001'] and c['raWithoutTc'] == []


# ── A2: contrato de claves y "sin datos" ─────────────────────────────────────

@pytest.mark.xfail(strict=True, reason="A2: contrato de mayusculas/minusculas y falta de aviso de 'sin datos' (0 de 0 = 100 %)")
def test_claves_en_minuscula_dan_el_mismo_inventario(docs_min, docs_may):
    a = _pack(docs_may)
    b = _pack(docs_min)
    assert b['idInventory'] == a['idInventory']
    assert b['coverage'] == a['coverage']


@pytest.mark.xfail(strict=True, reason="A2: contrato de mayusculas/minusculas y falta de aviso de 'sin datos' (0 de 0 = 100 %)")
def test_sin_documentos_reconocidos_lo_dice_explicitamente():
    p = _pack({'xyz': {'secciones': []}})
    assert p['noData'] is True
    assert p['note']


@pytest.mark.xfail(strict=True, reason="A2: contrato de mayusculas/minusculas y falta de aviso de 'sin datos' (0 de 0 = 100 %)")
def test_con_documentos_reconocidos_no_hay_sin_datos(docs_may):
    assert _pack(docs_may)['noData'] is False


# ── A4: restricciones por tipo de documento ──────────────────────────────────

_FASES = {
    'PIQ': 'TC-IQ', 'IIQ': 'TC-IQ', 'RIQ': 'TC-IQ',
    'POQ': 'TC-OQ', 'IOQ': 'TC-OQ', 'ROQ': 'TC-OQ',
    'PPQ': 'TC-PQ', 'IPQ': 'TC-PQ', 'RPQ': 'TC-PQ',
}


_PARAMS = [pytest.param(t, p, marks=pytest.mark.xfail(strict=True, reason='A4: IOQ cae en la rama de IQ y recibe TC-IQ'))
           if t == 'IOQ' else pytest.param(t, p) for t, p in sorted(_FASES.items())]


@pytest.mark.parametrize('tipo,prefijo', _PARAMS)
def test_tipos_de_protocolo_e_informe_reciben_la_fase_correcta(docs_may, tipo, prefijo):
    g = _pack(docs_may, tipo)['generationConstraints']
    assert g['tcPrefix'] == prefijo
    esperado = {'TC-IQ': 'TC-IQ-016', 'TC-OQ': 'TC-OQ-048', 'TC-PQ': 'TC-PQ-009'}[prefijo]
    assert g['nextTcId'] == esperado


@pytest.mark.xfail(strict=True, reason='A4: restricciones por tipo de documento equivocadas o incompletas')
def test_ioq_recibe_restricciones_de_oq(docs_may):
    g = _pack(docs_may, 'IOQ')['generationConstraints']
    assert g['tcPrefix'] == 'TC-OQ' and g['nextTcId'] == 'TC-OQ-048'
    assert g['lastTcId'] == 'TC-OQ-047'


@pytest.mark.xfail(strict=True, reason='A4: restricciones por tipo de documento equivocadas o incompletas')
def test_tipo_en_minuscula_se_acepta(docs_may):
    assert _pack(docs_may, 'ioq')['generationConstraints']['tcPrefix'] == 'TC-OQ'


@pytest.mark.xfail(strict=True, reason='A4: restricciones por tipo de documento equivocadas o incompletas')
def test_pq_informa_ultimo_tc(docs_may):
    assert _pack(docs_may, 'PPQ')['generationConstraints']['lastTcId'] == 'TC-PQ-008'


@pytest.mark.xfail(strict=True, reason='A4: restricciones por tipo de documento equivocadas o incompletas')
def test_urs_ofrece_siguientes_ids_funcional_y_no_funcional(docs_may):
    g = _pack(docs_may, 'URS')['generationConstraints']
    assert g['nextUrsId'] == 'URS-051'
    assert g['nextUrNfId'] == 'URS-NF-006'      # nombre historico, se mantiene
    assert g['nextUrsNfId'] == 'URS-NF-006'     # nombre corregido


@pytest.mark.xfail(strict=True, reason='A4: restricciones por tipo de documento equivocadas o incompletas')
def test_frs_ofrece_siguientes_ids_de_requisito_e_interfaz(docs_may):
    g = _pack(docs_may, 'FRS')['generationConstraints']
    assert g['nextFrsId'] == 'FRS-001'
    assert g['nextFrsIfId'] == 'FRS-IF-001'


def test_ra_mtr_y_tipos_sin_ids_propios(docs_may):
    assert _pack(docs_may, 'RA')['generationConstraints']['nextRaId'] == 'RA-025'
    assert 'ursIdsToUse' in _pack(docs_may, 'MTR')['generationConstraints']
    for tipo in ('VSR', 'NCR', 'VP', 'DS', 'RRM', 'EVRA', ''):
        g = _pack(docs_may, tipo)['generationConstraints']
        assert 'absoluteRules' in g and 'tcPrefix' not in g, tipo


# ── E (A5): ids casi correctos y proximo id ──────────────────────────────────

@pytest.mark.xfail(strict=True, reason='A5: ids casi correctos se pierden en silencio y nextId puede chocar')
def test_next_id_no_choca_con_ids_casi_correctos():
    p = _pack({'URS': urs_doc(['URS-001', 'URS-3', 'URS-003', 'urs-004'])})
    inv = p['idInventory']['URS']
    assert inv['nextId'] == 'URS-005'
    assert inv['existing'] == ['URS-001', 'URS-003', 'URS-004']


@pytest.mark.xfail(strict=True, reason='A5: ids casi correctos se pierden en silencio y nextId puede chocar')
def test_ids_mal_formados_se_informan():
    p = _pack({'URS': urs_doc(['URS-001', 'URS-3', 'urs-004', 'URS 005'])})
    avisos = {a['raw']: a for a in p['idWarnings']}
    assert set(avisos) == {'URS-3', 'urs-004', 'URS 005'}
    assert avisos['URS-3']['normalizedTo'] == 'URS-003'
    assert avisos['urs-004']['normalizedTo'] == 'URS-004'
    assert avisos['URS 005']['normalizedTo'] == 'URS-005'


@pytest.mark.xfail(strict=True, reason='A5: ids casi correctos se pierden en silencio y nextId puede chocar')
def test_id_mal_formado_repetido_es_duplicado():
    p = _pack({'URS': urs_doc(['URS-003', 'URS-3'])})
    assert p['idInventory']['URS']['duplicates'] == ['URS-003']


@pytest.mark.xfail(strict=True, reason='A5: ids casi correctos se pierden en silencio y nextId puede chocar')
def test_id_que_parece_id_pero_no_se_puede_leer_se_informa():
    p = _pack({'URS': urs_doc(['URS-001', 'URS-001 a URS-005'])})
    assert [a['raw'] for a in p['idWarnings']] == ['URS-001 a URS-005']
    assert p['idWarnings'][0]['normalizedTo'] is None


@pytest.mark.xfail(strict=True, reason='A5: ids casi correctos se pierden en silencio y nextId puede chocar')
def test_ids_bien_formados_no_generan_advertencias(docs_may):
    p = _pack(docs_may)
    assert p['idWarnings'] == []
    for seq in p['idInventory'].values():
        assert seq['warnings'] == []


@pytest.mark.xfail(strict=True, reason='A5: ids casi correctos se pierden en silencio y nextId puede chocar')
def test_tcs_casi_correctos_cuentan_en_el_proximo_id():
    docs = {'POQ': proto_doc([tc('TC-OQ-001'), tc('tc-oq-2'), tc('TC-OQ-003')])}
    inv = _pack(docs)['idInventory']['TC-OQ']
    assert inv['existing'] == ['TC-OQ-001', 'TC-OQ-002', 'TC-OQ-003'] and inv['nextId'] == 'TC-OQ-004'
