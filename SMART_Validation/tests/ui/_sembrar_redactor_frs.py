"""Deja un proyecto de prueba listo para el redactor de FRS, con datos inventados, usando la misma siembra que
tests/test_redactor_frs_rutas.py (URS guardado, ficha con una interfaz, levantamiento, mapa, HLRA y consentimiento).
Uso: _sembrar_redactor_frs.py <ruta_db> <project_id> <ruta_guion> [--sin-urs] [--con-frs] [--gamp3]
--sin-urs deja el proyecto sin URS (el redactor lo informa como faltante); --con-frs deja un FRS ya guardado; --gamp3 fija la categoria 3.
El guion (una salida por tanda) se escribe en <ruta_guion>; el servidor de prueba usa un proveedor simulado."""
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from types import SimpleNamespace

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(os.path.dirname(AQUI))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "tests"))
from _frs_helper import guion_frs, sembrar_frs  # noqa: E402
from _redactor_helper import sembrar_documento  # noqa: E402


def main(argv):
    db, pid, guion = argv[1:4]
    banderas = set(argv[4:])
    salidas = guion_frs()
    Path(guion).write_text(json.dumps(salidas), encoding="utf-8")
    s = SimpleNamespace(db_path=db, ruta_guion=Path(guion), guion=salidas)
    sembrar_frs(s, pid, urs="--sin-urs" not in banderas)
    if "--gamp3" in banderas:
        con = sqlite3.connect(db)
        con.execute("UPDATE projects SET gamp_category = 'GAMP 3' WHERE id = ?", (pid,))
        con.commit()
        con.close()
    if "--con-frs" in banderas:
        sembrar_documento(s, pid, "FRS", {"docType": "FRS", "title": "FRS"}, actualizado=time.time())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
