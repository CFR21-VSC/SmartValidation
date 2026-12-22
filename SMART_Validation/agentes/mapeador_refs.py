"""Referencia calificada de un paso del mapa: `PRn.Pm`. Sin prefijo es PR1, siempre (criterio permanente del diseno).

Modulo puro: no toca la base ni la red. Los ids de paso van de 1 a 999, como en el mapa."""
import re

RE_CITA_MAPA = re.compile(r"\bMapa\s+(?:(PR[1-9][0-9]{0,2})\s+)?(P[1-9][0-9]{0,2})\b", re.ASCII)
_RE_REF = re.compile(r"(?:(PR[1-9][0-9]{0,2})(?:\.|\s+))?(P[1-9][0-9]{0,2})", re.ASCII)


def canonica(ref):
    """'P7' -> 'PR1.P7'; 'PR2.P7' / 'PR2 P7' -> 'PR2.P7'; invalida -> None."""
    if not isinstance(ref, str):
        return None
    m = _RE_REF.fullmatch(ref.strip())
    return f"{m.group(1) or 'PR1'}.{m.group(2)}" if m else None


def partes(canonica_ref: str) -> tuple:
    proceso, paso = canonica_ref.split(".")
    return proceso, paso


def a_texto(canonica_ref: str, calificado: bool) -> str:
    """Lo que va en la columna «Fuente»: 'Mapa P7' o, calificado, 'Mapa PR2 P7'."""
    proceso, paso = partes(canonica_ref)
    return f"Mapa {proceso} {paso}" if calificado else f"Mapa {paso}"


def a_ref_interna(canonica_ref: str, calificado: bool) -> str:
    """La ref con la que el modelo y el paquete nombran el paso: 'P7' o, calificado, 'PR2.P7'."""
    return canonica_ref if calificado else partes(canonica_ref)[1]


def motivo_de_ref(ref, calificado: bool):
    """None si la ref es valida para el modo; si no, un motivo cerrado: ref_invalida, ref_ambigua (sin prefijo con 2+ procesos activos) o
    ref_calificada_sin_modo (con prefijo cuando hay un solo proceso: el modelo no debe usarlo)."""
    if canonica(ref) is None:
        return "ref_invalida"
    con_prefijo = ref.strip().startswith("PR")
    if calificado and not con_prefijo:
        return "ref_ambigua"
    if not calificado and con_prefijo:
        return "ref_calificada_sin_modo"
    return None


def canonicas_de_texto(texto) -> list:
    """Referencias canonicas citadas en un texto («Mapa P3», «Mapa PR2 P3»), sin repetir, en orden de aparicion."""
    if not isinstance(texto, str):
        return []
    return list(dict.fromkeys(f"{pr or 'PR1'}.{p}" for pr, p in RE_CITA_MAPA.findall(texto)))
