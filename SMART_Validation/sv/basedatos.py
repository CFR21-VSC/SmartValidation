"""Acceso a la base: conexion por hilo y utilidades de SQL sin estado propio.

Mudado tal cual desde server.py (etapa 2, paso S3). `_get_db` y `_release_db` siguen siendo el unico punto de
entrada a `db_adapter` (SQLite en desarrollo, PostgreSQL en produccion); el import de `config` garantiza que el
`.env` ya se cargo antes del `import db_adapter` diferido de `_get_db`.
"""
from sv import config  # noqa: F401  (carga el .env antes de que db_adapter lea DATABASE_URL / DB_PATH)


def _get_db():
    """Return a thread-local database connection.
    SQLite in dev (no DATABASE_URL), PostgreSQL in production (DATABASE_URL set).
    db_adapter is imported here so the .env loader above has already run."""
    import db_adapter  # noqa: PLC0415 — late import intentional (env must be loaded first)
    return db_adapter.get_db()


def _release_db():
    """Return this thread's DB connection to the pool (PostgreSQL) or no-op (SQLite).
    Must be called at the end of every request thread to prevent pool exhaustion."""
    import db_adapter  # noqa: PLC0415
    db_adapter.release_db()


def _db_rollback_quiet(db) -> None:
    try:
        db.execute("ROLLBACK")
    except Exception:
        pass


def _contar(db, sql: str, params: tuple = ()) -> int:
    row = db.execute(sql, params).fetchone()
    return int(row["n"] or 0) if row else 0


def _cond_rev(rev_esperada, prefijo=""):
    """Condicion SQL (y su parametro) para 'la revision guardada sigue siendo la que lei'. Valida en SQLite y
    PostgreSQL: con NULL se usa IS NULL. El nombre de columna es constante, nunca input."""
    if rev_esperada is None:
        return f"{prefijo}snapshot_rev IS NULL", ()
    return f"{prefijo}snapshot_rev = ?", (rev_esperada,)
