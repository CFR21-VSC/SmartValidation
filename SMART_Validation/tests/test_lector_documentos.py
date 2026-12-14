"""Registro del documento del lector: validacion, alta atomica, codigo unico y tope por proyecto."""
import os
import sqlite3
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import lector_documentos as ld
from test_agentes_filas_dict import DbDict

CUERPO_OK = {"codigo": " MAN-LIMS ", "titulo": " Manual de usuario ", "version": "4.2", "nombre_archivo": "manual.PDF",
             "paginas": 12, "tamano_bytes": 34567, "huella_archivo": "a" * 64, "autorizo": True}


def _con(ruta):
    con = sqlite3.connect(ruta, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    return con


def _base(ruta):
    con = _con(ruta)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY)")
    con.execute("INSERT OR IGNORE INTO projects (id) VALUES ('P1')")
    con.execute("INSERT OR IGNORE INTO projects (id) VALUES ('P2')")
    ld.crear_tabla(con)
    return con


@pytest.fixture
def archivo_db(tmp_path):
    ruta = str(tmp_path / "lector.db")
    _base(ruta).close()
    return ruta


@pytest.fixture
def db(archivo_db):
    con = _con(archivo_db)
    con.execute("PRAGMA foreign_keys = ON")
    yield con
    con.close()


def _alta(db, project="P1", usuario="adm_a", **cambios):
    return ld.registrar(db, project, ld.validar_alta({**CUERPO_OK, **cambios}), usuario=usuario, ahora=1000.0)


def test_alta_valida_se_normaliza():
    d = ld.validar_alta(CUERPO_OK)
    assert d["codigo"] == "MAN-LIMS" and d["titulo"] == "Manual de usuario" and d["version"] == "4.2"
    assert d["nombre_archivo"] == "manual.PDF"
    assert ld.validar_alta({**CUERPO_OK, "version": ""})["version"] is None
    assert ld.validar_alta({**CUERPO_OK, "version": None})["version"] is None


@pytest.mark.parametrize("malo", ["AB", "MAN LIMS", "MAÑ-001", "-MAN", "x" * 41, 5, None, "MAN/1", "", "MAN-1\nX"])
def test_codigo_invalido(malo):
    with pytest.raises(ld.ErrorLector) as e:
        ld.validar_alta({**CUERPO_OK, "codigo": malo})
    assert e.value.campo == "codigo" and e.value.estado == 400


@pytest.mark.parametrize("valor", [False, None, "true", 1])
def test_sin_autorizacion_no_hay_alta(valor):
    with pytest.raises(ld.ErrorLector) as e:
        ld.validar_alta({**CUERPO_OK, "autorizo": valor})
    assert e.value.campo == "autorizo"
    assert e.value.mensaje == "Falta la autorización de uso del documento."


@pytest.mark.parametrize("campo,valor", [
    ("titulo", ""), ("titulo", "x" * 201), ("titulo", "a\x00b"), ("titulo", None), ("version", "v" * 41),
    ("nombre_archivo", "m.docx"), ("nombre_archivo", "x" * 197 + ".pdf"), ("nombre_archivo", ""),
    ("nombre_archivo", "a\x07.pdf"), ("nombre_archivo", 7),
    ("paginas", 0), ("paginas", 2001), ("paginas", True), ("paginas", "3"), ("paginas", 2.0),
    ("tamano_bytes", 0), ("tamano_bytes", 50 * 1024 * 1024 + 1), ("tamano_bytes", True),
    ("huella_archivo", "A" * 64), ("huella_archivo", "a" * 63), ("huella_archivo", "a" * 64 + "\n"),
    ("huella_archivo", None)])
def test_campos_fuera_de_regla(campo, valor):
    with pytest.raises(ld.ErrorLector) as e:
        ld.validar_alta({**CUERPO_OK, campo: valor})
    assert e.value.campo == campo and e.value.estado == 400


def test_limites_validos():
    ok = ld.validar_alta({**CUERPO_OK, "paginas": 2000, "tamano_bytes": 50 * 1024 * 1024,
                          "nombre_archivo": "x" * 196 + ".pdf", "codigo": "a" * 40})
    assert ok["paginas"] == 2000 and ok["tamano_bytes"] == 50 * 1024 * 1024 and len(ok["nombre_archivo"]) == 200


def test_claves_de_mas_o_de_menos():
    with pytest.raises(ld.ErrorLector) as e:
        ld.validar_alta({**CUERPO_OK, "project_id": "P2"})
    assert e.value.campo == "cuerpo"
    faltante = {k: v for k, v in CUERPO_OK.items() if k != "huella_archivo"}
    with pytest.raises(ld.ErrorLector) as e:
        ld.validar_alta(faltante)
    assert e.value.campo == "cuerpo" and e.value.estado == 400
    with pytest.raises(ld.ErrorLector) as e:
        ld.validar_alta([1, 2])
    assert e.value.campo == "cuerpo"


def test_el_mensaje_no_repite_el_texto():
    with pytest.raises(ld.ErrorLector) as e:
        ld.validar_alta({**CUERPO_OK, "titulo": "CANARIO-77 " + "x" * 300})
    assert "CANARIO" not in e.value.mensaje
    with pytest.raises(ld.ErrorLector) as e:
        ld.validar_alta({**CUERPO_OK, "codigo": "CANARIO 77"})
    assert "CANARIO" not in e.value.mensaje


def test_registrar_y_obtener(db):
    doc = ld.registrar(db, "P1", ld.validar_alta(CUERPO_OK), usuario="adm_a", ahora=1000.0)
    assert ld.obtener(db, "P1", doc["id"]) == doc and doc["autorizado_por"] == "adm_a" and doc["autorizado_en"] == 1000.0
    assert doc["autorizacion_version"] == "L-AUT-1" and doc["retirado"] is False and len(doc["id"]) == 32
    assert doc["codigo"] == "MAN-LIMS" and doc["creado_en"] == 1000.0 and doc["paginas"] == 12
    assert set(doc) == {"id", "codigo", "titulo", "version", "nombre_archivo", "paginas", "tamano_bytes",
                        "huella_archivo", "autorizado_por", "autorizado_en", "autorizacion_version", "retirado",
                        "creado_en"}
    fila = db.execute("SELECT autorizacion_texto, codigo_clave FROM lector_documentos WHERE id = ?",
                      (doc["id"],)).fetchone()
    assert fila["autorizacion_texto"] == ld.AUTORIZACION_TEXTO and fila["codigo_clave"] == "man-lims"


def test_codigo_repetido_sin_distinguir_mayusculas(db):
    _alta(db)
    with pytest.raises(ld.ErrorLector) as e:
        _alta(db, codigo="man-lims")
    assert e.value.estado == 409 and e.value.razon == "codigo_repetido" and e.value.campo == "codigo"
    assert e.value.mensaje == "Ya hay un documento con ese código en este proyecto."
    assert len(ld.listar(db, "P1")) == 1


def test_mismo_codigo_en_otro_proyecto_vale(db):
    a = _alta(db, "P1")
    b = _alta(db, "P2")
    assert a["id"] != b["id"] and len(ld.listar(db, "P1")) == 1 and len(ld.listar(db, "P2")) == 1


def test_documento_de_otro_proyecto_no_se_obtiene(db):
    doc = _alta(db, "P1")
    assert ld.obtener(db, "P2", doc["id"]) is None
    assert ld.obtener(db, "P1", "../x") is None
    assert ld.obtener(db, "P1", doc["id"].upper()) is None
    assert ld.obtener(db, "P1", 5) is None
    assert ld.obtener(db, "P1", doc["id"]) == doc


def test_tope_de_documentos(db):
    for i in range(60):
        _alta(db, codigo=f"DOC-{i:03d}")
    with pytest.raises(ld.ErrorLector) as e:
        _alta(db, codigo="DOC-999")
    assert e.value.estado == 409 and e.value.razon == "tope_documentos"
    assert db.execute("SELECT COUNT(*) AS n FROM lector_documentos").fetchone()["n"] == 60
    assert len(ld.listar(db, "P1")) == 60
    assert _alta(db, "P2", codigo="DOC-999")["codigo"] == "DOC-999"   # el tope es por proyecto


def test_listar_ordena_por_creacion(db):
    for i, (cod, t) in enumerate([("C-B", 30.0), ("C-A", 10.0), ("C-C", 20.0)]):
        ld.registrar(db, "P1", ld.validar_alta({**CUERPO_OK, "codigo": cod}), usuario="u", ahora=t)
    assert [d["codigo"] for d in ld.listar(db, "P1")] == ["C-A", "C-C", "C-B"]
    assert ld.listar(db, "P2") == []


def test_ocho_altas_simultaneas_del_mismo_codigo_dejan_una(archivo_db):
    barrera = threading.Barrier(8)
    resultados = []
    lock = threading.Lock()

    def hilo():
        con = _con(archivo_db)
        con.execute("PRAGMA foreign_keys = ON")
        try:
            barrera.wait(timeout=10)
            try:
                r = ld.registrar(con, "P1", ld.validar_alta(CUERPO_OK), usuario="adm_a")
            except ld.ErrorLector as exc:
                r = exc
            with lock:
                resultados.append(r)
        finally:
            con.close()

    hilos = [threading.Thread(target=hilo) for _ in range(8)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=30)
    assert len(resultados) == 8
    oks = [r for r in resultados if isinstance(r, dict)]
    errs = [r for r in resultados if isinstance(r, ld.ErrorLector)]
    assert len(oks) == 1 and len(errs) == 7 and all(e.razon == "codigo_repetido" for e in errs)
    con = _con(archivo_db)
    assert con.execute("SELECT COUNT(*) AS n FROM lector_documentos").fetchone()["n"] == 1
    con.close()


def test_codigos_en_ficha():
    ficha = {"listas": {"documentos_cliente": [{"id": "r00000001", "datos": {"codigo": " Man-Lims "}},
                                               {"id": "r00000002", "datos": {"codigo": None}},
                                               {"id": "r00000003", "datos": {}}]}}
    assert ld.codigos_en_ficha(ficha) == {"man-lims"}
    assert ld.codigos_en_ficha(None) == set() and ld.codigos_en_ficha({"listas": {}}) == set()
    assert ld.codigos_en_ficha({}) == set() and ld.codigos_en_ficha({"listas": {"documentos_cliente": "x"}}) == set()


def test_conflicto_de_codigo():
    assert ld.conflicto_de_codigo("man-lims", en_ficha={"man-lims"}, del_proyecto=set()) == "codigo_en_ficha"
    assert ld.conflicto_de_codigo("urs", en_ficha=set(), del_proyecto={"urs"}) == "codigo_de_documento"
    assert ld.conflicto_de_codigo("man-lims", en_ficha=set(), del_proyecto=set()) is None


def test_filas_dict(archivo_db):
    con = _con(archivo_db)
    d = DbDict(con)
    ld.crear_tabla(d)
    doc = ld.registrar(d, "P1", ld.validar_alta(CUERPO_OK), usuario="adm_a", ahora=5.0)
    assert ld.obtener(d, "P1", doc["id"]) == doc
    assert ld.listar(d, "P1") == [doc]
    with pytest.raises(ld.ErrorLector) as e:
        ld.registrar(d, "P1", ld.validar_alta(CUERPO_OK), usuario="adm_a")
    assert e.value.razon == "codigo_repetido"
    con.close()


def test_crear_tabla_idempotente(db):
    ld.crear_tabla(db)
    ld.crear_tabla(db)
    assert db.execute("SELECT COUNT(*) AS n FROM lector_documentos").fetchone()["n"] == 0


def test_el_modulo_no_borra_documentos():
    assert "DELETE FROM LECTOR_DOCUMENTOS" not in Path(ld.__file__).read_text(encoding="utf-8").upper()


# ------------------------------------------------------------------ tanda final: sondeo de la tabla (A6) y errores de alta (B8)

class _DbQueTragaElDDL:
    """Como el adaptador de Postgres: executescript no avisa del error y la tabla no existe."""
    def executescript(self, sql):
        pass

    def execute(self, sql, params=()):
        raise RuntimeError("detalle-secreto-del-manual")


@pytest.fixture
def restaurar_flag():
    yield
    ld._TABLA_OK = True


def test_si_la_tabla_no_quedo_creada_se_avisa_sin_detalle_y_queda_marcada(capsys, restaurar_flag):
    ld.crear_tabla(_DbQueTragaElDDL())
    salida = capsys.readouterr().out
    assert ld.tabla_disponible() is False
    assert "RuntimeError" in salida and "detalle-secreto" not in salida


def test_con_la_tabla_creada_queda_disponible(db, restaurar_flag):
    ld._TABLA_OK = False
    ld.crear_tabla(db)
    assert ld.tabla_disponible() is True


def test_registrar_sobre_un_proyecto_inexistente_no_es_codigo_repetido(archivo_db):
    con = _con(archivo_db)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            ld.registrar(con, "NO-EXISTE", ld.validar_alta(CUERPO_OK), usuario="adm_a")
    finally:
        con.close()


def test_una_excepcion_con_pgcode_23505_es_codigo_repetido():
    class Unica(Exception):
        pgcode = "23505"

    class Otra(Exception):
        pgcode = "23503"

    class Db:
        def __init__(self, exc):
            self.exc = exc

        def execute(self, sql, params=()):
            raise self.exc

    with pytest.raises(ld.ErrorLector) as e:
        ld.registrar(Db(Unica()), "P1", ld.validar_alta(CUERPO_OK), usuario="adm_a")
    assert e.value.razon == "codigo_repetido" and e.value.estado == 409
    with pytest.raises(Otra):
        ld.registrar(Db(Otra()), "P1", ld.validar_alta(CUERPO_OK), usuario="adm_a")
