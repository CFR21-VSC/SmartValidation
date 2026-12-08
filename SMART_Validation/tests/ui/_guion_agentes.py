"""Escribe el guion del proveedor simulado y la descripcion de prueba para las pruebas de interfaz.
Uso: _guion_agentes.py <ruta_guion> <ruta_descripcion> [--xss | --vacio | --humano]
El guion es la lista de una salida valida del clasificador (la de test_agentes_clasificador.py); con --xss el
fundamento de cada respuesta lleva una etiqueta HTML y la cita de Q1 es un fragmento de la descripcion con otra etiqueta,
para comprobar que la interfaz las muestra como texto; con --vacio el guion es una lista vacia (la primera llamada falla); con --humano la respuesta de Q2 queda sin dato y la corrida
resulta en «requiere_humano» (derivacion, sin categoria propuesta)."""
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
CITA_XSS = "<img src=x onerror=window.__xss=1> y registros de existencias"   # va en la descripcion y como cita de Q1


def main(argv):
    if len(argv) < 3:
        print("uso: _guion_agentes.py <ruta_guion> <ruta_descripcion> [--xss]", file=sys.stderr)
        return 2
    salida = salida_buena(arbol_gamp.cargar_guia())
    descripcion = DESCRIPCION
    if "--xss" in argv[3:]:
        descripcion = DESCRIPCION + " Detalle: " + CITA_XSS + " de cada deposito."
        for fila in salida["respuestas"]:
            fila["fundamento"] = XSS
            if fila["pregunta_id"] == "Q1":
                fila["cita"] = CITA_XSS
    if "--humano" in argv[3:]:
        for fila in salida["respuestas"]:
            if fila["pregunta_id"] == "Q2":
                fila.update({"opcion": "sin_dato", "cita": ""})
    if "--vacio" in argv[3:]:
        salida = None   # guion vacio: el proveedor simulado falla en la primera llamada
    with open(argv[1], "w", encoding="utf-8") as f:
        json.dump([] if salida is None else [salida], f, ensure_ascii=False)
    with open(argv[2], "w", encoding="utf-8") as f:
        f.write(descripcion)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
