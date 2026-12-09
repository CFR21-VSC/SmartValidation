"""Lanzador del servidor de prueba contra el Postgres DESCARTABLE de test_agentes_carreras_postgres.py.

db_adapter fuerza sslmode=require y el Postgres de prueba (Docker, tmpfs) no ofrece TLS. Este lanzador, que vive solo en
tests/, baja ese unico parametro en memoria (sslmode=disable) y ejecuta server.py tal cual: el codigo del producto no se
toca. Se niega a arrancar si DATABASE_URL no apunta a 127.0.0.1/localhost."""
import os
import runpy
import sys
from urllib.parse import urlparse

url = os.environ.get("DATABASE_URL", "")
if (urlparse(url).hostname or "") not in ("127.0.0.1", "localhost"):
    sys.exit("lanzador de prueba: DATABASE_URL no es local; no arranco")

import psycopg2.pool  # noqa: E402

_orig = psycopg2.pool.ThreadedConnectionPool.__init__


def _init(self, *a, **kw):
    kw["sslmode"] = "disable"
    return _orig(self, *a, **kw)


psycopg2.pool.ThreadedConnectionPool.__init__ = _init


RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
sys.argv = [os.path.join(RAIZ, "server.py")] + sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
