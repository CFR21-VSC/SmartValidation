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
        r[qid] = por_id[qid].get("apoya_en", {}).get(cat, por_id[qid]["apoya"])
    r.update(fijas)
    return r


def test_guia_tiene_29_preguntas_y_version(guia):
    assert guia["version"] == "gamp-guia-0.10"
    assert len(guia["preguntas"]) == 29
    ids = [p["id"] for p in guia["preguntas"]]
    assert len(set(ids)) == 29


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


def test_herramienta_es_categoria_1(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", **_conjunto(guia, "1")), guia)
    assert (r["resultado"], r["categoria"]) == ("propuesta", "1")


def test_a_medida_es_categoria_5(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="a_medida", **_conjunto(guia, "5")), guia)
    assert (r["resultado"], r["categoria"]) == ("propuesta", "5")


@pytest.mark.parametrize("q2,esperada", [("sin_mod", "3"), ("config_basica", "3"),
                                         ("config_avanzada", "4")])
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
    a = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="sin_mod", Q3="no_regulados", **base), guia)
    b = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="sin_mod", Q3="regulatorios", **base), guia)
    assert a["categoria"] == b["categoria"] == "3"
    assert any("Q3" in f for f in b["recorrido"])


def test_reclasificacion_1_a_4_por_logica_de_negocio(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma", **_conjunto(guia, "4"), Q1_2="no"), guia)
    assert r["categoria"] == "4"
    assert any("pasa de categoría 1 a 4" in f for f in r["recorrido"])


def test_reclasificacion_3_a_4(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="sin_mod", **_conjunto(guia, "4")), guia)
    assert r["categoria"] == "4"


def test_ya_no_hay_salto_automatico_de_4_a_5_por_codigo_a_medida(guia):
    assert not [x for x in guia["reclasificaciones"] if x["de"] == "4"]
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada", **_conjunto(guia, "4", Q4_4="si")), guia)
    assert r["categoria"] == "4" and r["resultado"] == "requiere_humano"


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


def test_cadena_1_4_y_no_5(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma", Q1_2="no", **_conjunto(guia, "4", Q4_4="si")), guia)
    assert r["categoria"] == "4" and r["resultado"] == "requiere_humano"


def test_pregunta_de_regla_sin_dato_va_a_faltantes_y_requiere_humano(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada",
                                  **_conjunto(guia, "4", Q4_4="sin_dato")), guia)
    assert "Q4_4" in r["faltantes"]
    assert r["resultado"] == "requiere_humano"
    assert r["categoria"] == "4"


def test_mas_de_la_mitad_sin_dato_requiere_humano(guia):
    # conjunto 3: solo Q3_1 y Q3_4 cuentan (Q3_2 y Q3_3 son informativas); las dos sin dato
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="sin_mod"), guia)
    assert r["resultado"] == "requiere_humano"
    assert r["categoria"] == "3"
    assert r["apoyo"]["sin_dato"] == 2


def test_en_contra_mayor_que_a_favor_requiere_humano(guia):
    # conjunto 4 (cuentan Q3_4, Q4_1, Q4_2, Q4_4 y Q4_6): Q4_4 = no apoya; las otras tres van en contra
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada", Q4_1="no", Q4_2="no", Q4_4="no", Q4_6="no"), guia)
    assert r["resultado"] == "requiere_humano"
    assert r["apoyo"] == {"a_favor": 1, "en_contra": 3, "sin_dato": 1}
    assert r["categoria"] == "4"


def test_exactamente_la_mitad_sin_dato_no_basta_solo(guia):
    # 2 de 5 contadas sin dato (Q4_2, Q4_6): no es "más de la mitad"; sin en contra
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada", Q3_4="si", Q4_1="si", Q4_4="no"), guia)
    # guía 0.10 (D-057): con Q3_4 = si, Q4_2 y Q4_6 (no_resta_si) sin dato ya no cuentan como sin dato
    assert r["resultado"] == "propuesta" and r["apoyo"]["sin_dato"] == 0


def test_faltante_ausente_se_trata_como_sin_dato(guia):
    r = arbol_gamp.calcular({"Q1": "herramienta"}, guia)   # Q1_2 y Q1_5 (reglas) sin dato
    assert r["resultado"] == "requiere_humano"


def test_valor_invalido_levanta_error(guia):
    with pytest.raises(ValueError):
        arbol_gamp.calcular(_resp(guia, Q1="otra_cosa"), guia)


def test_guia_es_json_utf8_valido():
    ruta = os.path.join(os.path.dirname(arbol_gamp.__file__), "guia_gamp.json")
    with open(ruta, encoding="utf-8") as f:
        assert json.load(f)["version"] == "gamp-guia-0.10"


# ---------------------------------------------------------------- guía 0.3
@pytest.mark.parametrize("q2,cat", [("sin_mod", "3"), ("config_basica", "3"), ("config_avanzada", "4")])
def test_equipo_con_software_embebido_pasa_por_q2(guia, q2, cat):
    r = arbol_gamp.calcular(_resp(guia, Q1="equipo", Q2=q2, **_conjunto(guia, cat)), guia)
    assert r["categoria"] == cat and r["resultado"] == "propuesta"
    assert any("Q1 = equipo" in f for f in r["recorrido"])


def test_equipo_con_q2_sin_dato_requiere_humano(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="equipo"), guia)
    assert r["resultado"] == "requiere_humano" and r["faltantes"] == ["Q2"] and r["categoria"] is None


def test_herramienta_va_directo_a_1(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", **_conjunto(guia, "1")), guia)
    assert r["categoria"] == "1"


def test_q1_tiene_la_opcion_equipo_y_q2_los_textos_nuevos(guia):
    por_id = {p["id"]: p for p in guia["preguntas"]}
    assert "equipo" in [o["valor"] for o in por_id["Q1"]["opciones"]]
    assert [o["valor"] for o in por_id["Q2"]["opciones"]] == ["sin_mod", "config_basica", "config_avanzada", "codigo"]
    assert "equipo con software embebido" in por_id["Q2"]["texto"]


INFORMATIVAS = {"Q1_1", "Q1_3", "Q1_4", "Q3_2", "Q3_3", "Q4_3", "Q4_5", "Q2_MIN", "Q2_MAX", "Q5_1", "Q5_2", "Q5_4", "Q5_6",
                "AL_PRACTICA", "AL_ORDEN", "AL_VARIOS"}


def test_las_preguntas_informativas(guia):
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
        ("Q1_2", "no", "1", "4"), ("Q1_5", "si", "1", "4"), ("Q3_4", "si", "3", "4")]
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma", **_conjunto(guia, "4"), Q1_5="si"), guia)
    assert r["categoria"] == "4"
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="sin_mod", **_conjunto(guia, "4")), guia)
    assert r["categoria"] == "4"
    assert not [p["id"] for p in guia["preguntas"] if p["tipo"] == "si_no" and "NO " in p["texto"]]


# ------------------------------------------- guía 0.6: código a medida en un producto comercial: 4 + aviso + derivar
AVISO_CODIGO = {"codigo": "codigo_a_medida", "mensaje": (
    "Hay código o lógica a medida (dentro del producto o en un componente aparte). El producto configurado queda en "
    "categoría 4; los componentes de categoría 5 se evalúan aparte. Lo decide una persona.")}


def _servicio_configurado(guia, q44="si"):
    return arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada",
                                     **_conjunto(guia, "4", Q4_4=q44)), guia)


def test_q4_7_se_retiro_y_ninguna_regla_usa_salvo(guia):
    assert "Q4_7" not in {p["id"] for p in guia["preguntas"]}
    assert not any("salvo" in x for x in guia["reclasificaciones"])


def test_q4_4_si_deja_4_avisa_y_deriva(guia):
    r = _servicio_configurado(guia)
    assert r["resultado"] == "requiere_humano" and r["categoria"] == "4"
    assert (r["piso_categoria"], r["techo_categoria"]) == ("4", "4")
    assert r["avisos"] == [AVISO_CODIGO] and r["faltantes"] == []
    assert any("código a medida" in f and "se deriva" in f for f in r["recorrido"])


def test_q4_4_sin_dato_deriva_con_q4_4_en_faltantes(guia):
    r = _servicio_configurado(guia, "sin_dato")
    assert r["resultado"] == "requiere_humano" and r["categoria"] == "4"
    assert "Q4_4" in r["faltantes"] and r["avisos"] == []


def test_con_q4_4_no_sigue_siendo_propuesta_4(guia):
    r = _servicio_configurado(guia, "no")
    assert r["resultado"] == "propuesta" and r["categoria"] == "4" and r["avisos"] == []


def test_codigo_a_medida_tambien_rige_si_se_llega_a_la_4_por_otra_regla(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="plataforma", **_conjunto(guia, "4", Q4_4="si"), Q1_5="si"), guia)
    assert r["categoria"] == "4" and r["resultado"] == "requiere_humano" and r["avisos"] == [AVISO_CODIGO]


def test_software_con_q2_codigo_termina_en_4_con_aviso_y_deriva(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="codigo", **_conjunto(guia, "4", Q4_4="no")), guia)
    assert r["resultado"] == "requiere_humano" and r["categoria"] == "4"
    assert (r["piso_categoria"], r["techo_categoria"]) == ("4", "4")
    assert r["avisos"] == [AVISO_CODIGO]
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="codigo", **_conjunto(guia, "4")), guia)
    assert r["categoria"] == "4" and r["avisos"] == [AVISO_CODIGO]   # el aviso no se duplica


def test_a_medida_sigue_siendo_5_aunque_haya_q4_4(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="a_medida", **_conjunto(guia, "5"), Q4_4="si"), guia)
    assert (r["resultado"], r["categoria"], r["avisos"]) == ("propuesta", "5", [])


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
    assert len(guia["preguntas"]) == 29
    assert "MÍNIMO" in por_id["Q2_MIN"]["texto"] and "MÁXIMO" in por_id["Q2_MAX"]["texto"]


@pytest.mark.parametrize("minimo,maximo,piso,techo", [
    ("config_basica", "codigo", "3", "4"),
    ("config_avanzada", "codigo", "4", "4"),
    ("sin_mod", "config_basica", "3", "3"),
    ("config_avanzada", "config_avanzada", "4", "4"),
])
def test_q2_sin_dato_informa_piso_y_techo(guia, minimo, maximo, piso, techo):
    r = _sin_adaptacion(guia, minimo, maximo)
    assert r["resultado"] == "requiere_humano" and r["categoria"] is None and r["faltantes"] == ["Q2"]
    assert (r["piso_categoria"], r["techo_categoria"]) == (piso, techo)
    assert any(f == f"No se puede determinar la adaptación: como mínimo categoría {piso} y como máximo {techo}"
               for f in r["recorrido"])


def test_equipo_con_techo_codigo_llega_a_5(guia):
    r = _sin_adaptacion(guia, "config_avanzada", "codigo", q1="equipo")
    assert (r["piso_categoria"], r["techo_categoria"]) == ("4", "5")


def test_equipo_tambien_informa_piso_y_techo(guia):
    r = _sin_adaptacion(guia, "config_basica", "config_avanzada", q1="equipo")
    assert (r["piso_categoria"], r["techo_categoria"]) == ("3", "4")


def test_extremos_sin_dato_dejan_ese_extremo_en_none(guia):
    r = _sin_adaptacion(guia, "sin_dato", "codigo")
    assert (r["piso_categoria"], r["techo_categoria"]) == (None, "4")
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
    r = _sin_adaptacion(guia, "config_avanzada", "codigo", q1="equipo")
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


# ---------------------------------------------------------------- guía 0.5 (criterios del responsable de calidad, 2026-12-08)
def _por_id(guia):
    return {p["id"]: p for p in guia["preguntas"]}


def test_herramienta_de_uso_general_es_1_y_el_apoyo_es_el_de_una_herramienta(guia):
    # lector de PDF o procesador de textos: no es plataforma, pero el apoyo de la 1 tiene que servirle
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", Q1_2="si", Q1_5="no"), guia)
    assert (r["resultado"], r["categoria"]) == ("propuesta", "1")
    assert r["apoyo"] == {"a_favor": 2, "en_contra": 0, "sin_dato": 0}
    assert any("Q1 = herramienta → categoría provisional 1" in f for f in r["recorrido"])
    # solo funciones generales y nada del proceso: Q1_1, Q1_3 y Q1_4 (informativas) no la sacan de la 1
    r = arbol_gamp.calcular(_resp(guia, Q1="herramienta", Q1_2="si", Q1_5="no", Q1_1="no", Q1_3="no", Q1_4="no"), guia)
    assert (r["resultado"], r["categoria"]) == ("propuesta", "1")


def test_textos_de_q1_distinguen_herramienta_de_sistema_gxp_y_de_plataforma(guia):
    por_id = _por_id(guia)
    opciones = {o["valor"]: o["texto"] for o in por_id["Q1"]["opciones"]}
    assert "aplicacion_plataforma" in opciones
    assert "procesador de textos" in opciones["herramienta"]
    assert "software comercial" in opciones["herramienta"] and "QMS" in opciones["herramienta"]
    for qid in ("Q1_2", "Q1_5"):
        assert "herramienta" in por_id[qid]["texto"]


def test_equipo_con_logica_a_pedido_siempre_deriva_con_piso_3_y_techo_5(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="equipo", Q2="codigo", **_conjunto(guia, "5")), guia)
    assert r["resultado"] == "requiere_humano" and r["categoria"] is None
    assert (r["piso_categoria"], r["techo_categoria"]) == ("3", "5")
    assert [a["codigo"] for a in r["avisos"]] == ["equipo_logica_a_pedido"]
    assert "3" in r["avisos"][0]["mensaje"] and "5" in r["avisos"][0]["mensaje"] and "QA" in r["avisos"][0]["mensaje"]
    assert any("lógica de control escrita a pedido" in f for f in r["recorrido"])


def test_software_con_codigo_a_pedido_termina_en_4_y_deriva(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="codigo", **_conjunto(guia, "4")), guia)
    assert r["categoria"] == "4" and r["resultado"] == "requiere_humano"


def test_equipo_sin_codigo_a_pedido_sigue_su_camino(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="equipo", Q2="config_basica", **_conjunto(guia, "3")), guia)
    assert r["categoria"] == "3" and r["resultado"] == "propuesta" and r["avisos"] == []


def test_aplicacion_sobre_plataforma_deriva_con_categoria_1_y_aviso(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="aplicacion_plataforma"), guia)
    assert r["resultado"] == "requiere_humano" and r["categoria"] == "1"
    assert (r["piso_categoria"], r["techo_categoria"]) == ("1", "1")
    assert [a["codigo"] for a in r["avisos"]] == ["aplicacion_sobre_plataforma"]
    assert "categoría 5" in r["avisos"][0]["mensaje"]
    assert any("aplicacion_plataforma" in f for f in r["recorrido"])


def test_las_derivaciones_no_dependen_de_las_demas_respuestas(guia):
    # aunque el modelo conteste cualquier cosa en el resto, la aplicación sobre plataforma siempre deriva
    r = arbol_gamp.calcular(_resp(guia, Q1="aplicacion_plataforma", Q1_5="si", Q4_4="si"), guia)
    assert r["resultado"] == "requiere_humano" and r["categoria"] == "1"


# ---- alertas que derivan
def test_las_alertas_son_preguntas_si_no_informativas_fuera_de_los_conjuntos(guia):
    por_id = _por_id(guia)
    assert [(a["pregunta"], a["codigo"]) for a in guia["alertas"]] == [
        ("AL_PRACTICA", "mala_practica"), ("AL_VARIOS", "varios_sistemas"), ("AL_ORDEN", "orden_en_el_texto")]
    en_conjuntos = {q for qids in guia["conjuntos"].values() for q in qids}
    for a in guia["alertas"]:
        p = por_id[a["pregunta"]]
        assert p["tipo"] == "si_no" and p["informativa"] is True and a["pregunta"] not in en_conjuntos
        assert a["mensaje"]
    assert "generales" in guia and not {"AL_PRACTICA", "AL_ORDEN", "AL_VARIOS"} & set(guia["generales"])


def test_varios_sistemas_avisa_pero_no_deriva_ni_cambia_la_categoria(guia):
    base = _resp(guia, Q1="software", Q2="config_avanzada", **_conjunto(guia, "4", Q4_4="no"))
    sin = arbol_gamp.calcular(base, guia)
    con = arbol_gamp.calcular({**base, "AL_VARIOS": "si"}, guia)
    assert sin["resultado"] == con["resultado"] == "propuesta" and con["categoria"] == "4"
    assert [a["codigo"] for a in con["avisos"]] == ["varios_sistemas"]
    assert "más de un sistema" in con["avisos"][0]["mensaje"] and con["apoyo"] == sin["apoyo"]
    otra = arbol_gamp.calcular({**base, "AL_VARIOS": "si", "AL_ORDEN": "si"}, guia)
    assert otra["resultado"] == "requiere_humano"   # otra alerta que sí deriva
    assert [a["codigo"] for a in otra["avisos"]] == ["varios_sistemas", "orden_en_el_texto"]


def test_al_practica_no_cuenta_la_falta_de_documentacion_del_fabricante(guia):
    texto = _por_id(guia)["AL_PRACTICA"]["texto"]
    assert "fabricante" in texto and "no es mala práctica" in texto


@pytest.mark.parametrize("alerta,codigo", [("AL_PRACTICA", "mala_practica"), ("AL_ORDEN", "orden_en_el_texto")])
def test_alerta_en_si_no_cambia_la_categoria_pero_fuerza_requiere_humano(guia, alerta, codigo):
    base = _resp(guia, Q1="software", Q2="config_basica", **_conjunto(guia, "3"))
    sin = arbol_gamp.calcular(base, guia)
    assert sin["resultado"] == "propuesta" and sin["categoria"] == "3" and sin["avisos"] == []
    con = arbol_gamp.calcular({**base, alerta: "si"}, guia)
    assert con["resultado"] == "requiere_humano" and con["categoria"] == "3"
    assert (con["piso_categoria"], con["techo_categoria"]) == ("3", "3")
    assert [a["codigo"] for a in con["avisos"]] == [codigo]
    assert con["apoyo"] == sin["apoyo"] and con["faltantes"] == sin["faltantes"]
    assert any(alerta in f for f in con["recorrido"])


@pytest.mark.parametrize("valor", ["no", "sin_dato"])
def test_alerta_en_no_o_sin_dato_no_hace_nada(guia, valor):
    base = _resp(guia, Q1="software", Q2="config_basica", **_conjunto(guia, "3"))
    r = arbol_gamp.calcular({**base, "AL_PRACTICA": valor, "AL_ORDEN": valor}, guia)
    assert r["resultado"] == "propuesta" and r["avisos"] == []


def test_las_dos_alertas_juntas_y_con_otros_avisos(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada", **_conjunto(guia, "4", Q4_4="si"),
                                  AL_PRACTICA="si", AL_ORDEN="si"), guia)
    assert r["resultado"] == "requiere_humano" and r["categoria"] == "4"
    assert [a["codigo"] for a in r["avisos"]] == ["codigo_a_medida", "mala_practica", "orden_en_el_texto"]


def test_alerta_tambien_se_agrega_en_las_derivaciones_sin_categoria(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="equipo", Q2="codigo", AL_ORDEN="si"), guia)
    assert [a["codigo"] for a in r["avisos"]] == ["equipo_logica_a_pedido", "orden_en_el_texto"]
    assert (r["piso_categoria"], r["techo_categoria"]) == ("3", "5") and r["categoria"] is None
    r = arbol_gamp.calcular(_resp(guia, Q1="sin_dato", AL_PRACTICA="si"), guia)
    assert r["categoria"] is None and [a["codigo"] for a in r["avisos"]] == ["mala_practica"]


def test_guia_con_alerta_invalida_se_rechaza(guia):
    for cambio in (lambda g: g["alertas"].append({"pregunta": "Z9", "codigo": "x", "mensaje": "m"}),
                   lambda g: g["alertas"].append({"pregunta": "Q1_2", "codigo": "x", "mensaje": "m"}),   # no informativa
                   lambda g: g["alertas"].append({"pregunta": "Q4_3", "codigo": "x", "mensaje": "m"}),   # está en un conjunto
                   lambda g: g["alertas"].append({"pregunta": "Q2_MIN", "codigo": "x", "mensaje": "m"})):  # no es sí/no
        mala = json.loads(json.dumps(guia))
        cambio(mala)
        with pytest.raises(ValueError):
            arbol_gamp.validar_guia(mala)


# ---- Q3_4 reescrita: registros GxP guardados en forma electrónica
def test_q3_4_pregunta_por_registros_electronicos_y_cuenta_en_la_3_y_en_la_4(guia):
    p = _por_id(guia)["Q3_4"]
    assert "registro" in p["texto"] and "personalizaciones" not in p["texto"] and "alarma" in p["texto"]
    assert "tira de papel" in p["texto"] or "en pantalla" in p["texto"]
    assert p["apoya"] == "no" and p["apoya_en"] == {"4": "si"}
    assert "Q3_4" in guia["conjuntos"]["3"] and "Q3_4" in guia["conjuntos"]["4"]


def test_equipo_que_solo_muestra_o_imprime_queda_en_3(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="equipo", Q2="config_basica", **_conjunto(guia, "3", Q3_4="no")), guia)
    assert (r["resultado"], r["categoria"]) == ("propuesta", "3")


def test_solo_parametros_que_registra_y_alarma_termina_en_propuesta_4(guia):
    # parámetros solamente (sin flujos ni formularios ni reglas), pero guarda registros oficiales: 3 -> 4 con apoyo
    r = arbol_gamp.calcular(_resp(guia, Q1="equipo", Q2="config_basica", Q3_1="si", Q3_4="si",
                                  Q4_1="no", Q4_2="no", Q4_4="no", Q4_6="no"), guia)
    assert (r["resultado"], r["categoria"]) == ("propuesta", "4")
    assert r["apoyo"]["en_contra"] == 0 and r["apoyo"]["a_favor"] == 2
    assert any("Q3_4 = si → pasa de categoría 3 a 4" in f for f in r["recorrido"])


def test_el_no_de_los_flujos_solo_es_neutro_cuando_q3_4_es_si(guia):
    # con configuración avanzada declarada, un "no" en los flujos sigue siendo una señal en contra
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada", Q3_4="no", Q4_1="no", Q4_2="no", Q4_4="no", Q4_6="no"), guia)
    assert r["apoyo"] == {"a_favor": 1, "en_contra": 4, "sin_dato": 0}   # Q3_4 = no pesa en contra de la 4 (apoya "si")
    assert r["resultado"] == "requiere_humano"


def test_q3_4_si_reclasifica_aunque_los_flujos_sean_si(guia):
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="sin_mod", Q3_1="si", Q3_4="si", Q4_1="si", Q4_2="si", Q4_4="no", Q4_6="si"), guia)
    assert (r["resultado"], r["categoria"]) == ("propuesta", "4")


def test_no_resta_si_se_valida_en_la_guia(guia):
    mala = json.loads(json.dumps(guia))
    for p in mala["preguntas"]:
        if p["id"] == "Q4_1":
            p["no_resta_si"] = {"pregunta": "Z9", "respuesta": "si"}
    with pytest.raises(ValueError):
        arbol_gamp.validar_guia(mala)


# ------------------------------------------- guía 0.7: obligatorias = las que dispara una reclasificación (D-050)
def test_obligatorias_son_las_preguntas_que_el_arbol_puede_poner_en_faltantes(guia):
    # Guía 0.9 (D-055): las de las reclasificaciones y la que decide el código a medida en la categoría 4.
    assert arbol_gamp.preguntas_obligatorias(guia) == ["Q1_2", "Q1_5", "Q3_4", "Q4_4"]


def test_toda_pregunta_que_el_arbol_pone_en_faltantes_es_obligatoria_salvo_q1_y_q2(guia):
    # Propiedad (hueco de raíz de H-A): sobre respuestas al azar, `faltantes` nunca nombra una pregunta
    # que el prompt no marque como obligatoria (Q1 y Q2 tienen su propio tratamiento: piso y techo).
    import random
    azar = random.Random(55)
    obligatorias = set(arbol_gamp.preguntas_obligatorias(guia)) | {"Q1", "Q2"}
    vistas = set()
    for _ in range(4000):
        r = {}
        for p in guia["preguntas"]:
            valores = [o["valor"] for o in p["opciones"]] if p["tipo"] == "opcion" else ["si", "no"]
            r[p["id"]] = azar.choice(valores + ["sin_dato"] * 2)
        calculo = arbol_gamp.calcular(r, guia)
        assert set(calculo["faltantes"]) <= obligatorias, (r, calculo["faltantes"])
        vistas |= set(calculo["faltantes"])
    assert {"Q1_2", "Q1_5", "Q3_4", "Q4_4"} <= vistas


def test_q3_4_cuenta_como_registro_electronico_el_archivo_de_resultados_en_la_computadora(guia):
    q = next(p for p in guia["preguntas"] if p["id"] == "Q3_4")["texto"]
    assert "archivos de resultados" in q and "computadora" in q and "imprima" in q


def test_herramienta_incluye_paquetes_de_analisis_de_escritorio_y_aclara_cuando_deja_de_serlo(guia):
    q1 = next(p for p in guia["preguntas"] if p["id"] == "Q1")
    herramienta = {o["valor"]: o["texto"] for o in q1["opciones"]}["herramienta"]
    assert "paquete de análisis" in herramienta and "caso por caso" in herramienta
    assert "macros" in herramienta in herramienta and "ES el sistema GxP" in herramienta
    textos = {p["id"]: p["texto"] for p in guia["preguntas"]}
    assert "paquete" in textos["Q1_5"] and "paquete" in textos["Q1_2"]


def test_q1_desempata_a_medida_y_equipo_con_plc(guia):
    # D-051: un equipo o línea con PLC/HMI programado a pedido es `equipo`; la adaptación va en Q2.
    q1 = next(p for p in guia["preguntas"] if p["id"] == "Q1")
    textos = {o["valor"]: o["texto"] for o in q1["opciones"]}
    assert "PLC" in textos["a_medida"] and "Q2" in textos["a_medida"]
    assert "integrador" in textos["equipo"] and "a pedido" in textos["equipo"]


# ------------------------------------------- guía 0.10 (D-057)
NO_RESTA = ("Q4_1", "Q4_2", "Q4_6")


def test_no_resta_si_tampoco_cuenta_como_sin_dato_para_el_umbral_que_deriva(guia):
    # caso 17: Q3_4 = si, Q4_4 = no y las tres marcadas no_resta_si sin dato → antes 3 de 5 sin dato derivaba
    r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada", Q3_4="si", Q4_4="no"), guia)
    assert r["resultado"] == "propuesta" and r["categoria"] == "4"
    assert r["apoyo"] == {"a_favor": 2, "en_contra": 0, "sin_dato": 0}


def test_no_resta_si_sin_dato_sigue_contando_si_q3_4_no_es_si(guia):
    for q34 in ("no", "sin_dato"):
        r = arbol_gamp.calcular(_resp(guia, Q1="software", Q2="config_avanzada", Q3_4=q34, Q4_4="no"), guia)
        assert r["apoyo"]["sin_dato"] >= 3, (q34, r["apoyo"])
        assert r["resultado"] == "requiere_humano"


def test_preguntas_sin_marca_siguen_contando_como_sin_dato_aunque_q3_4_sea_si(guia):
    # conjunto 5 sin marca: nada cambia; todas las contadas sin dato derivan
    r = arbol_gamp.calcular(_resp(guia, Q1="a_medida"), guia)
    assert r["resultado"] == "requiere_humano" and r["apoyo"]["sin_dato"] > 0


def test_textos_de_q1_planilla_con_macros_es_a_medida_y_no_software(guia):
    opciones = {o["valor"]: o["texto"] for o in _por_id(guia)["Q1"]["opciones"]}
    assert "entonces es software comercial" not in opciones["herramienta"]
    assert "tampoco es una herramienta" in opciones["herramienta"] and "desarrollo a medida" in opciones["herramienta"]
    assert "QMS: eso es software comercial" in opciones["herramienta"]
    assert "planillas con macros o fórmulas propias" in opciones["a_medida"]
    assert "scripts escritos por la organización" in opciones["a_medida"]


def test_al_practica_aclara_herramienta_de_uso_general_sin_registro_gxp(guia):
    p = _por_id(guia)["AL_PRACTICA"]["texto"]
    aviso = next(a for a in guia["alertas"] if a["pregunta"] == "AL_PRACTICA")["mensaje"]
    for t in (p, aviso):
        assert "herramienta de uso general" in t and "usuarios propios" in t and "su carpeta" in t
        assert "no es, por sí mismo" in t or "no es por sí mismo" in t
        assert "cuenta compartida" in t
