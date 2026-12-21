"""Deja un proyecto de prueba listo para el redactor de HLRA, con datos inventados, usando la misma siembra que tests/test_redactor_hlra_rutas.py.
Uso: _sembrar_redactor_hlra.py <ruta_db> <project_id> <ruta_guion> [--con-hlra] [--vp-viejo]
--con-hlra deja un HLRA ya guardado (el redactor lo informa como faltante); --vp-viejo deja un VP anterior al HLRA.
El guion (una salida de HLRA) se escribe en <ruta_guion>; el servidor de prueba usa un proveedor simulado."""
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(os.path.dirname(AQUI))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "tests"))
from _redactor_helper import salida_hlra, sembrar_documento, sembrar_hlra  # noqa: E402


def main(argv):
    db, pid, guion = argv[1:4]
    banderas = set(argv[4:])
    s = SimpleNamespace(db_path=db, ruta_guion=Path(guion), guion=[salida_hlra()])
    sembrar_hlra(s, pid)
    if "--vp-viejo" in banderas:
        sembrar_documento(s, pid, "VP", {"docType": "VP", "title": "VP"}, actualizado=1.0)
    if "--con-hlra" in banderas:
        sembrar_documento(s, pid, "HLRA", {"docType": "HLRA", "title": "HLRA"}, actualizado=time.time())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
