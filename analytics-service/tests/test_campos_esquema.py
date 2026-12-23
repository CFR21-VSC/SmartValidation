"""Aviso de campos obligatorios faltantes y de tipo incorrecto segun el esquema (paso 3.3, verificacion C)."""
import pytest

from app import coherencia_paquete as cp
from app import motor
from app.esquemas import ESQUEMAS

from helpers import proto_doc, ra_doc, tc, urs_doc

FALTANTE, TIPO = 'campo-obligatorio-faltante', 'campo-de-tipo-incorrecto'


def _analizar(documents):
    estado, r = motor.responder('POST', '/analyze', {'projectId': 'P', 'documents': documents})
    assert estado == 200
    return r


def _avisos(r):
    return [h for h in r['coherenciaPaquete']['hallazgos'] if h['tipo'] in (FALTANTE, TIPO)]


def test_fixtures_cantidad_de_avisos_por_documento(docs_min):
    """Los fixtures cumplen el esquema salvo 4 TC de infraestructura del PIQ y del IIQ sin URS vinculado."""
    por_tipo = {}
    for tipo, doc in docs_min.items():
        v = cp.verificar({tipo: doc})
        por_tipo[tipo] = sorted((h['tipo'], h['esperado'].split(' ')[0]) for h in v['hallazgos'] if h['tipo'] in (FALTANTE, TIPO))
    esperados = {'piq': [(FALTANTE, 'ursVinculados')], 'iiq': [(FALTANTE, 'ursVinculados')]}
    assert {t: a for t, a in por_tipo.items() if a} == esperados


def test_los_avisos_son_menores_y_no_bajan_la_nota_ni_cambian_el_estado():
    docs = {'urs': urs_doc(['URS-001', 'URS-002']), 'ra': ra_doc([('RA-001', 'URS-001', 1, 1, 1), ('RA-002', 'URS-002', 1, 1, 1)]),
            'poq': proto_doc([tc('TC-OQ-001', ['URS-001', 'URS-002'], 'RA-001', 'BAJO'), tc('TC-OQ-002', ['URS-002'], 'RA-002', 'BAJO')])}
    r = _analizar(docs)
    avisos = _avisos(r)
    assert avisos, 'el documento minimo no completa los campos del esquema: tiene que haber avisos'
    assert all(h['severidad'] == 'MENOR' for h in avisos)
    # la penalizacion de la nota sale de los demas hallazgos: sin los avisos es la misma
    resto = [h for h in r['coherenciaPaquete']['hallazgos'] if h not in avisos]
    assert r['coherenciaPaquete']['penalizacion'] == min(cp.TOPE_PENALIZACION_NOTA,
                                                          sum(cp.PENALIZACION_NOTA[h['severidad']] for h in resto))
    # y no tocan el estado ni los bloqueos: es el resultado de siempre para estos documentos
    assert r['status'] == 'OK' and r['blockingIssues'] == []
    from app import tracer
    assert r['score'] == tracer.analyze(docs, None)['score']


def test_muchos_avisos_no_bajan_la_nota_aunque_pasen_el_tope():
    tcs = [{'tcId': f'TC-OQ-{i:03d}'} for i in range(1, 40)]          # 39 TC sin titulo, grupo, etc.
    r = cp.verificar({'poq': proto_doc(tcs)})
    assert len([h for h in r['hallazgos'] if h['tipo'] == FALTANTE]) > 3
    assert r['penalizacion'] == 0


def test_la_respuesta_no_tiene_claves_nuevas_de_primer_nivel():
    r = _analizar({'urs': urs_doc(['URS-001'])})
    assert set(r) == {'projectId', 'status', 'score', 'traceability', 'matrix', 'gaps', 'coherenceIssues', 'blockingIssues',
                      'cascadeIssues', 'regMatrix', 'executionGaps', 'summary', 'coherenciaPaquete'}


def test_un_hallazgo_agrupa_los_registros_y_los_nombra():
    poq = proto_doc([{'tcId': 'TC-OQ-001', 'titulo': 't'}, {'tcId': 'TC-OQ-002', 'titulo': 't'}])
    poq['secciones'][0]['tipo'] = 'tabla-test-case'
    poq['document'] = {'code': 'POQ-001'}
    hs = [h for h in cp.verificar({'poq': poq})['hallazgos'] if h['tipo'] == FALTANTE and h['esperado'].startswith('grupo')]
    assert len(hs) == 1
    assert hs[0]['documentos'] == ['POQ-001'] and 'TC-OQ-001' in hs[0]['encontrado'] + hs[0]['mensaje']
    assert 'TC-OQ-002' in hs[0]['mensaje'] and hs[0]['encontrado'] == 'falta'


def test_tipo_sin_esquema_se_anota_y_no_se_verifica():
    r = cp.verificar({'aex': {'secciones': [{'tcs': [{'tcId': 'TC-OQ-001'}]}]}, 'zzz': {'secciones': []}, 'urs': urs_doc(['URS-001'])})
    assert any('No hay esquema para "aex"' in n and '"zzz"' in n for n in r['notas'])
    assert not [h for h in r['hallazgos'] if h['tipo'] in (FALTANTE, TIPO) and h['documentos'] == ['AEX']]


def test_el_documento_de_un_tipo_con_esquema_no_lleva_nota():
    r = cp.verificar({'urs': urs_doc(['URS-001'])})
    assert not [n for n in r['notas'] if 'esquema' in n]


def test_el_esquema_cubre_los_tipos_del_ciclo():
    # los tipos con generador tienen esquema; los demas (aex, process-map...) se anotan
    for t in ('URS', 'RA', 'MTR', 'PIQ', 'POQ', 'PPQ', 'IIQ', 'IOQ', 'IPQ', 'FRS', 'IRA', 'HLRA', 'NCR', 'RRM', 'VSR'):
        assert t in ESQUEMAS


HOSTILES = [
    {'urs': {'secciones': [{'filas': [[{'text': {'a': 1}}, None, [], {}, 5]]}]}},
    {'poq': {'secciones': [{'tipo': 'tabla-test-case', 'tcs': [{'tcId': 'TC-OQ-001', 'ursVinculados': [None, 1, {}], 'nivel': {}}]}]}},
    {'ira': {'document': {'escalaRiesgo': {'x': 1}}, 'secciones': [{'tipo': 'tabla-componentes-ira', 'filas': [{'id': 'COMP-001', 'S': [1]}]}]}},
    {'evra': {'secciones': [{'tipo': 'tabla-riesgos', 'riesgos': [None, 1, 'x', {'id': {}}, {'id': 'R-1', 'severidad': {}}]}]}},
    {'ncr': {'secciones': [{'tipo': 'ncr-analisis-causa', 'analisis': [{'ncId': 'NC-001', 'porques': 'x'}]}]}},
    {'mtr': {'secciones': [{'tipo': 'tabla-trazabilidad', 'filas': [[], [None], {'ursId': ['URS-001']}]}]}},
    {'riq': {'secciones': [{'tipo': 'release-condicionantes', 'condicionantes': 'ninguna'}]}},
    {'urs': {'secciones': [{'filas': [['URS-001'] * 5000]}]}},
    {'poq': {'secciones': [{'tipo': 'tabla-test-case', 'tcs': [{'tcId': 'TC-OQ-001', 'titulo': 'x' * 2_000_000}]}]}},
]


@pytest.mark.parametrize('documents', HOSTILES)
def test_documentos_hostiles_no_tiran_el_analisis(documents):
    estado, r = motor.responder('POST', '/analyze', {'projectId': 'P', 'documents': documents})
    assert estado in (200, 422)
    if estado == 200:
        assert 'coherenciaPaquete' in r


def _ncr(hallazgo):
    base = {'id': 'NC-001', 'tipo': 'NC', 'criticidad': 'MENOR', 'tcRef': 'TC-OQ-001', 'docOrigen': 'IOQ-1',
            'descripcion': 'd', 'fechaApertura': '01/12/2026'}
    base.update(hallazgo)
    return {'secciones': [{'tipo': 'ncr-registro-hallazgos', 'hallazgos': [base]}]}


def test_ncr_limitacion_aceptada_es_opcional_y_booleana():
    """La casilla de limitacion aceptada y su justificacion no son obligatorias; si se carga, debe ser verdadero/falso."""
    def avisos(h):
        return [x for x in cp.verificar({'ncr': _ncr(h)})['hallazgos'] if x['tipo'] in (FALTANTE, TIPO)]
    assert avisos({}) == []
    assert avisos({'limitacionAceptada': True, 'justificacionLimitacion': 'no se corrige', 'controlCompensatorio': 'revision'}) == []
    malos = avisos({'limitacionAceptada': 'si'})
    assert len(malos) == 1 and malos[0]['tipo'] == TIPO


def test_ra_campos_residuales_opcionales():
    """Pres, Dres y mitigacion de una fila del RA son opcionales, solo de forma objeto, y Pres/Dres son enteros."""
    campos = {c.nombre: c for lista in ESQUEMAS['RA'].listas for c in lista.campos}
    for nombre, tipo in (('Pres', 'entero'), ('Dres', 'entero'), ('mitigacion', 'texto')):
        assert nombre in campos, nombre
        assert campos[nombre].tipo == tipo and campos[nombre].obligatorio is False
        assert campos[nombre].formas == ('objeto',)

    def avisos(fila):
        doc = {'secciones': [{'tipo': 'tabla-fmea', 'filas': [dict(
            {'id': 'RA-001', 'urs': 'URS-001', 'peligro': 'p', 'S': 3, 'P': 2, 'D': 2, 'control': 'c', 'RR': 6}, **fila)]}]}
        return [h for h in cp.verificar({'ra': doc})['hallazgos']
                if h['tipo'] in (FALTANTE, TIPO) and any(n in h['esperado'] for n in ('Pres', 'Dres', 'mitigacion'))]
    assert avisos({}) == []
    assert avisos({'Pres': 1, 'Dres': 2, 'mitigacion': 'otra'}) == []
    malos = avisos({'Pres': 'uno'})
    assert len(malos) == 1 and malos[0]['tipo'] == TIPO
