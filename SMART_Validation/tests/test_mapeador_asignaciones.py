"""Pertenencia funcion-proceso de Mapi (E2 / T15) sobre SQLite en memoria. Datos inventados."""
import json
import sqlite3
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agentes import bitacora, lector_lecturas, mapeador_almacen as alm, mapeador_asignaciones as asig, mapeador_modelo as mm, mapeador_procesos as mp
from test_mapeador_tramo import linea


def _conexion():
    c = sqlite3.connect(":memory:", isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL)")
    for p in ("p1", "p2"):
        c.execute("INSERT INTO projects VALUES (?, 0)", (p,))
    bitacora.crear_tabla(c)
    lector_lecturas.crear_tabla(c)
    return c


@pytest.fixture()
def db():
    c = _conexion()
    alm.crear_tabla(c)
    asig.crear_tabla(c)
    return c


def con_funciones(n, *vinculos):
    """Mapa lineal de n pasos con funciones enlazadas: vinculos = [(paso, funcion_id)]."""
    m = linea(n)
    for pid, fid in vinculos:
        mm.buscar(m, pid)["funciones"].append({"id": fid, "o": mm.origen("persona", confirmado=True)})
    return m


def sembrar(db, pid, proceso, mapa, rev=1, estado="activo"):
    db.execute("INSERT OR IGNORE INTO mapeador_procesos (id, project_id, codigo, nombre, nombre_norm, orden, estado, origen, creado_por, creado_en) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, 'persona', 'ana', 1.0)", (f"{pid}:{proceso}", pid, proceso, f"Nombre {proceso}", f"nombre {proceso}",
                                                                      int(proceso[2:]), estado))
    db.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en, proceso) "
               "VALUES (?, ?, ?, ?, 'edicion', 0, 'ana', 2.0, ?)", (uuid.uuid4().hex, pid, rev, json.dumps(mapa) if not isinstance(mapa, str) else mapa, proceso))


def revisiones(db):
    return [tuple(f) for f in db.execute("SELECT * FROM mapeador_revisiones ORDER BY project_id, rev").fetchall()]


def test_semilla_arma_PR1_desde_los_pasos_y_no_toca_revisiones():
    c = _conexion()
    alm.crear_tabla(c)
    sembrar(c, "p1", "PR1", con_funciones(4, ("P1", "F-1"), ("P2", "F-2"), ("P3", "F-1")))
    antes = revisiones(c)
    asig.crear_tabla(c)
    assert revisiones(c) == antes
    filas = asig.listar(c, "p1")
    assert [(f["proceso"], f["funcion_id"], f["origen"], f["confirmado_por"], f["quitada_en"]) for f in filas] == [
        ("PR1", "F-1", "migrado", None, None), ("PR1", "F-2", "migrado", None, None)]
    assert asig.listar(c, "p2") == []


def test_semilla_idempotente_y_tolera_mapa_ilegible():
    c = _conexion()
    alm.crear_tabla(c)
    sembrar(c, "p1", "PR1", con_funciones(3, ("P1", "F-1")))
    sembrar(c, "p2", "PR1", "no es json {")
    asig.crear_tabla(c)
    primera = asig.listar(c, "p1")
    for _ in range(3):
        asig.crear_tabla(c)
    assert asig.listar(c, "p1") == primera and len(primera) == 1
    assert asig.listar(c, "p2") == [] and asig.tabla_disponible()


def test_semilla_no_pisa_lo_que_ya_hay_ni_resucita_una_quitada():
    c = _conexion()
    alm.crear_tabla(c)
    sembrar(c, "p1", "PR1", con_funciones(3, ("P1", "F-1"), ("P2", "F-2")))
    asig.crear_tabla(c)
    assert asig.quitar(c, "p1", "PR1", "F-1", 5.0)
    asig.crear_tabla(c)                                 # el proyecto ya tiene filas: la semilla no corre
    por = {f["funcion_id"]: f for f in asig.listar(c, "p1")}
    assert por["F-1"]["quitada_en"] == 5.0 and por["F-2"]["quitada_en"] is None


def test_asignar_revive_la_quitada_sin_confirmar(db):
    sembrar(db, "p1", "PR1", con_funciones(2))
    assert asig.asignar(db, "p1", "PR1", "F-1", origen="persona", usuario="ana", ahora=10.0, confirmar=True) is True
    assert asig.asignar(db, "p1", "PR1", "F-1", origen="persona", usuario="ana", ahora=11.0) is False      # ya activa
    f = asig.listar(db, "p1")[0]
    assert (f["confirmado_por"], f["confirmado_en"], f["creado_en"]) == ("ana", 10.0, 10.0)
    assert asig.quitar(db, "p1", "PR1", "F-1", 12.0) is True and asig.quitar(db, "p1", "PR1", "F-1", 13.0) is False
    assert asig.asignar(db, "p1", "PR1", "F-1", origen="paso", ahora=20.0) is True
    f = asig.listar(db, "p1")[0]
    assert (f["quitada_en"], f["confirmado_por"], f["confirmado_en"], f["origen"], f["creado_en"]) == (None, None, None, "paso", 20.0)
    assert len(asig.listar(db, "p1")) == 1


def test_sincronizar_recorre_todo_el_mapa_no_solo_lo_nuevo(db):
    sembrar(db, "p1", "PR1", con_funciones(3))
    # una instancia vieja guardo dos enlaces sin asignarlos; otro paso enlaza la misma funcion
    m = con_funciones(4, ("P1", "F-1"), ("P2", "F-2"), ("P4", "F-1"))
    assert asig.sincronizar_desde_mapa(db, "p1", "PR1", m, "ana", 3.0) == ["F-1", "F-2"]
    assert asig.sincronizar_desde_mapa(db, "p1", "PR1", m, "ana", 4.0) == []
    asig.quitar(db, "p1", "PR1", "F-2", 5.0)
    assert asig.sincronizar_desde_mapa(db, "p1", "PR1", m, "ana", 6.0) == ["F-2"]          # sigue enlazada: vuelve
    assert all(f["origen"] == "paso" and f["confirmado_por"] is None for f in asig.listar(db, "p1"))


def test_confirmar_proceso_solo_las_activas(db):
    sembrar(db, "p1", "PR1", con_funciones(2))
    for f in ("F-1", "F-2", "F-3"):
        asig.asignar(db, "p1", "PR1", f, origen="persona", ahora=1.0)
    asig.quitar(db, "p1", "PR1", "F-3", 2.0)
    assert asig.confirmar_proceso(db, "p1", "PR1", "ana", 3.0) == 2
    assert asig.confirmar_proceso(db, "p1", "PR1", "beto", 4.0) == 0          # ya confirmadas: no se pisa
    por = {f["funcion_id"]: f for f in asig.listar(db, "p1")}
    assert (por["F-1"]["confirmado_por"], por["F-1"]["confirmado_en"]) == ("ana", 3.0) and por["F-3"]["confirmado_por"] is None


def test_una_funcion_en_dos_procesos(db):
    sembrar(db, "p1", "PR1", con_funciones(2))
    sembrar(db, "p1", "PR2", con_funciones(2), rev=2)
    assert asig.asignar(db, "p1", "PR1", "F-1", origen="persona") and asig.asignar(db, "p1", "PR2", "F-1", origen="persona")
    asig.quitar(db, "p1", "PR1", "F-1")
    assert asig.activas_de(db, "p1", "PR1") == [] and asig.activas_de(db, "p1", "PR2") == ["F-1"]


def test_no_se_asigna_a_un_proceso_archivado_ni_inexistente_ni_con_ids_raros(db):
    sembrar(db, "p1", "PR1", con_funciones(2), estado="archivado")
    assert asig.asignar(db, "p1", "PR1", "F-1", origen="persona") is False
    assert asig.asignar(db, "p1", "PR7", "F-1", origen="persona") is False
    for malo in ("", "x y", "F;DROP", "a" * 41):
        with pytest.raises(ValueError):
            asig.asignar(db, "p1", "PR1", malo, origen="persona")
    with pytest.raises(ValueError):
        asig.asignar(db, "p1", "PR1", "F-1", origen="otro")
    assert asig.listar(db, "p1") == []


# ── T17: calculo de avisos (funcion pura) ───────────────────────────────────────────────────────────────────
def fila(proceso, fid, quitada=None, conf=None):
    return {"proceso": proceso, "funcion_id": fid, "origen": "persona", "confirmado_por": conf, "confirmado_en": None, "creado_en": 1.0, "quitada_en": quitada}


def test_avisos_puros():
    a = [fila("PR1", "F-1"), fila("PR1", "F-9"), fila("PR2", "F-2", quitada=3.0), fila("PR3", "F-1")]
    r = asig.avisos(a, ["F-1", "F-2", "F-3"], ["PR1", "PR2"])
    assert r == [{"codigo": "funcion_sin_proceso", "ids": ["F-2", "F-3"]}, {"codigo": "proceso_sin_funciones", "procesos": ["PR2"]},
                 {"codigo": "funcion_huerfana", "ids": ["F-9"], "procesos": ["PR1"]}]          # PR3 no esta activo: no cuenta
    assert asig.avisos([], [], ["PR1"]) == []                                                   # sin funciones en uso no hay nada que asignar
    assert asig.avisos([], ["F-1"], []) == []                                                   # sin procesos activos tampoco
    assert asig.avisos(a, None, ["PR1", "PR2"]) == []                                          # funciones ilegibles: ningun aviso inventado
