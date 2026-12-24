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


def test_la_memo_no_retiene_textos_despues_de_verificar_un_paquete():
    from app import coherencia_paquete as cp
    assert 'autoverif.vaciar_memo()' in open(cp.__file__, encoding='utf-8').read()
    av._es_basura('texto cualquiera ' * 10)
    assert av._es_basura.cache_info().currsize >= 1
    av.vaciar_memo()
    for f in (av._es_basura, av._tiene_marca, av._menciones, av._ids_en, av._normas_de_texto, av._tiene_frase):
        assert f.cache_info().currsize == 0
