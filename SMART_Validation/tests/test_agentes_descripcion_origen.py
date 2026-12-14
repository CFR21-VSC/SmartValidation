"""La descripción del sistema guarda su origen (projects.descripcion_origen): módulo y migración (SQLite temporal)."""
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import proyecto


@pytest.fixture
def db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, descripcion_sistema TEXT, descripcion_origen TEXT)")
    con.execute("INSERT INTO projects (id) VALUES ('p1')")
    yield con
    con.close()


def test_tipos_posibles():
    assert proyecto.TIPOS_ORIGEN_DESCRIPCION == ("documento", "documento_editado", "editado")


def test_guardar_sin_origen_deja_null_y_leer_da_none(db):
    proyecto.guardar_descripcion(db, "p1", "texto")
    assert proyecto.leer_descripcion(db, "p1") == "texto"
    assert proyecto.leer_origen_descripcion(db, "p1") is None
    assert db.execute("SELECT descripcion_origen FROM projects").fetchone()[0] is None


def test_guardar_con_origen_ida_y_vuelta(db):
    o = proyecto.origen_editado("adm_a", 1700000000.5)
    assert o == {"tipo": "editado", "por": "adm_a", "en": 1700000000.5}
    proyecto.guardar_descripcion(db, "p1", "texto", o)
    assert proyecto.leer_origen_descripcion(db, "p1") == o


def test_texto_none_borra_ambos_aunque_venga_origen(db):
    proyecto.guardar_descripcion(db, "p1", "texto", proyecto.origen_editado("u", 1.0))
    proyecto.guardar_descripcion(db, "p1", None, proyecto.origen_editado("u", 2.0))
    assert proyecto.leer_descripcion(db, "p1") is None
    assert proyecto.leer_origen_descripcion(db, "p1") is None
    assert db.execute("SELECT descripcion_origen FROM projects").fetchone()[0] is None


def test_guardar_sin_origen_pisa_el_origen_anterior(db):
    proyecto.guardar_descripcion(db, "p1", "uno", proyecto.origen_editado("u", 1.0))
    proyecto.guardar_descripcion(db, "p1", "dos")
    assert proyecto.leer_origen_descripcion(db, "p1") is None


def test_origen_ilegible_o_de_tipo_desconocido_es_none(db):
    for crudo in ("no es json", "[1]", json.dumps({"tipo": "inventado"}), json.dumps({"por": "u"})):
        db.execute("UPDATE projects SET descripcion_origen = ? WHERE id = 'p1'", (crudo,))
        assert proyecto.leer_origen_descripcion(db, "p1") is None
    assert proyecto.leer_origen_descripcion(db, "no_existe") is None


def test_guardar_rechaza_origen_de_tipo_desconocido(db):
    with pytest.raises(ValueError):
        proyecto.guardar_descripcion(db, "p1", "texto", {"tipo": "inventado"})
    assert proyecto.leer_descripcion(db, "p1") is None


LECTURA = {"id": "lec_1", "salida": {"afirmaciones": [
    {"id": "A-01", "pagina": 9}, {"id": "A-02", "pagina": 3}, {"id": "A-03", "pagina": 9}, {"id": "A-04", "pagina": 5}]}}
DOC = {"id": "doc_1", "codigo": "MAN-001", "titulo": "no va"}


def test_origen_desde_lectura_paginas_ordenadas_y_sin_repetir():
    o = proyecto.origen_desde_lectura(lectura=LECTURA, documento=DOC, ids=["A-02", "A-01", "A-03"], editada=False,
                                      usuario="adm_a", ahora=10.0)
    assert o == {"tipo": "documento", "documento_id": "doc_1", "codigo": "MAN-001", "lectura_id": "lec_1",
                 "afirmaciones": ["A-02", "A-01", "A-03"], "paginas": [3, 9], "por": "adm_a", "en": 10.0}


def test_origen_desde_lectura_editada():
    o = proyecto.origen_desde_lectura(lectura=LECTURA, documento=DOC, ids=["A-04"], editada=True, usuario="u", ahora=1.0)
    assert o["tipo"] == "documento_editado" and o["paginas"] == [5]


def test_origen_desde_lectura_ids_que_no_estan_fallan():
    with pytest.raises(ValueError):
        proyecto.origen_desde_lectura(lectura=LECTURA, documento=DOC, ids=["A-99"], editada=False, usuario="u", ahora=1.0)
    with pytest.raises(ValueError):
        proyecto.origen_desde_lectura(lectura=LECTURA, documento=DOC, ids=[], editada=False, usuario="u", ahora=1.0)


def test_asegurar_columna_en_base_vieja_dos_veces(tmp_path):
    con = sqlite3.connect(str(tmp_path / "v.db"))
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, descripcion_sistema TEXT)")
    con.execute("INSERT INTO projects (id, descripcion_sistema) VALUES ('p1', 'vieja')")
    con.commit()
    proyecto.asegurar_columna_origen(con)
    proyecto.asegurar_columna_origen(con)
    assert proyecto.leer_descripcion(con, "p1") == "vieja"
    assert proyecto.leer_origen_descripcion(con, "p1") is None
    proyecto.guardar_descripcion(con, "p1", "nueva", proyecto.origen_editado("u", 1.0))
    assert proyecto.leer_origen_descripcion(con, "p1")["tipo"] == "editado"
    con.close()


def test_leer_origen_sin_la_columna_devuelve_none_y_la_conexion_sigue_usable():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, descripcion_sistema TEXT)")
    con.execute("INSERT INTO projects (id, descripcion_sistema) VALUES ('p1', 'texto')")
    con.commit()
    assert proyecto.leer_origen_descripcion(con, "p1") is None
    assert proyecto.leer_descripcion(con, "p1") == "texto"
    with pytest.raises(Exception):     # guardar sigue fallando cerrado
        proyecto.guardar_descripcion(con, "p1", "x", proyecto.origen_editado("u", 1.0))
    con.close()


@pytest.mark.parametrize("lectura,documento,ids", [
    (LECTURA, DOC, ["A-01", "A-01"]),                                   # duplicados
    ({"id": "l", "salida": {"afirmaciones": [{"id": "A-01"}]}}, DOC, ["A-01"]),            # sin pagina
    ({"id": "l", "salida": {"afirmaciones": [{"pagina": 1}]}}, DOC, ["A-01"]),             # sin id
    ({"id": "l", "salida": {"afirmaciones": [{"id": ["x"], "pagina": 1}]}}, DOC, ["A-01"]),  # id no hashable
    (LECTURA, DOC, [["A-01"]]),                                         # id pedido no hashable
    (LECTURA, DOC, None),
    (LECTURA, {"id": "d"}, ["A-01"]),                                   # documento sin codigo
    (LECTURA, None, ["A-01"]),
    ({"salida": {"afirmaciones": []}}, DOC, ["A-01"]),                  # lectura sin id
    ({"id": "l", "salida": None}, DOC, ["A-01"]),
    ({"id": "l", "salida": {"afirmaciones": "x"}}, DOC, ["A-01"]),
    ({"id": "l", "salida": {"afirmaciones": [5]}}, DOC, ["A-01"]),
    (None, DOC, ["A-01"]),
    ({"id": "l", "salida": {"afirmaciones": [{"id": "A-01", "pagina": "3"}]}}, DOC, ["A-01"]),  # pagina no entera
])
def test_origen_desde_lectura_formas_malas_dan_value_error(lectura, documento, ids):
    with pytest.raises(ValueError):
        proyecto.origen_desde_lectura(lectura=lectura, documento=documento, ids=ids, editada=False, usuario="u", ahora=1.0)
