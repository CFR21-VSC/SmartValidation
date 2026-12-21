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


def _uniones(esq, n=0):
    """Cuenta parametros con tipo union (lista de tipos o anyOf) y avisa de enum junto a una lista de tipos."""
    if isinstance(esq, dict):
        if isinstance(esq.get("type"), list):
            assert "enum" not in esq, "el proveedor rechaza enum con tipo lista: usar anyOf"
            n += 1
        if "anyOf" in esq:
            n += 1
        for v in esq.values():
            n = _uniones(v, n)
    elif isinstance(esq, list):
        for v in esq:
            n = _uniones(v, n)
    return n


def test_el_esquema_del_mapeador_respeta_los_limites_del_proveedor():
    """El 19/12/2026 produccion dio 502: el proveedor rechaza enum con tipo ["string","null"] y mas de 16 uniones."""
    from agentes import mapeador_conversacion as conv
    assert _uniones(conv.esquema_salida()) <= 16


def test_los_esquemas_de_los_demas_agentes_respetan_los_limites_del_proveedor():
    from agentes import (lector_levantamiento, lector_depuracion, lector_descripcion, redactor_frs_modelo, redactor_hlra_modelo,
                         redactor_urs_modelo)
    for m in (lector_levantamiento, lector_depuracion, lector_descripcion, redactor_urs_modelo, redactor_hlra_modelo, redactor_frs_modelo):
        assert _uniones(m.esquema_salida()) <= 16, m.__name__


def test_la_cadena_vacia_del_modelo_vale_como_no_aplica():
    from agentes import mapeador_conversacion as conv, mapeador_modelo as mm
    op = {k: None for k in mm.CLAVES_OP}
    op.update({"op": "agregar_paso", "campo": None, "valor": "Recibir la muestra", "fuente": mm.FUENTES_MODELO[0],
               "paso_b": "", "despues_de": "", "hasta": "", "cita": "", "funcion_id": "", "motivo": ""})
    crudo = {"operaciones": [op], "pregunta": {"texto": "¿Quién la recibe?", "sobre_paso": "", "campo": None, "opciones": None},
             "resumen_para_confirmar": None}
    r = conv.validar_salida(crudo, mm.mapa_vacio())
    assert r["forma_ok"] is True
    assert r["pregunta"] is None or r["pregunta"]["sobre_paso"] is None
    assert all(o.get("cita") is None and o.get("motivo") is None for o in r["operaciones"])


def test_suma_el_libro_del_redactor_de_urs(db):
    from agentes import redactor_urs_almacen as ra
    ra.crear_tablas(db)
    db.execute("INSERT INTO redactor_reservas (id, project_id, trabajo_id, clave, estado, reserva_usd, costo_usd, creado_por, creado_en) "
               "VALUES ('r1', 'p1', 't', 'k1', 'fallida', 0.3, 0.3, 'u', 1.0)")                       # sin corrida: cuenta
    db.execute("INSERT INTO redactor_reservas (id, project_id, trabajo_id, clave, estado, reserva_usd, costo_usd, corrida_id, creado_por, creado_en) "
               "VALUES ('r2', 'p1', 't', 'k2', 'lista', 0.5, 0.5, 'a', 'u', 1.0)")                    # con corrida: ya esta en agent_runs
    db.execute("INSERT INTO redactor_reservas (id, project_id, trabajo_id, clave, estado, reserva_usd, creado_por, creado_en) "
               "VALUES ('r3', 'p1', 't', 'k3', 'en_curso', 0.4, 'u', 1.0)")
    g = gasto_proyecto.gasto_total(db, "p1")
    assert g["gastado_usd"] == pytest.approx(0.3) and g["reservado_usd"] == pytest.approx(0.4)
    with pytest.raises(ErrorLectura):                                                                # frena a los otros agentes
        alm.reservar(db, "p1", clave=uuid.uuid4().hex, reserva_usd=4.4, tope=5.0, usuario="ana")


def test_sin_las_tablas_del_redactor_no_las_consulta(db):
    from agentes import redactor_urs_almacen as ra
    assert ra.tabla_disponible() is False                  # lo fija conftest: la base minima de esta prueba no las tiene
    assert gasto_proyecto.gasto_total(db, "p1") == {"gastado_usd": 0.0, "reservado_usd": 0.0}
