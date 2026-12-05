"""
Lanzador de pruebas: arranca server.py con un modulo r2_adapter FALSO (en memoria) para ver que llamadas hace el
servidor a R2 sin tocar ningun bucket real. Uso: python _servidor_r2_falso.py <puerto>
El registro de llamadas se escribe, una por linea ("put|get|delete <clave>"), en el archivo de la variable
FAKE_R2_LOG. Los objetos "existentes" (data URI) se leen de FAKE_R2_SEED (claves separadas por coma).
Objetos binarios (API put_bytes/get_bytes/head_object/delete_prefix/list_prefix): FAKE_R2_BYTES =
"clave:hex:tipo,clave:hex:tipo". FAKE_R2_CAIDO=1 hace que todas las lecturas fallen (R2 "no responde").
"""
import os
import runpy
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_LOG = os.environ["FAKE_R2_LOG"]
_OBJ = {k: "data:image/png;base64,AAAA" for k in os.environ.get("FAKE_R2_SEED", "").split(",") if k}


_BYTES = {}
for _it in os.environ.get("FAKE_R2_BYTES", "").split(","):
    if _it:
        _k, _h, _t = _it.split(":")
        _BYTES[_k] = (bytes.fromhex(_h), _t)
_CAIDO = os.environ.get("FAKE_R2_CAIDO") == "1"


def _reg(linea):
    with open(_LOG, "a", encoding="utf-8") as f:
        f.write(linea + "\n")


fake = types.ModuleType("r2_adapter")
fake.is_configured = lambda: True


def put_image(key, data_uri):
    _reg("put " + key)
    _OBJ[key] = data_uri
    return True


def get_image(key):
    _reg("get " + key)
    return None if _CAIDO else _OBJ.get(key)


def delete_image(key):
    _reg("delete " + key)
    return _OBJ.pop(key, None) is not None


def put_bytes(key, datos, mime="application/octet-stream"):
    _reg("put_bytes " + key)
    _BYTES[key] = (bytes(datos), mime)
    return True


def get_bytes(key):
    _reg("get_bytes " + key)
    return None if _CAIDO else _BYTES.get(key)


def head_object(key):
    _reg("head " + key)
    o = None if _CAIDO else _BYTES.get(key)
    return {"size": len(o[0]), "mime": o[1]} if o else None


def list_prefix(prefix):
    return [k for k in list(_BYTES) + list(_OBJ) if k.startswith(prefix)]


def delete_prefix(prefix):
    _reg("delete_prefix " + prefix)
    n = 0
    for k in list_prefix(prefix):
        _BYTES.pop(k, None)
        _OBJ.pop(k, None)
        n += 1
    return n


fake.ping = lambda: not _CAIDO
fake.put_bytes, fake.get_bytes, fake.head_object = put_bytes, get_bytes, head_object
fake.list_prefix, fake.delete_prefix = list_prefix, delete_prefix
fake.put_image, fake.get_image, fake.delete_image = put_image, get_image, delete_image
sys.modules["r2_adapter"] = fake

# CONTAR_SQL=1: ademas de lo de R2, cada sentencia SQL que ejecuta el servidor se anota en FAKE_R2_LOG como
# "sql <texto>" (las pruebas de rendimiento cuentan consultas por pedido).
if os.environ.get("CONTAR_SQL") == "1":
    import db_adapter
    _get_db_real = db_adapter.get_db

    def _get_db_contado():
        con = _get_db_real()
        con.set_trace_callback(lambda stmt: _reg("sql " + " ".join(str(stmt).split())[:160]))
        return con

    db_adapter.get_db = _get_db_contado

    import json as _json
    _loads_real = _json.loads

    def _loads_contado(s, *a, **k):
        if isinstance(s, (str, bytes, bytearray)) and len(s) > 2000:
            _reg("loads %d" % len(s))
        return _loads_real(s, *a, **k)

    _json.loads = _loads_contado
sys.argv = [str(ROOT / "server.py"), sys.argv[1]]
runpy.run_path(str(ROOT / "server.py"), run_name="__main__")
