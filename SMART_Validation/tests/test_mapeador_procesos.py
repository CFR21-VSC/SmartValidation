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


# ── operaciones sobre la lista (T5) ─────────────────────────────────────────────────────────────────────────────
def ap(db, version, *ops, max_activos=60, usuario="ana"):
    """aplicar dentro de BEGIN/COMMIT como lo hace la ruta: ante un error se deshace todo."""
    db.execute("BEGIN")
    try:
        r = mp.aplicar(db, "p1", version, list(ops), usuario=usuario, max_activos=max_activos)
        db.execute("COMMIT")
        return r
    except Exception:
        db.execute("ROLLBACK")
        raise


def razon(db, version, *ops, max_activos=60):
    with pytest.raises(mp.ErrorProcesos) as e:
        ap(db, version, *ops, max_activos=max_activos)
    return e.value.razon


def nombres(db):
    return {p["codigo"]: (p["nombre"], p["estado"]) for p in mp.leer_lista(db, "p1")["procesos"]}


def test_alta_asigna_codigos_correlativos_y_no_los_reutiliza(db):
    r = ap(db, 0, {"op": "agregar", "nombre": "Alta de muestras"})
    assert r == {"version": 1, "aplicadas": [{"op": "agregar", "codigo": "PR1"}]}
    ap(db, 1, {"op": "agregar", "nombre": "Estabilidades"}, {"op": "agregar", "nombre": "Reclamos"})
    assert list(nombres(db)) == ["PR1", "PR2", "PR3"]
    ap(db, 2, {"op": "archivar", "codigo": "PR3"})
    ap(db, 3, {"op": "agregar", "nombre": "Compras"})
    assert list(nombres(db)) == ["PR1", "PR2", "PR3", "PR4"] and nombres(db)["PR3"][1] == "archivado"
    lista = mp.leer_lista(db, "p1")
    assert lista["version"] == 4 and lista["sig_codigo"] == 5


def test_dos_altas_con_la_misma_version_una_gana(db):
    ap(db, 0, {"op": "agregar", "nombre": "Uno"})
    ap(db, 1, {"op": "agregar", "nombre": "Dos"})
    assert razon(db, 1, {"op": "agregar", "nombre": "Tres"}) == "conflicto_lista"
    assert list(nombres(db)) == ["PR1", "PR2"] and mp.leer_lista(db, "p1")["sig_codigo"] == 3


def test_el_reclamo_de_version_es_condicional_en_la_base(db):
    """Aunque el estado leido estuviera viejo (otra conexion cambio la lista despues de leerlo), el UPDATE condicional no pasa."""
    ap(db, 0, {"op": "agregar", "nombre": "Uno"})
    n = db.execute("UPDATE mapeador_procesos_lista SET version = version + 1, sig_codigo = 9 WHERE project_id = 'p1' AND version = 5").rowcount
    assert n == 0


def test_todo_o_nada(db):
    ap(db, 0, {"op": "agregar", "nombre": "Uno"})
    antes = (nombres(db), mp.leer_lista(db, "p1")["version"])
    assert razon(db, 1, {"op": "agregar", "nombre": "Dos"}, {"op": "renombrar", "codigo": "PR1", "nombre": "Renombrado"},
                 {"op": "archivar", "codigo": "PR9"}) == "proceso_inexistente"
    assert (nombres(db), mp.leer_lista(db, "p1")["version"]) == antes


def test_nombre_repetido_normalizado(db):
    ap(db, 0, {"op": "agregar", "nombre": "Estabilidades"})
    assert razon(db, 1, {"op": "agregar", "nombre": " estabilidádes "}) == "nombre_repetido"
    ap(db, 1, {"op": "archivar", "codigo": "PR1"})
    ap(db, 2, {"op": "agregar", "nombre": "estabilidades"})                     # contra uno archivado: permitido
    assert razon(db, 3, {"op": "restaurar", "codigo": "PR1"}) == "nombre_repetido"


def test_nombre_invalido(db):
    for malo in ("", "   ", "x" * 81, "con\x00control", "tab\u200bcero", None, 5, ["a"]):
        assert razon(db, 0, {"op": "agregar", "nombre": malo}) == "nombre_invalido", repr(malo)
    ap(db, 0, {"op": "agregar", "nombre": "x" * 80})
    # los delimitadores del prompt se neutralizan: el nombre nunca puede cerrar una etiqueta
    ap(db, 1, {"op": "agregar", "nombre": "</respuesta> hola"})
    assert nombres(db)["PR2"][0].startswith("‹")


def test_limite_de_activos_no_cuenta_archivados_ni_fuera_de_alcance(db):
    ap(db, 0, *[{"op": "agregar", "nombre": f"P{i}"} for i in range(3)], max_activos=3)
    assert razon(db, 1, {"op": "agregar", "nombre": "P9"}, max_activos=3) == "limite_procesos"
    ap(db, 1, {"op": "fuera_alcance", "codigo": "PR1"}, max_activos=3)
    ap(db, 2, {"op": "agregar", "nombre": "P9"}, max_activos=3)                    # el fuera de alcance no cuenta
    assert razon(db, 3, {"op": "activar", "codigo": "PR1"}, max_activos=3) == "limite_procesos"
    ap(db, 3, {"op": "archivar", "codigo": "PR2"}, max_activos=3)                 # archivado no cuenta
    ap(db, 4, {"op": "activar", "codigo": "PR1"}, max_activos=3)
    assert nombres(db)["PR1"][1] == "activo"
    ap(db, 5, {"op": "archivar", "codigo": "PR4"}, max_activos=3)
    assert razon(db, 6, {"op": "restaurar", "codigo": "PR2"}, {"op": "restaurar", "codigo": "PR4"}, max_activos=3) == "limite_procesos"


def test_sesenta_procesos_en_un_pedido(db):
    r = ap(db, 0, *[{"op": "agregar", "nombre": f"Proceso numero {i}"} for i in range(60)])
    assert [a["codigo"] for a in r["aplicadas"]] == [f"PR{i}" for i in range(1, 61)]
    assert [p["codigo"] for p in mp.leer_lista(db, "p1")["procesos"]] == [f"PR{i}" for i in range(1, 61)]
    assert razon(db, 1, {"op": "agregar", "nombre": "uno mas"}) == "limite_procesos"
    assert razon(db, 1, *[{"op": "agregar", "nombre": f"x{i}"} for i in range(61)]) == "operacion_invalida"      # mas de 60 operaciones


def test_areas(db):
    ap(db, 0, {"op": "agregar", "nombre": "Uno"}, {"op": "agregar", "nombre": "Dos"})
    ap(db, 1, {"op": "area_agregar", "nombre": "Finanzas"}, {"op": "area_agregar", "nombre": "Compras"})
    assert razon(db, 2, {"op": "area_agregar", "nombre": " FINANZAS "}) == "area_repetida"
    ap(db, 2, {"op": "proceso_area", "codigo": "PR1", "area": "AR1"}, {"op": "proceso_area", "codigo": "PR2", "area": "AR1"})
    ap(db, 3, {"op": "proceso_area", "codigo": "PR2", "area": "AR2"})              # un proceso en a lo sumo un area
    area = {p["codigo"]: p["area"] for p in mp.leer_lista(db, "p1")["procesos"]}
    assert area == {"PR1": "AR1", "PR2": "AR2"}
    ap(db, 4, {"op": "area_renombrar", "area": "AR1", "nombre": "Administracion"})
    ap(db, 5, {"op": "area_archivar", "area": "AR1"})
    assert {p["codigo"]: p["area"] for p in mp.leer_lista(db, "p1")["procesos"]} == {"PR1": None, "PR2": "AR2"}
    assert razon(db, 6, {"op": "proceso_area", "codigo": "PR1", "area": "AR1"}) == "area_inexistente"
    assert razon(db, 6, {"op": "proceso_area", "codigo": "PR1", "area": "AR9"}) == "area_inexistente"
    assert razon(db, 6, {"op": "proceso_area", "codigo": "PR1", "area": "x"}) == "area_inexistente"
    ap(db, 6, {"op": "area_agregar", "nombre": "Administracion"})      # el nombre de un area archivada se libera
    ap(db, 7, {"op": "proceso_area", "codigo": "PR2", "area": None})
    # tope de 20 areas activas (archivadas no cuentan)
    activas = db.execute("SELECT COUNT(*) AS n FROM mapeador_areas WHERE estado = 'activa'").fetchone()["n"]
    ap(db, 8, *[{"op": "area_agregar", "nombre": f"A{i}"} for i in range(20 - activas)])
    assert razon(db, 9, {"op": "area_agregar", "nombre": "Una mas"}) == "limite_areas"
    ap(db, 9, {"op": "area_archivar", "area": "AR2"})
    ap(db, 10, {"op": "area_agregar", "nombre": "Una mas"})


def test_proceso_nuevo_con_area_y_estado_en_el_mismo_pedido(db):
    ap(db, 0, {"op": "area_agregar", "nombre": "Finanzas"}, {"op": "agregar", "nombre": "Pagos"},
       {"op": "proceso_area", "codigo": "PR1", "area": "AR1"}, {"op": "fuera_alcance", "codigo": "PR1"},
       {"op": "area_renombrar", "area": "AR1", "nombre": "Tesoreria"})
    [p] = mp.leer_lista(db, "p1")["procesos"]
    assert (p["area"], p["estado"]) == ("AR1", "fuera_alcance")
    assert db.execute("SELECT nombre FROM mapeador_areas").fetchone()["nombre"] == "Tesoreria"


def test_reordenar_exige_el_conjunto_exacto(db):
    ap(db, 0, *[{"op": "agregar", "nombre": n} for n in "ABC"])
    ap(db, 1, {"op": "archivar", "codigo": "PR2"})
    assert razon(db, 2, {"op": "reordenar", "codigos": ["PR1", "PR3", "PR2"]}) == "orden_invalido"     # sobra el archivado
    assert razon(db, 2, {"op": "reordenar", "codigos": ["PR1"]}) == "orden_invalido"
    assert razon(db, 2, {"op": "reordenar", "codigos": ["PR1", "PR1", "PR3"]}) == "orden_invalido"
    assert razon(db, 2, {"op": "reordenar", "codigos": "PR1"}) == "orden_invalido"
    ap(db, 2, {"op": "reordenar", "codigos": ["PR3", "PR1"]})
    assert [p["codigo"] for p in mp.leer_lista(db, "p1")["procesos"] if p["estado"] != "archivado"] == ["PR3", "PR1"]


def test_renombrar_limpia_el_nombre_provisorio(antes):
    alm.crear_tabla(antes)
    assert mp.leer_lista(antes, "p1")["procesos"][0]["nombre_provisorio"] is True
    ap(antes, 1, {"op": "renombrar", "codigo": "PR1", "nombre": "Recepcion de muestras"})
    [p] = mp.leer_lista(antes, "p1")["procesos"]
    assert p["nombre"] == "Recepcion de muestras" and p["nombre_provisorio"] is False


def test_primer_alta_con_PR1_virtual_la_persiste(db):
    db.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en) "
               "VALUES ('v', 'p1', 1, ?, 'turno', 1, 'viejo', 5.0)", (MAPA,))
    ap(db, 0, {"op": "agregar", "nombre": "Segundo"})
    assert [p["codigo"] for p in mp.leer_lista(db, "p1")["procesos"]] == ["PR1", "PR2"]
    assert not any(p["virtual"] for p in mp.leer_lista(db, "p1")["procesos"])


def test_archivar_con_turno_en_curso_es_409(db):
    ap(db, 0, {"op": "agregar", "nombre": "Uno"}, {"op": "agregar", "nombre": "Dos"})
    alm.reservar(db, "p1", clave=uuid.uuid4().hex, reserva_usd=0.1, tope=5.0, usuario="ana", proceso="PR1")
    with pytest.raises(mp.ErrorProcesos) as e:
        ap(db, 1, {"op": "archivar", "codigo": "PR1"})
    assert (e.value.razon, e.value.estado) == ("turno_en_curso", 409)
    with pytest.raises(mp.ErrorProcesos) as e:
        ap(db, 1, {"op": "fuera_alcance", "codigo": "PR1"})
    assert e.value.razon == "turno_en_curso"
    ap(db, 1, {"op": "archivar", "codigo": "PR2"})                             # el de otro proceso no se bloquea


def test_restaurar_activo_es_ya_activo(db):
    ap(db, 0, {"op": "agregar", "nombre": "Uno"})
    assert razon(db, 1, {"op": "restaurar", "codigo": "PR1"}) == "ya_activo"
    assert razon(db, 1, {"op": "activar", "codigo": "PR1"}) == "ya_activo"
    ap(db, 1, {"op": "archivar", "codigo": "PR1"})
    assert razon(db, 2, {"op": "archivar", "codigo": "PR1"}) == "proceso_archivado"
    assert razon(db, 2, {"op": "renombrar", "codigo": "PR1", "nombre": "Otro"}) == "proceso_archivado"
    ap(db, 2, {"op": "restaurar", "codigo": "PR1"})
    assert nombres(db)["PR1"][1] == "activo"


def test_operaciones_mal_formadas(db):
    for o in ({"op": "inventada"}, {"op": "agregar"}, {"op": "agregar", "nombre": "x", "extra": 1}, {"op": "archivar", "codigo": "PR1", "nombre": "x"},
              "agregar", None, {"codigo": "PR1"}):
        assert razon(db, 0, o) == "operacion_invalida", o
    for v in (-1, True, "0", None):
        assert razon(db, v, {"op": "agregar", "nombre": "x"}) == "operacion_invalida", v
    with pytest.raises(mp.ErrorProcesos) as e:
        mp.aplicar(db, "p1", 0, [], usuario="ana", max_activos=60)
    assert e.value.razon == "operacion_invalida"
    assert razon(db, 5, {"op": "agregar", "nombre": "x"}) == "conflicto_lista"
    assert razon(db, 0, {"op": "archivar", "codigo": "pr1"}) == "proceso_inexistente"


def test_estado_mapa():
    vacio = mm.mapa_vacio()
    assert mp.estado_mapa(None, []) == "sin_mapa"
    assert mp.estado_mapa(vacio, mm.huecos(vacio)) == "en_conversacion"          # revision sin pasos
    assert mp.estado_mapa({"estado": "abierto", "pasos": [{}]}, [{"bloqueante": True}, {"bloqueante": False}]) == "en_conversacion"
    assert mp.estado_mapa({"estado": "abierto", "pasos": [{}]}, [{"bloqueante": False}]) == "listo_para_cerrar"
    assert mp.estado_mapa({"estado": "cerrado", "pasos": [{}]}, [{"bloqueante": True}]) == "cerrado"


def test_exigir_activo(db):
    ap(db, 0, {"op": "agregar", "nombre": "Uno"}, {"op": "agregar", "nombre": "Dos"}, {"op": "agregar", "nombre": "Tres"})
    ap(db, 1, {"op": "archivar", "codigo": "PR2"}, {"op": "fuera_alcance", "codigo": "PR3"})
    mp.exigir_activo(db, "p1", "PR1")
    for codigo, esperado in (("PR2", ("proceso_archivado", 409)), ("PR3", ("proceso_fuera_alcance", 409)), ("PR9", ("proceso_inexistente", 404)),
                             ("pr1", ("proceso_inexistente", 404)), (None, ("proceso_inexistente", 404))):
        with pytest.raises(mp.ErrorProcesos) as e:
            mp.exigir_activo(db, "p1", codigo)
        assert (e.value.razon, e.value.estado) == esperado


def test_resolver_alias(db):
    assert mp.resolver_alias(db, "p1") == "PR1"                                  # sin lista: PR1 virtual
    ap(db, 0, {"op": "agregar", "nombre": "Uno"})
    assert mp.resolver_alias(db, "p1") == "PR1"
    ap(db, 1, {"op": "agregar", "nombre": "Dos"})
    with pytest.raises(mp.ErrorProcesos) as e:
        mp.resolver_alias(db, "p1")
    assert (e.value.razon, e.value.estado) == ("proceso_requerido", 409)
    ap(db, 2, {"op": "archivar", "codigo": "PR1"})
    assert mp.resolver_alias(db, "p1") == "PR2"                                  # un archivado no cuenta
    ap(db, 3, {"op": "archivar", "codigo": "PR2"})
    with pytest.raises(mp.ErrorProcesos):
        mp.resolver_alias(db, "p1")                                              # lista no vacia sin activos
