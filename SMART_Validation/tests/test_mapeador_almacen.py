"""Almacen de Mapi sobre SQLite en memoria: revisiones condicionadas, cerrojo de turnos, barrido de vencidos y tope compartido."""
import json
import sqlite3
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import bitacora, lector_lecturas, mapeador_almacen as alm, mapeador_modelo as mm, mapeador_procesos as mp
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
    mp.asegurar_primero(c, "p1", "ana")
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


# ── varios procesos (T4) ────────────────────────────────────────────────────────────────────────────────────────
def _alta(db, codigo, estado="activo", pid="p1"):
    """Fila de proceso sembrada a mano (las operaciones de la lista llegan en otra tarea)."""
    n = int(codigo[2:])
    db.execute("INSERT INTO mapeador_procesos (id, project_id, codigo, nombre, nombre_norm, orden, estado, origen, creado_por, creado_en) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, 'persona', 'ana', 1.0)", (f"{pid}:{codigo}", pid, codigo, f"Proceso {n}", f"proceso {n}", n, estado))


def _g(db, rev_esperada, proceso, tipo="edicion", autor="ana"):
    return alm.guardar(db, "p1", rev_esperada, mm.mapa_vacio(), tipo=tipo, turno=0, autor=autor, proceso=proceso)


def test_guardar_en_dos_procesos_comparte_el_contador(db):
    _alta(db, "PR2")
    assert _g(db, 0, "PR1") == 1
    assert _g(db, 0, "PR2") == 2
    assert _g(db, 1, "PR1") == 3
    assert alm.rev_actual(db, "p1") == 3 and alm.rev_actual(db, "p1", proceso="PR2") == 2
    assert _g(db, 1, "PR2") is None          # la vigente de PR2 es la 2, no la 1
    assert _g(db, 2, "PR2") == 4


def test_guardar_en_proceso_archivado_devuelve_None(db):
    _alta(db, "PR2", estado="archivado")
    _alta(db, "PR3", estado="fuera_alcance")
    _alta(db, "PR4", estado="propuesto")
    for pr in ("PR2", "PR3", "PR4"):
        assert _g(db, 0, pr) is None
    db.execute("UPDATE mapeador_procesos SET estado = 'archivado' WHERE codigo = 'PR1'")
    assert _g(db, 0, "PR1") is None
    assert db.execute("SELECT COUNT(*) AS n FROM mapeador_revisiones").fetchone()["n"] == 0


def test_guardar_en_proceso_inexistente_devuelve_None(db):
    assert _g(db, 0, "PR2") is None and _g(db, 0, "PR9") is None
    with pytest.raises(ValueError):
        _g(db, 0, "pr1")
    with pytest.raises(ValueError):
        _g(db, 0, "PR1; DROP")


def test_leer_rev_y_anterior_no_cruzan_procesos(db):
    _alta(db, "PR2")
    _g(db, 0, "PR1", tipo="inicio")          # 1
    _g(db, 0, "PR2", tipo="inicio")          # 2
    _g(db, 1, "PR1")                         # 3
    _g(db, 2, "PR2")                         # 4
    assert alm.leer_rev(db, "p1", 2) is None and alm.leer_rev(db, "p1", 2, proceso="PR2")["rev"] == 2
    assert alm.leer_rev(db, "p1", 3, proceso="PR2") is None
    assert alm.leer_anterior(db, "p1", 4, proceso="PR2")["rev"] == 2
    assert alm.leer_anterior(db, "p1", 3)["rev"] == 1
    assert alm.leer_anterior(db, "p1", 1) is None and alm.leer_anterior(db, "p1", 2, proceso="PR2") is None


def test_listar_por_proceso(db):
    _alta(db, "PR2")
    _g(db, 0, "PR1"); _g(db, 0, "PR2"); _g(db, 1, "PR1")
    assert [r["rev"] for r in alm.listar(db, "p1")] == [3, 1]
    assert [r["rev"] for r in alm.listar(db, "p1", proceso="PR2")] == [2]


def test_leer_actuales_una_fila_por_proceso(db):
    _alta(db, "PR2")
    _alta(db, "PR3")
    _g(db, 0, "PR1", autor="a1"); _g(db, 0, "PR2", autor="a2"); _g(db, 1, "PR1", autor="a3")
    act = alm.leer_actuales(db, "p1")
    assert set(act) == {"PR1", "PR2"} and act["PR1"]["rev"] == 3 and act["PR1"]["autor"] == "a3" and act["PR2"]["rev"] == 2
    assert alm.leer_actuales(db, "otro") == {}
    # un mapa ilegible no entra en el resultado
    db.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en, proceso) "
               "VALUES ('x', 'p1', 9, '{\"formato\": 9}', 'turno', 1, 'x', 1.0, 'PR3')")
    assert "PR3" not in alm.leer_actuales(db, "p1")


def test_turno_en_curso_es_del_proyecto_pero_en_curso_filtra(db):
    _alta(db, "PR2")
    alm.reservar(db, "p1", clave=clave(), reserva_usd=0.1, tope=5.0, usuario="ana", proceso="PR1")
    with pytest.raises(ErrorLectura) as e:
        alm.reservar(db, "p1", clave=clave(), reserva_usd=0.1, tope=5.0, usuario="beto", proceso="PR2")
    assert e.value.razon == "turno_en_curso"
    assert alm.en_curso(db, "p1") and alm.en_curso(db, "p1", proceso="PR1") and not alm.en_curso(db, "p1", proceso="PR2")
    assert db.execute("SELECT proceso FROM mapeador_turnos").fetchone()["proceso"] == "PR1"


def test_redactores_siguen_leyendo_PR1(db):
    """Las llamadas sin `proceso` (las de los redactores) devuelven el de PR1 aunque exista un PR2 mas nuevo."""
    _alta(db, "PR2")
    _g(db, 0, "PR1", tipo="inicio", autor="uno")
    _g(db, 0, "PR2", tipo="inicio", autor="dos")
    assert alm.rev_actual(db, "p1") == 1 and alm.leer_actual(db, "p1")["autor"] == "uno"
    assert alm.leer_rev(db, "p1", 1)["autor"] == "uno" and alm.leer_rev(db, "p1", 2) is None
    assert [r["rev"] for r in alm.listar(db, "p1")] == [1]
    assert alm.guardar(db, "p1", 1, mm.mapa_vacio(), tipo="edicion", turno=0, autor="x") == 3        # sin proceso: PR1


def test_guardar_sobre_pr1_sin_fila_sigue_andando(db):
    """Una base sin la fila de PR1 (proyecto viejo, o los que arman las pruebas de los redactores) guarda en PR1 como siempre."""
    db.execute("DELETE FROM mapeador_procesos"); db.execute("DELETE FROM mapeador_procesos_lista")
    assert alm.guardar(db, "p1", 0, mm.mapa_vacio(), tipo="inicio", turno=0, autor="ana") == 1
    assert _g(db, 0, "PR2") is None


class _Viola(sqlite3.IntegrityError):
    sqlite_errorname = "SQLITE_CONSTRAINT_UNIQUE"


class _Envoltorio:
    """Hace fallar con violacion de unicidad los primeros `fallas` INSERT de revisiones (otro proceso tomo el numero)."""

    def __init__(self, c, fallas):
        self._c, self.fallas, self.intentos = c, fallas, 0

    def execute(self, sql, params=()):
        if sql.startswith("INSERT INTO mapeador_revisiones"):
            self.intentos += 1
            if self.intentos <= self.fallas:
                raise _Viola("UNIQUE constraint failed: mapeador_revisiones.project_id, mapeador_revisiones.rev")
        return self._c.execute(sql, params)

    def __getattr__(self, n):
        return getattr(self._c, n)


def test_guardar_reintenta_una_vez_si_otro_proceso_gano_el_numero(db):
    e = _Envoltorio(db, 1)
    assert alm.guardar(e, "p1", 0, mm.mapa_vacio(), tipo="inicio", turno=0, autor="ana", proceso="PR1") == 1 and e.intentos == 2
    e = _Envoltorio(db, 5)           # vuelve a perder: se rinde (None), sin tercer intento
    assert alm.guardar(e, "p1", 1, mm.mapa_vacio(), tipo="edicion", turno=0, autor="ana", proceso="PR1") is None and e.intentos == 2
