"""Los nombres de documento salen de una sola lista: corre en la bateria la prueba de Node `ui/nombres-documentos.test.cjs` y comprueba
que Python lee la misma."""
import os
import subprocess

from agentes import nombres_documentos, redactor_hlra_documento, redactor_vp_modelo

AQUI = os.path.dirname(os.path.abspath(__file__))


def test_la_lista_unica_de_nombres():
    r = subprocess.run(["node", os.path.join(AQUI, "ui", "nombres-documentos.test.cjs")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-4000:]


def test_los_catalogos_de_los_redactores_toman_los_nombres_de_la_lista():
    for d in redactor_hlra_documento.matriz()["documentos"]:
        assert d["titulo"] == nombres_documentos.es(d["sigla"])
        assert d["etiqueta"] == f"{d['sigla']} — {d['titulo']}"
    definiciones = dict(redactor_vp_modelo.catalogo()["definiciones"])
    assert not any("{" in texto for texto in definiciones.values())
    for sigla in ("URS", "RRM", "IRA", "NCR", "VSR"):
        assert definiciones[sigla].startswith(nombres_documentos.es(sigla) + ": ")
