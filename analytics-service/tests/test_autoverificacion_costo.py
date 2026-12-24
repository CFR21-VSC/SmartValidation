"""El mismo texto enorme repetido en muchos campos y documentos se examina una sola vez (costo lineal en el tamano distinto)."""
import time

from app import autoverificacion as av


def test_texto_enorme_repetido_se_examina_una_vez():
    t = 'x' + ' ' * 900_000 + 'y'
    secs = [{'tipo': 'texto', 'titulo': t, 'bloques': [{'texto': t}, {'texto': t}]} for _ in range(40)]
    doc = {'type': 'URS', 'secciones': secs, 'document': {'code': t, 'version': t}}
    t0 = time.perf_counter()
    for _ in range(10):
        av.verificar_estructura(doc)
    assert time.perf_counter() - t0 < 2.0


def test_basura_y_marca_siguen_detectandose_en_texto_largo_repetido():
    t = ('a ' * 50_000) + 'undefined'
    doc = {'type': 'URS', 'secciones': [{'tipo': 'texto', 'titulo': t}, {'tipo': 'texto', 'titulo': t + '\x01'}]}
    codigos = {h['codigo'] for h in av.verificar_estructura(doc)}
    assert {'texto_basura', 'marca_sin_resolver'} <= codigos
