"""Pedidos hostiles al motor: textos enormes, Excel bomba. Cada caso debe terminar rapido y sin tirar nada.
Todo se genera en la prueba (nada grande en el repo)."""
import base64
import io
import time
import zipfile

import pytest

from app import motor
from app.cascade_checker import check_cascade, _iro_from_text

TOPE_S = 2.0
GRANDE = 2_000_000


def _medir(fn):
    t0 = time.perf_counter()
    try:
        r = fn()
    finally:
        dt = time.perf_counter() - t0
    return r, dt


def _hlra_con_texto(texto):
    return {'secciones': [{'tipo': 'tabla', 'filas': [{'a': texto}]}]}


def _doc_extras(valor):
    return {'document': {'extras': {'x': valor}}, 'package': {}, 'secciones': []}


def test_iro_texto_enorme_directo():
    doc = _hlra_con_texto('IRO' * (GRANDE // 3))
    _, dt = _medir(lambda: _iro_from_text(doc))
    assert dt < TOPE_S, f'tardo {dt:.1f} s'


@pytest.mark.parametrize('relleno', ['1', '1 ', ' ', 'req ', '1' * 5 + ' '], ids=['digitos', 'digito-espacio', 'espacios', 'req', 'cinco-digitos'])
def test_extras_enormes_en_cascada(relleno):
    valor = (relleno * (GRANDE // len(relleno)))[:GRANDE]
    docs = {'RA': _doc_extras(valor), 'URS': _doc_extras(valor), 'PIQ': _doc_extras(valor),
            'IRA': _doc_extras(valor), 'POQ': _doc_extras(valor), 'VP': _doc_extras(valor),
            'HLRA': _doc_extras(valor)}
    _, dt = _medir(lambda: check_cascade(docs))
    assert dt < TOPE_S, f'tardo {dt:.1f} s'


def test_extras_digitos_via_motor_no_cuelga():
    valor = '1' * 1_000_000
    docs = {'RA': _doc_extras(valor), 'URS': {'secciones': []}, 'POQ': _doc_extras(valor), 'PIQ': _doc_extras(valor),
            'IRA': {'secciones': []}}
    (estado, _), dt = _medir(lambda: motor.responder('POST', '/analyze', {'projectId': 'P', 'documents': docs}))
    assert dt < TOPE_S, f'tardo {dt:.1f} s (estado {estado})'


@pytest.mark.parametrize('texto', ['IRO' * (GRANDE // 3), '1' * GRANDE, ' ' * GRANDE, 'URS-' + '1' * GRANDE,
                                   'URS' + ' ' * GRANDE + 'x', 'GAMP' * (GRANDE // 4), '1,' * (GRANDE // 2)],
                         ids=['IRO', 'digitos', 'espacios', 'URS-digitos', 'URS-espacios', 'GAMP', 'comas'])
def test_texto_enorme_via_motor(texto):
    _probar_texto(texto)
    _probar_texto(texto[:900_000])   # justo debajo del tope: pasa por todas las expresiones regulares


def _probar_texto(texto):
    docs = {'URS': {'secciones': [{'tipo': 'tabla', 'filas': [[texto, 'a', 'b', 'M', 'ALTA']]}]},
            'RA': {'secciones': [{'tipo': 'tabla', 'filas': [{'id': texto, 'urs': texto, 'S': 1, 'P': 1, 'D': 1}]}]},
            'HLRA': _hlra_con_texto(texto),
            'PIQ': {'secciones': [{'tipo': 'tabla-test-case', 'tcs': [
                {'tcId': texto, 'ursVinculados': [texto], 'raVinculado': texto}]}]}}
    for ruta, cuerpo in (('/analyze', {'projectId': 'P', 'documents': docs}),
                         ('/coherence-pack', {'projectId': 'P', 'documents': docs, 'generatingFor': 'URS'})):
        (estado, _), dt = _medir(lambda: motor.responder('POST', ruta, cuerpo))
        assert dt < TOPE_S, f'{ruta} tardo {dt:.1f} s'
        assert estado in (200, 422)


def test_cadena_demasiado_larga_se_rechaza_422():
    docs = {'URS': {'secciones': [{'texto': 'a' * (motor.MAX_LARGO_CADENA + 1)}]}}
    estado, r = motor.responder('POST', '/analyze', {'projectId': 'P', 'documents': docs})
    assert estado == 422 and 'demasiado' in r['error'].lower()


def test_profundidad_excesiva_se_rechaza_422():
    nodo = x = {}
    for _ in range(motor.MAX_PROFUNDIDAD + 5):
        x['h'] = {}
        x = x['h']
    estado, r = motor.responder('POST', '/coherence-pack', {'projectId': 'P', 'documents': {'URS': nodo}})
    assert estado == 422


def test_demasiados_nodos_se_rechaza_422():
    docs = {'URS': {'secciones': [0] * (motor.MAX_NODOS + 1)}}
    estado, _ = motor.responder('POST', '/analyze', {'projectId': 'P', 'documents': docs})
    assert estado == 422


# ---- Excel ----
def _b64(b):
    return base64.b64encode(b).decode()


def _xlsx_valido():
    openpyxl = pytest.importorskip('openpyxl')
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(['TC', 'Resultado'])
    ws.append(['TC-IQ-001', 'PASA'])
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def _analizar_excel(b64):
    return motor.responder('POST', '/analyze', {'projectId': 'P', 'documents': {}, 'executionExcelB64': b64})


def test_excel_valido_sigue_andando():
    estado, r = _analizar_excel(_b64(_xlsx_valido()))
    assert estado == 200


def test_excel_bomba_de_descompresion_se_rechaza():
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<a/>')
        z.writestr('xl/worksheets/sheet1.xml', b'0' * (60 * 1024 * 1024))   # ~60 MB que comprimen a unos KB
    assert len(bio.getvalue()) < 200_000
    (estado, r), dt = _medir(lambda: _analizar_excel(_b64(bio.getvalue())))
    assert estado == 422 and 'excel' in r['error'].lower()
    assert dt < TOPE_S


def test_excel_no_es_zip():
    estado, r = _analizar_excel(_b64(b'esto no es un excel'))
    assert estado == 422 and 'excel' in r['error'].lower()


def test_excel_base64_invalido():
    estado, r = _analizar_excel('###no-base64###')
    assert estado == 422


def test_excel_demasiado_grande():
    estado, r = _analizar_excel(_b64(b'0' * (5 * 1024 * 1024 + 10)))
    assert estado == 422


def test_excel_demasiadas_entradas():
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, 'w', zipfile.ZIP_STORED) as z:
        for i in range(3000):
            z.writestr(f'f{i}.xml', '')
    estado, r = _analizar_excel(_b64(bio.getvalue()))
    assert estado == 422


def test_error_de_excel_no_filtra_detalle():
    # zip valido y chico pero que no es un xlsx: el mensaje al cliente no lleva el texto de la excepcion
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, 'w') as z:
        z.writestr('hola.txt', 'x')
    estado, r = _analizar_excel(_b64(bio.getvalue()))
    texto = repr(r)
    assert 'Error procesando Excel:' not in texto
    assert 'KeyError' not in texto and 'BadZip' not in texto and 'There is no item' not in texto
