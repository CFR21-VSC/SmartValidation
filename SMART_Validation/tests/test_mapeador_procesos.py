"""Procesos de Mapi sobre SQLite en memoria: tablas, migracion de los mapas existentes a PR1 y lectura de la lista."""
import json
import sqlite3
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import bitacora, lector_lecturas, mapeador_almacen as alm, mapeador_modelo as mm, mapeador_procesos as mp

# DDL de «antes» (sin procesos): copia literal de lo que creaba mapeador_almacen antes de esta version.
DDL_VIEJO = """CREATE TABLE IF NOT EXISTS mapeador_revisiones (
    id         TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    rev        INTEGER NOT NULL,
    mapa_json  TEXT NOT NULL,
    tipo       TEXT NOT NULL,
    turno      INTEGER,
    autor      TEXT NOT NULL,
    creado_en  REAL NOT NULL,
    UNIQUE(project_id, rev)
);
CREATE TABLE IF NOT EXISTS mapeador_turnos (
    id           TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    clave        TEXT NOT NULL,
    estado       TEXT NOT NULL,
    reserva_usd  REAL NOT NULL,
    costo_usd    REAL,
    corrida_id   TEXT,
    creado_por   TEXT NOT NULL,
    creado_en    REAL NOT NULL,
    terminado_en REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_mapeador_turno_clave ON mapeador_turnos(project_id, clave);
CREATE UNIQUE INDEX IF NOT EXISTS uq_mapeador_turno_en_curso ON mapeador_turnos(project_id) WHERE estado = 'en_curso'"""
MAPA = json.dumps(mm.mapa_vacio(), sort_keys=True)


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
def antes():
    """Base «de antes»: tablas viejas con datos, todavia sin la columna ni las tablas de procesos."""
    c = _conexion()
    c.executescript(DDL_VIEJO)
    for rev in (1, 2):
        c.execute("INSERT INTO mapeador_revisiones VALUES (?, 'p1', ?, ?, 'turno', ?, 'ana', ?)", (uuid.uuid4().hex, rev, MAPA, rev, 100.0 + rev))
    return c


@pytest.fixture()
def db():
    c = _conexion()
    alm.crear_tabla(c)
    return c


def test_migracion_crea_PR1_solo_para_proyectos_con_revisiones(antes):
    alm.crear_tabla(antes)
    lista = mp.leer_lista(antes, "p1")
    assert lista["version"] == 1 and lista["sig_codigo"] == 2
    [pr1] = lista["procesos"]
    assert (pr1["codigo"], pr1["estado"], pr1["origen"], pr1["nombre"], pr1["nombre_provisorio"], pr1["virtual"]) == \
        ("PR1", "activo", "migrado", "Proceso 1", True, False)
    assert pr1["creado_en"] == 101.0
    assert mp.leer_lista(antes, "p2") == {"version": 0, "sig_codigo": 1, "procesos": []}
    filas = antes.execute("SELECT rev, proceso FROM mapeador_revisiones WHERE project_id = 'p1' ORDER BY rev").fetchall()
    assert [(f["rev"], f["proceso"]) for f in filas] == [(1, "PR1"), (2, "PR1")]
    assert antes.execute("SELECT COUNT(*) AS n FROM mapeador_procesos WHERE project_id = 'p2'").fetchone()["n"] == 0


def test_migracion_es_idempotente(antes):
    alm.crear_tabla(antes)
    primera = antes.execute("SELECT * FROM mapeador_procesos").fetchall()
    lista1 = antes.execute("SELECT * FROM mapeador_procesos_lista").fetchall()
    for _ in range(3):
        mp.crear_tabla(antes)
        alm.crear_tabla(antes)
    assert [tuple(f) for f in antes.execute("SELECT * FROM mapeador_procesos").fetchall()] == [tuple(f) for f in primera]
    assert [tuple(f) for f in antes.execute("SELECT * FROM mapeador_procesos_lista").fetchall()] == [tuple(f) for f in lista1]
    assert len(primera) == 1


def test_migracion_conserva_turno_en_curso_y_guardado_de_columnas_viejas(antes):
    ahora = alm._ahora()
    antes.execute("INSERT INTO mapeador_turnos VALUES ('t1', 'p1', ?, 'en_curso', 0.1, NULL, NULL, 'ana', ?, NULL)", (uuid.uuid4().hex, ahora))
    alm.crear_tabla(antes)
    assert antes.execute("SELECT proceso FROM mapeador_turnos WHERE id = 't1'").fetchone()["proceso"] == "PR1"
    assert alm.en_curso(antes, "p1")
    from agentes.lector_lecturas import ErrorLectura
    with pytest.raises(ErrorLectura) as e:
        alm.reservar(antes, "p1", clave=uuid.uuid4().hex, reserva_usd=0.1, tope=5.0, usuario="beto")
    assert e.value.razon == "turno_en_curso"
    # la instancia vieja sigue escribiendo con 8 columnas posicionales: queda en PR1
    antes.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en) "
                  "VALUES (?, 'p1', 3, ?, 'edicion', 2, 'viejo', 200.0)", (uuid.uuid4().hex, MAPA))
    assert antes.execute("SELECT proceso FROM mapeador_revisiones WHERE rev = 3").fetchone()["proceso"] == "PR1"


def test_revisiones_sin_fila_se_listan_como_PR1_virtual(db):
    db.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en) "
               "VALUES (?, 'p1', 1, ?, 'turno', 1, 'viejo', 50.0)", (uuid.uuid4().hex, MAPA))
    [pr1] = mp.leer_lista(db, "p1")["procesos"]
    assert pr1["codigo"] == "PR1" and pr1["virtual"] is True and pr1["nombre_provisorio"] is True
    assert mp.leer_lista(db, "p1")["version"] == 0
    assert mp.asegurar_primero(db, "p1", "ana") == "PR1"
    lista = mp.leer_lista(db, "p1")
    assert lista["version"] == 1 and lista["sig_codigo"] == 2 and lista["procesos"][0]["virtual"] is False
    antes_ = [tuple(f) for f in db.execute("SELECT * FROM mapeador_procesos").fetchall()]
    assert mp.asegurar_primero(db, "p1", "beto") == "PR1"
    assert [tuple(f) for f in db.execute("SELECT * FROM mapeador_procesos").fetchall()] == antes_
    assert db.execute("SELECT COUNT(*) AS n FROM mapeador_procesos_lista").fetchone()["n"] == 1


def test_proyecto_sin_mapa_tiene_lista_vacia(db):
    assert mp.leer_lista(db, "p2") == {"version": 0, "sig_codigo": 1, "procesos": []}


def test_PR1_migrado_nace_sin_area_y_activo(antes):
    alm.crear_tabla(antes)
    [pr1] = mp.leer_lista(antes, "p1")["procesos"]
    assert pr1["area"] is None and pr1["estado"] == "activo"
    assert antes.execute("SELECT COUNT(*) AS n FROM mapeador_areas").fetchone()["n"] == 0


def test_codigo_valido():
    assert all(mp.RE_CODIGO.fullmatch(c) for c in ("PR1", "PR60", "PR999"))
    assert not any(mp.RE_CODIGO.fullmatch(c) for c in ("PR0", "pr1", "PR1000", "PR01", "PR1/", "PR1\n", "PR٣"))
