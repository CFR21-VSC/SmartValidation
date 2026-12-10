"""El almacén de la ficha lee las filas POR NOMBRE de columna (el adaptador de Postgres devuelve dict, sin índice entero)."""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ficha import almacen
from ficha.esquema import ficha_vacia


class _Cursor:
    def __init__(self, cur):
        self._cur = cur
        self.rowcount = cur.rowcount

    def fetchone(self):
        f = self._cur.fetchone()
        return None if f is None else dict(f)

    def fetchall(self):
        return [dict(f) for f in self._cur.fetchall()]


class DbDict:
    """Como el adaptador de Postgres: las filas son dict (sin indice entero)."""

    def __init__(self, con):
        self._con = con

    def execute(self, sql, params=()):
        return _Cursor(self._con.execute(sql, params))

    def executescript(self, sql):
        self._con.executescript(sql)


@pytest.fixture
def db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY)")
    d = DbDict(con)
    almacen.crear_tabla(d)
    yield d
    con.close()


def test_el_envoltorio_no_admite_indice_entero(db):
    db.execute("INSERT INTO projects (id) VALUES ('P1')")
    with pytest.raises(KeyError):
        db.execute("SELECT id FROM projects").fetchone()[0]


def test_ida_y_vuelta_con_filas_dict(db):
    assert almacen.rev_actual(db, "P1") == 0 and almacen.leer_actual(db, "P1") is None
    assert almacen.guardar(db, "P1", 0, ficha_vacia(), motivo="Alta", autor="a", campos_cambiados=["identificacion.version_sistema"]) == 1
    assert almacen.guardar(db, "P1", 0, ficha_vacia(), motivo="otro", autor="b", campos_cambiados=[]) is None
    assert almacen.guardar(db, "P1", 1, ficha_vacia(), motivo="segundo cambio", autor="b", campos_cambiados=[]) == 2
    assert almacen.rev_actual(db, "P1") == 2
    a = almacen.leer_actual(db, "P1")
    assert a["rev"] == 2 and a["autor"] == "b" and a["datos"] == ficha_vacia()
    lista = almacen.listar(db, "P1")
    assert [r["rev"] for r in lista] == [2, 1] and lista[1]["campos_cambiados"] == ["identificacion.version_sistema"]
