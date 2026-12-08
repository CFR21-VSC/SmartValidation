"""El guardado del snapshot y la categoría GAMP del servidor. Sin decisión registrada (gamp_origen nulo) manda la
pantalla; con decisión manda el servidor, en la columna y dentro del snapshot guardado, en el guardado completo y en
el delta. Servidor real con base descartable (datos sintéticos)."""
import copy
import json

import pytest

from _permisos_helper import SNAPSHOT_MINIMO, _con
from test_agentes_clasificador import salida_buena
from test_agentes_rutas import (P1, _fixture_servidor, auditoria, decidir, gamp_de, guia, poner_gamp,   # noqa: F401
                                sembrar_corrida, ses)
from agentes import proyecto

MOTIVO = "Cambio acordado con el responsable de calidad."


@pytest.fixture(scope="module")
def srv(guia):   # noqa: F811
    yield from _fixture_servidor([salida_buena(guia)])


def _sql(s, sql, *params):
    con = _con(s.db_path)
    try:
        con.execute(sql, params)
        con.commit()
    finally:
        con.close()


def _fila(s, pid=P1):
    con = _con(s.db_path)
    try:
        return dict(con.execute("SELECT gamp_category, gamp_origen, gamp_decidida_por, gamp_decidida_en, snapshot_json "
                                "FROM projects WHERE id=?", (pid,)).fetchone())
    finally:
        con.close()


def _sin_decision(s, categoria=None):
    """Proyecto sin decision y con la categoria dada tanto en la columna como en la pantalla (el snapshot guardado): sin decision
    la categoria vigente es la de la pantalla, asi que un snapshot con otra categoria de una prueba anterior la cambiaria."""
    snap = copy.deepcopy(SNAPSHOT_MINIMO)
    snap["systemInfo"] = {} if categoria is None else {"categoriaGamp": categoria}
    _sql(s, "UPDATE projects SET gamp_category=?, gamp_origen=NULL, gamp_decidida_por=NULL, gamp_decidida_en=NULL, "
            "snapshot_json=? WHERE id=?", categoria, json.dumps(snap), P1)


def _decidir_manual(s, cat, vista):
    r = ses(s, "adm_a").post(f"{s.base}/api/projects/{P1}/agentes/categoria", timeout=30,
                             json={"categoria": cat, "motivo": MOTIVO, "categoria_vigente_vista": vista})
    assert r.status_code == 200, r.text


def _rev(s, usuario="adm_a"):
    return ses(s, usuario).get(f"{s.base}/api/projects/{P1}/snapshot", timeout=15).json()["rev"]


def _snap(**sys_info):
    snap = copy.deepcopy(SNAPSHOT_MINIMO)
    snap["systemInfo"] = dict(sys_info)
    return snap


def guardar(s, snap, usuario="adm_a", base=None):
    cuerpo = {"snapshot": snap, "baseRev": _rev(s, usuario) if base is None else base}
    return ses(s, usuario).post(f"{s.base}/api/projects/{P1}/snapshot", json=cuerpo, timeout=30)


def delta(s, meta, usuario="adm_a"):
    cuerpo = {"baseRev": _rev(s, usuario), "changes": {"meta": meta}}
    return ses(s, usuario).post(f"{s.base}/api/projects/{P1}/snapshot/delta", json=cuerpo, timeout=30)


def _cat_en_snapshot(s):
    return (json.loads(_fila(s)["snapshot_json"]).get("systemInfo") or {}).get("categoriaGamp")


# ------------------------------------------------------------------ sin decisión: manda la pantalla
def test_sin_decision_toma_categoriaGamp_de_la_pantalla(srv):
    _sin_decision(srv)
    r = guardar(srv, _snap(categoriaGamp="GAMP 4"))
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == "GAMP 4"
    assert r.json()["gamp_category"] == "GAMP 4" and r.json()["gamp_origen"] is None


@pytest.mark.parametrize("clave", ["gampCategory", "gamp_category"])
def test_sin_decision_acepta_la_clave_gampCategory_y_normaliza(srv, clave):
    _sin_decision(srv)
    assert guardar(srv, _snap(**{clave: "4"})).status_code == 200
    assert gamp_de(srv, P1) == "GAMP 4"


def test_sin_decision_categoriaGamp_gana_sobre_gampCategory(srv):
    _sin_decision(srv)
    assert guardar(srv, _snap(categoriaGamp="5", gampCategory="3")).status_code == 200
    assert gamp_de(srv, P1) == "GAMP 5"


def test_sin_decision_texto_que_no_se_reconoce_se_guarda_como_llega(srv):
    _sin_decision(srv)
    assert guardar(srv, _snap(categoriaGamp="Categoría IV")).status_code == 200
    assert gamp_de(srv, P1) == "Categoría IV"


# ------------------------------------------------------------------ con decisión: manda el servidor
def test_con_decision_el_guardado_conserva_la_del_servidor_y_la_devuelve(srv, guia):   # noqa: F811
    _sin_decision(srv)
    cid, cat = sembrar_corrida(srv, P1, guia)
    r = decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": ""})
    assert r.status_code == 200, r.text
    vigente = f"GAMP {cat}"
    distinta = "GAMP 5" if vigente != "GAMP 5" else "GAMP 3"
    r = guardar(srv, _snap(categoriaGamp=distinta, gampCategory=distinta))
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == vigente
    assert r.json()["gamp_category"] == vigente and r.json()["gamp_origen"] == f"corrida:{cid}"
    guardado = json.loads(_fila(srv)["snapshot_json"])["systemInfo"]
    assert guardado["categoriaGamp"] == vigente and guardado["gampCategory"] == vigente


def test_con_decision_sin_categoria_en_la_pantalla_igual_queda_la_del_servidor(srv):
    _sin_decision(srv, "GAMP 4")
    _decidir_manual(srv, "3", "GAMP 4")
    assert guardar(srv, _snap(nombreSistema="X")).status_code == 200
    assert gamp_de(srv, P1) == "GAMP 3" and _cat_en_snapshot(srv) == "GAMP 3"


def test_con_decision_el_delta_con_meta_systemInfo_no_la_cambia(srv):
    _sin_decision(srv, "GAMP 4")
    _decidir_manual(srv, "3", "GAMP 4")
    assert guardar(srv, _snap(categoriaGamp="GAMP 3")).status_code == 200
    r = delta(srv, {"systemInfo": {"categoriaGamp": "GAMP 5", "nombreSistema": "Nuevo nombre"}})
    assert r.status_code == 200, r.text
    assert r.json()["gamp_category"] == "GAMP 3" and r.json()["gamp_origen"] == "manual_panel"
    assert gamp_de(srv, P1) == "GAMP 3"
    guardado = json.loads(_fila(srv)["snapshot_json"])["systemInfo"]
    assert guardado["categoriaGamp"] == "GAMP 3" and guardado["nombreSistema"] == "Nuevo nombre"


def test_sin_decision_el_delta_deja_pasar_la_pantalla_y_la_escribe_en_la_columna(srv):
    # Antes el delta no escribia la columna (y esta prueba lo afirmaba): la categoria elegida en pantalla quedaba solo en el
    # snapshot y una decision la pisaba sin pedir confirmacion. Ahora la columna sigue a la pantalla mientras no hay decision.
    _sin_decision(srv, "GAMP 4")
    assert guardar(srv, _snap(categoriaGamp="GAMP 4")).status_code == 200
    r = delta(srv, {"systemInfo": {"categoriaGamp": "GAMP 5"}})
    assert r.status_code == 200, r.text
    assert r.json()["gamp_category"] == "GAMP 5" and r.json()["gamp_origen"] is None
    assert gamp_de(srv, P1) == "GAMP 5" and _cat_en_snapshot(srv) == "GAMP 5"
    assert _fila(srv)["gamp_origen"] is None


def test_get_snapshot_con_decision_devuelve_la_categoria_del_servidor(srv):
    _sin_decision(srv, "GAMP 4")
    _decidir_manual(srv, "3", "GAMP 4")
    # copia vieja con otra categoría guardada por fuera del contrato (p. ej. de antes de la decisión)
    _sql(srv, "UPDATE projects SET snapshot_json=? WHERE id=?", json.dumps(_snap(categoriaGamp="GAMP 5")), P1)
    j = ses(srv, "adm_a").get(f"{srv.base}/api/projects/{P1}/snapshot", timeout=15).json()
    assert j["gamp_category"] == "GAMP 3" and j["gamp_origen"] == "manual_panel"
    assert j["snapshot"]["systemInfo"]["categoriaGamp"] == "GAMP 3"


def test_get_snapshot_sin_decision_no_toca_el_snapshot(srv):
    _sin_decision(srv, "GAMP 4")
    _sql(srv, "UPDATE projects SET snapshot_json=? WHERE id=?", json.dumps(_snap(categoriaGamp="GAMP 5")), P1)
    j = ses(srv, "adm_a").get(f"{srv.base}/api/projects/{P1}/snapshot", timeout=15).json()
    assert j["gamp_origen"] is None and j["snapshot"]["systemInfo"]["categoriaGamp"] == "GAMP 5"


def test_cambio_manual_tambien_rige_en_el_guardado(srv):
    _sin_decision(srv, "GAMP 4")
    _decidir_manual(srv, "1", "GAMP 4")
    assert _fila(srv)["gamp_origen"] == "manual_panel"
    r = guardar(srv, _snap(categoriaGamp="GAMP 5"))
    assert r.status_code == 200 and gamp_de(srv, P1) == "GAMP 1" and _cat_en_snapshot(srv) == "GAMP 1"


def test_el_guardado_no_toca_gamp_origen_ni_quien_ni_cuando(srv, guia):   # noqa: F811
    _sin_decision(srv)
    cid, cat = sembrar_corrida(srv, P1, guia)
    assert decidir(srv, P1, cid, {"decision": "aceptada", "categoria_final": cat, "categoria_vigente_vista": ""}).status_code == 200
    antes = {k: v for k, v in _fila(srv).items() if k.startswith("gamp_")}
    assert guardar(srv, _snap(categoriaGamp="GAMP 5")).status_code == 200
    assert delta(srv, {"systemInfo": {"categoriaGamp": "GAMP 1"}}).status_code == 200
    assert {k: v for k, v in _fila(srv).items() if k.startswith("gamp_")} == antes


# ------------------------------------------------------------------ lo que no cambia
@pytest.mark.parametrize("decidida", [False, True])
def test_analista_no_cambia_la_categoria_con_o_sin_decision(srv, decidida):
    _sin_decision(srv, "GAMP 4")
    if decidida:
        _decidir_manual(srv, "3", "GAMP 4")
    esperado = gamp_de(srv, P1)
    assert guardar(srv, _snap(categoriaGamp="GAMP 5"), usuario="ana_a").status_code == 200
    assert gamp_de(srv, P1) == esperado
    assert delta(srv, {"systemInfo": {"categoriaGamp": "GAMP 1"}}, usuario="ana_a").status_code == 200
    assert gamp_de(srv, P1) == esperado


def test_conflicto_de_revision_sigue_dando_409(srv):
    _sin_decision(srv, "GAMP 4")
    _decidir_manual(srv, "3", "GAMP 4")
    base = _rev(srv)
    assert guardar(srv, _snap(categoriaGamp="GAMP 3"), base=base).status_code == 200
    r = guardar(srv, _snap(categoriaGamp="GAMP 5"), base=base)
    assert r.status_code == 409 and r.json().get("conflict") is True
    assert gamp_de(srv, P1) == "GAMP 3"


# ------------------------------------------------------------------ unitaria
def test_aplicar_categoria_a_snapshot():
    s = {"systemInfo": {"categoriaGamp": "GAMP 5", "gampCategory": "GAMP 5", "otro": 1}}
    proyecto.aplicar_categoria_a_snapshot(s, "GAMP 3")
    assert s["systemInfo"] == {"categoriaGamp": "GAMP 3", "gampCategory": "GAMP 3", "otro": 1}
    s = {"tests": []}
    proyecto.aplicar_categoria_a_snapshot(s, "GAMP 4")
    assert s["systemInfo"] == {"categoriaGamp": "GAMP 4"}          # crea systemInfo y no inventa gampCategory
    s = {"systemInfo": None}
    proyecto.aplicar_categoria_a_snapshot(s, "GAMP 1")
    assert s["systemInfo"] == {"categoriaGamp": "GAMP 1"}
    s = {"systemInfo": {"categoriaGamp": "GAMP 5"}}
    proyecto.aplicar_categoria_a_snapshot(s, None)                 # None no toca nada
    assert s == {"systemInfo": {"categoriaGamp": "GAMP 5"}}
