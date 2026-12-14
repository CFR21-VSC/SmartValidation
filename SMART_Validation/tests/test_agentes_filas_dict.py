"""Las funciones de agentes/ leen las filas POR NOMBRE de columna, no por posicion.

El adaptador de PostgreSQL devuelve filas tipo diccionario (RealDictRow): `fila[0]` da KeyError. SQLite (sqlite3.Row) si
admite indice entero, por eso un acceso posicional pasa todas las pruebas de SQLite y rompe en produccion. Aca se corren
esas funciones contra una conexion que devuelve diccionarios simples (sin indice entero), sin necesitar PostgreSQL."""
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import bitacora, proyecto

COLUMNAS_NUEVAS = ("descripcion_sistema", "ia_consent_usuario", "ia_consent_en", "ia_consent_version",
                   "gamp_origen", "gamp_decidida_por", "gamp_decidida_en", "descripcion_origen")


class _Cursor:
    def __init__(self, cur):
        self._cur = cur
        self.rowcount = cur.rowcount

    def _dict(self, fila):
        return None if fila is None else dict(fila)

    def fetchone(self):
        return self._dict(self._cur.fetchone())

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
    con.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL, gamp_category TEXT, snapshot_json TEXT, "
                "snapshot_rev REAL, " + ", ".join(f"{c} TEXT" for c in COLUMNAS_NUEVAS) + ")")
    con.execute("INSERT INTO projects (id, updated_at) VALUES ('p1', 5.0)")
    d = DbDict(con)
    bitacora.crear_tabla(d)
    yield d
    con.close()


def test_el_envoltorio_no_admite_indice_entero(db):
    fila = db.execute("SELECT id FROM projects WHERE id = 'p1'").fetchone()
    with pytest.raises(KeyError):
        fila[0]


def test_descripcion_ida_y_vuelta(db):
    assert proyecto.leer_descripcion(db, "p1") is None
    proyecto.guardar_descripcion(db, "p1", "texto")
    assert proyecto.leer_descripcion(db, "p1") == "texto"
    assert proyecto.leer_descripcion(db, "no_existe") is None


def test_estado_consentimiento(db):
    assert proyecto.estado_consentimiento(db, "p1")["dado"] is False
    assert proyecto.estado_consentimiento(db, "no_existe")["usuario"] is None
    assert proyecto.dar_consentimiento(db, "p1", "u1", proyecto.CONSENTIMIENTO_VERSION)
    e = proyecto.estado_consentimiento(db, "p1")
    assert e["dado"] and e["vigente"] and e["usuario"] == "u1" and e["version"] == proyecto.CONSENTIMIENTO_VERSION


def test_categoria_vigente_con_y_sin_decision(db):
    assert proyecto.categoria_vigente(db, "no_existe")["vigente"] is None
    db.execute("UPDATE projects SET gamp_category='GAMP 4' WHERE id='p1'")
    assert proyecto.categoria_vigente(db, "p1")["vigente"] == "GAMP 4"
    assert proyecto.escribir_categoria(db, "p1", "GAMP 5", "manual_panel", "u1", anterior="GAMP 4")
    v = proyecto.categoria_vigente(db, "p1")
    assert (v["vigente"], v["origen"], v["decidida_por"]) == ("GAMP 5", "manual_panel", "u1") and v["decidida_en"]


def test_categoria_vigente_sin_decision_manda_la_pantalla(db):
    db.execute("UPDATE projects SET gamp_category='GAMP 5', snapshot_json=? WHERE id='p1'",
               (json.dumps({"systemInfo": {"categoriaGamp": "GAMP 3"}}),))
    assert proyecto.categoria_vigente(db, "p1")["vigente"] == "GAMP 3"


@pytest.mark.parametrize("rev", [None, 7.0])
def test_leer_categoria_alineada_alinea_la_columna_atrasada(db, rev):
    db.execute("UPDATE projects SET gamp_category='GAMP 5', snapshot_rev=?, snapshot_json=? WHERE id='p1'",
               (rev, json.dumps({"systemInfo": {"categoriaGamp": "GAMP 3"}})))
    assert proyecto.leer_categoria_alineada(db, "p1") == (True, "GAMP 3")
    assert db.execute("SELECT gamp_category FROM projects WHERE id='p1'").fetchone()["gamp_category"] == "GAMP 3"


def test_leer_categoria_alineada_proyecto_inexistente_y_con_decision(db):
    assert proyecto.leer_categoria_alineada(db, "no_existe") == (False, None)
    db.execute("UPDATE projects SET gamp_category='GAMP 5', gamp_origen='manual_panel', snapshot_json=? WHERE id='p1'",
               (json.dumps({"systemInfo": {"categoriaGamp": "GAMP 3"}}),))
    assert proyecto.leer_categoria_alineada(db, "p1") == (True, "GAMP 5")


def _salida():
    return {"resultado": "ok", "categoria_propuesta": "GAMP 4", "uso": {"proveedor": "x"}}


def test_bitacora_registrar_listar_obtener_ultima_y_decidir(db):
    assert bitacora.ultima_corrida_id(db, "p1", "clasificador_gamp") is None
    assert bitacora.obtener(db, "no_existe") is None
    c1 = bitacora.registrar(db, agente="clasificador_gamp", project_id="p1", usuario="u1", entrada="a", salida=_salida())
    c2 = bitacora.registrar(db, agente="clasificador_gamp", project_id="p1", usuario="u1", entrada="b", salida=_salida())
    assert bitacora.ultima_corrida_id(db, "p1", "clasificador_gamp") in (c1, c2)
    assert len(bitacora.listar(db, "p1")) == 2
    assert len(bitacora.listar(db, "p1", 1, agente="clasificador_gamp")) == 1
    c = bitacora.obtener(db, c1)
    assert c["id"] == c1 and c["campos_fallidos"] == [] and c["salida_json"]["categoria_propuesta"] == "GAMP 4"
    assert bitacora.decidir(db, c1, decision=sorted(bitacora.DECISIONES)[0], categoria_final="GAMP 4", usuario="u1",
                            motivo=None)
    assert not bitacora.decidir(db, c1, decision=sorted(bitacora.DECISIONES)[0], categoria_final="GAMP 4",
                                usuario="u1", motivo=None)


def test_bitacora_con_cache_y_versiones_sobre_filas_dict(db):
    vers = {"instrucciones": {"legible": "GAMPI-INS-1", "huella": "abcdef123456"}}
    s = _salida()
    s["uso"].update(tokens_cache_escritura=7, tokens_cache_lectura=9, modelo_respondio="m-r", versiones=vers)
    cid = bitacora.registrar(db, agente="clasificador_gamp", project_id="p1", usuario="u1", entrada="a", salida=s)
    f = bitacora.obtener(db, cid)
    assert (f["tokens_cache_escritura"], f["tokens_cache_lectura"], f["modelo_respondio"]) == (7, 9, "m-r")
    assert f["versiones"] == vers and "versiones_json" not in f
    fila = bitacora.listar(db, "p1")[0]
    assert fila["versiones"] == vers and fila["tokens_cache_lectura"] == 9
