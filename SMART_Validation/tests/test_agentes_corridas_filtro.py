"""GET /api/projects/{id}/agentes/corridas?agente=: filtro por agente de una lista cerrada (datos sintéticos)."""
import sqlite3

import pytest

from agentes import bitacora
from test_agentes_rutas import P1, _fixture_servidor, guia, listar, salida_buena, sembrar_corrida, ses
from agentes import clasificador_gamp
from agentes.proveedor import ProveedorSimulado
from test_agentes_clasificador import DESCRIPCION


@pytest.fixture(scope="module")
def srv(guia):
    yield from _fixture_servidor([salida_buena(guia)])


def _corrida_de(s, agente, guia):
    salida = clasificador_gamp.clasificar(DESCRIPCION, ProveedorSimulado([salida_buena(guia)]))
    con = sqlite3.connect(s.db_path, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        cid = bitacora.registrar(con, agente=agente, project_id=P1, usuario="adm_a", entrada=DESCRIPCION, salida=salida)
        con.commit()
    finally:
        con.close()
    return cid


def _get(s, qs, usuario="adm_a"):
    return ses(s, usuario).get(f"{s.base}/api/projects/{P1}/agentes/corridas{qs}", timeout=15)


def test_filtra_por_agente_y_sin_parametro_trae_todas(srv, guia):
    g, _ = sembrar_corrida(srv, P1, guia)
    r = _corrida_de(srv, "lector_descripcion", guia)    # la de Reedi es la más nueva
    todas = [c["id"] for c in _get(srv, "").json()["corridas"]]
    assert g in todas and r in todas and todas.index(r) < todas.index(g)
    solo_g = _get(srv, "?agente=clasificador_gamp")
    assert solo_g.status_code == 200
    ids_g = [c["id"] for c in solo_g.json()["corridas"]]
    assert g in ids_g and r not in ids_g
    ids_r = [c["id"] for c in _get(srv, "?agente=lector_descripcion").json()["corridas"]]
    assert r in ids_r and g not in ids_r


@pytest.mark.parametrize("qs", ["?agente=otro", "?agente=", "?agente=clasificador_gamp&agente=lector_descripcion", "?agente=%27%20OR%201%3D1"])
def test_agente_desconocido_400(srv, qs):
    r = _get(srv, qs)
    assert r.status_code == 400 and r.json()["ok"] is False and r.json()["campo"] == "agente"


def test_permisos_sin_cambio(srv):
    assert _get(srv, "?agente=clasificador_gamp", usuario="adm_b").status_code in (403, 404)
