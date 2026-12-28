"""Los nombres de documento salen de una sola lista: corre en la bateria la prueba de Node `ui/nombres-documentos.test.cjs` y comprueba
que Python lee la misma."""
import os
import re
import subprocess

import pytest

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


@pytest.mark.parametrize("tipo", ["URS", "FRS", "HLRA", "RA", "VP"])
def test_la_portada_de_cada_redactor_sale_de_la_lista(tipo):
    ruta = os.path.join(AQUI, os.pardir, "agentes", f"redactor_{tipo.lower()}_documento.py")
    with open(ruta, encoding="utf-8") as f:
        codigo = f.read()
    assert f'nombres_documentos.portada("{tipo}"' in codigo
    assert not re.search('"(titleEs|titleEn|headerTitle)"', codigo), "titulo de portada escrito a mano"


def test_la_portada_armada_con_la_lista():
    assert nombres_documentos.portada("RA") == {"titleEs": "ANÁLISIS DE RIESGOS FUNCIONAL", "titleEn": "FUNCTIONAL RISK ASSESSMENT (RA)",
                                               "headerTitle": "Análisis de Riesgos Funcional (RA)"}
    assert nombres_documentos.portada("HLRA", sigla_en_encabezado=False)["headerTitle"] == "Análisis de Riesgo de Alto Nivel"
