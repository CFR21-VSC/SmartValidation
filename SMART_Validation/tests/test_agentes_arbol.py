"""Árbol de decisión de categoría GAMP: código puro, sin red."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agentes import arbol_gamp  # noqa: E402


@pytest.fixture(scope="module")
def guia():
    return arbol_gamp.cargar_guia()


def _resp(guia, **fijas):
    """Todas las preguntas en sin_dato, salvo las indicadas."""
    r = {p["id"]: "sin_dato" for p in guia["preguntas"]}
    r.update(fijas)
    return r


def _conjunto(guia, cat, valor_por_defecto=None, **fijas):
    """Responde el conjunto de una categoría con la respuesta que la apoya."""
    por_id = {p["id"]: p for p in guia["preguntas"]}
    r = {}
    for qid in guia["conjuntos"][cat]:
        r[qid] = por_id[qid]["apoya"]
    r.update(fijas)
    return r


def test_guia_tiene_24_preguntas_y_version(guia):
    assert guia["version"] == "gamp-guia-0.2"
    assert len(guia["preguntas"]) == 24
    ids = [p["id"] for p in guia["preguntas"]]
    assert len(set(ids)) == 24


def test_cargar_guia_valida_referencias(tmp_path):
    mala = {"version": "x", "preguntas": [{"id": "Q1", "tipo": "opcion", "texto": "t", "opciones": []}],
            "conjuntos": {"1": ["QX"]}, "reclasificaciones": []}
    with pytest.raises(ValueError):
        arbol_gamp.validar_guia(mala)
    dup = {"version": "x", "preguntas": [{"id": "Q1", "tipo": "opcion", "texto": "t", "opciones": []},
                                          {"id": "Q1", "tipo": "opcion", "texto": "t", "opciones": []}],
           "conjuntos": {}, "reclasificaciones": []}
    with pytest.raises(ValueError):
        arbol_gamp.validar_guia(dup)
    rec_mala = {"version": "x", "preguntas": [{"id": "Q1", "tipo": "opcion", "texto": "t", "opciones": []}],
                "conjuntos": {}, "reclasificaciones": [{"pregunta": "Z9", "respuesta": "si", "de": "1", "a": "4"}]}
    with pytest.raises(ValueError):
        arbol_gamp.validar_guia(rec_mala)


def test_plataforma_pura_es_categoria_1(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma", **_conjunto(guia, "1")), guia)
    assert r["resultado"] == "propuesta"
    assert r["categoria"] == "1"
    assert r["apoyo"] == {"a_favor": 5, "en_contra": 0, "sin_dato": 0}
    assert r["faltantes"] == []
    assert any("Q1 = plataforma" in f for f in r["recorrido"])


def test_herramienta_es_categoria_3(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", **_conjunto(guia, "3")), guia)
    assert (r["resultado"], r["categoria"]) == ("propuesta", "3")


def test_a_medida_es_categoria_5(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="a_medida", **_conjunto(guia, "5")), guia)
    assert (r["resultado"], r["categoria"]) == ("propuesta", "5")


@pytest.mark.parametrize("q2,esperada", [("sin_mod", "3"), ("config_basica", "3"),
                                         ("config_avanzada", "4"), ("codigo", "5")])
def test_software_segun_adaptacion(guia, q2, esperada):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2=q2, **_conjunto(guia, esperada)), guia)
    assert (r["resultado"], r["categoria"]) == ("propuesta", esperada)


def test_q1_sin_dato_requiere_humano_sin_categoria(guia):
    r = arbol_gamp.calcular(_resp(guia), guia)
    assert r["resultado"] == "requiere_humano"
    assert r["categoria"] is None
    assert r["faltantes"] == ["Q1"]


def test_q2_sin_dato_requiere_humano(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software"), guia)
    assert r["resultado"] == "requiere_humano"
    assert r["categoria"] is None
    assert r["faltantes"] == ["Q2"]


def test_q3_no_cambia_la_categoria(guia):
    base = _conjunto(guia, "3")
    a = arbol_gamp.calcular(_resp(guia, Q1="herramienta", Q3="no_regulados", **base), guia)
    b = arbol_gamp.calcular(_resp(guia, Q1="herramienta", Q3="regulatorios", **base), guia)
    assert a["categoria"] == b["categoria"] == "3"
    assert any("Q3" in f for f in b["recorrido"])


def test_reclasificacion_1_a_4_por_logica_de_negocio(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma", **_conjunto(guia, "4"), Q1_2="no"), guia)
    assert r["categoria"] == "4"
    assert any("pasa de categoría 1 a 4" in f for f in r["recorrido"])


def test_reclasificacion_3_a_4(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", **_conjunto(guia, "4"), Q3_4="no"), guia)
    assert r["categoria"] == "4"


def test_reclasificacion_4_a_5_por_codigo_a_medida(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada",
                                  **_conjunto(guia, "5"), Q4_4="si"), guia)
    assert r["categoria"] == "5"
    assert any("Q4_4 = si → pasa de categoría 4 a 5" in f for f in r["recorrido"])


def test_ciclo_4_5_4_se_corta():
    # Guía armada en la prueba (la real ya no tiene regla 5 -> 4): 4 -> 5 por QA, y en 5 la regla QB mandaría a 4 (ya visitada).
    def preg(i, cat):
        return {"id": i, "tipo": "si_no", "categoria": cat, "apoya": "si", "texto": "t"}
    guia = {"version": "t", "preguntas": [
        {"id": "Q1", "tipo": "opcion", "texto": "t", "opciones": [{"valor": v, "texto": v} for v in ("plataforma", "software", "a_medida", "herramienta")]},
        {"id": "Q2", "tipo": "opcion", "texto": "t", "opciones": [{"valor": v, "texto": v} for v in ("sin_mod", "config_basica", "config_avanzada", "codigo")]},
        {"id": "Q3", "tipo": "opcion", "texto": "t", "opciones": [{"valor": "x", "texto": "x"}]},
        preg("QA", "4"), preg("QB", "5")],
        "conjuntos": {"1": ["QA"], "3": ["QA"], "4": ["QA"], "5": ["QB"]},
        "reclasificaciones": [{"pregunta": "QA", "respuesta": "si", "de": "4", "a": "5"},
                              {"pregunta": "QB", "respuesta": "si", "de": "5", "a": "4"}]}
    arbol_gamp.validar_guia(guia)
    r = arbol_gamp.calcular({"Q1": "software", "Q2": "config_avanzada", "Q3": "x", "QA": "si", "QB": "si"}, guia)
    assert r["categoria"] == "5"
    assert any("ya visitada" in f for f in r["recorrido"])


def test_q5_4_ya_no_baja_de_5_a_4_en_la_guia_real(guia):
    # Un desarrollo a medida es categoría 5 aunque el proveedor entregue documentación de validación.
    assert not [x for x in guia["reclasificaciones"] if x["de"] == "5"]
    r = arbol_gamp.calcular(_resp(guia, Q1="a_medida", **_conjunto(guia, "5", Q5_4="si")), guia)
    assert r["categoria"] == "5" and r["resultado"] == "propuesta"
    assert not any("pasa de categoría 5" in f for f in r["recorrido"])
    q54 = next(p for p in guia["preguntas"] if p["id"] == "Q5_4")
    assert q54["apoya"] == "si" and "Q5_4" in guia["conjuntos"]["5"]


def test_cadena_1_4_5(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma", Q1_2="no", Q4_4="si",
                                  **_conjunto(guia, "5")), guia)
    assert r["categoria"] == "5"


def test_pregunta_de_regla_sin_dato_va_a_faltantes_y_requiere_humano(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada",
                                  **_conjunto(guia, "4", Q4_4="sin_dato")), guia)
    assert "Q4_4" in r["faltantes"]
    assert r["resultado"] == "requiere_humano"
    assert r["categoria"] == "4"


def test_mas_de_la_mitad_sin_dato_requiere_humano(guia):
    # conjunto de 3: 4 preguntas; 3 sin dato > 2
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", Q3_1="si"), guia)
    # Q3_4 sin_dato dispara la regla: también va a faltantes
    assert r["resultado"] == "requiere_humano"
    assert r["categoria"] == "3"
    assert r["apoyo"]["sin_dato"] == 3


def test_en_contra_mayor_que_a_favor_requiere_humano(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", Q3_1="no", Q3_2="no", Q3_3="no", Q3_4="si"), guia)
    assert r["resultado"] == "requiere_humano"
    assert r["apoyo"] == {"a_favor": 1, "en_contra": 3, "sin_dato": 0}
    assert r["categoria"] == "3"


def test_exactamente_la_mitad_sin_dato_no_basta_solo(guia):
    # 2 de 4 sin dato (Q3_2, Q3_3), Q3_4 contestada si, Q3_1 si: 2 a favor, sin en contra
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", Q3_1="si", Q3_4="si"), guia)
    assert r["resultado"] == "propuesta"


def test_faltante_ausente_se_trata_como_sin_dato(guia):
    r = arbol_gamp.calcular({"Q1": "herramienta"}, guia)
    assert r["resultado"] == "requiere_humano"


def test_valor_invalido_levanta_error(guia):
    with pytest.raises(ValueError):
        arbol_gamp.calcular(_resp(guia, Q1="otra_cosa"), guia)


def test_guia_es_json_utf8_valido():
    ruta = os.path.join(os.path.dirname(arbol_gamp.__file__), "guia_gamp.json")
    with open(ruta, encoding="utf-8") as f:
        assert json.load(f)["version"] == "gamp-guia-0.2"
