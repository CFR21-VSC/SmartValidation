"""Redactor de FRS: lector del URS guardado. Funcion pura sobre el JSON del documento (no sobre el resumen del motor, que solo da ids).

Lee, con las funciones de lectura del URS (que se importan sin editarlas), cada requisito en alcance con su grupo, texto, fuente, tipo
(M|D), criticidad y los pasos del mapa que cita. Un requisito con tipo o criticidad ilegibles va a `sin_dato` y no entra: no se
inventa un valor que el FRS despues heredaria. Un id repetido se queda con el primero. Nunca lanza con un documento raro.
"""
import re

from . import redactor_urs_documento as udo

RE_ID_URS = re.compile(r"URS(?:-NF)?-\d{3,4}", re.ASCII)
RE_PASO_MAPA = re.compile(r"\bMapa\s+(P\d{1,3})\b", re.ASCII)
_RE_GAMP = re.compile(r"GAMP\s*([345])\b", re.IGNORECASE)


def _vacio() -> dict:
    return {"codigo": "", "version": "", "gamp": "", "requisitos": [], "fuera_de_alcance": [], "sin_dato": [], "repetidos": 0}


def urs_de_documento(doc) -> dict:
    """{"codigo", "version", "gamp": "3|4|5|", "requisitos": [{"id","clase","grupo","texto","fuente","tipo","criticidad","mapa"}],
    "fuera_de_alcance": [ids], "sin_dato": [ids], "repetidos": n}, en orden de aparicion."""
    salida = _vacio()
    if not isinstance(doc, dict):
        return salida
    try:
        d = doc.get("document") if isinstance(doc.get("document"), dict) else {}
        salida["codigo"] = udo._txt(d.get("code"))[:80]
        salida["version"] = udo._txt(d.get("version"))[:20]
        m = _RE_GAMP.search(udo._txt(d.get("gampCategory")))
        salida["gamp"] = m.group(1) if m else ""
        vistos = set()
        for _sec, fila, grupo, es_fuera in udo._recorrer(doc):
            ident = udo._txt(fila[0]).upper()
            if ident in vistos:
                salida["repetidos"] += 1
                continue
            vistos.add(ident)
            if es_fuera:
                salida["fuera_de_alcance"].append(ident)
                continue
            tipo = udo._txt(fila[3]).upper() if len(fila) > 3 else ""
            crit = udo._criticidad_de_celda(fila[4]) if len(fila) > 4 else ""
            texto = udo._txt(fila[2]) if len(fila) > 2 else ""
            if tipo not in ("M", "D") or not crit or not texto:
                salida["sin_dato"].append(ident)
                continue
            fuente = udo._txt(fila[1]) if len(fila) > 1 else ""
            salida["requisitos"].append({
                "id": ident, "clase": "no_funcional" if ident.startswith("URS-NF-") else "funcional",
                "grupo": udo._RE_PREFIJO_GRUPO.sub("", grupo).strip() if grupo else "", "texto": texto, "fuente": fuente,
                "tipo": tipo, "criticidad": crit, "mapa": list(dict.fromkeys(RE_PASO_MAPA.findall(fuente)))})
    except Exception:
        return _vacio()
    return salida


def ids_en_alcance(urs: dict) -> list:
    return [r["id"] for r in urs.get("requisitos") or []]


def por_id(urs: dict) -> dict:
    return {r["id"]: r for r in urs.get("requisitos") or []}
