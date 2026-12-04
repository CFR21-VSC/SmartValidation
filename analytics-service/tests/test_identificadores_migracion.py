"""Diferencias de conducta al pasar cada modulo al lector unico (app/identificadores.py), una prueba por caso.
Cada prueba dice que hacia la lectura vieja y por que estaba mal. Datos ficticios."""
from app import tracer
from helpers import mtr_doc, proto_doc, ra_doc, tc, urs_doc


# ── tracer ───────────────────────────────────────────────────────────────────

def test_tracer_urs_mal_escritos_se_leen_y_no_se_pierden():
    # Antes: 'urs-002' y 'URS 003' desaparecian del URS sin aviso; 'URS-1' quedaba como 'URS-1'.
    r = tracer.analyze({'urs': urs_doc(['URS-001', 'urs-002', 'URS 003', 'URS-4'])}, None)
    assert [m.ursId for m in r['matrix']] == ['URS-001', 'URS-002', 'URS-003', 'URS-004']
    assert r['stats'].ursTotal == 4


def test_tracer_tc_con_id_mal_escrito_cubre_igual():
    # Antes: 'tc-oq-001' no pasaba el patron y el TC no existia; el URS quedaba sin cobertura.
    docs = {'urs': urs_doc(['URS-001']),
            'poq': proto_doc([tc('tc-oq-001', urs=['urs 001'])])}
    r = tracer.analyze(docs, None)
    assert r['stats'].ursWithTC == 1
    assert r['matrix'][0].tcOQ == ['TC-OQ-001']


def test_tracer_urs_vinculados_en_lista_descarta_lo_que_no_es_un_id():
    # Antes: una lista con 'N/A' dejaba 'N/A' como "URS cubierto" y, con MTR, generaba el hueco
    # "N/A tiene TC en protocolo pero no esta en la MTR".
    docs = {'urs': urs_doc(['URS-001']),
            'mtr': mtr_doc([('URS-001', 'TC-IQ-001', '—', '—')]),
            'piq': proto_doc([tc('TC-IQ-001', urs=['URS-001', 'N/A'])]),
            'poq': proto_doc([tc('TC-OQ-001', urs=['pendiente'])])}
    r = tracer.analyze(docs, None)
    assert not [g for g in r['gaps'] if g.ursId in ('N/A', 'pendiente')]
    assert r['stats'].orphanedTC == ['TC-OQ-001']


def test_tracer_referencias_del_ra_en_texto_libre():
    # Antes: 'URS 001' (con espacio) se partia en 'URS' y '001' y no se leia como referencia.
    r = tracer.analyze({'urs': urs_doc(['URS-001', 'URS-002']),
                        'ra': ra_doc([('RA-001', 'URS 001 | urs-002', 1, 1, 1)])}, None)
    assert [m.raVinculado for m in r['matrix']] == ['RA-001', 'RA-001']


# ── cascade_checker ──────────────────────────────────────────────────────────

def test_cascada_cuenta_los_urs_mal_escritos():
    # Antes: solo se contaban los 'URS-NNN' exactos; 'urs-002' y 'URS 003' no entraban en el conteo de requisitos.
    from app.cascade_checker import _count_urs_ids
    doc = urs_doc(['URS-001', 'urs-002', 'URS 003', 'URS-NF-004', 'URS-1b'])
    assert _count_urs_ids(doc) == 4


def test_cascada_cuenta_componentes_con_guion_raro_y_sigue_contando_las_variantes():
    # Antes: 'COMP-SW-01' y 'comp-3' ya contaban (prefijo COMP-); 'COMP–005' (guion medio) no.
    from app.cascade_checker import _count_components
    ira = {'secciones': [{'filas': [
        {'id': 'COMP-001'}, {'id': 'COMP-SW-01'}, {'componente': 'comp-3'}, {'id': 'X-001'},
        [{'text': 'COMP-004'}], ['COMP–005'], ['Otro'],
    ]}]}
    assert _count_components(ira) == 5


# ── coherence_pack ───────────────────────────────────────────────────────────

def _pack(docs, para=''):
    from app.coherence_pack import build_coherence_pack
    return build_coherence_pack(docs, 'P', para)


def test_pack_referencia_a_urs_escrito_distinto_no_es_referencia_rota():
    # Antes: el RA citaba 'URS-1' (se guardaba tal cual) y el pack decia "Referencia a URS-1 que NO existe",
    # aunque URS-001 existe; y un 'urs-001' en minuscula se descartaba sin aviso.
    p = _pack({'URS': urs_doc(['URS-001', 'URS-002']),
               'RA': ra_doc([('RA-001', 'URS-1', 1, 1, 1), ('RA-002', 'urs 002', 1, 1, 1)])})
    assert p['referenceErrors'] == []
    assert p['validReferenceIds']['raUrsLinks'] == {'RA-001': ['URS-001'], 'RA-002': ['URS-002']}


def test_pack_tc_con_referencias_mal_escritas_cuenta_la_cobertura():
    # Antes: 'urs-001' en la lista y 'ra-001' se descartaban: URS-001 aparecia "sin OQ" y RA-001 "sin TC".
    p = _pack({'URS': urs_doc(['URS-001']), 'RA': ra_doc([('RA-001', 'URS-001', 1, 1, 1)]),
               'POQ': proto_doc([tc('TC-OQ-001', urs=['urs-001'], ra='ra-001')])})
    assert p['coverage']['ursWithoutOQ'] == []
    assert p['coverage']['raWithoutTc'] == []
    assert p['referenceErrors'] == []


def test_pack_tc_con_id_mal_escrito_se_informa_y_se_cuenta_una_vez():
    p = _pack({'POQ': proto_doc([tc('TC-OQ-001'), tc('tc-oq-2'), tc('TC-OQ-002')])})
    inv = p['idInventory']['TC-OQ']
    assert inv['existing'] == ['TC-OQ-001', 'TC-OQ-002'] and inv['nextId'] == 'TC-OQ-003'


# ── coherencia_paquete ───────────────────────────────────────────────────────

def test_paquete_mtr_con_tc_sin_ceros_no_es_tc_inexistente():
    # Antes: 'TC-OQ-14' en la MTR se expandia con el ancho escrito ('TC-OQ-14') y no coincidia con 'TC-OQ-014':
    # avisaba "la MTR cita un TC que no existe" aunque el TC existe.
    import test_coherencia_paquete as t
    poq = t._poq(t.tc('TC-OQ-014', urs=['URS-014']))
    r = t.correr(poq=poq, mtr=t._mtr([('URS-014', '—', 'TC-OQ-14')]))
    assert t.tipos(r) == []


def test_paquete_rango_de_la_mtr_sale_en_formato_canonico():
    import test_coherencia_paquete as t
    poq = t._poq(t.tc('TC-OQ-014', urs=['URS-014']), t.tc('TC-OQ-015', urs=['URS-014']))
    r = t.correr(poq=poq, mtr=t._mtr([('URS-014', '—', 'TC-OQ-14 a 15')]))
    assert t.tipos(r) == []


def test_paquete_titulos_de_tc_con_id_mal_escrito_en_el_informe_se_comparan():
    # Antes: el TC 'tc-iq-001' del informe no pasaba el patron exacto y no se comparaba con el protocolo.
    import test_coherencia_paquete as t
    piq = t.doc('PIQ-1', secciones=[t.matriz(t.tc('TC-IQ-001', 'Verificar acceso web'), tipo='tabla-test-case')])
    iiq = t.doc('IIQ-1', secciones=[t.matriz(t.tc('tc-iq-001', 'Verificar acceso'), tipo='tabla-test-case')])
    assert 'titulo-tc-distinto-protocolo-informe' in t.tipos(t.correr(piq=piq, iiq=iiq))


# ── Paso 3.2 (2): la MTR no cubre con un TC que no existe ─────────────────────

def test_mtr_con_tc_inexistente_no_cubre_el_requisito():
    docs = {'urs': urs_doc(['URS-001', 'URS-002', 'URS-003']),
            'poq': proto_doc([tc('TC-OQ-001', urs=['URS-001'])]),
            'mtr': mtr_doc([('URS-001', '—', 'TC-OQ-001', '—'), ('URS-002', '—', 'TC-OQ-999', '—'),
                            ('URS-003', 'pendiente', '—', '—')])}
    r = tracer.analyze(docs, None)
    assert r['stats'].orphanedURS == ['URS-002', 'URS-003']
    d = {g.ursId: g.description for g in r['gaps']}
    assert 'TC-OQ-999' in d['URS-002'] and 'no existe' in d['URS-002']
    assert 'pendiente' in d['URS-003']
    assert r['status'] == 'GAPS_FOUND'


def test_mtr_con_tc_que_existe_o_rango_o_formato_raro_sigue_cubriendo():
    docs = {'urs': urs_doc(['URS-001', 'URS-002']),
            'poq': proto_doc([tc('TC-OQ-014', urs=['URS-009']), tc('TC-OQ-015', urs=['URS-009'])]),
            'mtr': mtr_doc([('URS-001', '—', 'TC-OQ-14 a 15', '—'), ('URS-002', 'tc-oq-015 | TC-OQ-999', '—', '—')])}
    assert tracer.analyze(docs, None)['stats'].orphanedURS == []


def test_mtr_sin_protocolos_no_se_puede_verificar_y_cubre_como_antes():
    docs = {'urs': urs_doc(['URS-001']), 'mtr': mtr_doc([('URS-001', '—', 'TC-OQ-001', '—')])}
    assert tracer.analyze(docs, None)['stats'].orphanedURS == []


# ── Paso 3.2 (3): los controles viejos leen tipo-2, tipo-3 ────────────────────

def test_requisito_en_el_segundo_urs_no_es_referencia_rota_ni_hueco():
    docs = {'urs': urs_doc(['URS-001']), 'urs-2': urs_doc(['URS-002']),
            'ra': ra_doc([('RA-001', 'URS-001', 1, 1, 1)]), 'ra-2': ra_doc([('RA-002', 'URS-002', 1, 1, 1)]),
            'poq': proto_doc([tc('TC-OQ-001', ['URS-001'], 'RA-001')]),
            'poq-2': proto_doc([tc('TC-OQ-002', ['URS-002'], 'RA-002')]),
            'mtr': mtr_doc([('URS-001', '—', 'TC-OQ-001', '—')]), 'mtr-2': mtr_doc([('URS-002', '—', 'TC-OQ-002', '—')])}
    r = tracer.analyze(docs, None)
    assert r['stats'].ursTotal == 2 and r['stats'].orphanedURS == [] and r['stats'].risksTotal == 2
    assert r['stats'].unmitigatedRisks == [] and r['status'] == 'OK'
    p = _pack(docs)
    assert p['referenceErrors'] == []
    assert p['idInventory']['URS']['existing'] == ['URS-001', 'URS-002']
    assert p['idInventory']['TC-OQ']['nextId'] == 'TC-OQ-003'
    assert p['idInventory']['RA']['existing'] == ['RA-001', 'RA-002']


def test_tipo_con_mayusculas_y_modulo_tambien_se_leen():
    docs = {'URS': urs_doc(['URS-001']), 'URS-2': urs_doc(['URS-002']), 'PIQ-MOD1': proto_doc([tc('TC-IQ-001')])}
    assert tracer.analyze(docs, None)['stats'].ursTotal == 2
    assert _pack(docs)['idInventory']['TC-IQ']['existing'] == ['TC-IQ-001']


# ── Paso 3.2: riesgo.componentes_ira con el lector unico ──────────────────────

def test_ira_componentes_misma_lectura_y_guion_raro():
    from app.riesgo import componentes_ira
    ira = {'document': {'escalaRiesgo': 'v2'}, 'secciones': [{'tipo': 'tabla-componentes-ira', 'filas': [
        {'id': 'COMP-001', 'S': 1, 'P': 1, 'D': 1}, {'id': 'COMP-SW-01', 'S': 1, 'P': 1, 'D': 1},
        {'id': 'comp-3', 'S': 1, 'P': 1, 'D': 1}, {'id': 'COMP\u2013004', 'S': 1, 'P': 1, 'D': 1},
        {'id': 'X-005', 'S': 1, 'P': 1, 'D': 1}]}]}
    # COMP-SW-01 se sigue leyendo (formato pendiente de decision del dueño); el guion medio ahora tambien cuenta.
    assert sorted(componentes_ira(ira)) == ['COMP-001', 'COMP-SW-01', 'COMP\u2013004', 'comp-3']
