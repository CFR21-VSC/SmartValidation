"""La categoría elegida en pantalla sin decisión también cuenta como vigente: el guardado por diferencias la escribe en la
columna (sin pisar nunca una decisión) y, en proyectos cuya columna quedó atrás, la ruta de estado, la decisión y el cambio
manual toman la del snapshot guardado. Servidor real con base descartable (datos sintéticos)."""
import json

import pytest

from _permisos_helper import SNAPSHOT_MINIMO
from agentes import proyecto
from test_agentes_clasificador import salida_buena
from test_agentes_rutas import P1, _fixture_servidor, auditoria, decidir, gamp_de, guia, sembrar_corrida, ses   # noqa: F401
from test_agentes_snapshot_categoria import MOTIVO, _fila, _sin_decision, _sql, delta, guardar, _snap

URL_ESTADO = "/agentes/estado"


@pytest.fixture(scope="module")
def srv(guia):   # noqa: F811
    yield from _fixture_servidor([salida_buena(guia)])


def _columna_atrasada(s, columna, en_pantalla):
    """Proyecto que sincronizó solo por diferencias antes del arreglo: la pantalla tiene una categoría en el snapshot y la
    columna quedó con otra (o vacía), sin decisión."""
    _sin_decision(s, columna)
    snap = json.loads(json.dumps(SNAPSHOT_MINIMO))
    snap["systemInfo"] = {} if en_pantalla is None else {"categoriaGamp": en_pantalla}
    _sql(s, "UPDATE projects SET snapshot_json=? WHERE id=?", json.dumps(snap), P1)


def _estado(s, usuario="adm_a"):
    r = ses(s, usuario).get(f"{s.base}/api/projects/{P1}{URL_ESTADO}", timeout=15)
    assert r.status_code == 200, r.text
    return r.json()


def _otra(cat):
    return "GAMP 4" if cat != "4" else "GAMP 5"


# ------------------------------------------------------------------ (a) el delta escribe la columna, con guarda
def test_el_delta_con_systemInfo_sin_decision_escribe_la_columna_y_la_decision_pide_confirmar(srv, guia):   # noqa: F811
    cid, cat = sembrar_corrida(srv, P1, guia)
    pantalla = _otra(cat)
    _sin_decision(srv, None)
    assert guardar(srv, _snap()).status_code == 200
    r = delta(srv, {"systemInfo": {"categoriaGamp": pantalla}})
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == pantalla
    assert r.json()["gamp_category"] == pantalla and r.json()["gamp_origen"] is None
    j = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": pantalla})
    assert j.status_code == 409 and j.json()["reason"] == "requiere_confirmacion" and j.json()["vigente"] == pantalla, j.text
    assert gamp_de(srv, P1) == pantalla


def test_el_delta_con_la_categoria_borrada_en_pantalla_deja_la_columna_vacia(srv):
    _sin_decision(srv, "GAMP 4")
    assert guardar(srv, _snap(categoriaGamp="GAMP 4")).status_code == 200
    r = delta(srv, {"systemInfo": {"categoriaGamp": ""}})
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) is None and r.json()["gamp_category"] is None


def test_un_delta_sin_systemInfo_no_toca_la_columna(srv):
    _sin_decision(srv, "GAMP 4")
    assert guardar(srv, _snap(categoriaGamp="GAMP 5")).status_code == 200   # la columna queda con la de la pantalla
    _sql(srv, "UPDATE projects SET gamp_category='GAMP 1' WHERE id=?", P1)
    assert delta(srv, {"algunaClave": 1}).status_code == 200
    assert gamp_de(srv, P1) == "GAMP 1"


def test_con_decision_el_delta_no_escribe_la_columna_aunque_llegue_systemInfo(srv):
    _sin_decision(srv, "GAMP 4")
    assert guardar(srv, _snap(categoriaGamp="GAMP 4")).status_code == 200
    _sql(srv, "UPDATE projects SET gamp_category='GAMP 3', gamp_origen='manual_panel', gamp_decidida_por='adm_a', "
              "gamp_decidida_en='2026-01-01T00:00:00+00:00' WHERE id=?", P1)
    r = delta(srv, {"systemInfo": {"categoriaGamp": "GAMP 5"}})
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == "GAMP 3" and r.json()["gamp_category"] == "GAMP 3" and r.json()["gamp_origen"] == "manual_panel"


def test_el_analista_no_escribe_la_columna_por_delta(srv):
    _sin_decision(srv, "GAMP 4")
    assert guardar(srv, _snap(categoriaGamp="GAMP 4")).status_code == 200
    assert delta(srv, {"systemInfo": {"categoriaGamp": "GAMP 1"}}, usuario="ana_a").status_code == 200
    assert gamp_de(srv, P1) == "GAMP 4"


def test_texto_ilegible_en_pantalla_por_delta_se_guarda_recortado(srv):
    _sin_decision(srv, None)
    assert guardar(srv, _snap()).status_code == 200
    assert delta(srv, {"systemInfo": {"categoriaGamp": "  Categoría IV  "}}).status_code == 200
    assert gamp_de(srv, P1) == "Categoría IV"


# ------------------------------------------------------------------ (b) la columna quedó atrás
def test_estado_informa_la_categoria_del_snapshot_si_no_hay_decision(srv):
    _columna_atrasada(srv, None, "GAMP 4")
    c = _estado(srv)["categoria"]
    assert c["vigente"] == "GAMP 4" and c["origen"] is None
    assert gamp_de(srv, P1) is None                      # el estado solo lee: no alinea la columna


def test_estado_sin_categoria_en_el_snapshot_cae_a_la_columna(srv):
    _columna_atrasada(srv, "GAMP 5", None)
    assert _estado(srv)["categoria"]["vigente"] == "GAMP 5"
    _sql(srv, "UPDATE projects SET snapshot_json=NULL WHERE id=?", P1)
    assert _estado(srv)["categoria"]["vigente"] == "GAMP 5"


def test_decision_sin_confirmar_sobre_columna_atrasada_pide_confirmacion(srv, guia):   # noqa: F811
    cid, cat = sembrar_corrida(srv, P1, guia)
    pantalla = _otra(cat)
    _columna_atrasada(srv, None, pantalla)
    r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": pantalla})
    assert r.status_code == 409 and r.json()["reason"] == "requiere_confirmacion" and r.json()["vigente"] == pantalla, r.text
    assert r.json()["nueva"] == f"GAMP {cat}"
    assert gamp_de(srv, P1) is None or gamp_de(srv, P1) == pantalla


def test_decision_confirmada_sobre_columna_atrasada_audita_la_anterior_de_pantalla(srv, guia):   # noqa: F811
    cid, cat = sembrar_corrida(srv, P1, guia)
    pantalla = _otra(cat)
    _columna_atrasada(srv, None, pantalla)
    r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": pantalla,
                               "confirmar_cambio": True, "motivo": MOTIVO})
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == f"GAMP {cat}"
    ev = [e for e in auditoria(srv, "agente_decision", P1) if cid in e["detail"]]
    assert len(ev) == 1 and f"anterior: {pantalla}." in ev[0]["detail"], ev


def test_decision_con_vista_vacia_sobre_columna_atrasada_da_409_categoria_cambio(srv, guia):   # noqa: F811
    cid, cat = sembrar_corrida(srv, P1, guia)
    _columna_atrasada(srv, None, _otra(cat))
    r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": ""})
    assert r.status_code == 409 and r.json()["reason"] == "categoria_cambio" and r.json()["vigente"] == _otra(cat), r.text


def test_cambio_manual_sobre_columna_atrasada_pide_la_vista_y_audita_la_de_pantalla(srv):
    _columna_atrasada(srv, None, "GAMP 4")
    url = f"{srv.base}/api/projects/{P1}/agentes/categoria"
    r = ses(srv, "adm_a").post(url, timeout=30, json={"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": None})
    assert r.status_code == 409 and r.json()["reason"] == "categoria_cambio" and r.json()["vigente"] == "GAMP 4", r.text
    n = len(auditoria(srv, "agente_categoria_manual", P1))
    r = ses(srv, "adm_a").post(url, timeout=30, json={"categoria": "3", "motivo": MOTIVO, "categoria_vigente_vista": "GAMP 4"})
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == "GAMP 3"
    ev = auditoria(srv, "agente_categoria_manual", P1)
    assert len(ev) == n + 1 and ev[-1]["detail"].startswith("Categoría anterior: GAMP 4. ")


def test_con_decision_y_snapshot_atrasado_manda_la_columna(srv, guia):   # noqa: F811
    cid, cat = sembrar_corrida(srv, P1, guia)
    _columna_atrasada(srv, "GAMP 1", "GAMP 5")
    _sql(srv, "UPDATE projects SET gamp_origen='manual_panel', gamp_decidida_por='adm_a', "
              "gamp_decidida_en='2026-01-01T00:00:00+00:00' WHERE id=?", P1)
    assert _estado(srv)["categoria"]["vigente"] == "GAMP 1"
    r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": "GAMP 1"})
    if cat != "1":
        assert r.status_code == 409 and r.json()["reason"] == "requiere_confirmacion" and r.json()["vigente"] == "GAMP 1", r.text
    assert gamp_de(srv, P1) == "GAMP 1"   # sin confirmar no se pisa; y si la propuesta ya era GAMP 1, queda igual
    assert _fila(srv)["gamp_origen"] is not None


# ------------------------------------------------------------------ unitarias del helper
@pytest.mark.parametrize("columna, origen, snapshot, esperado", [
    (None, None, {"systemInfo": {"categoriaGamp": "4"}}, "GAMP 4"),
    ("GAMP 3", None, {"systemInfo": {"categoriaGamp": "GAMP 4"}}, "GAMP 4"),
    ("GAMP 3", None, json.dumps({"systemInfo": {"gampCategory": " Cat 5 "}}), "GAMP 5"),
    ("GAMP 3", None, {"systemInfo": {}}, "GAMP 3"),
    ("GAMP 3", None, {"systemInfo": {"categoriaGamp": "  "}}, "GAMP 3"),
    ("GAMP 3", None, None, "GAMP 3"),
    ("GAMP 3", None, "esto no es json", "GAMP 3"),
    ("GAMP 3", None, "[1, 2]", "GAMP 3"),
    (None, None, {"systemInfo": {"categoriaGamp": "Categoría IV"}}, "Categoría IV"),
    ("GAMP 3", "manual_panel", {"systemInfo": {"categoriaGamp": "GAMP 4"}}, "GAMP 3"),
    (None, "manual_panel", {"systemInfo": {"categoriaGamp": "GAMP 4"}}, None),
])
def test_categoria_en_vigor(columna, origen, snapshot, esperado):
    assert proyecto.categoria_en_vigor(columna, origen, snapshot) == esperado


@pytest.mark.parametrize("sys_info, esperado", [
    ({"categoriaGamp": "GAMP 4"}, "GAMP 4"),
    ({"categoriaGamp": "4"}, "GAMP 4"),
    ({"gampCategory": "5"}, "GAMP 5"),
    ({"gamp_category": " Categoría IV "}, "Categoría IV"),
    ({"categoriaGamp": "   "}, None),
    ({"categoriaGamp": ""}, None),
    ({"categoriaGamp": {"a": 1}}, None),
    ({"categoriaGamp": ["GAMP 4"]}, None),
    ({"categoriaGamp": 4}, None),
    ({"categoriaGamp": True}, None),
    ({"categoriaGamp": {"a": 1}, "gampCategory": "3"}, "GAMP 3"),
    ({}, None),
    (None, None),
    ("texto", None),
])
def test_categoria_de_pantalla(sys_info, esperado):
    assert proyecto.categoria_de_pantalla(sys_info) == esperado


# ------------------------------------------------------------------ valores raros en la pantalla: ni 500 ni basura en la columna
@pytest.mark.parametrize("raro", [{"a": 1}, ["GAMP 4"], 4, True, "   ", ""])
def test_guardado_y_delta_con_categoria_que_no_es_texto_o_esta_vacia_no_fallan_ni_guardan_basura(srv, raro):
    _sin_decision(srv, None)
    r = guardar(srv, _snap(categoriaGamp=raro))
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) is None
    r = delta(srv, {"systemInfo": {"categoriaGamp": raro, "nota": "x"}})
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) is None and r.json()["gamp_category"] is None


# ------------------------------------------------------------------ «última corrida» es la del agente (igual que en la decisión)
def test_estado_informa_como_ultima_corrida_la_del_clasificador_aunque_haya_otra_de_otro_agente_mas_reciente(srv, guia):   # noqa: F811
    import time
    from agentes import bitacora
    from test_agentes_rutas import DESCRIPCION
    from _permisos_helper import _con
    cid, _ = sembrar_corrida(srv, P1, guia)
    time.sleep(0.01)
    con = _con(srv.db_path)
    try:
        otra = bitacora.registrar(con, agente="otro_agente", project_id=P1, usuario="adm_a", entrada=DESCRIPCION,
                                  salida={"resultado": "propuesta", "categoria_propuesta": "3", "uso": {}})
        con.commit()
    finally:
        con.close()
    u = _estado(srv)["ultima_corrida"]
    assert u["id"] == cid and u["id"] != otra


# ------------------------------------------------------------------ contrato con la guía y versión de la guía en los textos
def test_cada_opcion_de_la_guia_lleva_dos_puntos_con_una_etiqueta_antes(guia):   # noqa: F811
    """El panel (etiquetaDeOpcion en agents-panel.js) toma como etiqueta lo que va antes de los dos puntos del texto de la opción;
    sin dos puntos (o con ellos al principio) usa el texto entero. Hoy todas las opciones de la guía tienen etiqueta propia."""
    sin = [(p["id"], o["valor"]) for p in guia["preguntas"] for o in p.get("opciones", []) if o["texto"].find(":") <= 0]
    assert sin == [], f"opciones sin etiqueta antes de los dos puntos (el panel muestra el texto entero): {sin}"
    assert sum(len(p.get("opciones", [])) for p in guia["preguntas"]) > 0


def test_los_textos_para_el_panel_llevan_la_version_de_la_guia_y_la_corrida_guarda_la_suya(srv, guia):   # noqa: F811
    cid, _ = sembrar_corrida(srv, P1, guia)
    j = ses(srv, "adm_a").get(f"{srv.base}/api/projects/{P1}/agentes/corridas/{cid}", timeout=15).json()
    assert j["textos"]["version_guia"] == guia["version"]
    assert j["corrida"]["version_guia"] == guia["version"]
