"""Redactor del RA, T7: lo calculable lo calcula el codigo. Nivel inicial y residual con la unica funcion de escala del motor
(`riesgo.clasificar_riesgo`, escala v2); el residual solo baja con un control existente citado o con una mitigacion que la persona acepto
(una mitigacion propuesta y no aceptada no baja nada). La mitigacion que todavia no baja el residual tiene ademas un residual esperado. Funciones puras; ninguna lanza ni copia texto."""
from . import redactor_base_autoverificar as ab, redactor_frs_urs as fu_urs, redactor_ra_control as ctl, redactor_ra_pisos as pisos, redactor_ra_prioridad as prio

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


_existe, control_citado = ctl.origen_existe, ctl.control_citado       # la unica definicion de «control citado y respaldado» esta en el modulo hoja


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
    """{"RI","nivel","RR","nivel_residual","Pres","Dres","respaldo","prioridad","prioridad_residual"} (la prioridad GAMP 5, aparte del RR). RI = S x P x D y RR = S x Pres x Dres; ambos niveles salen de
    `clasificar_riesgo(..., "v2")`. Con un valor ilegible los niveles y los indices quedan en None."""
    v = valores(item)
    respaldo = _respaldo(item, paquete)
    Pres, Dres = _residual(v, respaldo)
    clasificar = ab.riesgo().clasificar_riesgo
    inicial, residual = clasificar(v["S"], v["P"], v["D"], "v2"), clasificar(v["S"], Pres, Dres, "v2")
    indebido = {}
    if respaldo != "ninguno":       # lo elegido no se cambia: se informa lo que el control no permite (al guardar sale el hallazgo, con salida)
        indebido = ctl.recorte((item or {}).get("texto"), _vigente(item, "control"), {"P": v["P"], "D": v["D"], "Pres": Pres, "Dres": Dres},
                               respaldo == "control", mitigacion_aceptada(item),
                               ctl.textos_de_urs(((item or {}).get("campos") or {}).get("urs"), paquete),
                               ctl.deteccion_leida((item or {}).get("campos"), _vigente(item, "control")))[0]
    return {"indebido": indebido, "RI": inicial["indice"], "nivel": inicial["nivel"], "RR": residual["indice"], "nivel_residual": residual["nivel"],
            "Pres": Pres, "Dres": Dres, "respaldo": respaldo,
            "prioridad": prio.prioridad(v["S"], v["P"], v["D"]), "prioridad_residual": prio.prioridad(v["S"], Pres, Dres)}


def esperado(item: dict, paquete: dict) -> dict:
    """{"PresEsperado","DresEsperado","RREsperado","nivelEsperado"} de una mitigacion escrita en la fila que todavia no baja el residual:
    preventiva baja un paso la probabilidad; detectiva o de aviso automatico deja la deteccion en 2. Si no corresponde, {}."""
    if not mitigacion_aceptada(item):
        return {}
    v = valores(item)
    Pres, Dres = residual_efectivo(item, paquete)
    if (Pres, Dres) != (v["P"], v["D"]) or None in (_entero(v["S"]), _entero(Pres), _entero(Dres)):
        return {}
    preventivo, detectivo, automatico = ctl.tipos_de_control(_vigente(item, "mitigacion"))
    P = max(1, Pres - 1) if preventivo else Pres
    D = min(Dres, 2) if detectivo or automatico else Dres        # una mitigacion nunca llega a D = 1: eso pide un control citado
    r = ab.riesgo().clasificar_riesgo(v["S"], P, D, "v2")
    return {"PresEsperado": P, "DresEsperado": D, "RREsperado": r["indice"], "nivelEsperado": r["nivel"]}


def S_sugerida(item: dict, paquete: dict):
    """Severidad sugerida desde la mayor criticidad heredada de los URS que cita (CRITICO 4, ALTO 3, MEDIO 2), nunca menor que el piso del tema;
    None si no hay ni una ni otro. Solo sugiere."""
    try:
        por_id = fu_urs.por_id(paquete["urs"])
        s = [_S_POR_CRITICIDAD[(por_id.get(u) or {}).get("criticidad")] for u in (item.get("campos") or {}).get("urs") or []
             if (por_id.get(u) or {}).get("criticidad") in _S_POR_CRITICIDAD]
        piso = pisos.piso_de(item, paquete)
        return max(s + ([piso["piso"]] if piso else [])) if s or piso else None
    except Exception:      # noqa: BLE001
        return None
