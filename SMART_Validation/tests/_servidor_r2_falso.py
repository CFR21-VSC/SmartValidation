"""
Lanzador de pruebas: arranca server.py con un modulo r2_adapter FALSO (en memoria) para ver que llamadas hace el
servidor a R2 sin tocar ningun bucket real. Uso: python _servidor_r2_falso.py <puerto>
El registro de llamadas se escribe, una por linea ("put|get|delete <clave>"), en el archivo de la variable
FAKE_R2_LOG. Los objetos "existentes" se leen de FAKE_R2_SEED (claves separadas por coma).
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
    return _OBJ.get(key)


def delete_image(key):
    _reg("delete " + key)
    return _OBJ.pop(key, None) is not None


def delete_project_images(proj_id):
    _reg("delete_project " + proj_id)
    return 0


fake.put_image, fake.get_image, fake.delete_image = put_image, get_image, delete_image
fake.delete_project_images = delete_project_images
fake.list_project_keys = lambda p: [k for k in _OBJ if k.startswith(p + "_")]
sys.modules["r2_adapter"] = fake
sys.argv = [str(ROOT / "server.py"), sys.argv[1]]
runpy.run_path(str(ROOT / "server.py"), run_name="__main__")
