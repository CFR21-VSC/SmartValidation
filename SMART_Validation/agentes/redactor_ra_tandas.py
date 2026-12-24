"""Redactor del RA: tandas «un URS, una tanda», contexto por tanda y cobertura que cuenta riesgo o exclusion. Funciones puras.

La particion y su verificacion son las del FRS (se reexportan, no se copian). Un URS en alcance queda cubierto si lo cita un riesgo vivo
o una exclusion viva con motivo escrito: un marcador sin editar («Requisito sin riesgo propuesto...») no cubre. Lo no cubierto se repesca.
Nada de este modulo copia texto de las fuentes a un mensaje de error.
"""
import hashlib
import json

from . import redactor_base_modelo as bm, redactor_frs_tandas as frs_ta, redactor_urs_fuentes as fu, redactor_urs_modelo as um
from . import redactor_ra_control as ctl, redactor_urs_tandas as urs_ta

particionar = frs_ta.particionar
verificar_particion = frs_ta.verificar_particion
urs_de_tanda = frs_ta.urs_de_tanda

CONTEXTO_MAX_CAR = frs_ta.CONTEXTO_MAX_CAR      # 12000
TOPE_SIN_RIESGO = 200
TEXTO_MARCADOR = "Requisito sin riesgo propuesto: escribí el motivo de la exclusión o descartá este ítem."


def brechas(paquete: dict) -> list:
    """[{"id", "titulo"}] de lo que el RA tiene que tratar: las brechas del HLRA y los puntos abiertos del URS («PA-001» por su posicion)."""
    puntos = (paquete.get("urs") or {}).get("puntos_abiertos") or []
    return [{"id": g["id"], "titulo": g.get("titulo")} for g in (paquete.get("hlra") or {}).get("gaps") or []] + \
           [{"id": f"PA-{n:03d}", "titulo": p.get("texto")} for n, p in enumerate(puntos, 1)]


PAR_PALABRAS, PAR_SOLAPE = 2, 0.6      # el titulo de la brecha (corto) comparte su tema con el punto abierto (largo)


def raices(texto) -> frozenset:
    """Las palabras de contenido de un texto, recortadas a su raiz: para comparar de que trata, nunca para mostrar."""
    return frozenset(w[:5] for w in um._palabras_de_contenido(um._norm(str(texto or ""))) if len(w) > 2)


def pares_de_brechas(paquete: dict) -> dict:
    """{PA-id: GAP-id}: la brecha del HLRA y el punto abierto del URS que dicen lo mismo (uno a uno, el de mayor solape). Dos textos con cifras
    distintas no son el mismo; en la duda no se emparejan y cada uno se trata por separado."""
    todas = brechas(paquete)
    candidatos = []
    for g in [x for x in todas if not x["id"].startswith("PA-")]:
        for p in [x for x in todas if x["id"].startswith("PA-")]:
            a, b = raices(g["titulo"]), raices(p["titulo"])
            comunes = len(a & b)
            na, nb = um.cifras_de(str(g["titulo"] or "")), um.cifras_de(str(p["titulo"] or ""))
            if comunes >= PAR_PALABRAS and comunes / min(len(a), len(b)) >= PAR_SOLAPE and not (na and nb and na != nb):
                candidatos.append((-comunes / min(len(a), len(b)), -comunes, p["id"], g["id"]))
    pares = {}
    for _s, _c, pa, gap in sorted(candidatos):
        if pa not in pares and gap not in pares.values():
            pares[pa] = gap
    return pares


PALABRAS_PARA_RELACIONAR = 2


_ULTIMO = (None, None)        # (huella del URS y los documentos, reparto): se pide varias veces por tanda con el mismo paquete


def _sueltos(paquete: dict) -> tuple:
    global _ULTIMO
    huella = hashlib.sha256(json.dumps([paquete.get("urs"), paquete.get("documentos")], sort_keys=True, default=str).encode()).hexdigest()
    anterior = _ULTIMO
    if anterior[0] == huella:
        return anterior[1]
    resultado = _repartir_sueltos(paquete)
    _ULTIMO = (huella, resultado)
    return resultado


def _repartir_sueltos(paquete: dict) -> tuple:
    """({ref: id de tanda}, {id de tanda: tanda}): los items con un posible control que ninguna tanda muestra (su modulo no tiene requisitos),
    cada uno en la tanda cuyos URS mas comparten palabras con el, si entra en el tope del contexto. Sin relacion, no se suma."""
    tandas = particionar(paquete)
    items = {i["ref"]: i for d in paquete.get("documentos") or [] for i in d["items"] if i.get("decision") == "usa"}
    vistos, ocupado = set(), {}
    for t in tandas:
        refs = frs_ta.contexto_de_tanda(t, paquete)["items"]
        vistos.update(refs)
        ocupado[t["id"]] = sum(urs_ta._largo_item(items[r]) for r in refs)
    propias = {t["id"]: raices(" ".join(r.get("texto") or "" for r in urs_de_tanda(t, paquete))) for t in tandas}
    reparto = {}
    for ref, i in items.items():
        texto = f"{i.get('nombre') or ''}. {i.get('detalle') or ''}"
        if ref in vistos or not any(ctl.tipos_de_control(texto)):
            continue
        palabras, largo = raices(texto), urs_ta._largo_item(i)
        for n, tid in sorted(((len(palabras & p), tid) for tid, p in propias.items()), key=lambda x: (-x[0], x[1])):
            if n >= PALABRAS_PARA_RELACIONAR and ocupado[tid] + largo <= CONTEXTO_MAX_CAR:
                reparto[ref] = tid
                ocupado[tid] += largo
                break
    return reparto, {t["id"]: t for t in tandas}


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
    gaps = [g["id"] for g in brechas(paquete)]
    reparto, por_id = _sueltos(paquete)       # por los URS y no por el id: una repesca tiene otro id
    extra = [ref for ref, tid in reparto.items() if items & set(por_id[tid]["items"])]
    return {"items": base["items"] + [r for r in extra if r not in base["items"]], "pasos": base["pasos"], "interfaces": base["interfaces"], "roles": base["roles"],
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


def repesca_informada(filas: list, paquete: dict, tandas: list, progreso: list, ronda: int) -> list:
    """Tandas de repesca de la ronda `ronda` (1 o 2): lo no cubierto y, solo en la primera, lo cubierto que perdio un riesgo propio por
    descarte (se reintenta una vez). Cada tanda lleva el motivo (codigos) de cada requisito y deja los marcadores para el final."""
    pendientes = bm.descartes_pendientes(progreso, tandas)
    hechos = cubiertos(filas)
    pedir = [r["id"] for r in _sin_cubrir(filas, paquete)]
    if ronda == 1:
        pedir += [u for u in pendientes if u in hechos]
    salida = frs_ta.repesca([{"id": u} for u in pedir], paquete, tandas)
    for t in salida:
        t.update({"ronda": ronda, "sin_marcadores": True, "motivos": {u: list(pendientes[u]) for u in t["items"] if u in pendientes},
                  "cubiertos": [u for u in t["items"] if u in hechos]})
    return salida


def marcadores(filas: list, paquete: dict, tandas: list, hechas) -> list:
    """Marcadores de lo que se repesco (tandas informadas ya redactadas) y sigue sin cubrir, uno por requisito y solo si no tiene ya uno
    (descartado o no). Cada uno va en la ultima tanda que lo pidio."""
    ultima = {u: t for t in tandas if t.get("sin_marcadores") and t["id"] in hechas for u in t["items"]}
    hechos = cubiertos(filas)
    con_marcador = {u for f in filas or [] if (f.get("campos") or {}).get("marcador") for u in _urs_de_fila(f)}
    return [{"tanda": t["id"], "clase": "exclusion", "grupo": t["grupo"], "texto": TEXTO_MARCADOR, "origenes": [],
             "campos": {"urs": [u], "marcador": True}}
            for r in paquete["urs"].get("requisitos") or [] for u in [r["id"]]
            for t in [ultima.get(u)] if t is not None and u not in hechos and u not in con_marcador]
