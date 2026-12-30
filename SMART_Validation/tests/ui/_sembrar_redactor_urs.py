"""Deja un proyecto de prueba listo (o incompleto) para el redactor de URS, con datos inventados, usando la misma siembra que
tests/test_redactor_urs_rutas.py.
Uso: _sembrar_redactor_urs.py <ruta_db> <project_id> <ruta_guion> [--con-urs] [--incompleto] [--sin-consentimiento] [--sin-declarar]
El guion de tandas se escribe en <ruta_guion> (el servidor de prueba lo lee en cada llamada, proveedor simulado)."""
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(os.path.dirname(AQUI))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "tests"))
import test_redactor_urs_rutas as t  # noqa: E402
from _permisos_helper import _con, _insertar  # noqa: E402


def main(argv):
    db, pid, guion = argv[1:4]
    banderas = set(argv[4:])
    Path(guion).write_text(json.dumps(t.GUION_OK), encoding="utf-8")
    s = SimpleNamespace(db_path=db, ruta_guion=Path(guion), guion=t.GUION_OK)
    incompleto = "--incompleto" in banderas
    t.sembrar(s, pid, items=0 if incompleto else 3, mapa=not incompleto, categoria=not incompleto, hlra=not incompleto,
              consentimiento=None if (incompleto or "--sin-consentimiento" in banderas) else "4", urs=False,
              declara_integridad="--sin-declarar" not in banderas)      # sin declarar: el guardado pasa por «Guardar igual»
    if "--con-urs" in banderas:
        ahora = time.time()
        con = _con(db)
        try:
            _insertar(con, "documents", {"id": f"{pid}_URS", "project_id": pid, "doc_type": "URS", "code": "URS-001", "title": "URS", "version": 1,
                                         "rev": 1, "status": "draft", "json_data": json.dumps({"docType": "URS", "title": "URS"}),
                                         "created_by": "seed", "created_at": ahora, "updated_at": ahora})
            con.commit()
        finally:
            con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
