"""La corrida del clasificador usa la descripción guardada en el proyecto, no el texto del pedido (datos sintéticos)."""
import pytest

from test_agentes_rutas import (DESCRIPCION, P1, _fixture_servidor, auditoria, correr, fila_corrida, guardar_descripcion_sql,
                                guia, n_corridas, salida_buena)
from agentes import proyecto

OTRO = ("Sistema distinto que solo viaja en el cuerpo del pedido y no debe usarse jamás. " * 6)[:300]
OTRA_GUARDADA = ("Planilla de cálculo con macros para el cálculo de estabilidad de lotes, usada por el área de control. " * 4).strip()


@pytest.fixture(scope="module")
def srv(guia):
    # un guion por corrida que llega al proveedor: sobra margen
    yield from _fixture_servidor([salida_buena(guia)] * 4)


def test_la_corrida_usa_la_descripcion_guardada_y_no_la_del_cuerpo(srv):
    assert len(OTRO) == 300 and OTRO != DESCRIPCION
    r = correr(srv, P1, {"descripcion_sistema": OTRO})
    assert r.status_code == 200, r.text
    assert fila_corrida(srv, r.json()["corrida_id"])["entrada_sha256"] == proyecto.huella(DESCRIPCION)


def test_cuerpo_vacio_es_valido(srv):
    r = correr(srv, P1, {})
    assert r.status_code == 200, r.text
    assert fila_corrida(srv, r.json()["corrida_id"])["entrada_sha256"] == proyecto.huella(DESCRIPCION)


def test_sin_descripcion_guardada_400_reason_y_sin_corrida_ni_evento(srv):
    guardar_descripcion_sql(srv, P1, None)
    try:
        n, e = n_corridas(srv), len(auditoria(srv, "agente_corrida"))
        r = correr(srv, P1, {"descripcion_sistema": DESCRIPCION})      # el cuerpo no suple a la guardada
        assert r.status_code == 400
        assert r.json() == {"ok": False, "reason": "sin_descripcion", "campo": "descripcion_sistema",
                            "error": "El proyecto no tiene descripción del sistema."}
        assert n_corridas(srv) == n and len(auditoria(srv, "agente_corrida")) == e
    finally:
        guardar_descripcion_sql(srv, P1, DESCRIPCION)


def test_descripcion_guardada_corta_400_y_queda_registrada(srv):
    guardar_descripcion_sql(srv, P1, "demasiado corta")
    try:
        n, e = n_corridas(srv), len(auditoria(srv, "agente_corrida"))
        r = correr(srv, P1, {"descripcion_sistema": DESCRIPCION})
        assert r.status_code == 400 and r.json()["campo"] == "descripcion_sistema"
        assert n_corridas(srv) == n + 1 and len(auditoria(srv, "agente_corrida")) == e + 1
    finally:
        guardar_descripcion_sql(srv, P1, DESCRIPCION)


def test_descripcion_cambiada_entre_dos_corridas_cambia_la_huella(srv):
    r1 = correr(srv, P1, {})
    guardar_descripcion_sql(srv, P1, OTRA_GUARDADA)
    try:
        r2 = correr(srv, P1, {})
    finally:
        guardar_descripcion_sql(srv, P1, DESCRIPCION)
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    h1 = fila_corrida(srv, r1.json()["corrida_id"])["entrada_sha256"]
    h2 = fila_corrida(srv, r2.json()["corrida_id"])["entrada_sha256"]
    assert h1 == proyecto.huella(DESCRIPCION) and h2 == proyecto.huella(OTRA_GUARDADA) and h1 != h2
