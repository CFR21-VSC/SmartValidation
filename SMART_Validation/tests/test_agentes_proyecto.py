"""Descripción del sistema guardada en el proyecto: validación, huella y guardado (SQLite temporal)."""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import bitacora, proyecto
from agentes.contrato_gamp import ErrorContrato

COLUMNAS_NUEVAS = ("descripcion_sistema", "ia_consent_usuario", "ia_consent_en", "ia_consent_version",
                   "gamp_origen", "gamp_decidida_por", "gamp_decidida_en")


@pytest.fixture
def db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL, "
                + ", ".join(f"{c} TEXT" for c in COLUMNAS_NUEVAS) + ")")
    con.execute("INSERT INTO projects (id, updated_at) VALUES ('p1', 5.0)")
    yield con
    con.close()


def test_validar_descripcion_recorta_y_vacio_es_none():
    assert proyecto.validar_descripcion("  hola  ") == "hola"
    assert proyecto.validar_descripcion("   ") is None and proyecto.validar_descripcion(None) is None


def test_validar_descripcion_acepta_el_maximo_exacto():
    assert len(proyecto.validar_descripcion("x" * 8000)) == 8000


@pytest.mark.parametrize("malo", [5, ["x"], "a\x00b", "x" * 8001])
def test_validar_descripcion_rechaza(malo):
    with pytest.raises(ErrorContrato) as e:
        proyecto.validar_descripcion(malo)
    assert e.value.campo == "descripcion_sistema"


def test_huella_coincide_con_la_de_la_bitacora():
    texto = "Sistema de pesaje con balanza ñandú"
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    bitacora.crear_tabla(con)
    cid = bitacora.registrar(con, agente="a", project_id="p", usuario="u", entrada=texto,
                             salida={"resultado": "error_entrada", "error": {}, "uso": {}})
    assert con.execute("SELECT entrada_sha256 FROM agent_runs WHERE id=?", (cid,)).fetchone()[0] == proyecto.huella(texto)
    con.close()


def test_guardar_y_leer_ida_y_vuelta_y_none_borra(db):
    assert proyecto.leer_descripcion(db, "p1") is None
    proyecto.guardar_descripcion(db, "p1", "texto guardado")
    assert proyecto.leer_descripcion(db, "p1") == "texto guardado"
    proyecto.guardar_descripcion(db, "p1", None)
    assert proyecto.leer_descripcion(db, "p1") is None


def test_guardar_no_toca_updated_at(db):
    proyecto.guardar_descripcion(db, "p1", "algo")
    assert db.execute("SELECT updated_at FROM projects WHERE id='p1'").fetchone()[0] == 5.0


def test_leer_de_un_proyecto_inexistente_da_none(db):
    assert proyecto.leer_descripcion(db, "no-existe") is None
