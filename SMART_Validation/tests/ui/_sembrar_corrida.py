"""Registra en la bitácora una corrida válida del clasificador con el nombre de agente indicado (datos sintéticos).
Uso: _sembrar_corrida.py <ruta_db> <project_id> <agente> <usuario>   (la descripción vigente llega por la entrada estándar; la salida es la de la descripción de prueba del clasificador)."""
import os
import sqlite3
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(os.path.dirname(AQUI))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "tests"))
from agentes import arbol_gamp, bitacora, clasificador_gamp  # noqa: E402
from agentes.proveedor import ProveedorSimulado  # noqa: E402
from test_agentes_clasificador import DESCRIPCION, salida_buena  # noqa: E402


def main(argv):
    db, pid, agente, usuario = argv[1:5]
    texto = sys.stdin.buffer.read().decode("utf-8")
    salida = clasificador_gamp.clasificar(DESCRIPCION, ProveedorSimulado([salida_buena(arbol_gamp.cargar_guia())]))
    con = sqlite3.connect(db, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        cid = bitacora.registrar(con, agente=agente, project_id=pid, usuario=usuario, entrada=texto, salida=salida)
        con.commit()
    finally:
        con.close()
    print(cid)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
