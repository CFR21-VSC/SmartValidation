"""Solo se decide la corrida vigente: aceptar o modificar (lo que escribe la categoría del proyecto) exige que la corrida
sea la más reciente del proyecto para ese agente y que se haya hecho con la descripción que el proyecto tiene ahora.
Rechazar no toca el proyecto y se permite sobre cualquier corrida sin decisión.
Servidor real con base descartable, proveedor simulado y datos sintéticos."""
import pytest

from test_agentes_rutas import (P1, _fixture_servidor, auditoria, decidir, fila_corrida, gamp_de, guia,   # noqa: F401
                                poner_gamp, sembrar_corrida)
from _permisos_helper import _con
from test_agentes_clasificador import salida_buena

MOTIVO = "El proveedor documenta la validación."


@pytest.fixture(scope="module")
def srv(guia):   # noqa: F811
    yield from _fixture_servidor([salida_buena(guia)])


def poner_descripcion(s, pid, texto):
    con = _con(s.db_path)
    try:
        con.execute("UPDATE projects SET descripcion_sistema=? WHERE id=?", (texto, pid))
        con.commit()
    finally:
        con.close()


def descripcion_de(s, pid):
    con = _con(s.db_path)
    try:
        return con.execute("SELECT descripcion_sistema FROM projects WHERE id=?", (pid,)).fetchone()["descripcion_sistema"]
    finally:
        con.close()


def origen_de(s, pid=P1):
    con = _con(s.db_path)
    try:
        return dict(con.execute("SELECT gamp_origen, gamp_decidida_por, gamp_decidida_en FROM projects WHERE id=?", (pid,)).fetchone())
    finally:
        con.close()


def dos_corridas(srv, guia):   # noqa: F811
    """Una corrida vieja y otra más reciente, ambas con la descripción actual del proyecto."""
    vieja, cat = sembrar_corrida(srv, P1, guia)
    nueva, _ = sembrar_corrida(srv, P1, guia)
    return vieja, nueva, cat


def cuerpo(decision, cat, vista=None):
    c = {"decision": decision, "categoria_final": cat, "categoria_vigente_vista": vista}
    if decision == "modificada":
        c["motivo"] = MOTIVO
    return c


def test_corrida_anterior_aceptar_da_409_y_no_cambia_nada(srv, guia):   # noqa: F811
    poner_gamp(srv, P1, None)
    vieja, nueva, cat = dos_corridas(srv, guia)
    antes_ev = len(auditoria(srv, "agente_decision", P1))
    r = decidir(srv, P1, vieja, cuerpo("aceptada", cat))
    assert r.status_code == 409
    j = r.json()
    assert j["ok"] is False and j["reason"] == "corrida_desactualizada" and isinstance(j["error"], str) and j["error"]
    assert fila_corrida(srv, vieja)["decision"] is None
    assert gamp_de(srv, P1) is None and origen_de(srv)["gamp_origen"] is None
    assert len(auditoria(srv, "agente_decision", P1)) == antes_ev


def test_corrida_anterior_modificar_da_409_y_no_cambia_nada(srv, guia):   # noqa: F811
    poner_gamp(srv, P1, None)
    vieja, nueva, cat = dos_corridas(srv, guia)
    antes_ev = len(auditoria(srv, "agente_decision", P1))
    r = decidir(srv, P1, vieja, cuerpo("modificada", "4"))
    assert r.status_code == 409 and r.json()["reason"] == "corrida_desactualizada"
    assert fila_corrida(srv, vieja)["decision"] is None and gamp_de(srv, P1) is None
    assert len(auditoria(srv, "agente_decision", P1)) == antes_ev


def test_corrida_anterior_rechazar_se_permite(srv, guia):   # noqa: F811
    poner_gamp(srv, P1, None)
    vieja, nueva, cat = dos_corridas(srv, guia)
    r = decidir(srv, P1, vieja, {"decision": "rechazada", "categoria_final": None})
    assert r.status_code == 200, r.text
    assert fila_corrida(srv, vieja)["decision"] == "rechazada" and gamp_de(srv, P1) is None
    # la vigente sigue sin decisión y se puede aceptar
    r2 = decidir(srv, P1, nueva, cuerpo("aceptada", cat))
    assert r2.status_code == 200, r2.text


def test_la_mas_reciente_con_la_descripcion_cambiada_da_409(srv, guia):   # noqa: F811
    poner_gamp(srv, P1, None)
    original = descripcion_de(srv, P1)
    vieja, nueva, cat = dos_corridas(srv, guia)
    poner_descripcion(srv, P1, original + " Se agregó un párrafo nuevo.")
    try:
        for dec in ("aceptada", "modificada"):
            r = decidir(srv, P1, nueva, cuerpo(dec, cat))
            assert r.status_code == 409 and r.json()["reason"] == "corrida_desactualizada", dec
        assert fila_corrida(srv, nueva)["decision"] is None and gamp_de(srv, P1) is None
        # rechazar sigue permitido: no toca el proyecto
        assert decidir(srv, P1, nueva, {"decision": "rechazada", "categoria_final": None}).status_code == 200
    finally:
        poner_descripcion(srv, P1, original)


def test_descripcion_borrada_tambien_deja_la_corrida_desactualizada(srv, guia):   # noqa: F811
    poner_gamp(srv, P1, None)
    original = descripcion_de(srv, P1)
    _, nueva, cat = dos_corridas(srv, guia)
    poner_descripcion(srv, P1, None)
    try:
        r = decidir(srv, P1, nueva, cuerpo("aceptada", cat))
        assert r.status_code == 409 and r.json()["reason"] == "corrida_desactualizada"
        assert fila_corrida(srv, nueva)["decision"] is None
    finally:
        poner_descripcion(srv, P1, original)


def test_la_mas_reciente_con_la_misma_descripcion_se_acepta(srv, guia):   # noqa: F811
    poner_gamp(srv, P1, None)
    _, nueva, cat = dos_corridas(srv, guia)
    r = decidir(srv, P1, nueva, cuerpo("aceptada", cat))
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == f"GAMP {cat}" and origen_de(srv)["gamp_origen"] == f"corrida:{nueva}"
    assert fila_corrida(srv, nueva)["decision"] == "aceptada"


def test_la_mas_reciente_se_modifica_con_la_misma_descripcion(srv, guia):   # noqa: F811
    poner_gamp(srv, P1, None)
    _, nueva, cat = dos_corridas(srv, guia)
    r = decidir(srv, P1, nueva, cuerpo("modificada", "4"))
    assert r.status_code == 200, r.text
    assert gamp_de(srv, P1) == "GAMP 4"


def test_el_orden_es_por_proyecto_no_global(srv, guia):   # noqa: F811
    """Una corrida más reciente de OTRO proyecto no vuelve vieja a la de este."""
    from test_agentes_rutas import P2
    poner_gamp(srv, P1, None)
    _, nueva, cat = dos_corridas(srv, guia)
    sembrar_corrida(srv, P2, guia)   # posterior, pero de otro proyecto
    r = decidir(srv, P1, nueva, cuerpo("aceptada", cat))
    assert r.status_code == 200, r.text
