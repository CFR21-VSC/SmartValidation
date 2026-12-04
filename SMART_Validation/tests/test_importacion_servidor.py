"""Candado de importacion: importar `server` no tiene efectos laterales.

Etapa 2 mueve codigo a `sv/`. Para que ningun modulo nuevo abra la base, cree carpetas o lance hilos al importarse
(todo eso pasa en `main()`), se importa `server` en una copia limpia y sin `DATA_DIR`/`DB_PATH`: si algo escribe
en disco, queda en la copia temporal y la prueba lo ve. Lo unico permitido al importar es calcular `_DUMMY_HASH`.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from _imagen_docker import copiar_imagen, entorno_limpio

CODIGO = r"""
import json, os, sys, threading
antes = {t.ident for t in threading.enumerate()}
import server
despues = [t.name for t in threading.enumerate() if t.ident not in antes]
import db_adapter
print(json.dumps({
    "hilos_nuevos": despues,
    "data_dir": server.DATA_DIR,
    "data_dir_existe": os.path.exists(server.DATA_DIR),
    "sqlite_path": db_adapter.SQLITE_PATH,
    "db_existe": os.path.exists(db_adapter.SQLITE_PATH),
    "conexion_abierta": hasattr(db_adapter._sqlite_local, "conn"),
}))
"""


def _archivos(carpeta: Path):
    return sorted(str(p.relative_to(carpeta)) for p in carpeta.rglob("*")
                  if p.is_file() and "__pycache__" not in p.parts)


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    raiz = tmp_path_factory.mktemp("imp")
    workdir = copiar_imagen(raiz)
    antes_copia = set(_archivos(raiz))
    r = subprocess.run([sys.executable, "-c", CODIGO], cwd=str(workdir), env=entorno_limpio(),
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    datos = json.loads(r.stdout.strip().splitlines()[-1])
    return datos, raiz, antes_copia


def test_importar_no_deja_hilos_propios(resultado):
    datos, _, _ = resultado
    assert datos["hilos_nuevos"] == [], f"importar server lanzo hilos: {datos['hilos_nuevos']}"


def test_importar_no_crea_la_carpeta_de_datos(resultado):
    datos, raiz, _ = resultado
    assert datos["data_dir_existe"] is False, f"importar server creo {datos['data_dir']}"
    assert not (raiz / "data").exists()


def test_importar_no_abre_ni_crea_la_base(resultado):
    datos, raiz, _ = resultado
    assert datos["db_existe"] is False, f"importar server creo la base {datos['sqlite_path']}"
    assert not list(raiz.rglob("*.db")) and not list(raiz.rglob("*.sqlite*"))
    assert datos["conexion_abierta"] is False


def test_importar_no_escribe_archivos_nuevos(resultado):
    _, raiz, antes = resultado
    nuevos = set(_archivos(raiz)) - antes
    assert not nuevos, f"importar server escribio archivos: {sorted(nuevos)}"
