"""Casos dorados del motor: paquetes de documentos ficticios chicos (tests/dorados/<caso>/paquete.json) y, para
cada uno, la respuesta esperada escrita a mano (esperado.json). El motor corre sobre cada caso y se mide
precision y exhaustividad por tipo de hallazgo.

  - Verdadero positivo (VP): hallazgo esperado que el motor da.
  - Falso positivo (FP): hallazgo que el motor da y no esta en lo esperado.
  - Falso negativo (FN): hallazgo esperado que el motor no da.
  precision = VP / (VP + FP)     exhaustividad = VP / (VP + FN)     (1,00 si el denominador es cero)

Si el motor falla un caso legitimo, el caso NO se adapta: va a CONOCIDOS con el motivo (xfail estricto: cuando se
arregle el motor la prueba avisa para sacarlo de la lista). La tabla cuenta esos casos como FP o FN.

Los umbrales de abajo salen de la medicion inicial (paso 3.1): la tabla no puede bajar de ahi.
"""
import json
import os
import re

import pytest

from app import motor

_AQUI = os.path.dirname(os.path.abspath(__file__))
_DORADOS = os.path.join(_AQUI, 'dorados')

TIPOS = ('urs-sin-prueba', 'riesgo-sin-prueba', 'profundidad-insuficiente', 'referencia-rota', 'id-mal-formado',
         'id-duplicado', 'riesgo-fuera-de-escala', 'salto-de-secuencia', 'coherencia-paquete')

# Casos en los que el motor hoy se equivoca (defectos encontrados). Clave = carpeta del caso.
CONOCIDOS: dict = {
    '08b-documentos-repetidos-requisito-en-el-segundo':
        'Los controles de trazabilidad y el pack leen solo la clave "urs": un requisito que vive en "urs-2" se '
        'informa como referencia rota (informe de coherencia, punto 1; diagnostico 05 M5).',
    '09b-documentos-rotos':
        'Un documento con forma imposible (texto, nulo o lista donde va un documento) tira /analyze y /coherence-pack '
        'con 500 en vez de saltearse: tracer.analyze, coherence_pack (tcs de una seccion nula) y cascade_checker._docfield.',
    '09c-un-documento-roto-entre-buenos':
        'Un solo documento con forma imposible (el RA como lista) tira /analyze con 500 y se pierde el analisis de los '
        'documentos buenos (tracer.analyze y cascade_checker._extras no revisan el tipo del documento).',
    '10-mtr-cita-prueba-inexistente':
        'El tracer da por cubierto un URS si la MTR cita cualquier TC, aunque no exista en ningun protocolo '
        '(tracer.analyze, cobertura por MTR; diagnostico 05 M2). Solo se entera el aviso del paquete.',
}

# Umbral minimo (precision, exhaustividad) por tipo de hallazgo, fijado con la medicion inicial.
UMBRALES: dict = {
    'urs-sin-prueba': (1.00, 0.33),          # 09c y 10: el motor no da el hueco
    'riesgo-sin-prueba': (1.00, 1.00),
    'profundidad-insuficiente': (1.00, 1.00),
    'referencia-rota': (0.60, 1.00),         # 08b: dos referencias rotas falsas (requisito en "urs-2")
    'id-mal-formado': (1.00, 1.00),
    'id-duplicado': (1.00, 1.00),
    'riesgo-fuera-de-escala': (1.00, 1.00),
    'salto-de-secuencia': (1.00, 1.00),
    'coherencia-paquete': (1.00, 1.00),
}


def _casos() -> list:
    return sorted(d for d in os.listdir(_DORADOS) if os.path.isfile(os.path.join(_DORADOS, d, 'paquete.json')))


def _leer(caso: str, nombre: str) -> dict:
    with open(os.path.join(_DORADOS, caso, nombre), encoding='utf-8') as fh:
        return json.load(fh)


_RE_REFERENCIA = re.compile(r'Referencia a (\S+) que NO existe')


def medir(paquete: dict) -> tuple:
    """Corre el motor sobre un paquete y devuelve ({tipo: set(claves)}, estado del analisis, estados HTTP)."""
    est_a, analisis = motor.responder('POST', '/analyze', paquete)
    est_p, pack = motor.responder('POST', '/coherence-pack', paquete)
    out = {t: set() for t in TIPOS}
    if est_a == 200:
        for g in analisis['gaps']:
            if g['phase'] == 'MTR' and 'no tiene TC asignado' in g['description']:
                out['urs-sin-prueba'].add(g['ursId'])
            elif g['phase'] == 'RA':
                out['riesgo-sin-prueba'].add(g['ursId'])
        for c in analisis['coherenceIssues']:
            if 'profundidad' in c['issue'] and 'insuficiente' in c['issue']:
                out['profundidad-insuficiente'].add(c['tcId'])
        for b in analisis['blockingIssues']:
            if b['tipo'] == 'riesgo_fuera_de_escala':
                out['riesgo-fuera-de-escala'].add(b['valor'].split(':')[0])
        for h in analisis['coherenciaPaquete']['hallazgos']:
            out['coherencia-paquete'].add(f"{h['tipo']}@{','.join(h['documentos'])}")
    if est_p == 200:
        for r in pack['referenceErrors']:
            destino = _RE_REFERENCIA.search(r['issue']).group(1)
            out['referencia-rota'].add(f"{r.get('tcId') or r.get('raId')}->{destino}")
        for b in pack['blockingIssues']:
            if b['tipo'] == 'id_mal_formado':
                out['id-mal-formado'].add(b['valor'])
            elif b['tipo'] == 'id_duplicado':
                out['id-duplicado'].add(b['valor'])
        for s in pack['sequenceGaps']:
            for faltante in s.get('missing', []):
                out['salto-de-secuencia'].add(f"{s['prefix']}:{faltante}")
    return out, (analisis.get('status') if est_a == 200 else f'HTTP {est_a}'), (est_a, est_p)


def _esperado(caso: str) -> dict:
    e = _leer(caso, 'esperado.json')['hallazgos']
    return {t: set(e.get(t, [])) for t in TIPOS}


def _parametros() -> list:
    return [pytest.param(c, marks=pytest.mark.xfail(reason=CONOCIDOS[c], strict=True)) if c in CONOCIDOS else c
            for c in _casos()]


def test_hay_casos_dorados():
    assert len(_casos()) >= 14
    assert set(CONOCIDOS) <= set(_casos())


@pytest.mark.parametrize('caso', _parametros())
def test_caso_dorado(caso):
    paquete = _leer(caso, 'paquete.json')
    esperado = _leer(caso, 'esperado.json')
    obtenido, estado, http = medir(paquete)
    assert http == (200, 200), f'el motor no respondio 200: {http}'
    assert obtenido == _esperado(caso)
    if 'estado' in esperado:
        assert estado == esperado['estado']


def tabla() -> tuple:
    """({tipo: [VP, FP, FN]}, texto de la tabla) sobre todos los casos."""
    cuenta = {t: [0, 0, 0] for t in TIPOS}
    for caso in _casos():
        obtenido, _, _ = medir(_leer(caso, 'paquete.json'))
        esperado = _esperado(caso)
        for t in TIPOS:
            cuenta[t][0] += len(obtenido[t] & esperado[t])
            cuenta[t][1] += len(obtenido[t] - esperado[t])
            cuenta[t][2] += len(esperado[t] - obtenido[t])
    lineas = [f"{'tipo de hallazgo':28} {'VP':>3} {'FP':>3} {'FN':>3}  {'precision':>9} {'exhaustividad':>13}"]
    for t, (vp, fp, fn) in cuenta.items():
        lineas.append(f'{t:28} {vp:>3} {fp:>3} {fn:>3}  {_razon(vp, vp + fp):>9.2f} {_razon(vp, vp + fn):>13.2f}')
    vp, fp, fn = (sum(c[i] for c in cuenta.values()) for i in range(3))
    lineas.append(f"{'TOTAL':28} {vp:>3} {fp:>3} {fn:>3}  {_razon(vp, vp + fp):>9.2f} {_razon(vp, vp + fn):>13.2f}")
    return cuenta, '\n'.join(lineas)


def _razon(num: int, den: int) -> float:
    return 1.0 if den == 0 else num / den


def test_precision_y_exhaustividad_por_tipo(capsys):
    cuenta, texto = tabla()
    with capsys.disabled():
        print('\n' + texto)
    fallas = []
    for t, (vp, fp, fn) in cuenta.items():
        p_min, e_min = UMBRALES.get(t, (1.0, 1.0))
        if _razon(vp, vp + fp) < p_min - 1e-9:
            fallas.append(f'{t}: precision {_razon(vp, vp + fp):.2f} < {p_min:.2f}')
        if _razon(vp, vp + fn) < e_min - 1e-9:
            fallas.append(f'{t}: exhaustividad {_razon(vp, vp + fn):.2f} < {e_min:.2f}')
    assert not fallas, '\n' + texto + '\n' + '\n'.join(fallas)
