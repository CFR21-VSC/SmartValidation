"""Proveedor simulado con demora controlada, solo para pruebas de carrera de servidores reales.

`instalar()` envuelve ProveedorSimulado.pedir: si LECTOR_PRUEBA_ENTRADAS esta definida anota una linea por llamada que entra,
y si LECTOR_PRUEBA_PUERTA esta definida espera (hasta 90 s) a que exista ese archivo antes de contestar. Sin esas variables
no cambia nada. No toca codigo del producto: se aplica desde un lanzador que vive en tests/."""
import os
import time


def instalar():
    from agentes import proveedor as P
    original = P.ProveedorSimulado.pedir

    def pedir(self, **kw):
        entradas = os.environ.get("LECTOR_PRUEBA_ENTRADAS", "").strip()
        puerta = os.environ.get("LECTOR_PRUEBA_PUERTA", "").strip()
        if entradas:
            with open(entradas, "a", encoding="utf-8") as f:
                f.write("x\n")
        if puerta:
            limite = time.time() + 90
            while not os.path.exists(puerta) and time.time() < limite:
                time.sleep(0.05)
        return original(self, **kw)

    P.ProveedorSimulado.pedir = pedir
