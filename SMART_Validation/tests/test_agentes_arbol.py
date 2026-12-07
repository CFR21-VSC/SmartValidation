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


def test_guia_tiene_27_preguntas_y_version(guia):
    assert guia["version"] == "gamp-guia-0.4"
    assert len(guia["preguntas"]) == 27
    ids = [p["id"] for p in guia["preguntas"]]
    assert len(set(ids)) == 27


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
    assert r["apoyo"] == {"a_favor": 2, "en_contra": 0, "sin_dato": 0}   # Q1_1, Q1_3 y Q1_4 son informativas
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
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", **_conjunto(guia, "4"), Q3_4="si"), guia)
    assert r["categoria"] == "4"


def test_reclasificacion_4_a_5_por_codigo_a_medida(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada",
                                  **_conjunto(guia, "5"), Q4_4="si", Q4_7="no"), guia)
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
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma", Q1_2="no", Q4_4="si", Q4_7="no",
                                  **_conjunto(guia, "5")), guia)
    assert r["categoria"] == "5"


def test_pregunta_de_regla_sin_dato_va_a_faltantes_y_requiere_humano(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada",
                                  **_conjunto(guia, "4", Q4_4="sin_dato")), guia)
    assert "Q4_4" in r["faltantes"]
    assert r["resultado"] == "requiere_humano"
    assert r["categoria"] == "4"


def test_mas_de_la_mitad_sin_dato_requiere_humano(guia):
    # conjunto 3: solo Q3_1 y Q3_4 cuentan (Q3_2 y Q3_3 son informativas); las dos sin dato
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta"), guia)
    assert r["resultado"] == "requiere_humano"
    assert r["categoria"] == "3"
    assert r["apoyo"]["sin_dato"] == 2


def test_en_contra_mayor_que_a_favor_requiere_humano(guia):
    # conjunto 4 (cuentan Q4_1, Q4_2, Q4_4 y Q4_6): Q4_4 = no apoya; las otras tres van en contra
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada", Q4_1="no", Q4_2="no", Q4_4="no", Q4_6="no"), guia)
    assert r["resultado"] == "requiere_humano"
    assert r["apoyo"] == {"a_favor": 1, "en_contra": 3, "sin_dato": 0}
    assert r["categoria"] == "4"


def test_exactamente_la_mitad_sin_dato_no_basta_solo(guia):
    # 2 de 4 contadas sin dato (Q4_2, Q4_6): no es "más de la mitad"; sin en contra
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada", Q4_1="si", Q4_4="no"), guia)
    assert r["resultado"] == "propuesta" and r["apoyo"]["sin_dato"] == 2


def test_faltante_ausente_se_trata_como_sin_dato(guia):
    r = arbol_gamp.calcular({"Q1": "herramienta"}, guia)
    assert r["resultado"] == "requiere_humano"


def test_valor_invalido_levanta_error(guia):
    with pytest.raises(ValueError):
        arbol_gamp.calcular(_resp(guia, Q1="otra_cosa"), guia)


def test_guia_es_json_utf8_valido():
    ruta = os.path.join(os.path.dirname(arbol_gamp.__file__), "guia_gamp.json")
    with open(ruta, encoding="utf-8") as f:
        assert json.load(f)["version"] == "gamp-guia-0.4"


# ---------------------------------------------------------------- guía 0.3
@pytest.mark.parametrize("q2,cat", [("sin_mod", "3"), ("config_basica", "3"), ("config_avanzada", "4"), ("codigo", "5")])
def test_equipo_con_software_embebido_pasa_por_q2(guia, q2, cat):
    r = arbol_gamp.calcular(_resp(guia, Q1="equipo", Q2=q2, **_conjunto(guia, cat)), guia)
    assert r["categoria"] == cat and r["resultado"] == "propuesta"
    assert any("Q1 = equipo" in f for f in r["recorrido"])


def test_equipo_con_q2_sin_dato_requiere_humano(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="equipo"), guia)
    assert r["resultado"] == "requiere_humano" and r["faltantes"] == ["Q2"] and r["categoria"] is None


def test_herramienta_sigue_yendo_directo_a_3(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", **_conjunto(guia, "3")), guia)
    assert r["categoria"] == "3"


def test_q1_tiene_la_opcion_equipo_y_q2_los_textos_nuevos(guia):
    por_id = {p["id"]: p for p in guia["preguntas"]}
    assert "equipo" in [o["valor"] for o in por_id["Q1"]["opciones"]]
    assert [o["valor"] for o in por_id["Q2"]["opciones"]] == ["sin_mod", "config_basica", "config_avanzada", "codigo"]
    assert "equipo con software embebido" in por_id["Q2"]["texto"]


INFORMATIVAS = {"Q1_1", "Q1_3", "Q1_4", "Q3_2", "Q3_3", "Q4_3", "Q4_5", "Q4_7", "Q2_MIN", "Q2_MAX", "Q5_1", "Q5_2", "Q5_4", "Q5_6"}


def test_las_catorce_preguntas_informativas(guia):
    assert {p["id"] for p in guia["preguntas"] if p.get("informativa")} == INFORMATIVAS


def test_informativa_en_contra_o_sin_dato_no_cambia_apoyo_ni_resultado(guia):
    base = arbol_gamp.calcular(_resp(guia, Q1="a_medida", **_conjunto(guia, "5")), guia)
    assert base["resultado"] == "propuesta"
    por_id = {p["id"]: p for p in guia["preguntas"]}
    for valor in ("no", "sin_dato"):
        cambios = {q: valor for q in ("Q5_1", "Q5_2", "Q5_4", "Q5_6")}
        r = arbol_gamp.calcular(_resp(guia, Q1="a_medida", **_conjunto(guia, "5", **cambios)), guia)
        assert r["apoyo"] == base["apoyo"] and r["resultado"] == "propuesta" and r["categoria"] == "5"
    assert base["apoyo"]["a_favor"] == 2 and base["apoyo"]["en_contra"] == 0   # Q5_3 y Q5_5
    assert any("sobre 2 preguntas" in f for f in base["recorrido"])


def test_una_pregunta_informativa_no_puede_ser_de_una_reclasificacion(guia):
    mala = json.loads(json.dumps(guia))
    mala["reclasificaciones"].append({"pregunta": "Q4_3", "respuesta": "si", "de": "4", "a": "5"})
    with pytest.raises(ValueError):
        arbol_gamp.validar_guia(mala)


def test_enunciados_en_positivo_y_reglas_invertidas(guia):
    por_id = {p["id"]: p for p in guia["preguntas"]}
    assert (por_id["Q1_5"]["apoya"], por_id["Q3_4"]["apoya"], por_id["Q5_5"]["apoya"]) == ("no", "no", "no")
    assert [(x["pregunta"], x["respuesta"], x["de"], x["a"]) for x in guia["reclasificaciones"]] == [
        ("Q1_2", "no", "1", "4"), ("Q1_5", "si", "1", "4"), ("Q3_4", "si", "3", "4"), ("Q4_4", "si", "4", "5")]
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma", **_conjunto(guia, "4"), Q1_5="si"), guia)
    assert r["categoria"] == "4"
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", **_conjunto(guia, "4"), Q3_4="si"), guia)
    assert r["categoria"] == "4"
    assert not [p["id"] for p in guia["preguntas"] if p["tipo"] == "si_no" and "NO " in p["texto"]]


# ---------------------------------------------------------------- guía 0.4: código en un componente aparte (Q4_7)
AVISO_COMPONENTE = {"codigo": "componente_aparte", "mensaje": (
    "Hay código o lógica a medida en un componente separado del sistema principal. Ese componente se clasifica "
    "aparte (normalmente categoría 5); la categoría informada corresponde al sistema principal.")}


def _servicio_configurado(guia, q47, q44="si"):
    return arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada",
                                     **_conjunto(guia, "4", Q4_4=q44, Q4_7=q47)), guia)


def test_q4_7_es_informativa_de_la_categoria_4_y_la_regla_tiene_salvo(guia):
    por_id = {p["id"]: p for p in guia["preguntas"]}
    assert por_id["Q4_7"]["tipo"] == "si_no" and por_id["Q4_7"]["informativa"] is True
    assert por_id["Q4_7"]["categoria"] == "4" and "Q4_7" in guia["conjuntos"]["4"]
    regla = [x for x in guia["reclasificaciones"] if x["pregunta"] == "Q4_4"][0]
    assert regla["salvo"] == {"pregunta": "Q4_7", "respuesta": "si"}


def test_q4_4_si_y_q4_7_no_reclasifica_a_5_como_antes(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada", **_conjunto(guia, "5"), Q4_4="si", Q4_7="no"), guia)
    assert r["resultado"] == "propuesta" and r["categoria"] == "5" and r["avisos"] == []


def test_q4_4_si_y_q4_7_si_no_reclasifica_deriva_y_avisa(guia):
    r = _servicio_configurado(guia, "si")
    assert r["resultado"] == "requiere_humano" and r["categoria"] == "4"
    assert r["avisos"] == [AVISO_COMPONENTE]
    assert r["faltantes"] == []
    assert any("Q4_7 = si" in f and "no se reclasifica" in f for f in r["recorrido"])


def test_q4_4_si_y_q4_7_sin_dato_deriva_con_q4_7_en_faltantes(guia):
    r = _servicio_configurado(guia, "sin_dato")
    assert r["resultado"] == "requiere_humano" and r["categoria"] == "4"
    assert "Q4_7" in r["faltantes"] and r["avisos"] == []


def test_con_q4_4_no_la_q4_7_no_influye(guia):
    for q47 in ("si", "no", "sin_dato"):
        r = _servicio_configurado(guia, q47, q44="no")
        assert r["resultado"] == "propuesta" and r["categoria"] == "4" and r["avisos"] == []
        assert r["faltantes"] == []


def test_q4_7_no_cuenta_en_el_apoyo(guia):
    a = _servicio_configurado(guia, "no", q44="no")["apoyo"]
    assert a == _servicio_configurado(guia, "si", q44="no")["apoyo"] == _servicio_configurado(guia, "sin_dato", q44="no")["apoyo"]


def test_el_salvo_tambien_rige_si_se_llega_a_la_4_por_otra_regla(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma", **_conjunto(guia, "4", Q4_4="si", Q4_7="si"), Q1_5="si"), guia)
    assert r["categoria"] == "4" and r["resultado"] == "requiere_humano" and r["avisos"] == [AVISO_COMPONENTE]


def test_guia_con_salvo_sobre_pregunta_inexistente_es_invalida(guia):
    mala = json.loads(json.dumps(guia))
    mala["reclasificaciones"][-1]["salvo"] = {"pregunta": "Z9", "respuesta": "si"}
    with pytest.raises(ValueError):
        arbol_gamp.validar_guia(mala)


def test_los_resultados_de_error_del_arbol_traen_avisos_vacios(guia):
    r = arbol_gamp.calcular(_resp(guia), guia)
    assert r["resultado"] == "requiere_humano" and r["avisos"] == []


# ------------------------------------------------- guía 0.4: piso y techo cuando no se puede determinar la adaptación
def _sin_adaptacion(guia, minimo, maximo, q1="software"):
    return arbol_gamp.calcular(_resp(guia, Q1=q1, Q2="sin_dato", Q2_MIN=minimo, Q2_MAX=maximo), guia)


def test_q2_min_y_q2_max_son_opciones_informativas_generales_con_las_opciones_de_q2(guia):
    por_id = {p["id"]: p for p in guia["preguntas"]}
    for qid in ("Q2_MIN", "Q2_MAX"):
        assert por_id[qid]["tipo"] == "opcion" and por_id[qid]["informativa"] is True
        assert por_id[qid]["opciones"] == por_id["Q2"]["opciones"]
        assert not any(qid in qids for qids in guia["conjuntos"].values())
    assert guia["generales"] == ["Q1", "Q2", "Q3", "Q2_MIN", "Q2_MAX"]
    assert len(guia["preguntas"]) == 27
    assert "MÍNIMO" in por_id["Q2_MIN"]["texto"] and "MÁXIMO" in por_id["Q2_MAX"]["texto"]


@pytest.mark.parametrize("minimo,maximo,piso,techo", [
    ("config_basica", "codigo", "3", "5"),
    ("config_avanzada", "codigo", "4", "5"),
    ("sin_mod", "config_basica", "3", "3"),
    ("config_avanzada", "config_avanzada", "4", "4"),
])
def test_q2_sin_dato_informa_piso_y_techo(guia, minimo, maximo, piso, techo):
    r = _sin_adaptacion(guia, minimo, maximo)
    assert r["resultado"] == "requiere_humano" and r["categoria"] is None and r["faltantes"] == ["Q2"]
    assert (r["piso_categoria"], r["techo_categoria"]) == (piso, techo)
    assert any(f == f"No se puede determinar la adaptación: como mínimo categoría {piso} y como máximo {techo}"
               for f in r["recorrido"])


def test_equipo_tambien_informa_piso_y_techo(guia):
    r = _sin_adaptacion(guia, "config_basica", "config_avanzada", q1="equipo")
    assert (r["piso_categoria"], r["techo_categoria"]) == ("3", "4")


def test_extremos_sin_dato_dejan_ese_extremo_en_none(guia):
    r = _sin_adaptacion(guia, "sin_dato", "codigo")
    assert (r["piso_categoria"], r["techo_categoria"]) == (None, "5")
    r = _sin_adaptacion(guia, "config_basica", "sin_dato")
    assert (r["piso_categoria"], r["techo_categoria"]) == ("3", None)
    r = _sin_adaptacion(guia, "sin_dato", "sin_dato")
    assert (r["piso_categoria"], r["techo_categoria"]) == (None, None)


def test_minimo_mayor_que_maximo_es_incoherente(guia):
    r = _sin_adaptacion(guia, "codigo", "config_basica")
    assert (r["piso_categoria"], r["techo_categoria"]) == (None, None)
    assert r["categoria"] is None and r["resultado"] == "requiere_humano"
    assert any("el mínimo y el máximo informados son incoherentes" in f for f in r["recorrido"])


def test_piso_y_techo_no_aplican_reclasificaciones(guia):
    r = _sin_adaptacion(guia, "config_avanzada", "codigo")
    assert r["techo_categoria"] == "5" and r["piso_categoria"] == "4"


def test_camino_normal_piso_igual_techo_igual_categoria(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_basica", **_conjunto(guia, "3")), guia)
    assert r["resultado"] == "propuesta" and r["piso_categoria"] == r["techo_categoria"] == r["categoria"] == "3"
    r = _servicio_configurado(guia, "si")   # requiere_humano con categoría
    assert r["piso_categoria"] == r["techo_categoria"] == "4"


def test_errores_del_arbol_piso_y_techo_none(guia):
    r = arbol_gamp.calcular(_resp(guia), guia)   # Q1 sin dato
    assert r["categoria"] is None and r["piso_categoria"] is None and r["techo_categoria"] is None
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma"), guia)
    assert r["categoria"] == "1" and r["piso_categoria"] == r["techo_categoria"] == "1"


def test_generales_con_pregunta_inexistente_es_invalida(guia):
    mala = json.loads(json.dumps(guia))
    mala["generales"].append("Z9")
    with pytest.raises(ValueError):
        arbol_gamp.validar_guia(mala)
