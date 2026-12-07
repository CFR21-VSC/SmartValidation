"""Identidad del proyecto que viaja al puente de Firmas (carátula del Libro de Firmas).
Funciones puras: no tocan base ni red."""
import os
import sqlite3

os.environ.setdefault("DATABASE_URL", "")
import pytest


@pytest.fixture(scope="module")
def srv():
    import server
    return server


def _row(**kw):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    cols = ", ".join(f"? AS {k}" for k in kw)
    return db.execute(f"SELECT {cols}", tuple(kw.values())).fetchone()


def test_identidad_completa(srv):
    r = _row(code="ABC-SIS-001", name="Proyecto Demo", system_name="Sistema Demo")
    assert srv._bridge_project_identity(r) == {
        "code": "ABC-SIS-001", "name": "Proyecto Demo", "system_name": "Sistema Demo"}


def test_codigo_no_evaluado_o_ausente_no_se_manda(srv):
    # code NULL = no evaluado; columna inexistente (sin projects.code) tampoco rompe
    assert "code" not in srv._bridge_project_identity(_row(code=None, name="N", system_name=None))
    assert srv._bridge_project_identity(_row(name="N", system_name="S")) == {"name": "N", "system_name": "S"}


def test_codigo_vacio_se_manda_vacio_para_borrar(srv):
    assert srv._bridge_project_identity(_row(code="", name="N", system_name="S"))["code"] == ""


def test_limpia_control_y_recorta_largo(srv):
    r = _row(code="AB\u202eC\x07-1 ", name="x" * 500, system_name="S")
    out = srv._bridge_project_identity(r)
    assert out["code"] == "ABC-1" and len(out["name"]) == 200


def test_sin_fila_no_manda_nada(srv):
    assert srv._bridge_project_identity(None) == {}
