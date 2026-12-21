"""Procesos de un proyecto de Mapi: lista (mapeador_procesos), areas (mapeador_areas) y version/contadores de la lista
(mapeador_procesos_lista). Cada proceso tiene su propio mapa en mapeador_revisiones (columna `proceso`).

Recibe la conexion de server._get_db() (sqlite3 o adaptador de Postgres, filas dict): marcadores "?", columnas por nombre.
Los codigos (PR1, PR2...) nunca se reutilizan: se archiva, no se borra. Un nombre de proceso o de area es texto libre de la
persona: nunca va a logs, auditoria ni URLs (se usa el codigo).
"""
import re

from . import mapeador_almacen as alm
from . import mapeador_modelo as mm

PRIMERO = "PR1"
RE_CODIGO = re.compile(r"PR[1-9][0-9]{0,2}", re.ASCII)
ESTADOS = ("propuesto", "activo", "fuera_alcance", "archivado")
ORIGENES = ("migrado", "persona", "mapi")
NOMBRE_PROVISORIO = "Proceso 1"

_DDL = """CREATE TABLE IF NOT EXISTS mapeador_procesos (
    id                TEXT PRIMARY KEY,
    project_id        TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    codigo            TEXT NOT NULL,
    nombre            TEXT NOT NULL,
    nombre_norm       TEXT NOT NULL,
    nombre_provisorio INTEGER NOT NULL DEFAULT 0,
    orden             INTEGER NOT NULL,
    area              TEXT,
    estado            TEXT NOT NULL,
    origen            TEXT NOT NULL,
    creado_por        TEXT NOT NULL,
    creado_en         REAL NOT NULL,
    confirmado_por    TEXT,
    confirmado_en     REAL,
    archivado_en      REAL,
    UNIQUE(project_id, codigo)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_mapeador_proceso_nombre ON mapeador_procesos(project_id, nombre_norm) WHERE estado <> 'archivado';
CREATE TABLE IF NOT EXISTS mapeador_areas (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    codigo      TEXT NOT NULL,
    nombre      TEXT NOT NULL,
    nombre_norm TEXT NOT NULL,
    orden       INTEGER NOT NULL,
    estado      TEXT NOT NULL,
    creado_por  TEXT NOT NULL,
    creado_en   REAL NOT NULL,
    UNIQUE(project_id, codigo)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_mapeador_area_nombre ON mapeador_areas(project_id, nombre_norm) WHERE estado <> 'archivada';
CREATE TABLE IF NOT EXISTS mapeador_procesos_lista (
    project_id    TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    version       INTEGER NOT NULL,
    sig_codigo    INTEGER NOT NULL,
    sig_area      INTEGER NOT NULL DEFAULT 1,
    actualizado_en REAL NOT NULL
)"""

# Proyectos que ya tenian mapa quedan con PR1 (nombre provisorio). Valores constantes en el SQL (no parametros en la lista del
# SELECT: Postgres no siempre infiere su tipo). La fecha de PR1 es la de su primera revision: la migracion es determinista.
_MIGRAR_PROCESOS = (
    "INSERT INTO mapeador_procesos (id, project_id, codigo, nombre, nombre_norm, nombre_provisorio, orden, area, estado, origen, "
    "creado_por, creado_en) "
    "SELECT r.project_id || ':PR1', r.project_id, 'PR1', 'Proceso 1', 'proceso 1', 1, 1, NULL, 'activo', 'migrado', 'sistema', "
    "MIN(r.creado_en) FROM mapeador_revisiones r WHERE r.proceso = 'PR1' AND NOT EXISTS "
    "(SELECT 1 FROM mapeador_procesos p WHERE p.project_id = r.project_id AND p.codigo = 'PR1') "
    "GROUP BY r.project_id ON CONFLICT DO NOTHING")
_MIGRAR_LISTA = (
    "INSERT INTO mapeador_procesos_lista (project_id, version, sig_codigo, sig_area, actualizado_en) "
    "SELECT p.project_id, 1, COUNT(*) + 1, 1, MIN(p.creado_en) FROM mapeador_procesos p WHERE NOT EXISTS "
    "(SELECT 1 FROM mapeador_procesos_lista l WHERE l.project_id = p.project_id) "
    "GROUP BY p.project_id ON CONFLICT DO NOTHING")

_TABLA_OK = True


class ErrorProcesos(Exception):
    """Falla de una operacion sobre los procesos: `razon` es un codigo cerrado, `estado` el HTTP (404/409/422).
    Nunca lleva texto de la persona."""

    def __init__(self, razon: str, estado: int = 422):
        super().__init__(razon)
        self.razon, self.estado = razon, estado


def tabla_disponible() -> bool:
    return _TABLA_OK


def crear_tabla(db) -> None:
    """Idempotente y aditiva: crea las tablas de procesos y migra los mapas existentes a PR1 (sin tocar una revision)."""
    global _TABLA_OK
    alm.crear_base(db)       # la columna `proceso` de revisiones y turnos tiene que existir antes de migrar
    db.executescript(_DDL)
    try:
        db.execute("SELECT id FROM mapeador_procesos LIMIT 0")
        db.execute("SELECT id FROM mapeador_areas LIMIT 0")
        db.execute("SELECT project_id FROM mapeador_procesos_lista LIMIT 0")
        db.execute(_MIGRAR_PROCESOS)
        db.execute(_MIGRAR_LISTA)
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[MAPEADOR] las tablas de procesos no quedaron creadas ({type(e).__name__})")
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass


def _codigo_n(codigo: str) -> int:
    return int(codigo[2:]) if RE_CODIGO.fullmatch(codigo or "") else 0


def _fila(f) -> dict:
    return {"codigo": f["codigo"], "nombre": f["nombre"], "nombre_provisorio": bool(f["nombre_provisorio"]), "orden": int(f["orden"]),
            "area": f["area"], "estado": f["estado"], "origen": f["origen"], "creado_por": f["creado_por"],
            "creado_en": float(f["creado_en"]), "archivado_en": None if f["archivado_en"] is None else float(f["archivado_en"]),
            "virtual": False}


def leer_lista(db, project_id) -> dict:
    """{version, sig_codigo, procesos}. Un proyecto con revisiones de PR1 pero sin fila (lo escribio una instancia anterior a
    la migracion) lista a PR1 como virtual; asegurar_primero lo persiste. Sin mapa ni lista: version 0 y procesos vacios."""
    lista = db.execute("SELECT version, sig_codigo FROM mapeador_procesos_lista WHERE project_id = ?", (project_id,)).fetchone()
    filas = db.execute("SELECT codigo, nombre, nombre_provisorio, orden, area, estado, origen, creado_por, creado_en, archivado_en "
                       "FROM mapeador_procesos WHERE project_id = ?", (project_id,)).fetchall()
    procesos = [_fila(f) for f in filas]
    if not any(p["codigo"] == PRIMERO for p in procesos):
        v = db.execute("SELECT MIN(creado_en) AS desde FROM mapeador_revisiones WHERE project_id = ? AND proceso = ?",
                       (project_id, PRIMERO)).fetchone()
        if v is not None and v["desde"] is not None:
            procesos.append({"codigo": PRIMERO, "nombre": NOMBRE_PROVISORIO, "nombre_provisorio": True, "orden": 0, "area": None,
                             "estado": "activo", "origen": "migrado", "creado_por": "sistema", "creado_en": float(v["desde"]),
                             "archivado_en": None, "virtual": True})
    procesos.sort(key=lambda p: (p["orden"], _codigo_n(p["codigo"])))
    return {"version": int(lista["version"]) if lista else 0, "sig_codigo": int(lista["sig_codigo"]) if lista else 1,
            "procesos": procesos}


def asegurar_primero(db, project_id, usuario, ahora=None) -> str:
    """Idempotente: si el proyecto no tiene la fila de PR1, la crea (y la lista, si tampoco existe). Devuelve «PR1». No toca
    nada si ya existe. Corre dentro de la transaccion del llamador (o en autocommit): cada INSERT es atomico por si solo."""
    from .mapeador_almacen import _ahora
    ahora = _ahora() if ahora is None else float(ahora)
    n = db.execute("INSERT INTO mapeador_procesos (id, project_id, codigo, nombre, nombre_norm, nombre_provisorio, orden, area, "
                   "estado, origen, creado_por, creado_en) SELECT ?, ?, 'PR1', 'Proceso 1', 'proceso 1', 1, 1, NULL, 'activo', "
                   "'migrado', ?, ? WHERE NOT EXISTS (SELECT 1 FROM mapeador_procesos WHERE project_id = ? AND codigo = 'PR1') "
                   "ON CONFLICT DO NOTHING", (f"{project_id}:PR1", project_id, str(usuario), ahora, project_id)).rowcount
    if n:
        db.execute("INSERT INTO mapeador_procesos_lista (project_id, version, sig_codigo, sig_area, actualizado_en) "
                   "VALUES (?, 1, 2, 1, ?) ON CONFLICT DO NOTHING", (project_id, ahora))
    return PRIMERO
