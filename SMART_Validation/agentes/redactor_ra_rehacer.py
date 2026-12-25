"""Redactor del RA: lo que se rehace de lo que la consolidacion senala. Una exclusion senalada vuelve a una tanda de repesca dirigida (el
requisito necesita un riesgo propio); un control real que una fila ignora se juzga con la lectura de residuales y, si se sostiene, lo escribe
el codigo en la fila. El modelo no escribe texto en ninguno de los dos casos fuera de lo que ya pasa por la verificacion de una tanda.
Funciones puras (las llamadas, la reserva y la base son del trabajador). Ninguna registra ni copia texto en un error.
"""
from . import redactor_base_almacen as alm, redactor_frs_tandas as frs_ta

MOTIVO_DIRIGIDA = "lectura_exclusion"


def _urs(fila: dict) -> list:
    return [u for u in alm.campos_vigentes_de(fila).get("urs") or [] if isinstance(u, str)]


def senalada(fila: dict) -> bool:
    return any(a.get("c") == "exclusion_indebida" for a in (fila.get("campos") or {}).get("consolidacion") or [])


# ── A: la exclusion senalada ─────────────────────────────────────────────

def exclusiones_de(filas: list, urs_id: str) -> list:
    """Las exclusiones todavia propuestas y senaladas que traen ese requisito."""
    return [f for f in filas or [] if f.get("clase") == "exclusion" and f.get("estado") == "propuesto" and urs_id in _urs(f) and senalada(f)]


def filas_con_riesgo(filas: list, urs_id: str) -> set:
    return {f["id"] for f in filas or [] if f.get("clase") == "riesgo" and f.get("estado") != "descartado" and urs_id in _urs(f)}


def tanda_dirigida(urs_id: str, paquete: dict, plan: list, ya_cubierto: bool) -> dict:
    """Una tanda de repesca para ese requisito solo, marcada: la corre la consolidacion, no el bucle de tandas."""
    (tanda,) = frs_ta.repesca([{"id": urs_id}], paquete, plan)
    return {**tanda, "ronda": 1, "sin_marcadores": True, "dirigida": True, "motivos": {urs_id: [MOTIVO_DIRIGIDA]},
            "cubiertos": [urs_id] if ya_cubierto else []}


def campos_sin_la_exclusion(fila: dict, urs_id: str, quedan_senalados: set):
    """None si la exclusion se queda sin requisitos (se descarta); si no, sus campos sin ese requisito (y sin el aviso, si ningun otro
    requisito suyo sigue senalado)."""
    resto = [u for u in fila["campos"]["urs"] if u != urs_id]
    if not resto:
        return None
    campos = {**fila["campos"], "urs": resto}
    if not quedan_senalados & set(resto):
        campos["consolidacion"] = [a for a in campos.get("consolidacion") or [] if a.get("c") != "exclusion_indebida"]
    return campos
