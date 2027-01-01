"""IRA: reglas fijas de puntaje de un componente de la ficha. Funciones puras; el nivel lo da la escala unica (riesgo.clasificar_riesgo).

S sale de los datos que guarda el componente, de la prueba de restauracion del respaldo y de si detiene el proceso; P inicial, del tipo
(catalogo); D inicial es 3. El residual baja P un paso con redundancia (piso 1) y fija D segun la forma de detectar la falla.
"""
import functools
import json
import os

from . import redactor_base_autoverificar as ab, versiones

RUTA_CATALOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_ira_catalogo.json")
D_INICIAL = 3
_D_RESIDUAL = {"aviso_automatico": 1, "revision_periodica": 2, "no_se_nota": 3}
_PROFUNDIDAD = {"BAJO": "basica", "MEDIO": "estandar", "ALTO": "exhaustiva"}


@functools.lru_cache(maxsize=1)
def catalogo() -> dict:
    """El catalogo de textos, probabilidades y evidencias (no se modifica: es compartido)."""
    with open(RUTA_CATALOGO, encoding="utf-8") as f:
        return json.load(f)


def huella_catalogo() -> str:
    with open(RUTA_CATALOGO, encoding="utf-8") as f:
        return versiones.huella_texto(f.read())


def severidad(comp: dict, restauracion: str) -> tuple:
    """(valor, clave del motivo). `restauracion`: respaldo.restauracion_probada («si» o «no»)."""
    if comp["guarda_datos_gxp"] == "si":
        return (5, "datos_sin_restauracion") if restauracion == "no" else (4, "datos")
    if comp["detiene_proceso"] == "si":
        return 3, "detiene_proceso"
    return 2, "resto"


def detecciones(comp: dict) -> tuple:
    """(D inicial, D residual)."""
    return D_INICIAL, _D_RESIDUAL[comp["deteccion_falla"]]


def calcular(comp: dict, restauracion: str, catalogo: dict) -> dict:
    """{S, motivo, P, D, Pres, Dres, RI, nivel, RR, nivel_residual, profundidad}. La profundidad sale del nivel inicial."""
    s, motivo = severidad(comp, restauracion)
    p = catalogo["tipos"][comp["tipo"]]["p"]
    d, dres = detecciones(comp)
    pres = max(1, p - 1) if comp["redundancia"] == "si" else p
    clasificar = ab.riesgo().clasificar_riesgo
    inicial, residual = clasificar(s, p, d, "v2"), clasificar(s, pres, dres, "v2")
    return {"S": s, "motivo": motivo, "P": p, "D": d, "Pres": pres, "Dres": dres, "RI": inicial["indice"], "nivel": inicial["nivel"],
            "RR": residual["indice"], "nivel_residual": residual["nivel"], "profundidad": _PROFUNDIDAD[inicial["nivel"]]}
