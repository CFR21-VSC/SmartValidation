"""Redactor del RA: tandas «un URS, una tanda», contexto por tanda y cobertura que cuenta riesgo o exclusion. Funciones puras.

La particion y su verificacion son las del FRS (se reexportan, no se copian). Un URS en alcance queda cubierto si lo cita un riesgo vivo
o una exclusion viva con motivo escrito: un marcador sin editar («Requisito sin riesgo propuesto...») no cubre. Lo no cubierto se repesca.
Nada de este modulo copia texto de las fuentes a un mensaje de error.
"""
from . import redactor_frs_tandas as frs_ta, redactor_urs_fuentes as fu

particionar = frs_ta.particionar
verificar_particion = frs_ta.verificar_particion
urs_de_tanda = frs_ta.urs_de_tanda

CONTEXTO_MAX_CAR = frs_ta.CONTEXTO_MAX_CAR      # 12000
TOPE_SIN_RIESGO = 200
TEXTO_MARCADOR = "Requisito sin riesgo propuesto: escribí el motivo de la exclusión o descartá este ítem."


def contexto_de_tanda(tanda: dict, paquete: dict) -> dict:
    """{"items", "pasos", "interfaces", "roles", "frs": [FRS-id que trazan URS de la tanda], "funciones": [ref], "gaps": [GAP-id]}.
    Los items, pasos, interfaces y roles son los del FRS (tope CONTEXTO_MAX_CAR en los items); las funciones del HLRA son las que el grupo
    o los URS de la tanda nombran; los gaps, todos los del HLRA (solo ids)."""
    base = frs_ta.contexto_de_tanda(tanda, paquete)
    items = set(tanda.get("items") or [])
    frs = [r["id"] for r in (paquete.get("frs") or {}).get("requisitos") or [] if items & set(r.get("urs") or [])]
    texto = fu._norm(" ".join([tanda.get("grupo") or ""] + [(r.get("texto") or "") for r in urs_de_tanda(tanda, paquete)]))
    hlra = paquete.get("hlra") or {}
    funciones = [f["ref"] for f in hlra.get("funciones") or [] if fu._norm(f.get("funcion")) and fu._norm(f.get("funcion")) in texto]
    gaps = [g["id"] for g in hlra.get("gaps") or []]
    return {"items": base["items"], "pasos": base["pasos"], "interfaces": base["interfaces"], "roles": base["roles"],
            "frs": list(dict.fromkeys(frs)), "funciones": list(dict.fromkeys(funciones)), "gaps": list(dict.fromkeys(gaps))}


def _urs_de_fila(fila: dict) -> list:
    u = (fila.get("campos") or {}).get("urs")
    return [x for x in u if isinstance(x, str)] if isinstance(u, list) else []


def _exclusion_escrita(fila: dict) -> bool:
    """Una exclusion cubre si tiene un motivo que no es el marcador; un marcador solo cuenta si la persona lo edito."""
    texto = fila.get("texto")
    if not isinstance(texto, str) or not texto.strip() or texto.strip() == TEXTO_MARCADOR:
        return False
    if (fila.get("campos") or {}).get("marcador"):
        return bool(fila.get("editado")) or fila.get("estado") == "editado"
    return True


def cubiertos(filas: list) -> set:
    """URS citados por un riesgo vivo o por una exclusion viva y escrita (estado distinto de «descartado»)."""
    out = set()
    for f in filas or []:
        if not isinstance(f, dict) or f.get("estado") == "descartado":
            continue
        if f.get("clase") == "riesgo" or (f.get("clase") == "exclusion" and _exclusion_escrita(f)):
            out.update(_urs_de_fila(f))
    return out


def _sin_cubrir(filas: list, paquete: dict) -> list:
    hechos = cubiertos(filas)
    return [r for r in paquete["urs"].get("requisitos") or [] if r["id"] not in hechos]


def cobertura(filas: list, paquete: dict) -> dict:
    """{"urs_sin_riesgo": [{"id"}] (a lo sumo 200), "total_sin_riesgo", "exclusiones": vivas y escritas, "marcadores_sin_motivo": vivos}."""
    sin = _sin_cubrir(filas, paquete)
    vivas = [f for f in filas or [] if isinstance(f, dict) and f.get("clase") == "exclusion" and f.get("estado") != "descartado"]
    return {"urs_sin_riesgo": [{"id": r["id"]} for r in sin[:TOPE_SIN_RIESGO]], "total_sin_riesgo": len(sin),
            "exclusiones": sum(1 for f in vivas if _exclusion_escrita(f)),
            "marcadores_sin_motivo": sum(1 for f in vivas if not _exclusion_escrita(f))}


def repesca(filas: list, paquete: dict, tandas: list) -> list:
    """Tandas «R01»... solo con los URS en alcance que ni un riesgo ni una exclusion escrita cubren (mismas reglas que el FRS)."""
    return frs_ta.repesca([{"id": r["id"]} for r in _sin_cubrir(filas, paquete)], paquete, tandas)
