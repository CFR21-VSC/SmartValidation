"""Motor como libreria: el servidor lo importa y lo llama directo (sin FastAPI, sin uvicorn, sin HTTP)."""
import json
import os
import subprocess
import sys

import pytest

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_el_nucleo_se_importa_sin_fastapi_ni_pydantic_ni_openpyxl():
    """El calculo no necesita ni la web ni el lector de Excel para importarse."""
    codigo = (
        "import sys; sys.path.insert(0, %r)\n"
        "import app.motor\n"
        "malos = [m for m in ('fastapi', 'uvicorn', 'pydantic', 'openpyxl', 'starlette') if m in sys.modules]\n"
        "print(','.join(malos))\n" % _RAIZ
    )
    r = subprocess.run([sys.executable, '-I', '-c', codigo], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == '', f'se importaron de mas: {r.stdout.strip()}'


def test_salud():
    from app import motor
    estado, cuerpo = motor.responder('GET', '/health', None)
    assert estado == 200 and cuerpo['status'] == 'ok'


def test_analizar_devuelve_la_misma_forma_que_la_respuesta_http_de_siempre(docs_min):
    from app import motor
    estado, r = motor.responder('POST', '/analyze', {'projectId': 'P1', 'documents': docs_min})
    assert estado == 200
    assert set(r) == {'projectId', 'status', 'score', 'traceability', 'matrix', 'gaps', 'coherenceIssues',
                      'blockingIssues', 'cascadeIssues', 'regMatrix', 'executionGaps', 'summary',
                      'coherenciaPaquete'}
    assert r['projectId'] == 'P1'
    assert set(r['traceability']) == {'ursTotal', 'ursWithTC', 'ursCoverage', 'orphanedURS', 'orphanedTC',
                                      'risksMitigated', 'risksTotal', 'unmitigatedRisks', 'tcByPhase'}
    assert r['matrix'] and set(r['matrix'][0]) == {'ursId', 'description', 'tipo', 'raVinculado', 'raScore',
                                                   'tcIQ', 'tcOQ', 'tcPQ', 'covered', 'covIQ', 'covOQ', 'covPQ'}
    json.dumps(r)   # serializable tal cual


def test_paquete_de_coherencia(docs_may):
    from app import motor
    estado, p = motor.responder('POST', '/coherence-pack',
                                {'projectId': 'P1', 'documents': docs_may, 'generatingFor': 'IOQ'})
    assert estado == 200
    assert 'idInventory' in p and 'blockingIssues' in p and p['generatingFor'] == 'IOQ'


@pytest.mark.parametrize('cuerpo', [
    None, [], 'texto', {}, {'projectId': 'P1'}, {'projectId': 'P1', 'documents': []},
    {'projectId': 5, 'documents': {}},
])
def test_pedido_mal_formado_es_422_en_castellano(cuerpo):
    from app import motor
    for ruta in ('/analyze', '/coherence-pack'):
        estado, r = motor.responder('POST', ruta, cuerpo)
        assert estado == 422, (ruta, cuerpo)
        assert r['ok'] is False and 'error' in r and isinstance(r['error'], str) and r['error']


def test_generating_for_que_no_es_texto_es_422():
    from app import motor
    estado, r = motor.responder('POST', '/coherence-pack', {'projectId': 'P1', 'documents': {}, 'generatingFor': 7})
    assert estado == 422 and r['ok'] is False


def test_excel_que_no_es_texto_es_422():
    from app import motor
    estado, r = motor.responder('POST', '/analyze', {'projectId': 'P1', 'documents': {}, 'executionExcelB64': 7})
    assert estado == 422 and r['ok'] is False


def test_ruta_o_metodo_desconocido():
    from app import motor
    assert motor.responder('GET', '/nada', None)[0] == 404
    assert motor.responder('GET', '/analyze', None)[0] == 405
    assert motor.responder('POST', '/health', {})[0] == 405


def test_una_excepcion_del_motor_es_500_claro_y_sin_datos(monkeypatch, capsys):
    from app import motor, tracer

    def explota(*a, **k):
        raise ValueError('dato-secreto-del-documento')
    monkeypatch.setattr(tracer, 'analyze', explota)
    estado, r = motor.responder('POST', '/analyze', {'projectId': 'P1', 'documents': {'urs': {}}})
    assert estado == 500
    assert r['ok'] is False and 'dato-secreto' not in json.dumps(r)
    registrado = capsys.readouterr().err
    assert 'ValueError' in registrado and 'dato-secreto' not in registrado


def test_un_documento_mal_formado_no_tumba_el_motor():
    """Bloques que son texto, secciones que no son listas, etc.: error claro o resultado, nunca una excepcion."""
    from app import motor
    raros = [
        {'vp': {'secciones': [{'bloques': ['x']}]}},
        {'urs': 'texto', 'ra': 5, 'poq': [1, 2]},
        {'urs': {'secciones': 'no-lista'}},
    ]
    for docs in raros:
        for ruta, cuerpo in (('/analyze', {'projectId': 'P', 'documents': docs}),
                             ('/coherence-pack', {'projectId': 'P', 'documents': docs, 'generatingFor': 'URS'})):
            estado, r = motor.responder('POST', ruta, cuerpo)
            assert estado in (200, 500), (ruta, docs, estado)
            assert isinstance(r, dict)


def test_modelos_sin_pydantic_conservan_atributos_y_model_dump():
    from app.models import CascadeIssue, MatrixRow
    c = CascadeIssue(fromDoc='A', toDoc='B', issue='x', severity='MAYOR')
    assert c.issue == 'x' and c.model_dump() == {'fromDoc': 'A', 'toDoc': 'B', 'issue': 'x',
                                                  'severity': 'MAYOR', 'detail': ''}
    a, b = MatrixRow(ursId='URS-001'), MatrixRow(ursId='URS-002')
    a.tcIQ.append('TC-IQ-001')
    assert b.tcIQ == []   # listas independientes
