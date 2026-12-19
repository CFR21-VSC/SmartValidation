"""Funciones de lectura del motor de coherencia (analytics-service/app), cargadas una sola vez.

El servidor ya carga el motor como `smart_motor`; si no esta (pruebas sueltas) se carga igual desde la carpeta
hermana. Se usan `lector.leer` (registros por esquema), `identificadores`, `riesgo` y `alcance`: el tablero lee
los documentos EXACTAMENTE como los lee el motor, no con otra logica.
"""
import importlib
import importlib.util
import os
import sys
import threading

_LOCK = threading.Lock()
_MODS = None


def _carpeta():
    aqui = os.path.dirname(os.path.abspath(__file__))
    raiz = os.path.dirname(aqui)            # SMART_Validation/
    for cand in (os.path.join(raiz, "analytics-service"), os.path.join(os.path.dirname(raiz), "analytics-service")):
        if os.path.isfile(os.path.join(cand, "app", "motor.py")):
            return cand
    return None


def cargar():
    """Devuelve un objeto con .lector, .ident, .riesgo, .alcance (o lanza RuntimeError si no hay motor)."""
    global _MODS
    if _MODS is not None:
        return _MODS
    with _LOCK:
        if _MODS is not None:
            return _MODS
        nombre = "smart_motor"
        if nombre not in sys.modules:
            carpeta = _carpeta()
            if not carpeta:
                raise RuntimeError("No se encontro el motor de analisis (analytics-service/app).")
            paquete = os.path.join(carpeta, "app")
            spec = importlib.util.spec_from_file_location(
                nombre, os.path.join(paquete, "__init__.py"), submodule_search_locations=[paquete])
            mod = importlib.util.module_from_spec(spec)
            sys.modules[nombre] = mod
            try:
                spec.loader.exec_module(mod)
            except Exception:
                sys.modules.pop(nombre, None)
                raise

        class _M:
            lector = importlib.import_module(nombre + ".lector")
            ident = importlib.import_module(nombre + ".identificadores")
            riesgo = importlib.import_module(nombre + ".riesgo")
            alcance = importlib.import_module(nombre + ".alcance")
            documentos = importlib.import_module(nombre + ".documentos")
        _MODS = _M
        return _MODS
