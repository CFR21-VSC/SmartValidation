"""Escribe el guion del proveedor simulado y la descripcion de prueba para las pruebas de interfaz.
Uso: _guion_agentes.py <ruta_guion> <ruta_descripcion> [--xss]
El guion es la lista de una salida valida del clasificador (la de test_agentes_clasificador.py); con --xss el
fundamento de cada respuesta lleva una etiqueta HTML, para comprobar que la interfaz la muestra como texto."""
import json
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(os.path.dirname(AQUI))   # SMART_Validation/
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "tests"))
from agentes import arbol_gamp  # noqa: E402
from test_agentes_clasificador import DESCRIPCION, salida_buena  # noqa: E402

XSS = '<img src=x onerror="window.__xss=1">Texto con etiqueta'


def main(argv):
    if len(argv) < 3:
        print("uso: _guion_agentes.py <ruta_guion> <ruta_descripcion> [--xss]", file=sys.stderr)
        return 2
    salida = salida_buena(arbol_gamp.cargar_guia())
    if "--xss" in argv[3:]:
        for fila in salida["respuestas"]:
            fila["fundamento"] = XSS
    with open(argv[1], "w", encoding="utf-8") as f:
        json.dump([salida], f, ensure_ascii=False)
    with open(argv[2], "w", encoding="utf-8") as f:
        f.write(DESCRIPCION)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
