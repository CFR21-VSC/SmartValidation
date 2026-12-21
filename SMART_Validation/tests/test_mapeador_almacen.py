"""Almacen de Mapi sobre SQLite en memoria: revisiones condicionadas, cerrojo de turnos, barrido de vencidos y tope compartido."""
import sqlite3
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import bitacora, lector_lecturas, mapeador_almacen as alm, mapeador_modelo as mm
from agentes.lector_lecturas import ErrorLectura


@pytest.fixture()
def db():
    c = sqlite3.connect(":memory:", isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL)")
    c.execute("INSERT INTO projects VALUES ('p1', 0)")
    bitacora.crear_tabla(c)
    alm.crear_tabla(c)
    lector_lecturas.crear_tabla(c)
    return c


def clave():
    return uuid.uuid4().hex


def test_guardar_condicionado_a_la_revision_vigente(db):
    m = mm.mapa_vacio()
    assert alm.guardar(db, "p1", 0, m, tipo="inicio", turno=0, autor="ana") == 1
    assert alm.guardar(db, "p1", 0, m, tipo="edicion", turno=0, autor="beto") is None      # gano otro: no pisa
    assert alm.guardar(db, "p1", 1, m, tipo="edicion", turno=0, autor="beto") == 2
    assert alm.rev_actual(db, "p1") == 2 and alm.leer_actual(db, "p1")["autor"] == "beto"
    assert [r["rev"] for r in alm.listar(db, "p1")] == [2, 1]
    with pytest.raises(ValueError):
        alm.guardar(db, "p1", 2, m, tipo="otro", turno=0, autor="x")
    with pytest.raises(ValueError):
        alm.guardar(db, "p1", True, m, tipo="edicion", turno=0, autor="x")


def test_mapa_ilegible_no_se_usa(db):
    db.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en) "
               "VALUES ('a', 'p1', 1, '{\"formato\": 9}', 'turno', 1, 'x', 1.0)")
    with pytest.raises(ValueError):
        alm.leer_actual(db, "p1")


def test_un_solo_turno_en_curso_y_clave_unica(db):
    t1 = alm.reservar(db, "p1", clave=clave(), reserva_usd=0.1, tope=5.0, usuario="ana")
    with pytest.raises(ErrorLectura) as e:
        alm.reservar(db, "p1", clave=clave(), reserva_usd=0.1, tope=5.0, usuario="beto")
    assert e.value.razon == "turno_en_curso" and alm.en_curso(db, "p1")
    assert alm.cerrar_turno(db, t1, estado="lista", costo_usd=0.02) is True
    assert alm.cerrar_turno(db, t1, estado="lista", costo_usd=0.02) is False       # no se cierra dos veces
    k = clave()
    alm.reservar(db, "p1", clave=k, reserva_usd=0.1, tope=5.0, usuario="ana")
    with pytest.raises(ErrorLectura) as e:
        alm.reservar(db, "p1", clave=k, reserva_usd=0.1, tope=5.0, usuario="ana")
    assert e.value.razon == "turno_repetido"


def test_vencido_se_barre_y_cobra_la_reserva(db):
    t = alm.reservar(db, "p1", clave=clave(), reserva_usd=0.5, tope=5.0, usuario="ana", ahora=1000.0)
    barridas = []
    alm.reservar(db, "p1", clave=clave(), reserva_usd=0.1, tope=5.0, usuario="ana", ahora=1000.0 + alm.VENCE_EN_CURSO_S + 1, barridas=barridas)
    assert barridas == [(t, 0.5)]
    fila = db.execute("SELECT estado, costo_usd FROM mapeador_turnos WHERE id = ?", (t,)).fetchone()
    assert (fila["estado"], fila["costo_usd"]) == ("fallida", 0.5)
    assert alm.gasto(db, "p1")["gastado_usd"] == pytest.approx(0.5)


def test_tope_compartido_con_agent_runs_y_reservas(db):
    db.execute("INSERT INTO agent_runs (id, agente, project_id, costo_usd, creado_en) VALUES ('r1', 'clasificador_gamp', 'p1', 4.9, 'x')")
    with pytest.raises(ErrorLectura) as e:
        alm.reservar(db, "p1", clave=clave(), reserva_usd=0.2, tope=5.0, usuario="ana")
    assert e.value.razon == "tope_proyecto"
    assert db.execute("SELECT COUNT(*) AS n FROM mapeador_turnos").fetchone()["n"] == 0
    alm.reservar(db, "p1", clave=clave(), reserva_usd=0.1, tope=5.0, usuario="ana")      # entra justo
    assert alm.gasto(db, "p1") == {"gastado_usd": pytest.approx(4.9), "reservado_usd": pytest.approx(0.1)}


def test_gasto_de_turno_sin_corrida_cuenta_una_sola_vez(db):
    t = alm.reservar(db, "p1", clave=clave(), reserva_usd=0.1, tope=5.0, usuario="ana")
    alm.cerrar_turno(db, t, estado="fallida", costo_usd=0.03, corrida_id=None)
    assert alm.gasto(db, "p1")["gastado_usd"] == pytest.approx(0.03)
    t2 = alm.reservar(db, "p1", clave=clave(), reserva_usd=0.1, tope=5.0, usuario="ana")
    db.execute("INSERT INTO agent_runs (id, agente, project_id, costo_usd, creado_en) VALUES ('r2', 'mapeador', 'p1', 0.04, 'x')")
    alm.cerrar_turno(db, t2, estado="lista", costo_usd=0.04, corrida_id="r2")
    assert alm.gasto(db, "p1")["gastado_usd"] == pytest.approx(0.07)


def test_costos_techo_mayor_que_estimado(db):
    c = alm.costos("claude-sonnet-5-5", 6000)
    assert 0 < c["estimado_usd"] < c["techo_usd"] < 0.5
