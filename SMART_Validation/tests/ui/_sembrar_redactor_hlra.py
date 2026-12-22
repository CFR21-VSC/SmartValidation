"""Deja un proyecto de prueba listo para el redactor de HLRA, con datos inventados, usando la misma siembra que tests/test_redactor_hlra_rutas.py.
Uso: _sembrar_redactor_hlra.py <ruta_db> <project_id> <ruta_guion> [--con-hlra] [--vp-viejo] [--verif=parcial|error|sostenido] [--inyectar]
--con-hlra deja un HLRA ya guardado (el redactor lo informa como faltante); --vp-viejo deja un VP anterior al HLRA.
--verif=... agrega al guion la respuesta de la segunda lectura: `parcial` (el primer item con un fragmento sin respaldo y el segundo no sostenido),
`error` (el proveedor falla: todos quedan sin verificar) o `sostenido` (todos respaldados). --inyectar pone marcado HTML en el texto del primer item.
El guion (una salida de HLRA y, con --verif, la de la segunda lectura) se escribe en <ruta_guion>; el servidor de prueba usa un proveedor simulado."""
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(os.path.dirname(AQUI))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "tests"))
from _redactor_helper import salida_hlra, salida_verificador, sembrar_documento, sembrar_hlra  # noqa: E402


def main(argv):
    db, pid, guion = argv[1:4]
    banderas = set(argv[4:])
    verif = next((b.split("=", 1)[1] for b in banderas if b.startswith("--verif=")), None)
    salida = salida_hlra()
    if "--inyectar" in banderas:
        salida["alcance_incluido"][0]["texto"] = "Registro de muestras y control de acceso <img src=x onerror=window.__xss=1> del sistema"
    guion_verif = {"parcial": [salida_verificador(6, i1={"veredicto": "parcial", "motivo": "termino_de_otra_fuente", "fragmentos": ["control de acceso"]},
                                                   i2={"veredicto": "no_sostenido", "motivo": "contradice_la_fuente", "fragmentos": []})],
                   "error": [{"_error": "limite", "tokens_entrada": 10, "tokens_salida": 1}], "sostenido": [salida_verificador(6)]}.get(verif, [])
    s = SimpleNamespace(db_path=db, ruta_guion=Path(guion), guion=[salida] + guion_verif)
    sembrar_hlra(s, pid)
    if "--vp-viejo" in banderas:
        sembrar_documento(s, pid, "VP", {"docType": "VP", "title": "VP"}, actualizado=1.0)
    if "--con-hlra" in banderas:
        sembrar_documento(s, pid, "HLRA", {"docType": "HLRA", "title": "HLRA"}, actualizado=time.time())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
