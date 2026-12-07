"""
db.py — Capa de acceso a datos de la Suite de Revisión y Firmas.

  LOCAL / DEV:  sin DATABASE_URL  →  SQLite propio (revision_firmas.db)
  PRODUCCION:   DATABASE_URL=postgres://…  →  PostgreSQL via psycopg2

Copia adaptada de db_adapter.py (Suite de Validación) — mismo patrón probado,
pero completamente independiente: no importa ni comparte estado con el otro
servicio. Todas las tablas usan el prefijo `rf_` para aislarlas lógicamente
dentro de la misma instancia de Postgres (mismo costo, cero cruce de datos).
"""
import contextvars
import os
import re
import sqlite3
import sys
import threading
import time

DATABASE_URL: str = os.environ.get("DATABASE_URL", "")
USE_PG: bool = DATABASE_URL.startswith(("postgres://", "postgresql://"))

_HERE = os.path.dirname(os.path.abspath(__file__))
_DATA_DIR = os.path.join(_HERE, "..", "data")
SQLITE_PATH: str = os.environ.get(
    "RF_DB_PATH", os.path.join(_DATA_DIR, "revision_firmas.db")
)

_SCHEMA_PATH = os.path.join(_HERE, "schema.sql")

# ─── DDL adaptation (SQLite → PostgreSQL) ────────────────────────────────────

_DDL_SUBS = [
    (r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", "BIGSERIAL PRIMARY KEY"),
    (r"\bREAL\b", "DOUBLE PRECISION"),
]


def _adapt_ddl(sql: str) -> str:
    for pattern, replacement in _DDL_SUBS:
        sql = re.sub(pattern, replacement, sql, flags=re.IGNORECASE)
    return sql


# ─── Alcance por pedido HTTP ─────────────────────────────────────────────────
# Contenedor mutable por pedido. Starlette copia el contexto (contextvars) al hilo del threadpool donde
# corre cada ruta `def`, y como el contenedor es el MISMO objeto, lo que el hilo de trabajo guarda ahí lo
# ve el middleware (que corre en el bucle de eventos) al terminar. Un threading.local no sirve: el
# middleware miraba el del hilo equivocado y la conexión nunca volvía al pool.
_request_scope: "contextvars.ContextVar[dict | None]" = contextvars.ContextVar("rf_db_request_scope", default=None)


def begin_request_scope():
    """Abre el alcance de un pedido. Devuelve el token para end_request_scope()."""
    return _request_scope.set({"conn": None})


def end_request_scope(token) -> None:
    """Cierra el alcance: devuelve al pool (con rollback) la conexión que el pedido haya tomado."""
    scope = _request_scope.get()
    _request_scope.reset(token)
    if scope is not None:
        # Cerrado: si algo (un hilo que sobrevivió al pedido) llama a get_db() con este contenedor, falla
        # fuerte en vez de tomar una conexión que nadie volvería a devolver al pool. Las rutas `def` corren
        # en hilos del threadpool con cancelación protegida (anyio, cancellable=False): aunque el cliente
        # corte, el hilo termina la ruta ANTES de que este finally se ejecute, así que no se abandonan.
        scope["closed"] = True
        _release_scope(scope)


class RequestDBScope:
    """Middleware ASGI puro (no BaseHTTPMiddleware): fija el alcance antes de que corra cualquier ruta y
    libera la conexión cuando el pedido terminó del todo, incluida la respuesta en streaming. Tiene que
    ser el middleware más externo (se agrega el último en main.py)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = begin_request_scope()
        try:
            await self.app(scope, receive, send)
        finally:
            end_request_scope(token)


# ─── PostgreSQL adapter ───────────────────────────────────────────────────────

if USE_PG:
    import psycopg2                    # type: ignore
    import psycopg2.extras             # type: ignore
    import psycopg2.pool               # type: ignore

    _pg_pool: "psycopg2.pool.ThreadedConnectionPool | None" = None
    _pool_lock = threading.Lock()

    def _ensure_pool() -> None:
        global _pg_pool
        if _pg_pool is not None:
            return
        with _pool_lock:
            if _pg_pool is not None:
                return
            # sslmode='require' explícito: sin esto, psycopg2 cae a 'prefer' por default y
            # se conecta en texto plano en silencio si el server no ofrece TLS. Si el
            # DATABASE_URL ya trae su propio sslmode, este kwarg tiene precedencia (lo
            # sube a 'require', nunca lo baja) -- ver psycopg2.extensions.make_dsn().
            _pg_pool = psycopg2.pool.ThreadedConnectionPool(
                2, POOL_MAX, DATABASE_URL, sslmode="require",
                options=f"-c lock_timeout={LOCK_TIMEOUT_MS}",
                # Un corte silencioso de red (sin RST) no debe dejar colgado el SELECT 1 ni una sentencia:
                # conexión inicial con tope y keepalives TCP para detectar el par caído.
                connect_timeout=10, keepalives=1, keepalives_idle=30, keepalives_interval=10,
                keepalives_count=3, tcp_user_timeout=30000,
            )

    POOL_MAX = 20
    # Tope de espera por un bloqueo de fila (FOR UPDATE de las firmas, borrados, reaperturas). Pasado ese
    # tiempo Postgres corta la sentencia con 55P03 y la ruta responde 409 "reintentá" en vez de retener
    # una conexión del pool sin límite.
    def _env_ms(nombre: str, defecto: int) -> int:
        """Entero positivo desde el entorno; un valor mal escrito NO tumba el arranque: se usa el defecto y se avisa."""
        crudo = os.environ.get(nombre, "")
        if not crudo.strip():
            return defecto
        try:
            valor = int(crudo.strip())
            if valor <= 0:
                raise ValueError
            return valor
        except ValueError:
            sys.stderr.write(f"[db] {nombre}={crudo!r} no es un entero positivo; se usa {defecto}\n")
            return defecto

    LOCK_TIMEOUT_MS = _env_ms("RF_PG_LOCK_TIMEOUT_MS", 5000)
    INIT_LOCK_TIMEOUT_MS = 30000  # migraciones de arranque: pueden esperar más que un pedido
    INTEGRITY_ERRORS: tuple = (psycopg2.IntegrityError,)
    # En Postgres la fila se bloquea de verdad; en SQLite BEGIN IMMEDIATE ya serializa a los escritores.
    FOR_UPDATE = " FOR UPDATE"
    FOR_SHARE = " FOR SHARE"  # varios altas hijas a la vez, pero ningún borrado del padre en el medio

    _OR_IGNORE_RE   = re.compile(r'\bINSERT\s+OR\s+IGNORE\b', re.IGNORECASE)
    _BEGIN_IMMED_RE = re.compile(r'\bBEGIN\s+IMMEDIATE\b', re.IGNORECASE)

    def _adapt_dml(sql: str) -> tuple[str, bool]:
        had = bool(_OR_IGNORE_RE.search(sql))
        if had:
            sql = _OR_IGNORE_RE.sub("INSERT", sql)
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        sql = _BEGIN_IMMED_RE.sub("BEGIN", sql)
        return sql, had

    class _PGCursor:
        def __init__(self, raw: "psycopg2.extensions.cursor") -> None:
            self._cur = raw
            self.lastrowid: int | None = None

        def execute(self, sql: str, params: tuple = ()) -> "_PGCursor":
            sql, had_ignore = _adapt_dml(sql)
            sql = sql.replace("?", "%s")
            self._cur.execute(sql, params or ())
            if sql.lstrip().upper().startswith("INSERT") and not had_ignore:
                conn = self._cur.connection
                try:
                    in_txn = (
                        conn.get_transaction_status()
                        == psycopg2.extensions.TRANSACTION_STATUS_INTRANS
                    )
                    probe = conn.cursor()
                    if in_txn:
                        probe.execute("SAVEPOINT _lastval_probe")
                    try:
                        probe.execute("SELECT lastval()")
                        row = probe.fetchone()
                        self.lastrowid = row[0] if row else None
                        if in_txn:
                            probe.execute("RELEASE SAVEPOINT _lastval_probe")
                    except Exception:
                        self.lastrowid = None
                        if in_txn:
                            try:
                                probe.execute("ROLLBACK TO SAVEPOINT _lastval_probe")
                                probe.execute("RELEASE SAVEPOINT _lastval_probe")
                            except Exception:
                                pass
                    probe.close()
                except Exception:
                    self.lastrowid = None
            return self

        def executemany(self, sql: str, seq) -> "_PGCursor":
            sql, _ = _adapt_dml(sql)
            sql = sql.replace("?", "%s")
            self._cur.executemany(sql, list(seq))
            return self

        def fetchone(self):
            return self._cur.fetchone()

        def fetchall(self):
            return self._cur.fetchall()

        def __iter__(self):
            # sqlite3.Cursor es iterable directamente (for r in db.execute(...)) — sin esto,
            # ese mismo patrón sobre _PGCursor rompe con "TypeError: '_PGCursor' object is
            # not iterable" en modo Postgres (encontrado en list_projects, 2026-08-31).
            return iter(self._cur)

        @property
        def rowcount(self) -> int:
            return self._cur.rowcount

    class _PGConn:
        def __init__(self, raw: "psycopg2.extensions.connection") -> None:
            self._raw = raw
            self._raw.autocommit = True

        def _cursor(self) -> _PGCursor:
            return _PGCursor(
                self._raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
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
            # Los comentarios `--` se quitan antes de partir por ";": un ";" dentro de un comentario
            # generaba "sentencias" falsas (y las que eran solo comentario, consultas vacías).
            adapted = re.sub(r"--[^\n]*", "", _adapt_ddl(script))
            statements = [s.strip() for s in adapted.split(";") if s.strip()]
            raw_cur = self._raw.cursor()
            for stmt in statements:
                try:
                    raw_cur.execute(stmt)
                except Exception as exc:
                    sys.stderr.write(f"[db] DDL warning: {exc}\n")
            raw_cur.close()

        def commit(self) -> None:
            try:
                self._raw.commit()
            except Exception:
                pass

        def rollback(self) -> None:
            try:
                self._raw.rollback()
            except Exception:
                pass

        def close(self) -> None:
            """Devuelve la conexión al pool. Antes hace ROLLBACK de cualquier transacción abierta o
            abortada: la conexión corre en autocommit, donde raw.rollback() es un no-op y putconn()
            (que solo llama a raw.rollback()) dejaría la transacción viva para el próximo pedido."""
            assert _pg_pool is not None
            raw = self._raw
            roto = bool(raw.closed)
            if not roto:
                try:
                    estado = raw.info.transaction_status
                    if estado == psycopg2.extensions.TRANSACTION_STATUS_UNKNOWN:
                        roto = True
                    elif estado != psycopg2.extensions.TRANSACTION_STATUS_IDLE:
                        cur = raw.cursor()
                        cur.execute("ROLLBACK")
                        cur.close()
                except Exception:
                    roto = True
            try:
                _pg_pool.putconn(raw, close=roto)
            except Exception:
                pass

    def _conexion_viva(conn: "_PGConn") -> bool:
        """Verificación barata (un SELECT 1) al sacar una conexión del pool: una que el servidor cerró
        (reinicio, pg_terminate_backend, corte de red) no lo avisa hasta que se la usa."""
        try:
            if conn._raw.closed:
                return False
            cur = conn._raw.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
            cur.close()
            return True
        except Exception:
            return False

    def _checkout() -> _PGConn:
        """Toma una conexión VIVA del pool. Las muertas se descartan (close=True) y se pide otra; si el
        pool está agotado se reintenta unos instantes antes de fallar."""
        assert _pg_pool is not None
        last_err: "Exception | None" = None
        limite_espera = time.monotonic() + 5.0  # con el pool lleno el pedido espera a que otro termine
        descartadas = 0
        while True:
            try:
                raw = _pg_pool.getconn()
            except psycopg2.pool.PoolError as exc:
                last_err = exc
                if time.monotonic() >= limite_espera:
                    raise last_err
                time.sleep(0.02)
                continue
            try:
                conn = _PGConn(raw)  # poner autocommit en una conexión ya cerrada falla
                if _conexion_viva(conn):
                    return conn
            except Exception:
                pass
            try:
                _pg_pool.putconn(raw, close=True)
            except Exception:
                pass
            descartadas += 1
            if descartadas > POOL_MAX + 2:  # todas las del pool + una nueva: el servidor no está
                raise psycopg2.OperationalError("no se pudo obtener una conexión viva a la base")

    _pg_local: threading.local = threading.local()

    def get_db() -> _PGConn:
        """Dentro de un pedido HTTP (ver RequestDBScope) la conexión es del PEDIDO, no del hilo: FastAPI
        corre las rutas `def` en hilos del threadpool, y el contenedor mutable del pedido (copiado con el
        contexto a ese hilo) es donde se deja, para que el middleware la devuelva al terminar el pedido
        sin importar qué hilo la usó. Fuera de un pedido (arranque, migraciones, hilos propios) se sigue
        usando una conexión por hilo, que quien la usa libera con release_db()."""
        _ensure_pool()
        scope = _request_scope.get()
        if scope is not None:
            if scope.get("closed"):
                raise RuntimeError("get_db() llamado después de terminado el pedido HTTP (alcance cerrado)")
            conn = scope.get("conn")
            if conn is None:
                conn = scope["conn"] = _checkout()
            return conn
        conn = getattr(_pg_local, "conn", None)
        if conn is None:
            conn = _pg_local.conn = _checkout()
        return conn

    def release_db() -> None:
        """Devuelve al pool la conexión del contexto actual (la del pedido, si hay uno; si no, la del hilo)."""
        scope = _request_scope.get()
        if scope is not None:
            _release_scope(scope)
            return
        conn: "_PGConn | None" = getattr(_pg_local, "conn", None)
        if conn is not None:
            _pg_local.conn = None
            conn.close()

    def _release_scope(scope: dict) -> None:
        conn = scope.get("conn")
        scope["conn"] = None
        if conn is not None:
            conn.close()

# ─── SQLite adapter (dev / local) ────────────────────────────────────────────

else:
    INTEGRITY_ERRORS: tuple = (sqlite3.IntegrityError,)
    FOR_SHARE = ""
    FOR_UPDATE = ""  # SQLite no lo soporta ni lo necesita: BEGIN IMMEDIATE ya toma el lock de escritura

    _sqlite_local: threading.local = threading.local()

    def get_db() -> sqlite3.Connection:  # type: ignore[misc]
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
        pass

    def _release_scope(scope: dict) -> None:
        pass


def init_db() -> None:
    """Crea las tablas rf_* si no existen. Idempotente."""
    with open(_SCHEMA_PATH, encoding="utf-8") as f:
        schema = f.read()
    db = get_db()
    if USE_PG:
        db.execute(f"SET lock_timeout = {INIT_LOCK_TIMEOUT_MS}")
    try:
        _init_db_body(db, schema)
    finally:
        if USE_PG:
            db.execute("RESET lock_timeout")  # vuelve al valor de las opciones de conexión (el de los pedidos)


def _init_db_body(db, schema: str) -> None:
    db.executescript(schema)
    db.commit()
    _migrate_legacy_corrections(db)
    _migrate_add_comment_parent_id(db)
    _migrate_add_project_display_name(db)
    _migrate_add_project_branding(db)
    _migrate_add_signing_integrity(db)
    _migrate_signing_integrity_gaps(db)
    _migrate_add_document_display_order(db)
    _migrate_add_project_privacy(db)
    _migrate_add_project_identity(db)
    _migrate_add_project_involucrados(db)
    _migrate_add_project_marca_blanca(db)
    _migrate_add_project_owner2(db)
    _migrate_signature_consent_history(db)
    _migrate_add_consent_fk(db)
    _migrate_add_review_closed(db)
    _migrate_add_signature_display_name(db)
    _migrate_normalize_usernames_lowercase(db)
    _migrate_hash_invite_tokens(db)
    _migrate_projects_to_private(db)


_FLAG_PROYECTOS_PRIVADOS = "proyectos_privados_v1"

# Trabajo de una persona sobre un documento (solo revisores y firmantes): (pid, dt, uid|NULL, uname|NULL). Una consulta
# por fuente (sin UNION: portable y fácil de leer). Los nombres de usuario se guardan como
# texto en varias tablas; user_id solo donde existe la columna.
_PARTICIPACION_SQL = (
    # comentó (raíz o respuesta)
    "SELECT d.project_id AS pid, d.doc_type AS dt, c.user_id AS uid, c.username AS uname "
    "FROM rf_section_comments c JOIN rf_documents d ON d.id = c.document_id",
    # corrigió (tabla vieja de correcciones por sección)
    "SELECT d.project_id AS pid, d.doc_type AS dt, NULL AS uid, c.updated_by AS uname "
    "FROM rf_section_corrections c JOIN rf_documents d ON d.id = c.document_id",
    # firmó una revisión
    "SELECT d.project_id AS pid, d.doc_type AS dt, s.user_id AS uid, s.username AS uname "
    "FROM rf_review_signatures s JOIN rf_documents d ON d.id = s.document_id",
    # designado en una ronda de aprobación (haya firmado o no)
    "SELECT d.project_id AS pid, d.doc_type AS dt, s.user_id AS uid, s.username AS uname "
    "FROM rf_approval_signers s JOIN rf_approval_rounds r ON r.id = s.round_id "
    "JOIN rf_documents d ON d.id = r.document_id",
)


def _migrate_projects_to_private(db) -> None:
    """Los proyectos que YA existían pasan a PRIVADOS (is_private=1) conservando el acceso de
    quienes ya participaban (decisión del dueño, roles y proyectos privados, 2026-12-02).

    Antes un proyecto público lo veía cualquier DRP; ahora un proyecto privado sin dueño lo ve
    solo quien tiene una asignación (grant) en él. Para que nadie pierda de golpe lo que ya
    hacía, a cada persona que trabajó un documento (ya tenía asignación, firmó una revisión o
    una aprobación, está designada en una ronda, comentó o corrigió: los revisores) se le deja
    una asignación a ESE documento, con el mecanismo que ya existe (rf_document_access_grants,
    granted_by='migracion-privacidad'). Quien solo creó o cargó el proyecto, sin hacer nada de
    eso, NO recibe asignaciones por crearlo: si el proyecto tiene dueño registrado lo sigue
    siendo; si no, queda para que el superadministrador asigne. El superadministrador no
    recibe asignaciones. Los proyectos que ya eran privados no se tocan. Un proyecto con
    documentos pero sin fila en rf_projects (anterior a la fase 5) también se vuelve privado.

    Corre UNA vez: la fila de rf_schema_flags actúa de marca (y de árbitro si dos procesos
    arrancan a la vez: el INSERT de la marca es lo primero dentro de la transacción) y no
    reotorga accesos que después se quiten. Todo en una sola transacción: si algo falla se
    deshace entera (sin marca) y el arranque falla en voz alta -- fallar cerrado antes que dejar
    proyectos a medio migrar. Portable: SQLite y PostgreSQL (BEGIN IMMEDIATE se traduce a
    BEGIN, INSERT OR IGNORE a ON CONFLICT DO NOTHING)."""
    if db.execute("SELECT 1 FROM rf_schema_flags WHERE flag=?", (_FLAG_PROYECTOS_PRIVADOS,)).fetchone():
        return
    now = time.time()
    db.execute("BEGIN IMMEDIATE")
    try:
        marca = db.execute(
            "INSERT OR IGNORE INTO rf_schema_flags (flag, set_at) VALUES (?,?)",
            (_FLAG_PROYECTOS_PRIVADOS, now),
        )
        if marca.rowcount == 0:  # otro proceso la hizo entre medio
            db.execute("ROLLBACK")
            return

        pendientes = {
            r["id"]: r["created_by"]
            for r in db.execute(
                "SELECT id, created_by FROM rf_projects WHERE COALESCE(is_private,0)=0"
            ).fetchall()
        }
        sin_fila = [
            r["project_id"] for r in db.execute(
                "SELECT DISTINCT d.project_id FROM rf_documents d "
                "WHERE NOT EXISTS (SELECT 1 FROM rf_projects p WHERE p.id = d.project_id)"
            ).fetchall()
        ]
        for pid in sin_fila:
            pendientes[pid] = "sistema"

        # Personas que pueden recibir asignaciones: todas menos el superadministrador.
        por_id, por_nombre = set(), {}
        for u in db.execute("SELECT id, username FROM rf_users WHERE COALESCE(is_superadmin,0)=0").fetchall():
            por_id.add(u["id"])
            por_nombre[(u["username"] or "").strip().lower()] = u["id"]

        def resolver(uid, uname):
            if uid and uid in por_id:
                return uid
            return por_nombre.get((uname or "").strip().lower()) if uname else None

        # (project_id, doc_type, user_id) a asignar
        a_asignar = set()
        for sql in _PARTICIPACION_SQL:
            for r in db.execute(sql).fetchall():
                if r["pid"] in pendientes:
                    quien = resolver(r["uid"], r["uname"])
                    if quien:
                        a_asignar.add((r["pid"], r["dt"], quien))

        nuevas = {}
        for pid, dt, quien in sorted(a_asignar):
            cur = db.execute(
                "INSERT OR IGNORE INTO rf_document_access_grants "
                "(user_id, project_id, doc_type, granted_by, granted_at) VALUES (?,?,?,?,?)",
                (quien, pid, dt, "migracion-privacidad", now),
            )
            if cur.rowcount:
                nuevas[pid] = nuevas.get(pid, 0) + 1

        for pid in sorted(pendientes):
            if pid in sin_fila:
                db.execute(
                    "INSERT INTO rf_projects (id, status, created_by, created_at, updated_at, is_private, owner_user_id) "
                    "VALUES (?,'active','sistema',?,?,1,NULL)",
                    (pid, now, now),
                )
            else:
                db.execute("UPDATE rf_projects SET is_private=1, updated_at=? WHERE id=?", (now, pid))
            db.execute(
                "INSERT INTO rf_system_audit_log "
                "(user_id, username, event_type, project_id, doc_type, description, created_at) "
                "VALUES (NULL,?,?,?,NULL,?,?)",
                ("sistema", "project_made_private", pid,
                 f"El proyecto pasó a privado; se conservó el acceso de quienes ya participaban "
                 f"({nuevas.get(pid, 0)} asignación(es) nueva(s))", now),
            )
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def _migrate_hash_invite_tokens(db) -> None:
    """rf_invites.token pasa a guardar el SHA-256 del token en vez del token en claro
    (2026-10-03). Convierte las filas viejas una sola vez: un token en claro
    (secrets.token_urlsafe(32)) mide 43 caracteres y un hash SHA-256 en hex mide 64, así
    que el largo alcanza para distinguirlos y la migración es idempotente. Los links ya
    enviados por mail siguen funcionando -- se buscan por el hash de lo que trae el link."""
    import hashlib
    rows = db.execute("SELECT token FROM rf_invites WHERE LENGTH(token) != 64").fetchall()
    for r in rows:
        db.execute(
            "UPDATE rf_invites SET token=? WHERE token=?",
            (hashlib.sha256(r["token"].encode()).hexdigest(), r["token"]),
        )
    if rows:
        db.commit()


def _migrate_normalize_usernames_lowercase(db) -> None:
    """2026-09-23, pedido del usuario: "el sistema debe unir todo sea mayúsculas
    minúsculas, el nombre de usuario no debe ser duplicable". De acá en más create_user/
    login/bootstrap_superadmin siempre normalizan a minúscula al escribir o comparar, pero
    eso no arregla cuentas que ya existían con mayúsculas antes de este cambio -- esta
    migración las pasa a minúscula, una por una (no en un UPDATE masivo) porque si dos
    cuentas viejas ya chocaban por mayúsculas/minúsculas (ej. "Jperez" y "jperez" como
    cuentas distintas -- justo el bug que se está arreglando), normalizar la segunda viola
    el UNIQUE de la primera. Se salta esa fila puntual con un aviso en vez de romper el
    arranque entero; ese caso hay que resolverlo a mano (renombrar una de las dos)."""
    rows = db.execute("SELECT id, username FROM rf_users").fetchall()
    for r in rows:
        normalizado = (r["username"] or "").strip().lower()
        if normalizado == r["username"]:
            continue
        try:
            db.execute("UPDATE rf_users SET username=? WHERE id=?", (normalizado, r["id"]))
            db.commit()
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            sys.stderr.write(
                f"[migrate] no se pudo normalizar username '{r['username']}' (id={r['id']}) "
                f"a minúscula -- probablemente ya existe otra cuenta '{normalizado}'. "
                f"Resolver a mano (renombrar una de las dos). Error: {e}\n"
            )


def _migrate_add_signature_display_name(db) -> None:
    """Agrega signature_display_name (rf_users) y signature_name_at_signing
    (rf_review_signatures, rf_approval_signers) -- 2026-09-23, "firma cursiva"
    configurable por cada usuario. Mismo helper probado que review_closed (H-6 enseñó a no
    repetir el gap de Postgres a mano)."""
    _add_columns_if_missing(db, "rf_users", {"signature_display_name": "TEXT"})
    _add_columns_if_missing(db, "rf_review_signatures", {"signature_name_at_signing": "TEXT"})
    _add_columns_if_missing(db, "rf_approval_signers", {"signature_name_at_signing": "TEXT"})


def _migrate_add_review_closed(db) -> None:
    """Agrega review_closed_at/review_closed_by a rf_documents (cierre explícito de
    revisión, 2026-09-21) -- mismo motivo que las demás migraciones de columna: CREATE
    TABLE IF NOT EXISTS no altera una tabla que ya existe. Usa el helper genérico
    _add_columns_if_missing (ya probado en ambos motores) en vez de repetir el chequeo a
    mano -- justo el tipo de gap que causó el bug de H-6 (consent_id nunca se agregaba en
    Postgres porque la rama USE_PG de esa migración solo retornaba)."""
    _add_columns_if_missing(db, "rf_documents", {
        "review_closed_at": "REAL",
        "review_closed_by": "TEXT",
    })


def _migrate_add_comment_parent_id(db) -> None:
    """Agrega parent_id a rf_section_comments (hilos de respuesta, 2026-09-01) si el schema
    es de antes de este cambio -- CREATE TABLE IF NOT EXISTS no altera tablas que ya existen,
    así que las DB creadas antes de hoy necesitan este ALTER explícito, una sola vez."""
    if USE_PG:
        exists = db.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name='rf_section_comments' AND column_name='parent_id'"
        ).fetchone()
    else:
        cols = db.execute("PRAGMA table_info(rf_section_comments)").fetchall()
        exists = any(c["name"] == "parent_id" for c in cols)
    if not exists:
        db.execute(
            "ALTER TABLE rf_section_comments ADD COLUMN parent_id INTEGER "
            "REFERENCES rf_section_comments(id) ON DELETE CASCADE"
        )
        db.commit()


def _migrate_add_project_display_name(db) -> None:
    """Agrega display_name a rf_projects (nombre legible, 2026-09-01) si el schema es de
    antes de este cambio -- mismo motivo que _migrate_add_comment_parent_id."""
    if USE_PG:
        exists = db.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name='rf_projects' AND column_name='display_name'"
        ).fetchone()
    else:
        cols = db.execute("PRAGMA table_info(rf_projects)").fetchall()
        exists = any(c["name"] == "display_name" for c in cols)
    if not exists:
        db.execute("ALTER TABLE rf_projects ADD COLUMN display_name TEXT")
        db.commit()


def _migrate_add_project_branding(db) -> None:
    """Agrega partner_name/partner_logo a rf_projects (empresa partner/cliente opcional que
    viaja desde la Suite Documental junto con el push de un documento, 2026-09-19) -- mismo
    motivo que las migraciones anteriores."""
    if USE_PG:
        exists = db.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name='rf_projects' AND column_name='partner_name'"
        ).fetchone()
    else:
        cols = db.execute("PRAGMA table_info(rf_projects)").fetchall()
        exists = any(c["name"] == "partner_name" for c in cols)
    if not exists:
        db.execute("ALTER TABLE rf_projects ADD COLUMN partner_name TEXT")
        db.execute("ALTER TABLE rf_projects ADD COLUMN partner_logo TEXT")
        db.commit()


def _add_columns_if_missing(db, table: str, columns: dict) -> None:
    """`columns` es {nombre: definicion_sql_tipo}. Idempotente -- agrega solo las que falten,
    una ALTER TABLE por columna (SQLite no permite agregar varias en un solo ALTER)."""
    if USE_PG:
        existentes = {
            r["column_name"] for r in db.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name=?", (table,)
            ).fetchall()
        }
    else:
        existentes = {c["name"] for c in db.execute(f"PRAGMA table_info({table})").fetchall()}
    tocado = False
    for nombre, tipo in columns.items():
        if nombre not in existentes:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {nombre} {tipo}")
            tocado = True
    if tocado:
        db.commit()


def _migrate_add_signing_integrity(db) -> None:
    """Ronda 18 (2026-09-19): edit_locked (bloqueo desde la PRIMERA firma, no solo el sellado
    final), artefacto PDF real guardado al sellar (antes solo se guardaba el hash), branding/
    nombre del firmante fijados al momento de firmar (antes se releían siempre en vivo). Ver
    docs-privados/ronda-18-revision-firma-artefacto-inmutable.md para el diseño completo."""
    _add_columns_if_missing(db, "rf_documents", {
        "edit_locked": "INTEGER DEFAULT 0",
        "original_stored": "INTEGER DEFAULT 0",
        "pdf_data": "TEXT",
        "branding_name_at_signing": "TEXT",
        "branding_logo_at_signing": "TEXT",
    })
    for tabla in ("rf_review_signatures", "rf_approval_signers"):
        _add_columns_if_missing(db, tabla, {
            "content_fingerprint": "TEXT",
            "display_name_at_signing": "TEXT",
            "invalidated_at": "REAL",
            "invalidated_reason": "TEXT",
        })


def _migrate_signing_integrity_gaps(db) -> None:
    """Ronda 18, segunda vuelta (revisión de Codex sobre el commit 89909cf, 2026-09-19):

    1. branding_captured_at_signing distingue "se selló sin marca, a propósito" de "se selló
       antes de que este campo existiera" -- antes ambos casos se veían igual (logo NULL) y
       caían al branding actual del proyecto en los dos, incluyendo el que en realidad ya
       tenía un snapshot fijado (sin marca) que no debería pisarse.
    2. UNIQUE(document_id, user_id) en rf_review_signatures (TODA fila, no solo las activas)
       impedía volver a firmar después de una reapertura -- la fila invalidada seguía
       ocupando esa clave. Reemplazado por un índice único parcial, solo sobre firmas
       activas. SQLite no permite alterar un UNIQUE inline sin reconstruir la tabla."""
    _add_columns_if_missing(db, "rf_documents", {"branding_captured_at_signing": "INTEGER DEFAULT 0"})
    # Backfill: todo lo que ya tiene original_stored=1 se selló con la lógica de branding-al-
    # sellar ya activa (aunque haya sido con marca vacía) -- se marca como capturado.
    db.execute("UPDATE rf_documents SET branding_captured_at_signing=1 WHERE original_stored=1 AND branding_captured_at_signing=0")
    db.commit()

    if USE_PG:
        db.execute("ALTER TABLE rf_review_signatures DROP CONSTRAINT IF EXISTS rf_review_signatures_document_id_user_id_key")
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_rf_review_sig_active_unique "
            "ON rf_review_signatures(document_id, user_id) WHERE invalidated_at IS NULL"
        )
        db.commit()
        return

    row = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='rf_review_signatures'"
    ).fetchone()
    if not row or "UNIQUE(document_id, user_id)" not in (row["sql"] or ""):
        # Ya reconstruida en una corrida anterior, o tabla nueva (ya nace sin el constraint).
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_rf_review_sig_active_unique "
            "ON rf_review_signatures(document_id, user_id) WHERE invalidated_at IS NULL"
        )
        db.commit()
        return

    # Reconstrucción in-place: renombrar, crear la tabla nueva (sin el UNIQUE inline), copiar
    # filas, borrar la vieja. Todo en una transacción -- o se completa entero, o no se toca
    # nada (confirmado con el usuario: no hay firmas reales en la base local hoy, pero el
    # camino de migración tiene que ser seguro para cuando sí las haya).
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("ALTER TABLE rf_review_signatures RENAME TO rf_review_signatures_old_ronda18")
        db.execute("""
            CREATE TABLE rf_review_signatures (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id   TEXT NOT NULL REFERENCES rf_documents(id) ON DELETE CASCADE,
                user_id       TEXT NOT NULL,
                username      TEXT,
                role_label    TEXT,
                signed_at     REAL,
                content_fingerprint      TEXT,
                display_name_at_signing  TEXT,
                invalidated_at    REAL,
                invalidated_reason TEXT
            )
        """)
        db.execute("""
            INSERT INTO rf_review_signatures
                (id, document_id, user_id, username, role_label, signed_at,
                 content_fingerprint, display_name_at_signing, invalidated_at, invalidated_reason)
            SELECT id, document_id, user_id, username, role_label, signed_at,
                   content_fingerprint, display_name_at_signing, invalidated_at, invalidated_reason
            FROM rf_review_signatures_old_ronda18
        """)
        db.execute("DROP TABLE rf_review_signatures_old_ronda18")
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_rf_review_sig_active_unique "
            "ON rf_review_signatures(document_id, user_id) WHERE invalidated_at IS NULL"
        )
        db.execute("CREATE INDEX IF NOT EXISTS idx_rf_review_sig_doc ON rf_review_signatures(document_id)")
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def _migrate_add_document_display_order(db) -> None:
    """Orden de documentos elegido a mano por DRP dentro de un proyecto (pedido del usuario,
    2026-09-19: "el orden lo doy yo", no un orden fijo por tipo de documento). NULL en bases
    ya existentes = todavía nadie reordenó nada, cae al orden de cascada GxP por defecto
    (doc_order.py) -- no hace falta backfill."""
    _add_columns_if_missing(db, "rf_documents", {"display_order": "INTEGER"})


def _migrate_add_project_privacy(db) -> None:
    """Proyectos privados (pedido del usuario, 2026-09-19) -- ver comentario en schema.sql.
    0/NULL en bases existentes = todo lo que ya había sigue siendo "público" (visible para
    cualquier DRP, comportamiento sin cambios)."""
    _add_columns_if_missing(db, "rf_projects", {"is_private": "INTEGER DEFAULT 0", "owner_user_id": "TEXT"})


def _migrate_add_project_identity(db) -> None:
    """Datos de identidad del proyecto que manda el gestor por el puente (código legible del
    proyecto y nombre del sistema), para la carátula del Libro de Firmas. NULL = el gestor
    todavía no los mandó (se completan con el próximo envío de un documento)."""
    _add_columns_if_missing(db, "rf_projects", {"project_code": "TEXT", "system_name": "TEXT"})


def _migrate_add_project_involucrados(db) -> None:
    """Involucrados del proyecto (personas que participaron sin firmar) que manda el gestor por el puente, como lista
    JSON [{nombre, rol}]. NULL = el gestor nunca la mando. Idempotente."""
    _add_columns_if_missing(db, "rf_projects", {"involucrados": "TEXT"})


def _migrate_add_project_marca_blanca(db) -> None:
    """Marca blanca del proyecto que manda el gestor por el puente: marca_blanca (1 = ningun logo en los PDF) y
    marca_blanca_nombre (el unico texto de marca que se imprime). NULL = el gestor nunca la mando. Idempotente."""
    _add_columns_if_missing(db, "rf_projects", {"marca_blanca": "INTEGER", "marca_blanca_nombre": "TEXT"})


def _migrate_add_project_owner2(db) -> None:
    """Segundo dueno de un proyecto privado (mismos permisos que el titular, owner_user_id).
    NULL en bases existentes = un solo dueno o ninguno, comportamiento sin cambios."""
    _add_columns_if_missing(db, "rf_projects", {"owner2_user_id": "TEXT"})


def _migrate_signature_consent_history(db) -> None:
    """Ronda 19, revisión de Codex (2026-09-20): rf_signature_consent nació con user_id como
    PRIMARY KEY -- aceptar una declaración de versión nueva pisaba (ON CONFLICT DO UPDATE) la
    fila de la aceptación anterior, perdiendo evidencia de qué texto exacto se había aceptado
    antes. Reconstruye a PK autoincremental + UNIQUE(user_id, statement_version), insert-only
    -- ver schema.sql para el diseño final. `consent_id` en las dos tablas de firma (para
    vincular cada firma a la aceptación que la habilitó) se agrega aparte, en
    _migrate_add_consent_fk más abajo -- tiene que correr DESPUÉS de esta función, porque
    depende de que rf_signature_consent ya tenga la columna `id` final."""
    if USE_PG:
        has_id = db.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name='rf_signature_consent' AND column_name='id'"
        ).fetchone()
        if has_id:
            return  # ya reconstruida en una corrida anterior, o tabla nueva
        # Ronda 19, segunda devolución de Codex (2026-09-21): las 3 sentencias corrían sueltas
        # en autocommit -- un fallo entre el ADD COLUMN y el ADD CONSTRAINT dejaba `id` ya
        # creado, así que un reintento veía has_id=True y salía temprano sin terminar (sin
        # UNIQUE, sin índice). Envueltas en una transacción explícita: BEGIN funciona igual
        # que en cualquier conexión Postgres en autocommit (abre un bloque hasta COMMIT/
        # ROLLBACK), no depende de isolation_level como en SQLite. NO ejecutado contra un
        # Postgres real todavía -- ver nota en Ronda 19 sobre este gap.
        db.execute("BEGIN")
        try:
            db.execute("ALTER TABLE rf_signature_consent DROP CONSTRAINT IF EXISTS rf_signature_consent_pkey")
            db.execute("ALTER TABLE rf_signature_consent ADD COLUMN id SERIAL PRIMARY KEY")
            db.execute(
                "ALTER TABLE rf_signature_consent ADD CONSTRAINT rf_signature_consent_user_version_key "
                "UNIQUE(user_id, statement_version)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS idx_rf_signature_consent_user ON rf_signature_consent(user_id)")
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise
        return

    cols = {c["name"] for c in db.execute("PRAGMA table_info(rf_signature_consent)").fetchall()}
    if "id" in cols:
        return  # ya reconstruida, o tabla nueva (ya nace con la forma correcta)

    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("ALTER TABLE rf_signature_consent RENAME TO rf_signature_consent_old_ronda19")
        db.execute("""
            CREATE TABLE rf_signature_consent (
                id                        INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id                   TEXT NOT NULL,
                statement_version         TEXT NOT NULL,
                statement_text_snapshot   TEXT NOT NULL,
                accepted_at               REAL NOT NULL,
                UNIQUE(user_id, statement_version)
            )
        """)
        db.execute("""
            INSERT INTO rf_signature_consent
                (user_id, statement_version, statement_text_snapshot, accepted_at)
            SELECT user_id, statement_version, statement_text_snapshot, accepted_at
            FROM rf_signature_consent_old_ronda19
        """)
        db.execute("DROP TABLE rf_signature_consent_old_ronda19")
        db.execute("CREATE INDEX IF NOT EXISTS idx_rf_signature_consent_user ON rf_signature_consent(user_id)")
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def _migrate_add_consent_fk(db) -> None:
    """Ronda 19, tercera devolución de Codex (2026-09-21) -- corrección sobre mi afirmación
    anterior: ALTER TABLE ADD COLUMN SÍ puede agregar una REFERENCES inline en SQLite
    (Codex lo comprobó con PRAGMA foreign_key_list contra una tabla con una fila existente,
    `foreign_keys=ON`, y un UPDATE a un padre inexistente falló por integridad como
    corresponde). Corre DESPUÉS de _migrate_signature_consent_history, que garantiza que
    rf_signature_consent ya tiene su columna `id` final.

    Dos caminos, según si `consent_id` ya existe o no en la tabla de firma:
    - Si NO existe todavía (instalación nueva, o una que corre esta migración por primera
      vez): se agrega con la FK ya declarada inline, en un solo ALTER, sin reconstruir nada
      -- el camino barato que Codex demostró que funciona.
    - Si YA existe (bases que corrieron la migración de la ronda anterior, que agregaba la
      columna SIN la FK): el truco de ADD COLUMN no sirve para agregar una restricción a una
      columna que ya existe -- hace falta reconstruir la tabla, mismo patrón que
      rf_review_signatures ya usó en Ronda 18 para otro cambio. Se detecta consultando
      PRAGMA foreign_key_list -- si la columna existe pero ninguna FK apunta a
      rf_signature_consent, es el caso viejo sin arreglar.

    FIX (2026-09-21, hallazgo H-6 del testing E2E contra producción): el comentario
    original de esta función afirmaba que "la rama Postgres ya declara consent_id con FK
    en _migrate_signature_consent_history" -- eso es falso, esa función solo reconstruye
    la propia tabla rf_signature_consent, nunca toca rf_review_signatures ni
    rf_approval_signers. Con el `return` temprano de acá, ninguna base Postgres que ya
    tuviera esas dos tablas creadas ANTES de que consent_id existiera en schema.sql
    llegaba a tener la columna -- el INSERT de sign_review/sign_approval fallaba con
    "column consent_id does not exist" -> 500 sin capturar. No hace falta el camino de
    reconstrucción de tabla que usa SQLite: en Postgres un ALTER TABLE ADD COLUMN con
    REFERENCES inline funciona directo aunque la tabla ya tenga filas."""
    if USE_PG:
        for tabla in ("rf_review_signatures", "rf_approval_signers"):
            has_col = db.execute(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name=? AND column_name='consent_id'",
                (tabla,),
            ).fetchone()
            if not has_col:
                db.execute(
                    f"ALTER TABLE {tabla} ADD COLUMN consent_id INTEGER REFERENCES rf_signature_consent(id)"
                )
        return

    def _tiene_fk_a_consent(tabla: str) -> bool:
        return any(fk["table"] == "rf_signature_consent" for fk in db.execute(f"PRAGMA foreign_key_list({tabla})").fetchall())

    def _rebuild_review_signatures():
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("ALTER TABLE rf_review_signatures RENAME TO rf_review_signatures_old_ronda19c")
            db.execute("""
                CREATE TABLE rf_review_signatures (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id   TEXT NOT NULL REFERENCES rf_documents(id) ON DELETE CASCADE,
                    user_id       TEXT NOT NULL,
                    username      TEXT,
                    role_label    TEXT,
                    signed_at     REAL,
                    content_fingerprint      TEXT,
                    display_name_at_signing  TEXT,
                    invalidated_at    REAL,
                    invalidated_reason TEXT,
                    consent_id        INTEGER REFERENCES rf_signature_consent(id)
                )
            """)
            db.execute("""
                INSERT INTO rf_review_signatures
                    (id, document_id, user_id, username, role_label, signed_at,
                     content_fingerprint, display_name_at_signing, invalidated_at,
                     invalidated_reason, consent_id)
                SELECT id, document_id, user_id, username, role_label, signed_at,
                       content_fingerprint, display_name_at_signing, invalidated_at,
                       invalidated_reason, consent_id
                FROM rf_review_signatures_old_ronda19c
            """)
            db.execute("DROP TABLE rf_review_signatures_old_ronda19c")
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_rf_review_sig_active_unique "
                "ON rf_review_signatures(document_id, user_id) WHERE invalidated_at IS NULL"
            )
            db.execute("CREATE INDEX IF NOT EXISTS idx_rf_review_sig_doc ON rf_review_signatures(document_id)")
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise

    def _rebuild_approval_signers():
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("ALTER TABLE rf_approval_signers RENAME TO rf_approval_signers_old_ronda19c")
            db.execute("""
                CREATE TABLE rf_approval_signers (
                    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                    round_id            TEXT NOT NULL REFERENCES rf_approval_rounds(id) ON DELETE CASCADE,
                    user_id             TEXT NOT NULL,
                    username            TEXT,
                    role_label          TEXT,
                    sign_order          INTEGER NOT NULL,
                    signed_at           REAL,
                    justification_text  TEXT,
                    content_fingerprint      TEXT,
                    display_name_at_signing  TEXT,
                    invalidated_at    REAL,
                    invalidated_reason TEXT,
                    consent_id        INTEGER REFERENCES rf_signature_consent(id),
                    UNIQUE(round_id, user_id),
                    UNIQUE(round_id, sign_order)
                )
            """)
            db.execute("""
                INSERT INTO rf_approval_signers
                    (id, round_id, user_id, username, role_label, sign_order, signed_at,
                     justification_text, content_fingerprint, display_name_at_signing,
                     invalidated_at, invalidated_reason, consent_id)
                SELECT id, round_id, user_id, username, role_label, sign_order, signed_at,
                       justification_text, content_fingerprint, display_name_at_signing,
                       invalidated_at, invalidated_reason, consent_id
                FROM rf_approval_signers_old_ronda19c
            """)
            db.execute("DROP TABLE rf_approval_signers_old_ronda19c")
            db.execute("CREATE INDEX IF NOT EXISTS idx_rf_approval_signers_round ON rf_approval_signers(round_id)")
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise

    cols = {c["name"] for c in db.execute("PRAGMA table_info(rf_review_signatures)").fetchall()}
    if "consent_id" not in cols:
        db.execute("ALTER TABLE rf_review_signatures ADD COLUMN consent_id INTEGER REFERENCES rf_signature_consent(id)")
        db.commit()
    elif not _tiene_fk_a_consent("rf_review_signatures"):
        _rebuild_review_signatures()

    cols = {c["name"] for c in db.execute("PRAGMA table_info(rf_approval_signers)").fetchall()}
    if "consent_id" not in cols:
        db.execute("ALTER TABLE rf_approval_signers ADD COLUMN consent_id INTEGER REFERENCES rf_signature_consent(id)")
        db.commit()
    elif not _tiene_fk_a_consent("rf_approval_signers"):
        _rebuild_approval_signers()


def _migrate_legacy_corrections(db) -> None:
    """Corre una sola vez (mientras rf_section_comments esté vacía): copia lo que hubiera
    en la vieja rf_section_corrections (un comentario por sección, sección 2026-08-31) a la
    nueva rf_section_comments (varios por sección) para no perder comentarios ya cargados
    antes del cambio de modelo."""
    already = db.execute("SELECT 1 FROM rf_section_comments LIMIT 1").fetchone()
    if already:
        return
    legacy = db.execute(
        "SELECT document_id, section_key, content, resolved, updated_by, updated_at "
        "FROM rf_section_corrections"
    ).fetchall()
    for row in legacy:
        db.execute(
            "INSERT INTO rf_section_comments "
            "(document_id, section_key, content, resolved, user_id, username, created_at) "
            "VALUES (?,?,?,?,NULL,?,?)",
            (row["document_id"], row["section_key"], row["content"], row["resolved"],
             row["updated_by"], row["updated_at"]),
        )
    if legacy:
        db.commit()



def translate_db_error(exc: BaseException, *, unique: "tuple[int, str] | None" = None,
                       fk: "tuple | None" = None, fk_check=None):
    """Traduce un error de base conocido a una HTTPException limpia, o devuelve None si no es uno de los
    casos que una ruta sabe explicar (entonces se re-lanza el original, con su traza).

      - bloqueo vencido (lock_timeout, pgcode 55P03)  -> 409 "otra persona está modificando..."
      - violación de UNICIDAD (23505 / "UNIQUE constraint failed" en SQLite) -> `unique` = (estado, mensaje)
      - violación de clave FORÁNEA -> `fk` = (estado, mensaje[, fragmento del nombre de la restricción]).
        En Postgres solo cuenta si el nombre de la restricción contiene el fragmento (p. ej. "document_id"):
        una FK de otra tabla (usuario, consentimiento...) es un defecto de datos y NO se disfraza. SQLite no
        informa la restricción: ahí `fk_check()` (si se pasó) decide releyendo si el objeto realmente falta.
    Cualquier otra violación de integridad (NOT NULL, CHECK...) devuelve None."""
    from fastapi import HTTPException
    code = getattr(exc, "pgcode", None)
    texto = str(exc)
    if code == "55P03":
        return HTTPException(409, "Otra persona está modificando este documento — esperá unos segundos y reintentá")
    if code == "40P01":  # interbloqueo detectado por Postgres: la transaccion perdedora se reintenta
        return HTTPException(409, "Otra operación se cruzó con esta — reintentá en unos segundos")
    if not isinstance(exc, INTEGRITY_ERRORS):
        return None
    if unique and (code == "23505" or (code is None and "UNIQUE constraint failed" in texto)):
        return HTTPException(unique[0], unique[1])
    if fk:
        if code == "23503":
            diag = getattr(exc, "diag", None)
            nombre = (getattr(diag, "constraint_name", None) or "")
            if len(fk) < 3 or fk[2] in nombre:
                return HTTPException(fk[0], fk[1])
        elif code is None and "FOREIGN KEY constraint failed" in texto:
            if fk_check is None or fk_check():
                return HTTPException(fk[0], fk[1])
    return None


def reset_db_for_tests() -> None:
    """Solo para tests: vacía todas las tablas rf_* sin borrar el esquema."""
    db = get_db()
    for table in (
        "rf_schema_flags",
        "rf_usage_counters",
        "rf_system_audit_log",
        "rf_projects",
        "rf_people_book_events",
        "rf_approval_signers",
        "rf_approval_rounds",
        "rf_review_signatures",
        "rf_signature_consent",
        "rf_section_comments",
        "rf_section_corrections",
        "rf_documents",
        "rf_document_access_grants",
        "rf_invites",
        "rf_sessions",
        "rf_login_attempts",
        "rf_pin_attempts",
        "rf_users",
    ):
        db.execute(f"DELETE FROM {table}")
    db.commit()
