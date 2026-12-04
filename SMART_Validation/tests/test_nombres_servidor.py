"""Red de seguridad de la etapa 2 (ordenar server.py en el paquete sv/).

1. Fotografia de nombres: `fixtures/nombres_server.txt` lista los nombres de primer nivel de `server.py` y los
   miembros de `SyncHandler` de antes de empezar. Cada uno debe seguir existiendo como `server.NOMBRE`
   (o `SyncHandler.NOMBRE`), o estar listado como `movido NOMBRE sv.modulo` y ser alcanzable alli. Asi una
   mudanza que pierde un nombre (que otra pieza o una prueba usan) falla aca y no en produccion.
2. Candado de estado mutable: ningun archivo de `sv/` puede importar POR VALOR (`from sv.x import nombre`) un
   indicador que alguien reasigna o que las pruebas parchean. Una copia por valor no ve la reasignacion posterior
   y el parche de la prueba "no llega". Se leen por atributo (`config._IS_PROD`).
"""
import ast
import importlib
import os
from pathlib import Path

import pytest

SV_DIR = Path(__file__).resolve().parent.parent
FOTO = SV_DIR / "tests" / "fixtures" / "nombres_server.txt"

# Indicadores mutables o parcheables: se leen siempre como `modulo.NOMBRE`.
INDICADORES_MUTABLES = {
    "_IS_PROD", "_AUTH_SECRET", "_BRIDGE_API_KEY", "_HAS_PROJECT_CODE", "_DOCS_BY_CODE",
    "_DOCS_MULTI_PER_TYPE", "_MOTOR_MOD", "_MOTOR_INTENTADO",
}


def _lineas():
    out = []
    for linea in FOTO.read_text(encoding="utf-8").splitlines():
        if linea.strip() and not linea.startswith("#"):
            out.append(linea.split())
    return out


@pytest.fixture(scope="module")
def server():
    os.environ.setdefault("DATABASE_URL", "")
    import server as srv
    return srv


def test_la_fotografia_no_esta_vacia():
    assert len(_lineas()) > 300


def test_cada_nombre_de_la_fotografia_sigue_alcanzable(server):
    faltan = []
    for partes in _lineas():
        tipo, nombre = partes[0], partes[1]
        if tipo == "server":
            if not hasattr(server, nombre):
                faltan.append(f"server.{nombre}")
        elif tipo == "handler":
            if not hasattr(server.SyncHandler, nombre):
                faltan.append(f"SyncHandler.{nombre}")
        elif tipo == "movido":
            modulo = importlib.import_module(partes[2])
            if not hasattr(modulo, nombre):
                faltan.append(f"{partes[2]}.{nombre}")
        else:
            pytest.fail(f"linea desconocida en la fotografia: {partes}")
    assert not faltan, "nombres que ya no se alcanzan: " + ", ".join(faltan)


def _archivos_sv():
    paquete = SV_DIR / "sv"
    return sorted(p for p in paquete.rglob("*.py") if "__pycache__" not in p.parts) if paquete.is_dir() else []


def test_sv_no_importa_por_valor_los_indicadores_mutables():
    mal = []
    for archivo in _archivos_sv():
        arbol = ast.parse(archivo.read_text(encoding="utf-8"), filename=str(archivo))
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.ImportFrom) and (nodo.level > 0 or (nodo.module or "").split(".")[0] == "sv"):
                for alias in nodo.names:
                    if alias.name == "*" or alias.name in INDICADORES_MUTABLES:
                        mal.append(f"{archivo.name}:{nodo.lineno}: from {'.' * nodo.level}{nodo.module or ''} import {alias.name}")
    assert not mal, "importacion por valor de un indicador mutable (leerlo como modulo.NOMBRE):\n" + "\n".join(mal)


def test_el_candado_detecta_una_importacion_por_valor(tmp_path):
    """Control de la propia prueba: el patron prohibido se reconoce."""
    codigo = "from sv.config import _IS_PROD\nfrom sv import config\n"
    arbol = ast.parse(codigo)
    hallados = [a.name for n in ast.walk(arbol) if isinstance(n, ast.ImportFrom) and n.module == "sv.config"
                for a in n.names if a.name in INDICADORES_MUTABLES]
    assert hallados == ["_IS_PROD"]
