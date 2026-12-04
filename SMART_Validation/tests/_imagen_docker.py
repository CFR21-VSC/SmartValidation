"""Copia limpia de lo que el Dockerfile lleva a la imagen del servidor.

El Dockerfile hace `COPY SMART_Validation/ ./` y `COPY analytics-service/app/ ./analytics-service/app/`, con el
`.dockerignore` de la raiz excluyendo pruebas, secretos, datos, documentacion y herramientas de desarrollo.
`copiar_imagen(destino)` arma esa misma carpeta en `destino` para probar que el servidor arranca (y se puede
importar) solo con lo que de verdad llega a produccion.
"""
import fnmatch
import os
import shutil
from pathlib import Path

SV_DIR = Path(__file__).resolve().parent.parent          # <repo>/SMART_Validation
REPO = SV_DIR.parent

# Lo que el .dockerignore de la raiz deja afuera de SMART_Validation/ (por nombre, en cualquier nivel salvo
# que se indique). Se mantiene a mano; `test_estructura_servidor` ademas lee el .dockerignore real.
_EXCLUIR_NOMBRES = {
    "tests", ".env", "data", "__pycache__", ".venv", ".pytest_cache", "node_modules",
    "suite-revision-firmas", "claude-desktop-skills", "package.json", "package-lock.json",
    "generate_keys.py", "reset_password.py", "pytest.ini", "requirements-dev.txt", "docker-compose.yml",
}
_EXCLUIR_PATRONES = ("*.md", "*.bat", "*.sh", "*.vbs", "*.pyc", "*.pyo", "proj_*.project.json")


def _ignorar(_dir, nombres):
    fuera = set()
    for n in nombres:
        if n in _EXCLUIR_NOMBRES or any(fnmatch.fnmatch(n, p) for p in _EXCLUIR_PATRONES):
            fuera.add(n)
    return fuera


def copiar_imagen(destino) -> Path:
    """Copia SMART_Validation/ y analytics-service/app/ a `destino` como los dejaria la imagen. Devuelve la
    carpeta que hace de `WORKDIR` (donde se corre `python server.py`)."""
    destino = Path(destino)
    workdir = destino / "app"
    shutil.copytree(SV_DIR, workdir, ignore=_ignorar)
    motor = REPO / "analytics-service" / "app"
    if motor.is_dir():
        shutil.copytree(motor, workdir / "analytics-service" / "app", ignore=_ignorar)
    return workdir


def entorno_limpio(**extra) -> dict:
    """Entorno para un subproceso del servidor sin heredar nada que apunte a la base real o a otro checkout."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("DATABASE_URL", "DB_PATH", "DATA_DIR", "PYTHONPATH", "AUTH_SECRET_KEY", "ENV")}
    env["DATABASE_URL"] = ""
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(extra)
    return env
