"""Constructores de documentos minimos para las pruebas del motor (datos ficticios)."""


def urs_doc(ids, desc=None):
    """URS con la tabla de requerimientos: [id, fuente, descripcion, tipo, criticidad]."""
    filas = []
    for i in ids:
        d = (desc or {}).get(i, f'Requisito de prueba {i}')
        filas.append([i, 'SOP-PRUEBA 1.1', d, 'M', 'ALTA'])
    return {'secciones': [{
        'tipo': 'tabla',
        'columnas': ['URS-ID', 'Fuente', 'El sistema DEBERÁ...', 'Tipo', 'Criticidad'],
        'filas': filas,
    }]}


def ra_doc(riesgos):
    """RA con filas-objeto. riesgos: lista de (id, urs, S, P, D)."""
    return {'secciones': [{
        'tipo': 'tabla',
        'filas': [{'id': i, 'urs': u, 'S': s, 'P': p, 'D': d} for (i, u, s, p, d) in riesgos],
    }]}


def tc(tc_id, urs=(), ra='', nivel=''):
    return {'tcId': tc_id, 'ursVinculados': list(urs), 'raVinculado': ra, 'nivel': nivel}


def proto_doc(tcs):
    return {'secciones': [{'tipo': 'tabla-test-case', 'tcs': list(tcs)}]}


def mtr_doc(filas):
    """filas: lista de (ursId, tcIq, tcOq, tcPq)."""
    return {'secciones': [{
        'tipo': 'tabla-trazabilidad',
        'filas': [{'ursId': u, 'tcIq': i, 'tcOq': o, 'tcPq': p} for (u, i, o, p) in filas],
    }]}
