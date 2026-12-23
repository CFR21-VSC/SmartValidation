"""Redactor del RA, T7: lo calculable lo calcula el codigo. Nivel inicial y residual con la unica funcion de escala del motor
(`riesgo.clasificar_riesgo`, escala v2); el residual solo baja con un control existente citado o con una mitigacion que la persona acepto
(una mitigacion propuesta y no aceptada no baja nada). Funciones puras; ninguna lanza ni copia texto."""
from . import redactor_base_autoverificar as ab, redactor_frs_modelo as fm, redactor_frs_urs as fu_urs, redactor_ra_modelo as rm, redactor_urs_modelo as um

_CLAVES = ("S", "P", "D", "Pres", "Dres")
_S_POR_CRITICIDAD = {"CRITICO": 4, "ALTO": 3, "MEDIO": 2}


def _entero(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def valores(item: dict) -> dict:
    """{"S","P","D","Pres","Dres"}: lo confirmado por la persona o, si falta, lo que propuso el modelo (None si no hay ninguno)."""
    confirmado = (item or {}).get("confirmado") or {}
    campos = (item or {}).get("campos") or {}
    return {k: confirmado[k] if confirmado.get(k) is not None else campos.get(k + "_propuesta") for k in _CLAVES}


def _vigente(item: dict, clave: str) -> str:
    """Control o mitigacion con lo que la persona corrigio por encima de lo propuesto."""
    texto = ((item or {}).get("campos") or {}).get(clave)
    editados = ((item or {}).get("confirmado") or {}).get("campos")
    if isinstance(editados, dict) and isinstance(editados.get(clave), str):
        texto = editados[clave]
    return texto.strip() if isinstance(texto, str) else ""


def _existe(origen: dict, paquete: dict) -> bool:
    tipo, ref = origen.get("tipo"), origen.get("ref")
    if tipo not in rm.TIPOS_ORIGEN or not isinstance(ref, str) or not ref:
        return False
    if tipo == "manual":
        return ref in um._por_ref(paquete)
    if tipo == "mapa":
        return any(p.get("id") == ref for p in (paquete.get("mapa") or {}).get("pasos") or [])
    if tipo == "frs":
        return any(r.get("id") == ref for r in (paquete.get("frs") or {}).get("requisitos") or [])
    return fm._ficha_valor(paquete, ref) is not None


def control_citado(item: dict, paquete: dict) -> bool:
    """Control no vacio y al menos un origen de un tipo permitido que existe en el paquete."""
    try:
        return bool(_vigente(item, "control")) and any(isinstance(o, dict) and _existe(o, paquete) for o in item.get("origenes") or [])
    except Exception:      # noqa: BLE001
        return False


def mitigacion_aceptada(item: dict) -> bool:
    """La persona la acepto (`confirmado["mitigacion"] == "aceptada"`) y la mitigacion no esta vacia."""
    return ((item or {}).get("confirmado") or {}).get("mitigacion") == "aceptada" and bool(_vigente(item, "mitigacion"))


def _respaldo(item: dict, paquete: dict) -> str:
    if control_citado(item, paquete):
        return "control"
    return "mitigacion" if mitigacion_aceptada(item) else "ninguno"


def _residual(v: dict, respaldo: str):
    P, D, Pres, Dres = v["P"], v["D"], v["Pres"], v["Dres"]
    if respaldo == "ninguno" or None in (_entero(P), _entero(D)):
        return P, D
    Pres = P if _entero(Pres) is None else min(Pres, P)
    Dres = D if _entero(Dres) is None else min(Dres, D)
    if respaldo == "mitigacion" and D >= 2:
        Dres = max(Dres, 2)        # D=1 solo con un control citado: una mitigacion aceptada no lo alcanza
    return Pres, Dres


def residual_efectivo(item: dict, paquete: dict) -> tuple:
    """(Pres, Dres): sin control citado ni mitigacion aceptada, (P, D); con respaldo, no mayores que P y D."""
    return _residual(valores(item), _respaldo(item, paquete))


def calcular(item: dict, paquete: dict) -> dict:
    """{"RI","nivel","RR","nivel_residual","Pres","Dres","respaldo"}. RI = S x P x D y RR = S x Pres x Dres; ambos niveles salen de
    `clasificar_riesgo(..., "v2")`. Con un valor ilegible los niveles y los indices quedan en None."""
    v = valores(item)
    respaldo = _respaldo(item, paquete)
    Pres, Dres = _residual(v, respaldo)
    clasificar = ab.riesgo().clasificar_riesgo
    inicial, residual = clasificar(v["S"], v["P"], v["D"], "v2"), clasificar(v["S"], Pres, Dres, "v2")
    return {"RI": inicial["indice"], "nivel": inicial["nivel"], "RR": residual["indice"], "nivel_residual": residual["nivel"],
            "Pres": Pres, "Dres": Dres, "respaldo": respaldo}


def S_sugerida(item: dict, paquete: dict):
    """Severidad sugerida desde la mayor criticidad heredada de los URS que cita (CRITICO 4, ALTO 3, MEDIO 2); None si no hay. Solo sugiere."""
    try:
        por_id = fu_urs.por_id(paquete["urs"])
        s = [_S_POR_CRITICIDAD[(por_id.get(u) or {}).get("criticidad")] for u in (item.get("campos") or {}).get("urs") or []
             if (por_id.get(u) or {}).get("criticidad") in _S_POR_CRITICIDAD]
        return max(s) if s else None
    except Exception:      # noqa: BLE001
        return None
