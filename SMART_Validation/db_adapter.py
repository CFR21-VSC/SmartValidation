"""
db_adapter.py — Database abstraction layer.

  LOCAL / DEV:  no DATABASE_URL env var  →  SQLite (same as before)
  PRODUCTION:   DATABASE_URL=postgres://…  →  PostgreSQL via psycopg2

The adapter translates ? placeholders → %s, converts AUTOINCREMENT DDL,
and returns dict-like rows in both modes so server.py needs no changes
beyond the _get_db() and _db_init() functions.
"""
import os
import re
import sqlite3
import threading
import time

DATABASE_URL: str = os.environ.get("DATABASE_URL", "")
USE_PG: bool = DATABASE_URL.startswith(("postgres://", "postgresql://"))

_HERE = os.path.dirname(os.path.abspath(__file__))
_DATA_DIR = os.path.join(_HERE, "..", "data")


def _resolve_sqlite_path(environ) -> str:
    """Ruta de la base SQLite. Precedencia: DB_PATH > DATA_DIR/smart_validation.db > <repo>/data/.
    Valores vacios o solo espacios cuentan como no definidos. Mismo criterio que server.py
    (DATA_DIR), asi quien define solo DATA_DIR usa la base que cree usar."""
    db_path = (environ.get("DB_PATH") or "").strip()
    if db_path:
        return db_path
    data_dir = (environ.get("DATA_DIR") or "").strip()
    if data_dir:
        return os.path.join(data_dir, "smart_validation.db")
    return os.path.join(_DATA_DIR, "smart_validation.db")


SQLITE_PATH: str = _resolve_sqlite_path(os.environ)

# ─── DDL adaptation (SQLite → PostgreSQL) ────────────────────────────────────

_DDL_SUBS = [
    # AUTOINCREMENT primary keys → PostgreSQL sequences
    (r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", "BIGSERIAL PRIMARY KEY"),
    # Floating-point timestamp columns — PostgreSQL REAL is only 4 bytes
    (r"\bREAL\b", "DOUBLE PRECISION"),
]


def _adapt_ddl(sql: str) -> str:
    for pattern, replacement in _DDL_SUBS:
        sql = re.sub(pattern, replacement, sql, flags=re.IGNORECASE)
    return sql


# ─── PostgreSQL adapter ───────────────────────────────────────────────────────

if USE_PG:
    import psycopg2                    # type: ignore
    import psycopg2.extras             # type: ignore
    import psycopg2.pool               # type: ignore

    _pg_pool: "psycopg2.pool.ThreadedConnectionPool | None" = None

    def _ensure_pool() -> None:
        global _pg_pool
        if _pg_pool is None:
            # sslmode='require' explícito: sin esto, psycopg2 cae a 'prefer' por default y
            # se conecta en texto plano en silencio si el server no ofrece TLS. Si el
            # DATABASE_URL ya trae su propio sslmode, este kwarg tiene precedencia (lo
            # sube a 'require', nunca lo baja) -- ver psycopg2.extensions.make_dsn().
            # Topes de red: sin ellos, una base que no contesta (o un corte silencioso del proxy)
            # deja el hilo del pedido colgado sin limite. connect_timeout acota el intento de
            # conexion; los keepalives detectan en ~1 minuto una conexion que murio sin avisar.
            _pg_pool = psycopg2.pool.ThreadedConnectionPool(
                4, 50, DATABASE_URL, sslmode="require",
                connect_timeout=10,
                keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3,
            )

    # ── DML pattern translations (SQLite-only syntax → PostgreSQL) ───────────────
    _OR_IGNORE_RE   = re.compile(r'\bINSERT\s+OR\s+IGNORE\b',   re.IGNORECASE)
    _BEGIN_IMMED_RE = re.compile(r'\bBEGIN\s+IMMEDIATE\b',       re.IGNORECASE)

    def _adapt_dml(sql: str) -> tuple[str, bool]:
        """Return (adapted_sql, had_or_ignore)."""
        had = bool(_OR_IGNORE_RE.search(sql))
        if had:
            sql = _OR_IGNORE_RE.sub("INSERT", sql)
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        sql = _BEGIN_IMMED_RE.sub("BEGIN", sql)
        return sql, had

    class _PGCursor:
        """psycopg2 cursor wrapper: ? → %s, SQLite DML → PostgreSQL, lastrowid."""

        def __init__(self, raw: "psycopg2.extensions.cursor", owner=None) -> None:
            self._cur = raw
            self._owner = owner
            self._es_insert = False
            self._n_al_ejecutar = None
            self._lastrowid_cache = None
            self._lastrowid_listo = False

        @property
        def lastrowid(self) -> "int | None":
            """Ultimo id serial del INSERT de este cursor. Se sondea recien al leerlo, y solo es valido mientras no
            se haya ejecutado otra sentencia en la misma conexion (lastval() es de sesion): si no, None.
            Para tablas con PK de texto (sin secuencia) tambien da None, como antes."""
            if self._lastrowid_listo:
                return self._lastrowid_cache
            self._lastrowid_listo = True
            self._lastrowid_cache = None
            if not self._es_insert:
                return None
            if self._owner is not None and self._owner._n != self._n_al_ejecutar:
                return None
            # lastval() solo existe si el INSERT uso una secuencia (BIGSERIAL); con PK de texto falla y, dentro
            # de una transaccion, abortaria todo: por eso va en un SAVEPOINT. Se usa get_transaction_status()
            # + TRANSACTION_STATUS_INTRANS (conn.status no es fiable entre versiones de psycopg2).
            conn = self._cur.connection
            try:
                in_txn = (conn.get_transaction_status()
                          == psycopg2.extensions.TRANSACTION_STATUS_INTRANS)
                probe = conn.cursor()
                if in_txn:
                    probe.execute("SAVEPOINT _lastval_probe")
                try:
                    probe.execute("SELECT lastval()")
                    row = probe.fetchone()
                    self._lastrowid_cache = row[0] if row else None
                    if in_txn:
                        probe.execute("RELEASE SAVEPOINT _lastval_probe")
                except Exception:
                    self._lastrowid_cache = None
                    if in_txn:
                        try:
                            probe.execute("ROLLBACK TO SAVEPOINT _lastval_probe")
                            probe.execute("RELEASE SAVEPOINT _lastval_probe")
                        except Exception:
                            pass
                probe.close()
            except Exception:
                self._lastrowid_cache = None
            return self._lastrowid_cache

        # ----- execute -------------------------------------------------------
        def execute(self, sql: str, params: tuple = ()) -> "_PGCursor":
            sql, _had_ignore = _adapt_dml(sql)
            sql = sql.replace("?", "%s")
            self._cur.execute(sql, params or ())
            # lastrowid es PEREZOSO: el sondeo (SAVEPOINT + SELECT lastval() + RELEASE) cuesta tres viajes a la
            # base por cada INSERT y nadie lee lastrowid, asi que solo se hace si alguien lo pide (ver la propiedad).
            self._es_insert = (sql.lstrip().upper().startswith("INSERT") and not _had_ignore)
            if self._owner is not None:
                self._owner._n += 1
                self._n_al_ejecutar = self._owner._n
            return self

        def executemany(self, sql: str, seq) -> "_PGCursor":
            sql, _ = _adapt_dml(sql)
            sql = sql.replace("?", "%s")
            self._cur.executemany(sql, list(seq))
            if self._owner is not None:
                self._owner._n += 1
            return self

        # ----- fetch ---------------------------------------------------------
        def fetchone(self):
            return self._cur.fetchone()

        def fetchall(self):
            return self._cur.fetchall()

        @property
        def rowcount(self) -> int:
            return self._cur.rowcount

    class _PGConn:
        """
        psycopg2 connection wrapper that mimics the sqlite3 interface
        used throughout server.py.

        autocommit=True matches SQLite's isolation_level=None.
        Explicit transactions still work via db.execute('BEGIN') / COMMIT / ROLLBACK.
        db.commit() / db.rollback() are also forwarded for code that calls them directly.
        """

        def __init__(self, raw: "psycopg2.extensions.connection") -> None:
            self._raw = raw
            self._raw.autocommit = True
            self._n = 0     # sentencias ejecutadas en esta conexion (para validar el lastrowid perezoso)

        def _cursor(self) -> _PGCursor:
            if self._raw is None:
                raise RuntimeError("conexion devuelta al pool")
            return _PGCursor(
                self._raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor), self
            )

        def execute(self, sql: str, params: tuple = ()) -> _PGCursor:
            c = self._cursor()
            c.execute(sql, params)
            return c

        def executemany(self, sql: str, seq) -> _PGCursor:
            c = self._cursor()
            c.executemany(sql, seq)
            return c

        def executescript(self, script: str) -> None:
            """Execute multi-statement DDL (CREATE TABLE / INDEX …).

            autocommit=True means each statement is already its own transaction,
            so no rollback is needed on failure — just skip and continue.
            """
            if self._raw is None:
                raise RuntimeError("conexion devuelta al pool")
            self._n += 1
            adapted = _adapt_ddl(script)
            statements = [s.strip() for s in adapted.split(";") if s.strip()]
            raw_cur = self._raw.cursor()
            for stmt in statements:
                try:
                    raw_cur.execute(stmt)
                except Exception:
                    pass
            raw_cur.close()

        def commit(self) -> None:
            """Forward Python-level commit (no-op when autocommit=True and no open txn)."""
            try:
                self._raw.commit()
            except Exception:
                pass

        def rollback(self) -> None:
            """Forward Python-level rollback (safe to call outside explicit transactions)."""
            try:
                self._raw.rollback()
            except Exception:
                pass

        def close(self) -> None:
            """Devuelve la conexion al pool y deja inutilizable este envoltorio: quien lo siga teniendo falla en vez de
            usar una conexion que ya es de otro hilo. Cerrar de nuevo no hace nada."""
            raw, self._raw = self._raw, None
            if raw is None:
                return
            assert _pg_pool is not None
            _pg_pool.putconn(raw)

    _pg_local: threading.local = threading.local()

    def get_db() -> _PGConn:
        """Return a per-thread PostgreSQL connection checked out from the pool.

        Retries up to 5 times with short back-off when the pool is momentarily
        exhausted (e.g. burst of concurrent API requests).
        """
        _ensure_pool()
        if not hasattr(_pg_local, "conn") or _pg_local.conn is None:
            assert _pg_pool is not None
            last_err: "Exception | None" = None
            muertas = 0
            attempt = 0
            while attempt < 5:
                try:
                    raw = _pg_pool.getconn()
                except psycopg2.pool.PoolError as exc:
                    last_err = exc
                    attempt += 1
                    time.sleep(0.05 * attempt)  # 50ms, 100ms, 150ms, 200ms, 250ms
                    continue
                # Conexion muerta (reinicio de Postgres, corte del proxy): se descarta y se pide otra, en vez de
                # devolver un error por cada conexion ociosa que guardaba el pool.
                try:
                    cur = raw.cursor()
                    try:
                        cur.execute("SELECT 1")
                        cur.fetchone()
                    finally:
                        cur.close()
                    if not raw.autocommit:
                        raw.rollback()
                except Exception as exc:
                    last_err = exc
                    try:
                        _pg_pool.putconn(raw, close=True)
                    except Exception:
                        pass
                    muertas += 1
                    if muertas > 52:        # mas que el maximo del pool: la base no responde
                        raise
                    continue
                _pg_local.conn = _PGConn(raw)
                break
            else:
                raise last_err  # type: ignore[misc]
        return _pg_local.conn  # type: ignore[return-value]

    def release_db() -> None:
        """Return the current thread's connection to the pool."""
        conn: "_PGConn | None" = getattr(_pg_local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            _pg_local.conn = None


# ─── SQLite adapter (dev / local) ────────────────────────────────────────────

else:
    _sqlite_local: threading.local = threading.local()

    def get_db() -> sqlite3.Connection:  # type: ignore[misc]
        """Return a per-thread SQLite connection (unchanged from original)."""
        if not hasattr(_sqlite_local, "conn"):
            os.makedirs(os.path.dirname(os.path.abspath(SQLITE_PATH)), exist_ok=True)
            conn = sqlite3.connect(
                SQLITE_PATH, check_same_thread=False,
                timeout=30.0, isolation_level=None
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            _sqlite_local.conn = conn
        return _sqlite_local.conn

    def release_db() -> None:  # type: ignore[misc]
        """Cierra la conexión de este hilo.

        Antes esto era un no-op bajo la premisa de 'las conexiones se
        reusan entre requests del mismo hilo' -- cierto para un thread
        POOL, pero server.py usa ThreadingHTTPServer, que crea un hilo
        NUEVO por cada conexión entrante y lo descarta al terminar. Sin
        este cierre, cada request dejaba una conexión SQLite (+ sus
        file handles de journal WAL) sin cerrar nunca -- un leak que
        escala con el tráfico y termina agotando el límite de handles
        del proceso (confirmado: ~56 requests alcanzan para tumbar el
        servidor en Windows bajo stress test)."""
        if hasattr(_sqlite_local, "conn"):
            try:
                _sqlite_local.conn.close()
            except Exception:
                pass
            del _sqlite_local.conn
