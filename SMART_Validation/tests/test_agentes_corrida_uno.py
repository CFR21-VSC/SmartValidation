"""GET /api/projects/{id}/agentes/corridas/{corrida}: una corrida completa con su salida (datos sintéticos)."""
import pytest
import requests

from _permisos_helper import dar_acceso, sembrar_usuario
from test_agentes_rutas import (NO_ENCONTRADA, P1, P2, _fixture_servidor, bitacora, guia, ses, sembrar_corrida, salida_buena)

NO_CORRIDA = {"ok": False, "reason": "corrida_no_encontrada", "error": "Corrida no encontrada"}


@pytest.fixture(scope="module")
def srv(guia):
    yield from _fixture_servidor([salida_buena(guia)])


def uno(s, pid, cid, usuario="adm_a"):
    return ses(s, usuario).get(f"{s.base}/api/projects/{pid}/agentes/corridas/{cid}", timeout=15)


def test_devuelve_la_salida_completa_parseada(srv, guia):
    cid, cat = sembrar_corrida(srv, P1, guia)
    r = uno(srv, P1, cid)
    assert r.status_code == 200, r.text
    c = r.json()["corrida"]
    assert r.json()["ok"] is True and c["id"] == cid and c["project_id"] == P1
    assert c["resultado"] == "propuesta" and c["categoria_propuesta"] == cat
    assert isinstance(c["salida_json"], dict)
    assert c["salida_json"]["recorrido"] and c["salida_json"]["respuestas"]
    assert "entrada_sha256" in c and "decision" in c


def test_corrida_de_otro_proyecto_404_igual_que_inexistente(srv, guia):
    cid, _ = sembrar_corrida(srv, P2, guia)
    ajena = uno(srv, P1, cid)
    inexistente = uno(srv, P1, "a" * 32)
    assert ajena.status_code == inexistente.status_code == 404
    assert ajena.json() == inexistente.json() == NO_CORRIDA
    assert uno(srv, P2, cid).status_code == 200      # control: desde su proyecto si se lee


@pytest.mark.parametrize("malo", ["0" * 31, "0" * 33, "G" * 32, "A" * 32, "x", "..%2f..", "0" * 32 + "%20"])
def test_id_mal_formado_404(srv, malo):
    r = uno(srv, P1, malo)
    assert r.status_code == 404 and r.json() == NO_CORRIDA


def test_permisos(srv, guia):
    cid, _ = sembrar_corrida(srv, P1, guia)
    sembrar_usuario(srv.db_path, "sup_a", "admin", superadmin=True)
    dar_acceso(srv.db_path, "sup_a", P1)
    assert uno(srv, P1, cid, "ana_a").status_code == 403
    assert uno(srv, P1, cid, "aud_a").status_code == 403
    r = uno(srv, P1, cid, "adm_b")
    assert r.status_code == 404 and r.json() == NO_ENCONTRADA
    assert uno(srv, P1, cid, "sup_a").status_code == 403
    assert requests.get(f"{srv.base}/api/projects/{P1}/agentes/corridas/{cid}", timeout=15).status_code == 401
    assert uno(srv, P1, cid, "adm_a").status_code == 200


def test_corrida_con_error_trae_salida_json_none(srv):
    cid = _sembrar_error(srv)
    r = uno(srv, P1, cid)
    assert r.status_code == 200
    assert r.json()["corrida"]["salida_json"] is None and r.json()["corrida"]["resultado"] == "error_entrada"


def _sembrar_error(s):
    import sqlite3
    con = sqlite3.connect(s.db_path, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        cid = bitacora.registrar(con, agente="clasificador_gamp", project_id=P1, usuario="adm_a", entrada="corta",
                                 salida=bitacora.salida_entrada_invalida("descripcion_sistema", "x"))
        con.commit()
    finally:
        con.close()
    return cid
