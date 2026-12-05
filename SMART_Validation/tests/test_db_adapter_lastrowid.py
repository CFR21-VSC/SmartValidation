"""db_adapter (Postgres): lastrowid es perezoso. Sin Postgres real: se carga una copia del modulo con un psycopg2
falso que registra el SQL que llega al servidor."""
import importlib.util
import sys
import types
from pathlib import Path

ADAPTER = Path(__file__).resolve().parent.parent / "db_adapter.py"


def _cargar(monkeypatch):
    log = []

    class Cur:
        def __init__(self, conn):
            self.connection = conn
            self._row = None

        def execute(self, sql, params=()):
            log.append(sql)
            self._row = (42,) if "lastval" in sql else None

        def fetchone(self):
            return self._row

        def close(self):
            pass

    class Conn:
        autocommit = False

        def cursor(self, cursor_factory=None):
            return Cur(self)

        def get_transaction_status(self):
            return 2

    ps = types.ModuleType("psycopg2")
    ps.extensions = types.SimpleNamespace(TRANSACTION_STATUS_INTRANS=2)
    ps.extras = types.SimpleNamespace(RealDictCursor=object)
    ps.pool = types.SimpleNamespace(ThreadedConnectionPool=object, PoolError=Exception)
    for n, m in (("psycopg2", ps), ("psycopg2.extras", ps.extras), ("psycopg2.pool", ps.pool),
                 ("psycopg2.extensions", ps.extensions)):
        monkeypatch.setitem(sys.modules, n, m)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    spec = importlib.util.spec_from_file_location("db_adapter_pg_prueba", ADAPTER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.USE_PG
    return mod, mod._PGConn(Conn()), log


def test_insert_no_sondea_lastval(monkeypatch):
    mod, conn, log = _cargar(monkeypatch)
    conn.execute("INSERT INTO t (a) VALUES (?)", (1,))
    assert log == ["INSERT INTO t (a) VALUES (%s)"]     # antes: + SAVEPOINT, SELECT lastval(), RELEASE


def test_lastrowid_se_sondea_al_leerlo(monkeypatch):
    mod, conn, log = _cargar(monkeypatch)
    cur = conn.execute("INSERT INTO t (a) VALUES (?)", (1,))
    assert cur.lastrowid == 42
    assert "SELECT lastval()" in log and cur.lastrowid == 42 and log.count("SELECT lastval()") == 1


def test_lastrowid_none_si_hubo_otra_sentencia_o_no_es_insert(monkeypatch):
    mod, conn, log = _cargar(monkeypatch)
    cur = conn.execute("INSERT INTO t (a) VALUES (?)", (1,))
    conn.execute("SELECT 1")
    assert cur.lastrowid is None
    assert conn.execute("UPDATE t SET a=?", (2,)).lastrowid is None
