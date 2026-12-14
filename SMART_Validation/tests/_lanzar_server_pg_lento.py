"""Como _lanzar_server_pg.py (Postgres descartable, solo local) pero con el proveedor simulado detenido por una puerta
(ver _proveedor_lento.py). Vive solo en tests/."""
import os
import runpy
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)
sys.path.insert(0, AQUI)
import _proveedor_lento  # noqa: E402

_proveedor_lento.instalar()
runpy.run_path(os.path.join(AQUI, "_lanzar_server_pg.py"), run_name="__main__")
