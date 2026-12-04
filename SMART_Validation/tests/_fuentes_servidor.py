"""Texto del servidor para las pruebas que lo leen como fuente.

Hoy el servidor es `server.py` mas, a medida que se ordene (etapa 2), los modulos del paquete `sv/`.
`fuente_servidor()` los devuelve juntos para que las guardias estaticas (sinks peligrosos, ausencia de
subproceso) sigan mirando TODO el codigo del servidor y no solo `server.py`.
"""
from pathlib import Path

SV_DIR = Path(__file__).resolve().parent.parent
SERVER_PY = SV_DIR / "server.py"
PAQUETE_SV = SV_DIR / "sv"


def archivos_servidor() -> list:
    """`server.py` y todos los .py de `sv/` (recursivo), en orden estable."""
    archivos = [SERVER_PY]
    if PAQUETE_SV.is_dir():
        archivos += sorted(p for p in PAQUETE_SV.rglob("*.py") if "__pycache__" not in p.parts)
    return archivos


def fuente_servidor() -> str:
    """Todo el texto del servidor junto: `server.py` primero, despues `sv/**/*.py`."""
    return "\n".join(p.read_text(encoding="utf-8") for p in archivos_servidor())
