"""Los textos de la guía que el panel usa para mostrar el recorrido en palabras (datos sintéticos)."""
import json

import pytest

from test_agentes_rutas import P1, _con, _fixture_servidor, correr, guia, salida_buena, ses
from agentes import arbol_gamp, bitacora


@pytest.fixture(scope="module")
def srv(guia):
    yield from _fixture_servidor([salida_buena(guia)] * 3)


def test_textos_para_panel_sale_de_la_guia(guia):
    t = arbol_gamp.textos_para_panel(guia)
    assert t["version_guia"] == guia["version"]
    assert set(t["preguntas"]) == {p["id"] for p in guia["preguntas"]}
    q1 = next(p for p in guia["preguntas"] if p["id"] == "Q1")
    assert t["preguntas"]["Q1"]["enunciado"] == q1["texto"]
    assert t["preguntas"]["Q1"]["opciones"] == {o["valor"]: o["texto"] for o in q1["opciones"]}
    assert t["preguntas"]["Q1_1"]["opciones"] == {}                 # las de sí o no no traen opciones propias
    assert t["preguntas"]["Q1_1"]["enunciado"]


def test_textos_para_panel_se_arma_con_una_guia_chica():
    chica = {"version": "x-1", "preguntas": [{"id": "A", "tipo": "opcion", "texto": "¿Cuál?", "opciones": [{"valor": "uno", "texto": "Uno: el primero."}]}]}
    assert arbol_gamp.textos_para_panel(chica) == {"version_guia": "x-1", "preguntas": {"A": {"enunciado": "¿Cuál?", "opciones": {"uno": "Uno: el primero."}}}}


def test_la_corrida_nueva_trae_los_textos(srv, guia):
    r = correr(srv, P1, {})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["textos"] == arbol_gamp.textos_para_panel(guia)
    assert d["respuestas"] and all(x["pregunta_id"] in d["textos"]["preguntas"] for x in d["respuestas"])


def test_leer_una_corrida_trae_los_textos_y_no_cambia_lo_guardado(srv, guia):
    cid = correr(srv, P1, {}).json()["corrida_id"]
    r = ses(srv, "adm_a").get(f"{srv.base}/api/projects/{P1}/agentes/corridas/{cid}", timeout=15)
    assert r.status_code == 200, r.text
    assert r.json()["textos"] == arbol_gamp.textos_para_panel(guia)
    con = _con(srv.db_path)
    try:
        guardada = json.loads(con.execute("SELECT salida_json FROM agent_runs WHERE id=?", (cid,)).fetchone()["salida_json"])
    finally:
        con.close()
    assert "textos" not in guardada                                  # no se guarda: se arma al responder


def test_corrida_hecha_con_otra_guia_se_lee_igual(srv, guia):
    salida = salida_buena(guia)
    salida["respuestas"] = salida["respuestas"] + [{"pregunta_id": "Q9_PREGUNTA_VIEJA", "opcion": "algo_viejo", "cita": "", "fundamento": ""}]
    con = _con(srv.db_path)
    try:
        cid = bitacora.registrar(con, agente="clasificador_gamp", project_id=P1, usuario="adm_a", entrada="x" * 300, salida=salida)
        con.commit()
    finally:
        con.close()
    r = ses(srv, "adm_a").get(f"{srv.base}/api/projects/{P1}/agentes/corridas/{cid}", timeout=15)
    assert r.status_code == 200
    assert "Q9_PREGUNTA_VIEJA" not in r.json()["textos"]["preguntas"]      # el panel cae al código
    assert any(x["pregunta_id"] == "Q9_PREGUNTA_VIEJA" for x in r.json()["corrida"]["salida_json"]["respuestas"])
