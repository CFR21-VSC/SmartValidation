"""Lanza server.py para las pruebas de la cadena: proveedor simulado dinamico (`_cadena_simulador`), sin red fuera de la maquina y con
los limites por IP por minuto ampliados (una cadena entera hace cientos de pedidos seguidos; los limites tienen sus propias pruebas)."""
import os
import runpy
import socket
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

from _cadena_simulador import Simulado  # noqa: E402
from agentes import proveedor  # noqa: E402
import sv.limites  # noqa: E402

_conectar = socket.socket.connect


def _solo_local(self, destino):
    if isinstance(destino, tuple) and str(destino[0]) not in ("127.0.0.1", "::1", "localhost"):
        raise OSError("las pruebas de la cadena no salen a la red")
    return _conectar(self, destino)


socket.socket.connect = _solo_local
proveedor.crear_proveedor = lambda api_key, es_produccion: Simulado()
proveedor.disponible = lambda api_key, es_produccion: True
sv.limites._MAX_GLOBAL_PER_MIN = sv.limites._MAX_AI_PER_MIN = 100000

sys.argv = [str(RAIZ / "server.py")] + sys.argv[1:]
runpy.run_path(str(RAIZ / "server.py"), run_name="__main__")
