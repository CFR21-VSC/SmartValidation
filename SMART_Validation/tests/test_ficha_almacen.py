import os
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ficha import almacen
from ficha.esquema import ficha_vacia

_PROYECTOS = ("CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY)",)


def _abrir(ruta):
    con = sqlite3.connect(ruta, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    return con


def _preparar(con):
    con.execute(_PROYECTOS[0])
    almacen.crear_tabla(con)


@pytest.fixture
def archivo_db(tmp_path):
    ruta = str(tmp_path / "ficha.db")
    con = _abrir(ruta)
    _preparar(con)
    con.close()
    return ruta


@pytest.fixture
def db(archivo_db):
    con = _abrir(archivo_db)
    yield con
    con.close()


def correr_en_paralelo(ruta, n, base_rev):
    barrera = threading.Barrier(n)
    resultados = [None] * n
    errores = []

    def hilo(i):
        con = _abrir(ruta)
        try:
            barrera.wait(timeout=30)
            resultados[i] = almacen.guardar(con, "P1", base_rev, ficha_vacia(), motivo="x" * 10, autor=f"adm_{i}",
                                            campos_cambiados=[])
        except BaseException as e:      # noqa: BLE001
            errores.append(repr(e))
        finally:
            con.close()

    hilos = [threading.Thread(target=hilo, args=(i,)) for i in range(n)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(60)
    assert not errores, errores
    return resultados


def rev_actual_en_archivo(ruta, project_id):
    con = _abrir(ruta)
    try:
        return almacen.rev_actual(con, project_id)
    finally:
        con.close()


def test_primera_revision_es_la_1(db):
    assert almacen.rev_actual(db, "P1") == 0 and almacen.leer_actual(db, "P1") is None
    assert almacen.guardar(db, "P1", 0, ficha_vacia(), motivo=None, autor="adm_a", campos_cambiados=[]) == 1
    a = almacen.leer_actual(db, "P1")
    assert a["rev"] == 1 and a["autor"] == "adm_a" and a["datos"] == ficha_vacia() and len(a["huella"]) == 64


def test_base_vieja_devuelve_none_y_no_escribe(db):
    almacen.guardar(db, "P1", 0, ficha_vacia(), motivo=None, autor="a", campos_cambiados=[])
    assert almacen.guardar(db, "P1", 0, ficha_vacia(), motivo="x" * 10, autor="b",
                           campos_cambiados=["instalacion.planta"]) is None
    assert almacen.rev_actual(db, "P1") == 1
    assert almacen.guardar(db, "P1", 5, ficha_vacia(), motivo="x" * 10, autor="b", campos_cambiados=[]) is None


def test_dos_guardados_a_la_vez_con_la_misma_base_gana_uno(archivo_db):
    resultados = correr_en_paralelo(archivo_db, n=8, base_rev=0)
    assert sorted(r for r in resultados if r is not None) == [1] and resultados.count(None) == 7
    assert rev_actual_en_archivo(archivo_db, "P1") == 1


def test_cadena_de_revisiones_sin_huecos(db):
    for i in range(5):
        assert almacen.guardar(db, "P1", i, ficha_vacia(), motivo=None if i == 0 else "motivo valido", autor="a",
                               campos_cambiados=[]) == i + 1
    assert [r["rev"] for r in almacen.listar(db, "P1")] == [5, 4, 3, 2, 1]


def test_unique_es_la_red_de_seguridad(db):
    almacen.guardar(db, "P1", 0, ficha_vacia(), motivo=None, autor="a", campos_cambiados=[])
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO ficha_revisiones (id,project_id,rev,datos_json,huella,campos_cambiados,autor,creado_en) "
                   "VALUES ('x','P1',1,'{}','h','[]','a',0)")


def test_violacion_unica_se_traduce_a_none():
    """Si el motor lanza la violación (dos que pasaron la condición a la vez), guardar devuelve None."""
    class Falla(Exception):
        pgcode = "23505"

    class Cur:
        def __init__(self, fila=None):
            self._fila = fila

        def fetchone(self):
            return self._fila

    class DbFalsa:
        def execute(self, sql, params=()):
            if sql.lstrip().startswith("INSERT"):
                raise Falla()
            return Cur({"rev": 1})

    assert almacen.guardar(DbFalsa(), "P1", 0, ficha_vacia(), motivo=None, autor="a", campos_cambiados=[]) is None

    class OtroError(Exception):
        pgcode = "08006"

    class DbRota(DbFalsa):
        def execute(self, sql, params=()):
            if sql.lstrip().startswith("INSERT"):
                raise OtroError()
            return Cur({"rev": 0})

    with pytest.raises(OtroError):
        almacen.guardar(DbRota(), "P1", 0, ficha_vacia(), motivo=None, autor="a", campos_cambiados=[])


def test_listar_no_trae_datos_y_decodifica_campos(db):
    almacen.guardar(db, "P1", 0, ficha_vacia(), motivo="Alta del proyecto", autor="a",
                    campos_cambiados=["instalacion.planta", "lista:procesos"])
    fila = almacen.listar(db, "P1")[0]
    assert "datos" not in fila and "datos_json" not in fila
    assert fila["campos_cambiados"] == ["instalacion.planta", "lista:procesos"] and fila["motivo"] == "Alta del proyecto"


def test_un_proyecto_no_ve_las_revisiones_de_otro(db):
    almacen.guardar(db, "P1", 0, ficha_vacia(), motivo=None, autor="a", campos_cambiados=[])
    assert almacen.listar(db, "P2") == [] and almacen.leer_actual(db, "P2") is None and almacen.rev_actual(db, "P2") == 0
    assert almacen.guardar(db, "P2", 0, ficha_vacia(), motivo=None, autor="a", campos_cambiados=[]) == 1


def test_ficha_demasiado_grande_se_rechaza_sin_escribir(db):
    grande = ficha_vacia()
    grande["areas"]["ia"]["detalle"]["valor"] = "x" * (130 * 1024)
    with pytest.raises(ValueError):
        almacen.guardar(db, "P1", 0, grande, motivo=None, autor="a", campos_cambiados=[])
    assert almacen.rev_actual(db, "P1") == 0


def test_el_modulo_no_actualiza_ni_borra_revisiones():
    codigo = Path(almacen.__file__).read_text(encoding="utf-8").upper()
    assert "UPDATE FICHA_REVISIONES" not in codigo and "DELETE FROM FICHA_REVISIONES" not in codigo


def test_crear_tabla_es_idempotente(db):
    almacen.crear_tabla(db)
    almacen.crear_tabla(db)


def test_borrar_el_proyecto_borra_sus_revisiones(db):
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("INSERT INTO projects (id) VALUES ('P1')")
    almacen.guardar(db, "P1", 0, ficha_vacia(), motivo=None, autor="a", campos_cambiados=[])
    db.execute("DELETE FROM projects WHERE id = 'P1'")
    assert almacen.rev_actual(db, "P1") == 0


def test_si_la_relectura_tras_la_violacion_falla_igual_es_conflicto():
    """En Postgres, dentro de un BEGIN la violación aborta la transacción y la relectura lanza: sigue siendo conflicto."""
    class Falla(Exception):
        pgcode = "23505"

    class DbAbortada:
        def execute(self, sql, params=()):
            if sql.lstrip().startswith("INSERT"):
                raise Falla()
            raise RuntimeError("current transaction is aborted")

    assert almacen.guardar(DbAbortada(), "P1", 0, ficha_vacia(), motivo=None, autor="a", campos_cambiados=[]) is None


def test_integrity_error_que_no_es_de_unicidad_se_relanza(db):
    almacen.guardar(db, "P1", 0, ficha_vacia(), motivo=None, autor="a", campos_cambiados=[])
    with pytest.raises(sqlite3.IntegrityError):
        almacen.guardar(db, "P1", 1, ficha_vacia(), motivo=None, autor=None, campos_cambiados=[])
    assert almacen.rev_actual(db, "P1") == 1


def test_not_null_nunca_se_toma_por_conflicto_aunque_la_relectura_diga_que_hay_revision():
    class IntegrityError(sqlite3.IntegrityError):    # mismo nombre de clase que el del motor
        sqlite_errorname = "SQLITE_CONSTRAINT_NOTNULL"

    class Cur:
        def fetchone(self):
            return {"rev": 5}

    class Db:
        def execute(self, sql, params=()):
            if sql.lstrip().startswith("INSERT"):
                raise IntegrityError("NOT NULL constraint failed: ficha_revisiones.autor")
            return Cur()

    with pytest.raises(sqlite3.IntegrityError):
        almacen.guardar(Db(), "P1", 0, ficha_vacia(), motivo=None, autor=None, campos_cambiados=[])
