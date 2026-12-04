"""Estructura del servidor tal como llega a la imagen de Docker.

Etapa 2 parte `server.py` en un paquete `sv/`. Estas pruebas copian solo lo que el `Dockerfile` lleva a la imagen
(todo `SMART_Validation/` menos pruebas, `.env`, `data/`, documentacion y herramientas de desarrollo) a una
carpeta temporal y comprueban que alli se puede importar `server` y cada modulo de `sv/` por separado. Si un
modulo nuevo queda fuera de la imagen (por el `.dockerignore` o por vivir fuera de `SMART_Validation/`), falla aca.
"""
import fnmatch
import subprocess
import sys
from pathlib import Path

import pytest

from _imagen_docker import REPO, SV_DIR, copiar_imagen, entorno_limpio


def _correr(workdir, codigo, tmp_path, **extra):
    datos = tmp_path / "datos"
    env = entorno_limpio(DATA_DIR=str(datos), DB_PATH=str(datos / "t.db"), **extra)
    return subprocess.run([sys.executable, "-c", codigo], cwd=str(workdir), env=env,
                          capture_output=True, text=True, timeout=120)


@pytest.fixture(scope="module")
def imagen(tmp_path_factory):
    return copiar_imagen(tmp_path_factory.mktemp("imagen"))


def test_import_server_en_copia_limpia(imagen, tmp_path):
    r = _correr(imagen, "import server, os; print(os.path.dirname(os.path.abspath(server.__file__)))", tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    assert Path(r.stdout.strip().splitlines()[-1]).resolve() == imagen.resolve(), \
        "server se importo desde otro lado que la copia limpia"


def _modulos_sv():
    paquete = SV_DIR / "sv"
    if not paquete.is_dir():
        return []
    out = []
    for p in sorted(paquete.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        rel = p.relative_to(SV_DIR).with_suffix("")
        partes = list(rel.parts)
        if partes[-1] == "__init__":
            partes = partes[:-1]
        out.append(".".join(partes))
    return out


@pytest.mark.parametrize("modulo", _modulos_sv() or ["sv-vacio"])
def test_cada_modulo_de_sv_se_importa_solo_en_la_copia(imagen, tmp_path, modulo):
    if modulo == "sv-vacio":
        pytest.skip("todavia no hay modulos en sv/")
    r = _correr(imagen, f"import {modulo}", tmp_path)
    assert r.returncode == 0, f"{modulo} no se importa solo (importacion circular o dependencia fuera de la imagen):\n{r.stderr[-2000:]}"


def _patrones_dockerignore():
    out = []
    for linea in (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and not linea.startswith("!"):
            out.append(linea)
    return out


def test_dockerignore_no_excluye_sv_ni_los_py():
    """El paquete `sv/` y los .py del servidor no pueden caer en ningun patron de `.dockerignore`."""
    candidatos = ["SMART_Validation/sv", "SMART_Validation/sv/__init__.py", "SMART_Validation/sv/config.py",
                  "SMART_Validation/sv/rutas/base.py", "SMART_Validation/server.py"]
    for patron in _patrones_dockerignore():
        base = patron.rstrip("/")
        for cand in candidatos:
            assert not (fnmatch.fnmatch(cand, base) or fnmatch.fnmatch(cand, base + "/*")
                        or cand == base or cand.startswith(base + "/")), \
                f"el patron {patron!r} del .dockerignore excluiria {cand}"


def test_dockerfile_copia_smart_validation_completo():
    dockerfile = (REPO / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY SMART_Validation/ ./" in dockerfile, \
        "el Dockerfile ya no copia SMART_Validation/ entero: revisar que sv/ llegue a la imagen"
    assert 'CMD ["python", "-u", "server.py"]' in dockerfile


def test_la_copia_no_lleva_pruebas_ni_secretos(imagen):
    assert not (imagen / "tests").exists()
    assert not (imagen / ".env").exists()
    assert not (imagen / "data").exists()
