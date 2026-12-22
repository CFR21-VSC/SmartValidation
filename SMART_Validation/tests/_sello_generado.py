"""Sello de los JSON que las pruebas de Python escriben para las de Node: ruta de este arbol y huella de los armadores (agentes/*.py) y
del propio JSON. `ui/_sello.cjs` calcula lo mismo y falla si no coincide."""
import glob
import hashlib
import json
import os

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def huella_armador() -> str:
    h = hashlib.sha256()
    for f in sorted(glob.glob(os.path.join(RAIZ, "agentes", "*.py"))):
        h.update(os.path.basename(f).encode() + b"\0" + open(f, "rb").read() + b"\0")
    return h.hexdigest()


def huella_archivo(ruta: str) -> str:
    return hashlib.sha256(open(ruta, "rb").read()).hexdigest()


def escribir(ruta: str) -> None:
    with open(ruta + ".sello", "w", encoding="utf-8") as f:
        json.dump({"arbol": RAIZ, "huella": huella_armador(), "json": huella_archivo(ruta)}, f)
