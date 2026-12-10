"""Almacén de revisiones de la ficha del sistema (tabla ficha_revisiones), solo-agregar.

Recibe la conexión que devuelve server._get_db() (sqlite3 o el adaptador de Postgres, con filas dict): marcadores "?",
columnas leídas siempre por nombre. No hay UPDATE ni DELETE de revisiones: cada guardado agrega una fila nueva.
Nunca registra ni imprime el contenido de la ficha ni el motivo.
"""
import hashlib
import json
import uuid
from datetime import datetime, timezone

from . import esquema

_DDL = """CREATE TABLE IF NOT EXISTS ficha_revisiones (
    id               TEXT PRIMARY KEY,
    project_id       TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    rev              INTEGER NOT NULL,
    datos_json       TEXT NOT NULL,
    huella           TEXT NOT NULL,
    campos_cambiados TEXT NOT NULL,
    motivo           TEXT,
    autor            TEXT NOT NULL,
    creado_en        REAL NOT NULL,
    UNIQUE(project_id, rev)
);
CREATE INDEX IF NOT EXISTS idx_ficha_rev_proyecto ON ficha_revisiones(project_id, rev)"""

_GUARDAR = (
    "INSERT INTO ficha_revisiones (id, project_id, rev, datos_json, huella, campos_cambiados, motivo, autor, creado_en) "
    "SELECT ?, ?, ?, ?, ?, ?, ?, ?, ? "
    "WHERE (SELECT COALESCE(MAX(rev), 0) FROM ficha_revisiones WHERE project_id = ?) = ?"
)


def crear_tabla(db) -> None:
    db.executescript(_DDL)  # idempotente; el adaptador de Postgres traduce REAL a DOUBLE PRECISION


def _serializar(datos: dict) -> str:
    return json.dumps(datos, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def huella_datos(datos: dict) -> str:
    """sha256 (hex) de la ficha serializada; es la `huella` que guarda cada revisión."""
    return hashlib.sha256(_serializar(datos).encode("utf-8")).hexdigest()


def _es_violacion_unica(exc: Exception) -> bool:
    """Solo la violación de UNIQUE cuenta (otro guardado ganó la carrera). NOT NULL, CHECK o FK nunca.
    Postgres (psycopg2): pgcode 23505, sin importar psycopg2 acá. SQLite: código de error o mensaje UNIQUE."""
    pgcode = getattr(exc, "pgcode", None)
    if pgcode is not None:
        return pgcode == "23505"
    nombre = getattr(exc, "sqlite_errorname", None)
    if nombre is not None:
        return nombre in ("SQLITE_CONSTRAINT_UNIQUE", "SQLITE_CONSTRAINT_PRIMARYKEY")
    return type(exc).__name__ in ("IntegrityError", "UniqueViolation") and "UNIQUE" in str(exc).upper()


def rev_actual(db, project_id: str) -> int:
    fila = db.execute("SELECT COALESCE(MAX(rev), 0) AS rev FROM ficha_revisiones WHERE project_id = ?",
                      (project_id,)).fetchone()
    return int(fila["rev"]) if fila is not None else 0


def leer_actual(db, project_id: str):
    fila = db.execute(
        "SELECT rev, datos_json, huella, motivo, autor, creado_en FROM ficha_revisiones "
        "WHERE project_id = ? ORDER BY rev DESC LIMIT 1", (project_id,)).fetchone()
    if fila is None:
        return None
    return {"rev": int(fila["rev"]), "datos": json.loads(fila["datos_json"]), "motivo": fila["motivo"],
            "autor": fila["autor"], "creado_en": float(fila["creado_en"]), "huella": fila["huella"]}


def listar(db, project_id: str, limite: int = 200) -> list:
    limite = max(1, min(int(limite), 500))
    filas = db.execute(
        "SELECT rev, autor, creado_en, motivo, huella, campos_cambiados FROM ficha_revisiones "
        "WHERE project_id = ? ORDER BY rev DESC LIMIT ?", (project_id, limite)).fetchall()
    return [{"rev": int(f["rev"]), "autor": f["autor"], "creado_en": float(f["creado_en"]), "motivo": f["motivo"],
             "huella": f["huella"], "campos_cambiados": json.loads(f["campos_cambiados"] or "[]")} for f in filas]


def guardar(db, project_id: str, base_rev: int, datos: dict, *, motivo, autor: str, campos_cambiados: list,
            ahora=None):
    """Agrega la revisión base_rev + 1, o devuelve None si la actual ya no es base_rev. No abre ni cierra transacción.
    Debe llamarse SIN transacción abierta (autocommit): en Postgres una violación de unicidad dentro de un BEGIN
    aborta la transacción. Aun así, si la relectura posterior falla, se informa conflicto (None).
    ValueError si la ficha serializada supera MAX_BYTES_FICHA."""
    datos_json = _serializar(datos)
    if len(datos_json.encode("utf-8")) > esquema.MAX_BYTES_FICHA:
        raise ValueError("ficha demasiado grande")
    huella = hashlib.sha256(datos_json.encode("utf-8")).hexdigest()   # == huella_datos(datos)
    nueva = int(base_rev) + 1
    creado = datetime.now(timezone.utc).timestamp() if ahora is None else float(ahora)
    campos = json.dumps(list(campos_cambiados), ensure_ascii=False)
    try:
        cur = db.execute(_GUARDAR, (uuid.uuid4().hex, project_id, nueva, datos_json, huella, campos, motivo, autor,
                                    creado, project_id, int(base_rev)))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        try:
            adelantada = rev_actual(db, project_id) >= nueva
        except Exception:
            adelantada = True   # transacción abortada o relectura caída: la UNIQUE ya dijo que otro ganó
        if not adelantada:
            raise
        return None     # otro guardado con la misma base pasó la condición a la vez
    return nueva if cur.rowcount == 1 else None
