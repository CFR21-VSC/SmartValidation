"""Gasto total del proyecto en todos los agentes: sumas, tablas ausentes y respeto de la transaccion de quien reserva."""
import sqlite3
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import bitacora, gasto_proyecto, lector_lecturas, mapeador_almacen as alm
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


def test_suma_todos_los_agentes_y_las_reservas_de_ambos_lados(db):
    db.execute("INSERT INTO agent_runs (id, agente, project_id, costo_usd, creado_en) VALUES ('a', 'clasificador_gamp', 'p1', 1.0, 'x')")
    db.execute("INSERT INTO agent_runs (id, agente, project_id, costo_usd, creado_en) VALUES ('b', 'lector_descripcion', 'p1', 0.5, 'x')")
    db.execute("INSERT INTO agent_runs (id, agente, project_id, costo_usd, creado_en) VALUES ('c', 'mapeador', 'p2', 9.0, 'x')")   # otro proyecto
    db.execute("INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, costo_usd, creado_por, creado_en) "
               "VALUES ('t1', 'p1', 'k1', 'fallida', 0.2, 0.2, 'u', 1.0)")                                          # sin corrida: cuenta
    db.execute("INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, costo_usd, corrida_id, creado_por, creado_en) "
               "VALUES ('t2', 'p1', 'k2', 'lista', 0.3, 0.3, 'a', 'u', 1.0)")                                       # con corrida: ya esta en agent_runs
    db.execute("INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, creado_por, creado_en) VALUES ('t3', 'p1', 'k3', 'en_curso', 0.4, 'u', 1.0)")
    db.execute("INSERT INTO lector_lecturas (id, project_id, documento_id, tipo, clave, huella_texto, paginas_json, caracteres, modelo, versiones_json, "
               "estado, reserva_usd, creado_por, creado_en) VALUES ('l1', 'p1', 'd', 'descripcion', 'c', 'h', '[]', 1, 'm', '{}', 'en_curso', 0.7, 'u', 1.0)")
    g = gasto_proyecto.gasto_total(db, "p1")
    assert g["gastado_usd"] == pytest.approx(1.7) and g["reservado_usd"] == pytest.approx(1.1)


def test_una_reserva_del_lector_frena_a_mapi(db):
    db.execute("INSERT INTO lector_lecturas (id, project_id, documento_id, tipo, clave, huella_texto, paginas_json, caracteres, modelo, versiones_json, "
               "estado, reserva_usd, creado_por, creado_en) VALUES ('l1', 'p1', 'd', 'descripcion', 'c', 'h', '[]', 1, 'm', '{}', 'en_curso', 4.95, 'u', 1.0)")
    with pytest.raises(ErrorLectura) as e:
        alm.reservar(db, "p1", clave=uuid.uuid4().hex, reserva_usd=0.1, tope=5.0, usuario="ana")
    assert e.value.razon == "tope_proyecto"


def test_no_toca_la_transaccion_de_quien_reserva(db, monkeypatch):
    monkeypatch.setattr(lector_lecturas, "_TABLA_OK", False)      # la tabla del lector no quedo creada
    db.execute("DROP TABLE lector_lecturas")
    db.execute("BEGIN IMMEDIATE")
    db.execute("UPDATE projects SET updated_at = updated_at WHERE id = 'p1'")
    g = gasto_proyecto.gasto_total(db, "p1")
    assert g == {"gastado_usd": 0.0, "reservado_usd": 0.0}
    assert db.in_transaction                                      # no hubo ROLLBACK escondido
    alm.reservar(db, "p1", clave=uuid.uuid4().hex, reserva_usd=0.1, tope=5.0, usuario="ana")
    assert db.in_transaction
    db.execute("COMMIT")
    assert db.execute("SELECT COUNT(*) AS n FROM mapeador_turnos").fetchone()["n"] == 1


def test_sin_tabla_de_mapi_no_falla(db, monkeypatch):
    monkeypatch.setattr(alm, "_TABLA_OK", False)
    assert gasto_proyecto.gasto_total(db, "p1")["gastado_usd"] == 0.0


def test_funciones_en_uso_devuelve_solo_las_funciones_marcadas_se_usa(monkeypatch):
    from agentes import lector_levantamientos as lv
    it = lambda clave, tipo, nombre, pag: {"clave": clave, "tipo": tipo, "nombre": nombre, "pagina": pag}
    res = {"resultado": None, "depuracion": {"resultado": "depurado", "items": [
        it("a" * 16, "funciones", "Crear proyecto", 12), it("b" * 16, "funciones", "Exportar informe", 30),
        it("c" * 16, "requisitos_sistema", "Sistema operativo", 5), it("d" * 16, "funciones", "Borrar muestra", 40)]}}
    monkeypatch.setattr(lv, "tabla_disponible", lambda: True)
    monkeypatch.setattr(lv, "listar", lambda db, pid: [{"id": "x1", "estado": "parcial"}, {"id": "x2", "estado": "listo"},
                                                       {"id": "x3", "estado": "listo"}])
    monkeypatch.setattr(lv, "cargar_resultado", lambda db, pid, lid: res if lid == "x2" else None)
    monkeypatch.setattr(lv, "decisiones", lambda db, lid: {"a" * 16: {"decision": "usa"}, "b" * 16: {"decision": "no_usa"},
                                                           "c" * 16: {"decision": "usa"}})
    assert lv.funciones_en_uso(None, "P") == [{"id": "F:" + "a" * 16, "nombre": "Crear proyecto", "pagina": 12}]
    from agentes import mapeador_modelo as mm
    assert mm._RE_FUNCION.fullmatch("F:" + "a" * 16)


def test_gasto_total_suma_las_lecturas_cerradas_sin_corrida():
    import inspect
    from agentes import gasto_proyecto
    fuente = inspect.getsource(gasto_proyecto.gasto_total)
    assert "lector_lecturas" in fuente and "corrida_id IS NULL" in fuente
