"""Verificaciones de coherencia del paquete documental (app/coherencia_paquete.py).

Cada verificacion tiene un caso que la dispara y un caso limpio. Documentos ficticios ("Planilla de estabilidad").
"""
import glob
import json
import os

import pytest

from app import coherencia_paquete as cp
from app import motor


def doc(codigo, version_sistema='1.0', gamp='GAMP 3 — Software Estándar Configurable', status='Aprobado',
        secciones=None, extras=None, aprobaciones=None, version='1.0'):
    return {
        'package': {'code': 'PLA-001', 'systemName': 'Planilla de estabilidad', 'systemVersion': version_sistema,
                    'client': 'Cliente de prueba'},
        'document': {'code': codigo, 'version': version, 'issueDate': 'Marzo 2026', 'status': status,
                     'processOwner': 'Usuario de prueba', 'gampCategory': gamp, 'extras': extras or {}},
        'matrizAprobaciones': aprobaciones if aprobaciones is not None else [
            {'rol': 'Aprobador', 'nombre': 'Usuario de prueba', 'fecha': '01/03/2026'}],
        'secciones': secciones or [],
    }


def texto(t, titulo='SECCIÓN'):
    return {'tipo': 'texto', 'titulo': titulo, 'bloques': [{'texto': t}]}


def tc(tc_id, titulo='Verificar algo', urs=('URS-001',), estado=None, nivel=None, **extra):
    d = {'tcId': tc_id, 'titulo': titulo, 'ursVinculados': list(urs)}
    if estado:
        d['estado'] = estado
    if nivel:
        d['nivel'] = nivel
    d.update(extra)
    return d


def matriz(*tcs, tipo='matriz-tc'):
    return {'tipo': tipo, 'titulo': 'MATRIZ', 'tcs': list(tcs)}


# Avisos de campos segun el esquema (paso 3.3): los documentos minimos de estas pruebas no los completan; tienen sus
# propias pruebas en test_campos_esquema.py.
_AVISOS_DE_ESQUEMA = ('campo-obligatorio-faltante', 'campo-de-tipo-incorrecto')


def tipos(r):
    return [h['tipo'] for h in r['hallazgos'] if h['tipo'] not in _AVISOS_DE_ESQUEMA]


def correr(**docs):
    return cp.verificar({k.replace('_', '-'): v for k, v in docs.items()})


# ── 1. varios documentos del mismo tipo ───────────────────────────────────────

def test_recorre_todos_los_documentos_del_mismo_tipo():
    r = correr(urs=doc('URS-001'), urs_2=doc('URS-002', version_sistema='2.0'), piq_mod1=doc('PIQ-001'))
    hs = [h for h in r['hallazgos'] if h['tipo'] == 'version-sistema-distinta']
    assert len(hs) == 1 and hs[0]['documentos'] == ['URS-002']


def test_varios_documentos_iguales_no_avisan():
    r = correr(urs=doc('URS-001'), urs_2=doc('URS-002'), urs_3=doc('URS-003'))
    assert tipos(r) == []


def test_clave_en_mayuscula_y_documentos_no_dict_se_ignoran():
    r = cp.verificar({'URS': doc('URS-001'), 'RA': doc('RA-001', version_sistema='3.0'), 'PIQ': 'texto', 'X': None})
    assert tipos(r) == ['version-sistema-distinta']


def test_las_verificaciones_viejas_no_cambian_con_documentos_extra(docs_min):
    base = motor.analizar({'projectId': 'P', 'documents': docs_min})
    con_extra = dict(docs_min)
    con_extra['urs-2'] = docs_min['urs']
    r = motor.analizar({'projectId': 'P', 'documents': con_extra})
    for k in ('matrix', 'gaps', 'coherenceIssues', 'cascadeIssues', 'traceability', 'blockingIssues'):
        assert r[k] == base[k], k


# ── 2. version y categoria GAMP ───────────────────────────────────────────────

def test_version_y_gamp_distintos_en_cualquier_documento():
    r = correr(hlra=doc('HLRA-1', version_sistema='1.0', gamp='GAMP 3 — Software Estándar Comercial'),
               urs=doc('URS-1', version_sistema='1.1'), piq=doc('PIQ-1', version_sistema='1.1'),
               iiq=doc('IIQ-1', version_sistema='1.1'))
    por_tipo = {h['tipo']: h for h in r['hallazgos']}
    assert por_tipo['version-sistema-distinta']['encontrado'] == '1.0'
    assert por_tipo['version-sistema-distinta']['esperado'] == '1.1'
    assert por_tipo['version-sistema-distinta']['documentos'] == ['HLRA-1']
    g = por_tipo['categoria-gamp-distinta']
    assert g['encontrado'] == 'GAMP 3 — Software Estándar Comercial' and g['severidad'] == 'MENOR'
    assert 'Dejá' in g['mensaje']


def test_gamp_con_distinto_numero_es_mayor_y_el_empate_se_avisa():
    r = correr(urs=doc('URS-1', gamp='GAMP 3 — X'), ra=doc('RA-1', gamp='GAMP 4 — Y'))
    hs = [h for h in r['hallazgos'] if h['tipo'] == 'categoria-gamp-distinta']
    assert len(hs) == 1 and hs[0]['severidad'] == 'MAYOR' and 'mayoritario' in hs[0]['mensaje']


def test_version_y_gamp_iguales_o_ausentes_no_avisan():
    sin_pkg = doc('EVRA-1')
    sin_pkg['package'] = {}
    sin_pkg['document']['gampCategory'] = ''
    assert tipos(correr(urs=doc('URS-1'), ra=doc('RA-1'), evra=sin_pkg)) == []


# ── 3. citas normativas ───────────────────────────────────────────────────────

def _citas(t):
    r = correr(urs=doc('URS-1', secciones=[texto(t)]))
    return [h for h in r['hallazgos'] if h['tipo'].startswith('cita-')]


@pytest.mark.parametrize('t,tipo', [
    ('Cumple ANMAT Disp. 4159/2023 Anexo VI punto 4.', 'cita-anexo-vi'),
    ('Los 15 puntos del Anexo 6 de ANMAT.', 'cita-15-puntos'),
    ('Según GAMP 5 §8.2 se justifica.', 'cita-gamp-con-seccion'),
    ('Según GAMP 5 Second Edition (2022) Apéndice M4 se justifica.', 'cita-gamp-con-seccion'),
    ('ICH Q9(R1) sección 5.3 define el tratamiento.', 'cita-ich-q9-con-seccion'),
])
def test_cita_que_hay_que_corregir_o_cotejar(t, tipo):
    hs = _citas(t)
    assert [h['tipo'] for h in hs] == [tipo]
    assert hs[0]['documentos'] == ['URS-1'] and hs[0]['esperado'] and hs[0]['encontrado']


def test_severidad_de_citas():
    assert _citas('Anexo VI')[0]['severidad'] == 'MAYOR'
    assert _citas('GAMP 5 §8')[0]['severidad'] == 'MENOR'


@pytest.mark.parametrize('t', [
    'ANMAT Disp. 4159/2023, Anexo 6 (Sistemas Informatizados), 17 puntos.',
    'El plan tiene 15 puntos de control propios.',            # sin contexto del Anexo: no es la cita
    'Ver GAMP-001 Sección 6.3 y GAMP-CAT-001 §5.2.',          # codigos internos de documentos
    'GAMP 5 describe el enfoque basado en riesgo.',           # GAMP sin numero de seccion
    'Anexo VII de otra norma.',
])
def test_cita_correcta_o_ajena_no_avisa(t):
    assert _citas(t) == []


# ── 3b. citas de ANMAT contra el catálogo normativo ───────────────────────────

def _anmat(t):
    r = correr(urs=doc('URS-1', secciones=[texto(t)]))
    return [h for h in r['hallazgos'] if h['tipo'].startswith('cita-anmat')]


@pytest.mark.parametrize('t,encontrado', [
    ('Según ANMAT 4159/2023, Anexo 6, 9.1 se registra el audit trail.', '9.1'),
    ('Disposición ANMAT 4159/2023, Anexo 6, punto 18.', '18'),
    ('Ver el punto 18 del Anexo 6 de ANMAT.', '18'),
    ('ANMAT 4159/2023 Pto.12.5 sobre seguridad.', '12.5'),
    ('Cumple ANMAT 4159/2023 Anexo 6 puntos 4.1 y 4.10.', '4.10'),
])
def test_cita_de_anmat_con_punto_inexistente_avisa(t, encontrado):
    hs = _anmat(t)
    assert [h['tipo'] for h in hs] == ['cita-anmat-punto-inexistente']
    assert hs[0]['severidad'] == 'MAYOR' and hs[0]['encontrado'] == encontrado and hs[0]['documentos'] == ['URS-1']


def test_sistemas_informaticos_junto_a_anmat_avisa():
    hs = _anmat('Disposición ANMAT 4159/2023, Anexo 6: Sistemas Informáticos.')
    assert [h['tipo'] for h in hs] == ['cita-anmat-sistemas-informaticos'] and hs[0]['severidad'] == 'MENOR'


@pytest.mark.parametrize('t', [
    'Disposición ANMAT 4159/2023, Anexo 6 (Sistemas Informatizados), punto 9 (audit trail).',
    'ANMAT 4159/2023, Anexo 6, 4.7 y punto 12.4 de seguridad.',
    'ANMAT 4159/2023 Pto.7.1 | MAN §9.4',                         # el §9.4 es de otro documento
    'ANMAT 4159/2023 Puntos 9 y 13 | 21 CFR Part 11 Subpart C',
    'ANMAT 4159/2023, Anexo 6, 17 puntos. Hay 15 puntos de control propios.',
    'Los sistemas informáticos de la planta no se mencionan en ninguna disposición.',
    'Ver el punto 18 del procedimiento interno.',                  # sin ANMAT ni Anexo 6: no es esta cita
])
def test_cita_de_anmat_correcta_o_ajena_no_avisa(t):
    assert _anmat(t) == []


def test_aviso_de_anmat_no_cambia_la_nota_mas_que_los_avisos():
    r = correr(urs=doc('URS-1', secciones=[texto('ANMAT 4159/2023, Anexo 6, 9.1')]))
    assert r['penalizacion'] == 2 and 'citas de ANMAT contra el catálogo' in r['alcance']['verificado']


def test_las_citas_se_agrupan_por_documento():
    hs = _citas(' '.join(['Anexo VI.'] * 5))
    assert len(hs) == 1 and 'vez' in hs[0]['mensaje']


# ── 4. restos de plantilla ────────────────────────────────────────────────────

def _restos(d_, tipo='iiq'):
    r = correr(**{tipo: d_})
    return [h for h in r['hallazgos'] if h['tipo'] in ('resto-plantilla', 'campo-obligatorio-vacio')]


@pytest.mark.parametrize('t', ['Completar al finalizar la ejecución.', 'Exportar desde el sistema de origen.',
                               'Firma: ________________', 'Fecha TBD', 'Ver [...] más abajo', 'Código XXXX',
                               'Lorem ipsum dolor'])
def test_resto_de_plantilla_en_informe(t):
    hs = _restos(doc('IIQ-1', secciones=[texto(t)]))
    assert [h['tipo'] for h in hs] == ['resto-plantilla']


def test_resto_en_documento_aprobado_de_otro_tipo_pero_no_en_borrador():
    assert len(_restos(doc('URS-1', secciones=[texto('Fecha TBD')]), 'urs')) == 1
    assert _restos(doc('URS-1', status='Borrador', secciones=[texto('Fecha TBD')]), 'urs') == []


def test_protocolo_aprobado_conserva_sus_lineas_de_relleno_pero_no_un_tbd():
    ok = doc('PIQ-1', secciones=[texto('Completar al ejecutar. Firma: __________')])
    assert _restos(ok, 'piq') == []
    assert len(_restos(doc('PIQ-1', secciones=[texto('TBD')]), 'piq')) == 1


def test_informe_limpio_no_avisa():
    assert _restos(doc('IIQ-1', secciones=[texto('Se completó la ejecución. Resultados: 15 PASS.')])) == []


def test_campos_obligatorios_vacios_y_aprobacion_sin_fecha():
    d_ = doc('IIQ-1', aprobaciones=[{'rol': 'Aprobador', 'nombre': '', 'fecha': ''}])
    d_['document']['processOwner'] = ''
    hs = _restos(d_)
    assert [h['tipo'] for h in hs] == ['campo-obligatorio-vacio']
    assert 'document.processOwner' in hs[0]['ubicacion'] and 'matrizAprobaciones[0].nombre' in hs[0]['ubicacion']


# ── 5. titulo del TC ──────────────────────────────────────────────────────────

def test_titulo_distinto_entre_secciones_del_mismo_documento():
    iiq = doc('IIQ-1', secciones=[
        matriz(tc('TC-IQ-001', 'Verificar acceso'), tc('TC-IQ-002', 'Verificar TLS 1.3')),
        matriz(tc('TC-IQ-001', 'Verificar acceso '), tc('TC-IQ-002', 'Verificar TLS'), tipo='tabla-test-case')])
    hs = [h for h in correr(iiq=iiq)['hallazgos'] if h['tipo'] == 'titulo-tc-distinto-en-documento']
    assert len(hs) == 1 and 'TC-IQ-002' in hs[0]['ubicacion'] and 'TC-IQ-001' not in hs[0]['ubicacion']


def test_titulo_distinto_entre_protocolo_e_informe():
    piq = doc('PIQ-1', secciones=[matriz(tc('TC-IQ-001', 'Verificar acceso web'), tipo='tabla-test-case')])
    iiq = doc('IIQ-1', secciones=[matriz(tc('TC-IQ-001', 'Verificar acceso'), tipo='tabla-test-case')])
    hs = [h for h in correr(piq=piq, iiq=iiq)['hallazgos'] if h['tipo'] == 'titulo-tc-distinto-protocolo-informe']
    assert len(hs) == 1 and hs[0]['documentos'] == ['PIQ-1', 'IIQ-1'] and 'TC-IQ-001' in hs[0]['ubicacion']


def test_titulos_iguales_o_informe_parcial_no_avisan():
    piq = doc('PIQ-1', secciones=[matriz(tc('TC-IQ-001', 'Verificar acceso'), tc('TC-IQ-002', 'Otro'))])
    iiq = doc('IIQ-1', secciones=[matriz(tc('TC-IQ-001', 'verificar  acceso.'))])
    assert tipos(correr(piq=piq, iiq=iiq)) == []


# ── 6. formato de ID de hallazgo ──────────────────────────────────────────────

def test_mezcla_de_formatos_de_id_de_hallazgo():
    poq = doc('POQ-1', secciones=[texto('Se abrió NC-001-IQ-2026 en la etapa anterior.')])
    ioq = doc('IOQ-1', secciones=[texto('Hallazgos: NC-001 y NC-002.')])
    hs = [h for h in correr(poq=poq, ioq=ioq)['hallazgos'] if h['tipo'] == 'id-hallazgo-formato-mezclado']
    assert len(hs) == 1 and set(hs[0]['documentos']) == {'POQ-1', 'IOQ-1'} and 'NC-001-IQ-2026' in hs[0]['encontrado']


def test_un_solo_formato_no_avisa_ni_confunde_con_codigos_de_documento():
    ioq = doc('IOQ-1', secciones=[texto('NC-001 y NC-002. Ver NCR-DRP-001 y OBS-003.')])
    ncr = doc('NCR-1', secciones=[texto('NC-003. GAP-ID de ejemplo.')])
    assert tipos(correr(ioq=ioq, ncr=ncr)) == []


# ── 7. resultados que suman ───────────────────────────────────────────────────

def _informe(estados_matriz, estados_detalle=None, extras=None, resumen=None, titulo='IIQ-1', fase='IQ'):
    ids = [f'TC-{fase}-{i + 1:03d}' for i in range(len(estados_matriz))]
    secs = [matriz(*[tc(i, estado=e) for i, e in zip(ids, estados_matriz)])]
    if estados_detalle is not None:
        secs.append(matriz(*[tc(i, estado=e) for i, e in zip(ids, estados_detalle)], tipo='tabla-test-case'))
    if resumen is not None:
        secs.append({'tipo': 'resumen-ejecucion-iq', 'titulo': 'RESUMEN', 'tcs': [{'grupo': 'G', 'estado': e} for e in resumen]})
    return doc(titulo, secciones=secs, extras=extras)


def _res(r, tipo):
    return [h for h in r['hallazgos'] if h['tipo'] == tipo]


def test_resultado_del_tc_distinto_entre_matriz_y_detalle():
    r = correr(iiq=_informe(['PASS', 'PASS'], ['PASS', 'OBS']))
    hs = _res(r, 'resultado-tc-distinto-entre-secciones')
    assert len(hs) == 1 and 'TC-IQ-002' in hs[0]['ubicacion']


def test_resumen_que_no_suma_con_la_matriz():
    r = correr(iiq=_informe(['PASS', 'PASS', 'OBS'], resumen=['PASS', 'PASS']))
    assert len(_res(r, 'resumen-resultados-no-suma')) == 1


def test_resultado_global_declarado_contra_la_matriz_con_vocabularios_equivalentes():
    ex = {'Resultado global': '3 PASS / 0 FAIL / 0 OBS'}
    r = correr(iiq=_informe(['PASS', 'PASA', 'PASA CON OBSERVACIONES'], extras=ex))
    hs = _res(r, 'resultado-declarado-no-coincide')
    assert len(hs) == 1 and 'PASS: declara 3 y hay 2' in hs[0]['mensaje'] and 'OBS: declara 0 y hay 1' in hs[0]['mensaje']


def test_total_de_tc_declarado_contra_la_matriz():
    r = correr(iiq=_informe(['PASS', 'PASS'], extras={'Total TCs ejecutados': '3 / 3 (100%)'}))
    assert len(_res(r, 'total-tc-declarado-no-coincide')) == 1


def test_resultados_que_suman_no_avisan():
    ex = {'Resultado global': '2 PASS / 0 FAIL / 1 OBS / 0 NA', 'Total TCs ejecutados': '3 / 3 (100%)'}
    r = correr(iiq=_informe(['PASS', 'PASS', 'OBS'], ['PASS', 'PASS', 'OBS'], extras=ex, resumen=['PASS', 'PASS', 'OBS']))
    assert tipos(r) == []


def test_conteo_por_nivel_que_no_suma_y_que_no_coincide():
    tcs = [tc(f'TC-IQ-00{i}', profundidad=p) for i, p in enumerate(['Exhaustiva', 'Exhaustiva', 'Estándar', 'Básica'], 1)]
    piq = doc('PIQ-1', secciones=[matriz(*tcs)], extras={'Total TCs IQ': '4 TCs (3 ALTO / 1 MEDIO / 1 BAJO)'})
    hs = _res(correr(piq=piq), 'conteo-por-nivel-no-suma')
    assert len(hs) == 1 and 'suman 5 y hay 4' in hs[0]['mensaje'] and 'ALTO: declara 3 y hay 2' in hs[0]['mensaje']


def test_conteo_por_nivel_correcto_o_con_categoria_no_nivel_no_avisa():
    tcs = [tc(f'TC-OQ-00{i}', nivel=n) for i, n in enumerate(['CRÍTICO', 'ALTO', 'ALTO'], 1)]
    ok = doc('POQ-1', secciones=[matriz(*tcs)], extras={'Total TCs OQ': '3 TCs (1 CRÍTICO / 2 ALTO)'})
    con_nf = doc('POQ-2', secciones=[matriz(*tcs)], extras={'Total TCs OQ': '3 TCs (1 CRÍTICO / 1 ALTO / 1 NF)'})
    assert tipos(correr(poq=ok)) == [] and tipos(correr(poq=con_nf)) == []


def _release(tipo_doc, kpis):
    return doc(tipo_doc, secciones=[{'tipo': 'release-resumen-ejecutivo', 'titulo': 'RESUMEN', 'kpis': kpis}])


def test_kpi_que_no_suma_y_kpi_que_no_coincide_con_los_informes():
    ok = {'totalTcsEjecutados': 3, 'pass': 2, 'fail': 0, 'obs': 1, 'na': 0}
    iiq = _informe(['PASS', 'PASS', 'OBS'])
    assert tipos(correr(iiq=iiq, riq=_release('RIQ-1', ok))) == []
    malo_suma = dict(ok, **{'pass': 1})
    assert 'kpi-resultados-no-suma' in tipos(correr(iiq=iiq, riq=_release('RIQ-1', malo_suma)))
    otro = {'totalTcsEjecutados': 3, 'pass': 3, 'fail': 0, 'obs': 0, 'na': 0}
    assert 'kpi-no-coincide-con-informes' in tipos(correr(iiq=iiq, riq=_release('RIQ-1', otro)))


# ── 8. cobertura ──────────────────────────────────────────────────────────────

def _urs(ids):
    return {'package': {}, 'document': {'code': 'URS-1'}, 'secciones': [{'tipo': 'tabla', 'columnas': ['ID', 'x', 'El sistema DEBERÁ...'],
            'filas': [[i, 'SOP', f'Requisito {i}'] for i in ids]}]}


def _cobertura(r):
    return [h for h in r['hallazgos'] if h['tipo'] == 'cobertura-100-con-diferidos']


def test_cobertura_100_con_urs_sin_tc_y_con_tc_observado():
    mtr = doc('MTR-1', secciones=[texto('Cobertura URS→TC-OQ: 100% de los requerimientos.')])
    poq = doc('POQ-1', secciones=[matriz(tc('TC-OQ-001', urs=['URS-001']), tc('TC-OQ-002', urs=['URS-002']))])
    ioq = _informe(['PASS', 'OBS'], fase='OQ', titulo='IOQ-1')
    ioq['secciones'][0]['tcs'][0]['ursVinculados'] = ['URS-001']
    ioq['secciones'][0]['tcs'][1]['ursVinculados'] = ['URS-002']
    hs = _cobertura(correr(urs=_urs(['URS-001', 'URS-002', 'URS-003']), mtr=mtr, poq=poq, ioq=ioq))
    assert len(hs) == 1 and hs[0]['documentos'] == ['MTR-1']
    assert hs[0]['esperado'] == '1 de 3 URS verificados'
    assert 'URS-003 (sin ningún TC)' in hs[0]['mensaje'] and 'URS-002 (con TC observado TC-OQ-002)' in hs[0]['mensaje']


def test_cobertura_100_con_tc_na():
    mtr = doc('MTR-1', secciones=[texto('Cobertura de URS: 100 %.')])
    ioq = _informe(['PASS', 'NA'], fase='OQ', titulo='IOQ-1')
    ioq['secciones'][0]['tcs'][0]['ursVinculados'] = ['URS-001']
    ioq['secciones'][0]['tcs'][1]['ursVinculados'] = ['URS-002']
    hs = _cobertura(correr(urs=_urs(['URS-001', 'URS-002']), mtr=mtr, ioq=ioq))
    assert len(hs) == 1 and 'con TC N/A' in hs[0]['mensaje']


def test_cobertura_100_real_o_criterio_de_aceptacion_no_avisa():
    mtr = doc('MTR-1', secciones=[texto('Cobertura de URS: 100 %.')])
    poq = doc('POQ-1', secciones=[matriz(tc('TC-OQ-001', urs=['URS-001']), tc('TC-OQ-002', urs=['URS-002']))])
    ioq = _informe(['PASS', 'PASS'], fase='OQ', titulo='IOQ-1')
    ioq['secciones'][0]['tcs'][0]['ursVinculados'] = ['URS-001']
    ioq['secciones'][0]['tcs'][1]['ursVinculados'] = ['URS-002']
    assert _cobertura(correr(urs=_urs(['URS-001', 'URS-002']), mtr=mtr, poq=poq, ioq=ioq)) == []
    # un criterio de aceptacion del VP ("se espera 100 % de los URS") no es una afirmacion de resultado
    vp = doc('VP-1', secciones=[texto('Criterio: 100 % de los URS con TC.')])
    assert _cobertura(correr(urs=_urs(['URS-001', 'URS-002', 'URS-003']), vp=vp)) == []


def test_cobertura_de_ejecucion_sin_mencionar_urs_no_avisa():
    iiq = _informe(['PASS'], extras={'Total TCs ejecutados': '1 / 1 (100% cobertura)'})
    assert _cobertura(correr(urs=_urs(['URS-001', 'URS-002']), iiq=iiq)) == []


# ── 9. MTR contra vinculos reales ─────────────────────────────────────────────

def _mtr(filas, codigo='MTR-1'):
    return doc(codigo, secciones=[{'tipo': 'tabla-trazabilidad', 'filas': [
        {'ursId': u, 'tcIq': i, 'tcOq': o, 'tcPq': '—'} for (u, i, o) in filas]}])


def _poq(*tcs):
    return doc('POQ-1', secciones=[matriz(*tcs)])


def test_mtr_cita_tc_que_no_existe_o_no_esta_vinculado():
    poq = _poq(tc('TC-OQ-001', urs=['URS-001']), tc('TC-OQ-002', urs=['URS-009']))
    mtr = _mtr([('URS-001', '—', 'TC-OQ-001 | TC-OQ-077'), ('URS-002', '—', 'TC-OQ-002')])
    r = correr(poq=poq, mtr=mtr)
    inex = _res(r, 'mtr-cita-tc-inexistente')
    assert len(inex) == 1 and 'TC-OQ-077' in inex[0]['encontrado']
    sv = _res(r, 'mtr-tc-sin-vinculo')
    assert len(sv) == 1 and 'URS-002 cita TC-OQ-002' in sv[0]['encontrado']


def test_mtr_omite_un_tc_vinculado():
    poq = _poq(tc('TC-OQ-001', urs=['URS-001']), tc('TC-OQ-002', urs=['URS-001']))
    r = correr(poq=poq, mtr=_mtr([('URS-001', '—', 'TC-OQ-001')]))
    hs = _res(r, 'mtr-omite-vinculo-de-tc')
    assert len(hs) == 1 and 'TC-OQ-002' in hs[0]['encontrado'] and hs[0]['severidad'] == 'MENOR'


def test_mtr_coherente_y_con_rangos_no_avisa():
    poq = _poq(tc('TC-OQ-014', urs=['URS-014', 'URS-015', 'URS-016']), tc('TC-OQ-015', urs=['URS-015']),
               tc('TC-OQ-016', urs=['URS-015']), tc('TC-OQ-001', urs=['URS-001']))
    mtr = _mtr([('URS-001', '—', 'TC-OQ-001'), ('URS-014', '—', 'TC-OQ-014'),
                ('URS-015', '—', 'TC-OQ-014 a 016'), ('URS-016', '—', 'TC-OQ-014')])
    assert tipos(correr(poq=poq, mtr=mtr)) == []


# ── 10. orden de fechas de aprobacion ─────────────────────────────────────────

def _con_fecha(codigo, fecha, **kw):
    return doc(codigo, aprobaciones=[{'rol': 'Aprobador', 'nombre': 'Usuario de prueba', 'fecha': fecha}], **kw)


def test_aprobacion_fuera_de_orden():
    r = correr(vp=_con_fecha('VP-1', '15/02/2026'), urs=_con_fecha('URS-1', '08/02/2026'),
               hlra=_con_fecha('HLRA-1', '01/02/2026'))
    hs = _res(r, 'orden-aprobacion-invertido')
    assert len(hs) == 1 and hs[0]['documentos'] == ['URS-1', 'VP-1'] and hs[0]['severidad'] == 'MAYOR'
    assert '08/02/2026' in hs[0]['mensaje'] and '15/02/2026' in hs[0]['mensaje']


def test_aprobacion_en_orden_o_el_mismo_dia_no_avisa():
    r = correr(hlra=_con_fecha('HLRA-1', '08/02/2026'), vp=_con_fecha('VP-1', '08/02/2026'),
               urs=_con_fecha('URS-1', '9/2/2026'), ra=_con_fecha('RA-1', '10/02/2026'), ira=_con_fecha('IRA-1', '09/02/2026'))
    assert tipos(r) == []


def test_fecha_sin_dia_no_se_verifica_y_no_da_falsos_positivos():
    r = correr(vp=_con_fecha('VP-1', '03/2026'), urs=_con_fecha('URS-1', '08/02/2026'))
    assert tipos(r) == ['fecha-aprobacion-incompleta']
    h = r['hallazgos'][0]
    assert h['severidad'] == 'INFO' and h['documentos'] == ['VP-1']
    assert cp.PENALIZACION_NOTA['INFO'] == 0


def test_documento_en_version_nueva_o_sin_fecha_no_entra_al_orden():
    r = correr(vp=_con_fecha('VP-1', '20/02/2026', version='2.0'), urs=_con_fecha('URS-1', '08/02/2026'),
               ra=doc('RA-1', aprobaciones=[{'rol': 'Aprobador', 'nombre': '', 'fecha': ''}]))
    assert 'orden-aprobacion-invertido' not in tipos(r)
    assert any('versión 2.0' in n for n in r['notas'])


# ── Robustez, nota y motor ────────────────────────────────────────────────────

@pytest.mark.parametrize('basura', [None, 5, [], 'x', {'secciones': 'texto'}, {'secciones': [1, None, {'tcs': 3}]},
                                    {'secciones': [{'tcs': [None, 5, {'tcId': 7}], 'filas': 'x'}], 'matrizAprobaciones': 7},
                                    {'document': 'x', 'package': [], 'matrizAprobaciones': [None, 3]}])
def test_documentos_con_forma_inesperada_no_lanzan(basura):
    for tipo in ('urs', 'iiq', 'piq', 'mtr', 'roq', 'vp', 'ioq'):
        r = cp.verificar({tipo: basura, 'otro': doc('X-1')})
        assert isinstance(r['hallazgos'], list) and isinstance(r['notas'], list)
    cp.verificar(basura)


def test_una_verificacion_que_falla_se_anota_y_no_tira_las_otras(monkeypatch):
    def rota(paquete, ctx):
        raise RuntimeError('boom')
    monkeypatch.setattr(cp, 'VERIFICACIONES', (('rota', rota), ('version y categoria GAMP', cp.verificar_version_y_gamp)))
    r = cp.verificar({'urs': doc('URS-1'), 'ra': doc('RA-1', version_sistema='9')})
    assert any('rota' in n for n in r['notas']) and 'version-sistema-distinta' in tipos(r)
    assert 'rota' not in r['alcance']['verificado']


def test_penalizacion_moderada_con_tope():
    assert cp.PENALIZACION_NOTA == {'MAYOR': 2, 'MENOR': 1, 'INFO': 0} and cp.TOPE_PENALIZACION_NOTA == 10
    hs = [cp.Hallazgo('t', 'MAYOR', [], '', '', '', '')] * 20
    assert cp.penalizacion(hs) == 10
    assert cp.penalizacion([cp.Hallazgo('t', 'MENOR', [], '', '', '', ''), cp.Hallazgo('t', 'INFO', [], '', '', '', '')]) == 1
    assert cp.penalizacion([]) == 0


def test_avisos_en_el_analisis_completo_bajan_la_nota_pero_no_bloquean(docs_min):
    r = motor.analizar({'projectId': 'P', 'documents': docs_min})
    c = r['coherenciaPaquete']
    assert c['hallazgos'] and 0 < c['penalizacion'] <= cp.TOPE_PENALIZACION_NOTA
    assert r['blockingIssues'] == []
    from app import tracer
    assert r['score'] == max(0, tracer.analyze(docs_min, None)['score'] - c['penalizacion'])
    assert 'avisos de coherencia del paquete' in r['summary']
    for h in c['hallazgos']:
        assert set(h) == {'tipo', 'severidad', 'documentos', 'ubicacion', 'encontrado', 'esperado', 'mensaje'}
        assert h['severidad'] in ('MAYOR', 'MENOR', 'INFO')
    assert c['alcance']['noVerificado'] and len(c['alcance']['verificado']) == len(cp.VERIFICACIONES)
    json.dumps(r)


def test_sin_documentos_reconocidos_la_nota_no_se_toca():
    r = motor.analizar({'projectId': 'P', 'documents': {'x': {'secciones': []}}})
    assert r['status'] == 'NO_DATA' and r['score'] == 0 and r['coherenciaPaquete']['hallazgos'] == []


# ── Fixtures del repo: las inconsistencias reales deben aparecer ──────────────

_FIXTURES = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..',
                                          'SMART_Validation', 'tests', 'fixtures'))


@pytest.fixture(scope='module')
def paquete_fixtures():
    docs = {}
    for ruta in sorted(glob.glob(os.path.join(_FIXTURES, '*-drp-sis-001.json'))):
        with open(ruta, encoding='utf-8') as fh:
            docs[os.path.basename(ruta).split('-')[0].lower()] = json.load(fh)
    return cp.verificar(docs)


def _de(r, tipo):
    return [h for h in r['hallazgos'] if h['tipo'] == tipo]


def test_fixtures_version_y_gamp(paquete_fixtures):
    v = _de(paquete_fixtures, 'version-sistema-distinta')
    assert {h['encontrado'] for h in v} == {'1.0'} and {h['esperado'] for h in v} == {'1.1'}
    assert {h['documentos'][0].split('-')[0] for h in v} == {'HLRA', 'URS', 'RA', 'IRA', 'AEX'}
    assert len({h['encontrado'] for h in _de(paquete_fixtures, 'categoria-gamp-distinta')}) == 2   # + la mayoritaria = 3 redacciones


def test_fixtures_conteos_que_no_suman(paquete_fixtures):
    ioq = _de(paquete_fixtures, 'resultado-declarado-no-coincide')
    assert len(ioq) == 1 and ioq[0]['documentos'] == ['IOQ-DRP-SIS-001'] and 'declara 47 y hay 46' in ioq[0]['mensaje']
    piq = [h for h in _de(paquete_fixtures, 'conteo-por-nivel-no-suma') if h['documentos'] == ['PIQ-DRP-SIS-001']]
    assert len(piq) == 1 and 'suman 16 y hay 15' in piq[0]['mensaje']


def test_fixtures_titulos_de_tc(paquete_fixtures):
    d = {h['documentos'][0]: h['ubicacion'] for h in _de(paquete_fixtures, 'titulo-tc-distinto-en-documento')}
    assert 'TC-IQ-002' in d['IIQ-DRP-SIS-001'] and 'TC-IQ-003' in d['IIQ-DRP-SIS-001']
    assert 'TC-OQ-009' in d['IOQ-DRP-SIS-001'] and 'TC-OQ-015' in d['IOQ-DRP-SIS-001']


def test_fixtures_fechas_ids_y_cobertura(paquete_fixtures):
    orden = {tuple(h['documentos']) for h in _de(paquete_fixtures, 'orden-aprobacion-invertido')}
    assert ('URS-DRP-SIS-001', 'VP-DRP-SIS-001') in orden and ('PIQ-DRP-SIS-001', 'RRM-DRP-SIS-001') in orden
    assert ('POQ-DRP-SIS-001', 'RIQ-DRP-SIS-001') in orden
    assert len(_de(paquete_fixtures, 'id-hallazgo-formato-mezclado')) == 1
    cob = _de(paquete_fixtures, 'cobertura-100-con-diferidos')
    # Antes: 4 hallazgos (URS-029 a 032 por su caso OBS TC-OQ-024). Cada uno de esos URS tiene, entre sus casos vinculados (protocolo, informe y fila de la MTR), alguno PASS: un requisito con
    # al menos un caso aprobado esta verificado, y las observaciones se informan aparte.
    assert cob == []


def test_fixtures_citas_y_sin_restos_de_plantilla(paquete_fixtures):
    assert _de(paquete_fixtures, 'cita-anexo-vi')
    assert all('GAMP-001' not in h['encontrado'] and 'GAMP-CAT' not in h['encontrado']
               for h in _de(paquete_fixtures, 'cita-gamp-con-seccion'))
    assert _de(paquete_fixtures, 'resto-plantilla') == [] and _de(paquete_fixtures, 'campo-obligatorio-vacio') == []


# ── 8b. cobertura: un requisito con al menos un caso PASS esta verificado ─────

def _cien(estados_por_tc, urs_ids=('URS-001',), mtr_extra=()):
    """estados_por_tc: [(tcId, urs, estado)] en un IOQ; la MTR declara 100 %."""
    mtr = doc('MTR-1', secciones=[texto('Cobertura de URS: 100 %.')] + list(mtr_extra))
    ioq = doc('IOQ-1', secciones=[matriz(*[tc(t, urs=[u], estado=e) for t, u, e in estados_por_tc])])
    return _cobertura(correr(urs=_urs(list(urs_ids)), mtr=mtr, ioq=ioq))


def test_cobertura_100_requisito_con_un_pass_y_otro_na_esta_verificado():
    assert _cien([('TC-OQ-001', 'URS-001', 'PASS'), ('TC-OQ-002', 'URS-001', 'NA')]) == []


def test_cobertura_100_requisito_con_pass_y_fail_esta_verificado_pero_solo_fail_no():
    assert _cien([('TC-OQ-001', 'URS-001', 'PASS'), ('TC-OQ-002', 'URS-001', 'FAIL')]) == []
    hs = _cien([('TC-OQ-001', 'URS-001', 'FAIL')])
    assert len(hs) == 1 and 'URS-001 (con TC fallido TC-OQ-001)' in hs[0]['mensaje']


def test_cobertura_100_requisito_con_pass_y_obs_esta_verificado():
    assert _cien([('TC-OQ-001', 'URS-001', 'PASS'), ('TC-OQ-002', 'URS-001', 'OBS')]) == []


def test_cobertura_100_requisito_con_todos_los_casos_na_dispara_con_los_ids():
    hs = _cien([('TC-OQ-001', 'URS-001', 'NA'), ('TC-OQ-002', 'URS-001', 'NA')])
    assert len(hs) == 1 and 'URS-001 (con TC N/A TC-OQ-001; TC-OQ-002)' in hs[0]['mensaje']


def test_cobertura_100_requisito_solo_observado_sigue_disparando():
    # Decision vigente (ffec09e, test_cobertura_100_con_urs_sin_tc_y_con_tc_observado): un requisito cuyo UNICO caso es OBS no
    # esta «verificado del todo». Ver OBS_CUENTA_COMO_VERIFICADO en coherencia_paquete.py.
    assert len(_cien([('TC-OQ-001', 'URS-001', 'OBS')])) == 1


def test_cobertura_100_diferido_en_la_mtr_dispara_aunque_tenga_un_pass():
    mtr_extra = [{'tipo': 'tabla-trazabilidad', 'filas': [{'ursId': 'URS-001', 'tcIq': '—', 'tcOq': 'TC-OQ-001', 'tcPq': '—',
                                                          'fechaEjecucion': 'Diferido'}]}]
    hs = _cien([('TC-OQ-001', 'URS-001', 'PASS')], mtr_extra=mtr_extra)
    assert len(hs) == 1 and 'URS-001 (marcado como diferido)' in hs[0]['mensaje']
