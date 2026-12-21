"""Filtro de normas de los redactores: limite de palabra y mencion que la propia fuente trae literal. Datos inventados."""
import pytest

from agentes import redactor_frs_modelo as fm, redactor_hlra_modelo as hm, redactor_urs_modelo as um

NOMBRE = "Cuestionario adaptativo de categorización GAMP"
ASISTENTE = "Asistente GAMPI"


def _paquete():
    items = [{"ref": "d1:i1", "nombre": NOMBRE, "detalle": "Guía al usuario.", "citas": []},
             {"ref": "d1:i2", "nombre": ASISTENTE, "detalle": "Propone una categoría.", "citas": []}]
    return {"documentos": [{"codigo": "MAN", "sigla": "M", "items": items}], "mapa": {"pasos": []}, "ficha": {}, "descripcion": "",
            "urs": {"requisitos": []}}


def _o(ref):
    return [{"tipo": "manual", "ref": ref}]


def test_gampi_no_es_una_norma():
    assert um._RE_NORMA.search("Permitir usar el Asistente GAMPI") is None
    assert um._RE_NORMA.search("Permitir categorizar según GAMP 5") is not None
    for palabra in ("Ichigo", "Uspallata", "Isolado 1234", "Isoleucina"):
        assert um._RE_NORMA.search(palabra) is None, palabra


def test_urs_mencion_de_la_fuente_no_se_descarta():
    p = _paquete()
    assert um._motivo_texto("Permitir usar el Cuestionario adaptativo de categorización GAMP al crear el proyecto", _o("d1:i1"), p) is None
    assert um._motivo_texto("Permitir usar el Asistente GAMPI al crear el proyecto", _o("d1:i2"), p) is None


def test_urs_norma_que_la_fuente_no_trae_se_sigue_descartando():
    p = _paquete()
    assert um._motivo_texto("Permitir categorizar el sistema según GAMP 5 al crearlo", _o("d1:i2"), p) == "norma_citada"
    assert um._motivo_texto("Permitir cumplir 21 CFR Part 11 con el Asistente GAMPI", _o("d1:i2"), p) == "norma_citada"


def test_hlra_mencion_de_la_fuente_no_se_descarta():
    p = _paquete()
    base = hm._base_de_origenes(_o("d1:i1"), p)
    assert hm._motivo_texto("Permite usar el Cuestionario adaptativo de categorización GAMP al crear el proyecto", (10, 400), base,
                            fuente_norma=hm._fuente_norma(_o("d1:i1"), p)) is None
    assert hm._motivo_texto("Cumple 21 CFR Part 11 en todo el proyecto", (10, 400), base, fuente_norma=hm._fuente_norma(_o("d1:i1"), p)) == "id_o_norma"


def test_frs_mencion_de_la_fuente_no_se_descarta():
    p = _paquete()
    ctx = {"urs_ids": []}
    assert fm._sin_id_ni_norma("Permitir usar el Asistente GAMPI") is None
    assert fm._sin_id_ni_norma("Permitir usar el Asistente GAMPI", "Asistente GAMPI") is None
    assert fm._sin_id_ni_norma("Permitir categorizar según GAMP 5", "Asistente GAMPI") == "norma_citada"
    assert fm._sin_id_ni_norma("Permitir usar el Cuestionario adaptativo de categorización GAMP", NOMBRE) is None
    assert fm._fuente_norma([], _o("d1:i1"), p) and NOMBRE in fm._fuente_norma([], _o("d1:i1"), p)


def test_autoverificacion_no_marca_gampi_ni_la_funcion_citada():
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "analytics-service"))
    from app import autoverificacion as av
    for t in ("Asistente GAMPI", NOMBRE, "Permite usar el Cuestionario adaptativo de categorización GAMP al crear el proyecto"):
        doc = {"type": "URS", "secciones": [{"tipo": "texto", "titulo": "X", "contenido": t}]}
        assert av.verificar_normas(doc) == [], t
