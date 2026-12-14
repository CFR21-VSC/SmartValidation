"""Lecturas del lector: tope de gasto por proyecto con reserva, cierre, vencimiento y carreras."""
import os
import sqlite3
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import config
from agentes import lector_lecturas as ll
from test_agentes_filas_dict import DbDict

P = "P1"
DOC = "d" * 32
MODELO = "claude-sonnet-5-5"


def _con(ruta):
    con = sqlite3.connect(ruta, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def _base(ruta):
    con = _con(ruta)
    con.execute("CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, updated_at REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS lector_documentos (id TEXT PRIMARY KEY, "
                "project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE)")
    for pid in ("P1", "P2"):
        con.execute("INSERT OR IGNORE INTO projects (id, updated_at) VALUES (?, 1.0)", (pid,))
        con.execute("INSERT OR IGNORE INTO lector_documentos (id, project_id) VALUES (?, ?)",
                    ((pid == "P1" and DOC) or "e" * 32, pid))
    ll.crear_tabla(con)
    return con


@pytest.fixture
def archivo_db(tmp_path):
    ruta = str(tmp_path / "lecturas.db")
    _base(ruta).close()
    return ruta


@pytest.fixture(params=["sqlite", "dict"])
def db(archivo_db, request):
    con = _con(archivo_db)
    yield con if request.param == "sqlite" else DbDict(con)
    con.close()


def tx(db, hacer, project=P):
    """La transaccion serializada del proyecto que abre quien llama."""
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("UPDATE projects SET updated_at = updated_at WHERE id = ?", (project,))
        resultado = hacer()
        db.execute("COMMIT")
        return resultado
    except BaseException:
        db.execute("ROLLBACK")
        raise


def reservar(db, *, clave="c1", reserva=0.3, tope=1.0, ahora=1000.0, project=P, documento=DOC):
    return tx(db, lambda: ll.reservar(
        db, project, documento, tipo="descripcion", clave=clave, huella_texto="h" * 64, paginas=[1, 2, 3], caracteres=900,
        modelo=MODELO, versiones={"lector": "x"}, reserva_usd=reserva, tope=tope, usuario="adm_a", ahora=ahora), project)


@pytest.mark.parametrize("valor,esperado", [(None, 5.0), ("", 5.0), (" 7.5 ", 7.5), ("0", None), ("-1", None),
                                            ("nan", None), ("inf", None), ("1001", None), ("cinco", None),
                                            ("5,0", None), ("1000", 1000.0), ("0.01", 0.01), ("1e2", None)])
def test_tope_mal_configurado(monkeypatch, valor, esperado):
    if valor is None:
        monkeypatch.delenv("LECTOR_TOPE_USD_PROYECTO", raising=False)
    else:
        monkeypatch.setenv("LECTOR_TOPE_USD_PROYECTO", valor)
    assert ll.tope_usd() == esperado


def test_clave_cambia_con_cada_pieza():
    base = ll.clave("descripcion", "h" * 64, {"a": 1, "b": 2}, MODELO, "low")
    assert len(base) == 64
    assert ll.clave("descripcion", "i" * 64, {"a": 1, "b": 2}, MODELO, "low") != base
    assert ll.clave("descripcion", "h" * 64, {"a": 1, "b": 3}, MODELO, "low") != base
    assert ll.clave("descripcion", "h" * 64, {"a": 1, "b": 2}, "claude-opus-5-5", "low") != base
    assert ll.clave("descripcion", "h" * 64, {"a": 1, "b": 2}, MODELO, "medium") != base
    assert ll.clave("completa", "h" * 64, {"a": 1, "b": 2}, MODELO, "low") != base
    assert ll.clave("descripcion", "h" * 64, {"b": 2, "a": 1}, MODELO, "low") == base


def test_techo_cubre_dos_intentos_y_es_mayor_que_el_estimado():
    assert ll.techo_usd("lector_descripcion", MODELO, 60000) == 2 * config.costo_usd(MODELO, 27000, 8000)
    assert ll.estimado_usd("lector_descripcion", MODELO, 60000) < ll.techo_usd("lector_descripcion", MODELO, 60000)


def test_reservar_y_cerrar(db):
    lid = reservar(db, reserva=0.3)
    assert ll.gasto(db, P) == {"gastado_usd": 0.0, "reservado_usd": 0.3}
    assert ll.obtener(db, P, lid)["estado"] == "en_curso"
    assert ll.cerrar(db, lid, estado="lista", costo_usd=0.1, corrida_id="run1", salida={"x": "ñ"}, ahora=1001.0) is True
    assert ll.gasto(db, P) == {"gastado_usd": 0.1, "reservado_usd": 0.0}
    fila = ll.obtener(db, P, lid)
    assert fila["estado"] == "lista" and fila["costo_usd"] == 0.1 and fila["salida"] == {"x": "ñ"}
    assert fila["corrida_id"] == "run1" and fila["terminado_en"] == 1001.0
    assert ll.cerrar(db, lid, estado="fallida", costo_usd=9.0, corrida_id=None, salida=None) is False
    assert ll.obtener(db, P, lid)["estado"] == "lista"


def test_cerrar_rechaza_estados_que_no_cierran(db):
    lid = reservar(db)
    with pytest.raises(ValueError):
        ll.cerrar(db, lid, estado="en_curso", costo_usd=0.0, corrida_id=None, salida=None)


def test_misma_clave_en_curso_409(db):
    reservar(db, clave="igual")
    with pytest.raises(ll.ErrorLectura) as e:
        reservar(db, clave="igual")
    assert e.value.razon == "lectura_en_curso" and e.value.estado == 409
    assert "en curso" in str(e.value)


def test_misma_clave_lista_tambien_bloquea_y_se_encuentra(db):
    lid = reservar(db, clave="igual")
    ll.cerrar(db, lid, estado="lista", costo_usd=0.1, corrida_id=None, salida={"a": 1})
    with pytest.raises(ll.ErrorLectura):
        reservar(db, clave="igual")
    assert ll.buscar_lista(db, P, "igual")["id"] == lid
    assert ll.buscar_lista(db, "P2", "igual") is None
    assert ll.buscar_lista(db, P, "otra") is None


def test_misma_clave_tras_fallida_vuelve_a_reservar(db):
    lid = reservar(db, clave="igual", reserva=0.1)
    ll.cerrar(db, lid, estado="fallida", costo_usd=0.05, corrida_id=None, salida=None)
    assert ll.buscar_lista(db, P, "igual") is None
    lid2 = reservar(db, clave="igual", reserva=0.1)
    assert lid2 != lid and ll.obtener(db, P, lid2)["estado"] == "en_curso"


def test_tope_cuenta_reservas_y_fallidas(db):
    a = reservar(db, clave="a", reserva=0.6)
    ll.cerrar(db, a, estado="fallida", costo_usd=0.6, corrida_id=None, salida=None)
    reservar(db, clave="b", reserva=0.3)
    with pytest.raises(ll.ErrorLectura) as e:
        reservar(db, clave="c", reserva=0.2)
    assert e.value.razon == "tope_proyecto" and e.value.estado == 409
    assert "USD 1.0" in str(e.value)
    reservar(db, clave="d", reserva=0.1)       # justo en el tope: entra
    assert ll.gasto(db, P)["gastado_usd"] + ll.gasto(db, P)["reservado_usd"] == pytest.approx(1.0)
    # otro proyecto no se ve afectado
    reservar(db, clave="a", reserva=0.9, project="P2", documento="e" * 32)


def test_reserva_vencida_se_cierra_y_cuenta(db):   # Foco 3
    lid = reservar(db, clave="vieja", reserva=0.27, ahora=1000.0)
    reservar(db, clave="otra", reserva=0.1, ahora=1000.0 + ll.VENCE_EN_CURSO_S + 1)
    fila = ll.obtener(db, P, lid)
    assert fila["estado"] == "fallida" and fila["costo_usd"] == 0.27
    assert ll.gasto(db, P)["gastado_usd"] == pytest.approx(0.27)


def test_reserva_no_vencida_sigue_en_curso(db):
    lid = reservar(db, clave="vieja", reserva=0.27, ahora=1000.0)
    reservar(db, clave="otra", reserva=0.1, ahora=1000.0 + ll.VENCE_EN_CURSO_S - 1)
    assert ll.obtener(db, P, lid)["estado"] == "en_curso"


def test_reserva_vencida_libera_la_clave(db):
    reservar(db, clave="igual", reserva=0.2, ahora=1000.0)
    lid = reservar(db, clave="igual", reserva=0.2, ahora=1000.0 + ll.VENCE_EN_CURSO_S + 1)
    assert ll.obtener(db, P, lid)["estado"] == "en_curso"


def _hilos(archivo_db, claves, reserva, tope):
    resultados, barrera = [], threading.Barrier(len(claves))

    def trabajo(clave):
        con = _con(archivo_db)
        try:
            barrera.wait()
            resultados.append(reservar(con, clave=clave, reserva=reserva, tope=tope))
        except ll.ErrorLectura as e:
            resultados.append(e.razon)
        finally:
            con.close()

    hilos = [threading.Thread(target=trabajo, args=(c,)) for c in claves]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    return resultados


def test_ocho_reservas_simultaneas_no_pasan_el_tope(archivo_db):   # Foco 2
    res = _hilos(archivo_db, [f"c{i}" for i in range(8)], 0.3, 1.0)
    assert sum(1 for r in res if r not in ("tope_proyecto", "lectura_en_curso")) == 3
    assert res.count("tope_proyecto") == 5
    con = _con(archivo_db)
    assert ll.gasto(con, P)["reservado_usd"] == pytest.approx(0.9)
    con.close()


def test_ocho_reservas_con_la_misma_clave_dejan_una(archivo_db):
    res = _hilos(archivo_db, ["igual"] * 8, 0.1, 5.0)
    assert sum(1 for r in res if r != "lectura_en_curso") == 1
    assert res.count("lectura_en_curso") == 7


def test_otro_proyecto_no_ve_la_lectura(db):
    lid = reservar(db)
    assert ll.obtener(db, "P2", lid) is None
    assert ll.obtener(db, P, "no-es-un-id") is None
    assert ll.obtener(db, P, lid + "' OR '1'='1") is None
    assert ll.obtener(db, P, 5) is None
    assert ll.ultima_de_documento(db, "P2", DOC, "descripcion") is None


def test_ultima_de_documento_toma_la_mas_nueva(db):
    a = reservar(db, clave="a", reserva=0.1, ahora=1000.0)
    ll.cerrar(db, a, estado="fallida", costo_usd=0.0, corrida_id=None, salida=None)
    b = reservar(db, clave="b", reserva=0.1, ahora=1010.0)
    assert ll.ultima_de_documento(db, P, DOC, "descripcion")["id"] == b
    assert ll.ultima_de_documento(db, P, DOC, "completa") is None


def test_filas_dict(db):
    lid = reservar(db)
    fila = ll.obtener(db, P, lid)
    assert set(fila) == {"id", "documento_id", "tipo", "estado", "paginas", "caracteres", "modelo", "versiones",
                         "reserva_usd", "costo_usd", "corrida_id", "salida", "creado_por", "creado_en", "terminado_en"}
    assert fila["paginas"] == [1, 2, 3] and fila["versiones"] == {"lector": "x"} and fila["salida"] is None
    assert fila["creado_por"] == "adm_a" and fila["documento_id"] == DOC and fila["caracteres"] == 900
    assert "clave" not in fila and "huella_texto" not in fila


def test_borrar_el_proyecto_borra_sus_lecturas(archivo_db):
    con = _con(archivo_db)
    reservar(con)
    con.execute("DELETE FROM projects WHERE id = 'P1'")
    assert con.execute("SELECT COUNT(*) FROM lector_lecturas").fetchone()[0] == 0
    con.close()


def test_el_modulo_no_borra_lecturas():
    assert "DELETE FROM LECTOR_LECTURAS" not in Path(ll.__file__).read_text(encoding="utf-8").upper()


@pytest.mark.parametrize("es_produccion", [True, False])
@pytest.mark.parametrize("valor,enciende", [
    (None, None), ("", None), ("  ", None), ("1", True), ("true", True), ("YES", True), ("si", True), ("on", True),
    (" On ", True), ("0", False), ("false", False), ("no", False), ("off", False), ("x", False), ("talvez", False)])
def test_lector_habilitado(monkeypatch, valor, enciende, es_produccion):
    if valor is None:
        monkeypatch.delenv("LECTOR_HABILITADO", raising=False)
    else:
        monkeypatch.setenv("LECTOR_HABILITADO", valor)
    esperado = (not es_produccion) if enciende is None else enciende   # sin valor: solo fuera de producción
    assert config.lector_habilitado(es_produccion) is esperado


def _filas(db):
    return db.execute("SELECT COUNT(*) AS n FROM lector_lecturas").fetchone()["n"]


@pytest.mark.parametrize("cambio", [{"reserva": -0.1}, {"reserva": 0}, {"reserva": float("nan")},
                                    {"reserva": float("inf")}, {"reserva": float("-inf")}, {"tipo": "otro"},
                                    {"tipo": None}])
def test_reservar_rechaza_valores_invalidos(db, cambio):
    with pytest.raises(ValueError):
        tx(db, lambda: ll.reservar(
            db, P, DOC, tipo=cambio.get("tipo", "descripcion"), clave="c1", huella_texto="h" * 64, paginas=[1],
            caracteres=10, modelo=MODELO, versiones={}, reserva_usd=cambio.get("reserva", 0.3), tope=1.0, usuario="u"))
    assert _filas(db) == 0


@pytest.mark.parametrize("costo", [-0.01, float("nan"), float("inf"), float("-inf")])
def test_cerrar_rechaza_costo_invalido(db, costo):
    lid = reservar(db)
    with pytest.raises(ValueError):
        ll.cerrar(db, lid, estado="lista", costo_usd=costo, corrida_id=None, salida=None)
    assert ll.obtener(db, P, lid)["estado"] == "en_curso"
