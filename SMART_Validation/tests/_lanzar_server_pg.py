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

# ANDAMIO DE PRUEBA (opt-in): agentes/proyecto.py y agentes/bitacora.py leen filas por posicion (fila[0]) y el adaptador
# de Postgres devuelve RealDictRow, que no admite indice entero (KeyError: 0). Con esta variable las filas lo admiten, como
# sqlite3.Row, para poder ejercitar el resto de las rutas. Sin la variable el servidor corre tal cual es.
if os.environ.get("SV_PG_PRUEBA_FILAS_POSICIONALES") == "1":
    import psycopg2.extras

    _get = psycopg2.extras.RealDictRow.__getitem__

    def _getitem(self, k):
        if isinstance(k, int):
            return list(self.values())[k]
        return _get(self, k)

    psycopg2.extras.RealDictRow.__getitem__ = _getitem
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
sys.argv = [os.path.join(RAIZ, "server.py")] + sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
