"""Registro de versiones legibles de las piezas de los agentes (agentes/versiones.py)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agentes import arbol_gamp, clasificador_gamp, lector_descripcion, lector_reduccion, versiones  # noqa: E402

# Pares ya liberados: editar uno obliga a tocar este archivo y versiones.json, a la vista del revisor (C16).
LIBERADAS = {
    ("clasificador_gamp.instrucciones", "GAMPI-INS-1", "c9e74e6b0a59"),
    ("clasificador_gamp.guia", "gamp-guia-0.10", "5414bcba55ce"),
    ("lector.reduccion", "L-RED-0.1", "73725b7c8c97"),
    ("lector.descripcion.instrucciones", "L-DESC-INS-0.1", "68ca005bdc20"),
    ("lector.descripcion.verificacion", "L-DESC-VER-0.1", "405c15faae6f"),
}


def test_instrucciones_vigentes_de_gampi_estan_registradas():
    guia = arbol_gamp.cargar_guia()
    h = versiones.huella_texto(clasificador_gamp.texto_sistema(guia))
    assert versiones.registrada("clasificador_gamp.instrucciones", clasificador_gamp.VERSION_INSTRUCCIONES, h)


def test_guia_vigente_registrada():
    guia = arbol_gamp.cargar_guia()
    h = versiones.huella_texto(json.dumps(guia, sort_keys=True, ensure_ascii=False))
    assert versiones.registrada("clasificador_gamp.guia", guia["version"], h)


def test_huella_distinta_no_esta_registrada():
    assert not versiones.registrada("clasificador_gamp.instrucciones", "GAMPI-INS-1", "000000000000")
    assert not versiones.registrada("pieza.inexistente", "X", "000000000000")


def test_ninguna_huella_se_repite_dentro_de_una_pieza():
    for pieza, mapa in versiones.registro().items():
        assert len(set(mapa.values())) == len(mapa), pieza


def test_huella_ignora_finales_de_linea_de_windows():
    assert versiones.huella_texto("a\r\nb") == versiones.huella_texto("a\nb") and len(versiones.huella_texto("x")) == 12


def test_pieza_arma_el_par():
    assert versiones.pieza("V-1", "abc") == {"legible": "V-1", "huella": "abc"}


def test_las_versiones_liberadas_siguen_registradas():
    for pieza, legible, huella in LIBERADAS:
        assert versiones.registrada(pieza, legible, huella), (pieza, legible)


def test_reduccion_vigente_registrada():
    # C17: la huella cubre lector_palabras.json, lector_entrada.py y lector_reduccion.py; si se toca uno de los tres hay que
    # volver a registrarla en versiones.json (y subir L-RED-* si cambio el comportamiento).
    assert versiones.registrada("lector.reduccion", lector_reduccion.VERSION_LEGIBLE, lector_reduccion.huella())
    assert lector_reduccion.version() == {"legible": "L-RED-0.1", "huella": lector_reduccion.huella()}
    ruta = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentes", "lector_palabras.json")
    with open(ruta, encoding="utf-8") as f:
        assert json.load(f)["version"] == lector_reduccion.VERSION_LEGIBLE


def test_descripcion_vigente_registrada():
    # Cambiar las instrucciones, el esquema o lector_descripcion.py obliga a subir L-DESC-* y a registrar la huella nueva.
    assert versiones.registrada("lector.descripcion.instrucciones", lector_descripcion.VERSION_INSTRUCCIONES,
                                lector_descripcion.huella_instrucciones())
    assert versiones.registrada("lector.descripcion.verificacion", lector_descripcion.VERSION_VERIFICACION,
                                lector_descripcion.huella_verificacion())

