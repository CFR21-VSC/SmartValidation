"""Redactor de FRS: lector del URS guardado. Funcion pura sobre el JSON del documento (no sobre el resumen del motor, que solo da ids).

Lee, con las funciones de lectura del URS (que se importan sin editarlas), cada requisito en alcance con su grupo, texto, fuente, tipo
(M|D), criticidad y los pasos del mapa que cita. Un requisito con tipo o criticidad ilegibles va a `sin_dato` y no entra: no se
inventa un valor que el FRS despues heredaria. Un id repetido se queda con el primero. Nunca lanza con un documento raro.
"""
import re

from . import mapeador_refs as refs, redactor_afirmaciones as af, redactor_urs_documento as udo

RE_ID_URS = re.compile(r"URS(?:-NF)?-\d{3,4}", re.ASCII)
RE_PASO_MAPA = re.compile(r"\bMapa\s+(P\d{1,3})\b", re.ASCII)   # legado: solo pasos sin prefijo
_RE_GAMP = re.compile(r"GAMP\s*([345])\b", re.IGNORECASE)
# una pieza de manual de la columna «Fuente»: «MAN §4.2 (pág. 37)», «MAN §4.2», «MAN pág. 37» o «MAN»
_RE_PIEZA_MANUAL = re.compile(r"^(?P<sigla>.+?)(?: §(?P<sec>\d[\d.]*))?(?: \(pág\. (?P<p1>\d+)\)| pág\. (?P<p2>\d+))?$")


def leer_pieza_manual(pieza: str, documentos: list) -> tuple:
    """(sigla, [documentos de esa sigla], seccion|None, pagina|None) de una pieza de la columna «Fuente»; sin documento de esa sigla, la
    lista va vacia."""
    m = _RE_PIEZA_MANUAL.match(pieza)
    if m is None:
        return "", [], None, None
    sigla = m.group("sigla")
    return sigla, [d for d in documentos if str(d.get("sigla")) == sigla], m.group("sec"), m.group("p1") or m.group("p2")


def seccion_y_pagina(item: dict) -> tuple:
    """(seccion|None, pagina|None) de un item del levantamiento, como las escribe la columna «Fuente»."""
    m = udo._RE_SECCION.match(item.get("seccion") or "")
    p = item.get("pagina")
    return (m.group(1) if m else None), (str(p) if isinstance(p, int) and not isinstance(p, bool) else None)


def items_de_fuente(fuente, documentos: list) -> list:
    """Los refs de todos los items «usa» que la columna «Fuente» de un URS puede estar citando (aunque sean varios): los que coinciden con la
    seccion y la pagina de la cita, o con la que la cita traiga. Si ninguno coincide con las dos, los que coinciden con alguna. Una cita sin
    seccion ni pagina, o que no es de un manual del paquete, no trae items."""
    salida = []
    for pieza in (x.strip() for x in str(fuente or "").split(" | ")):
        if pieza.startswith(("Mapa ", "Ficha: ")):
            continue
        _sigla, mios, sec, pag = leer_pieza_manual(pieza, documentos)
        if sec is None and pag is None:
            continue
        datos = [(i["ref"], seccion_y_pagina(i)) for d in mios for i in d["items"] if i.get("decision") == "usa"]
        refs_ = [r for r, (s, p) in datos if (sec is None or s == sec) and (pag is None or p == pag)]
        if not refs_ and sec is not None and pag is not None:
            refs_ = [r for r, (s, p) in datos if s == sec or p == pag]
        salida += [r for r in refs_ if r not in salida]
    return salida


def _pasos_citados(fuente: str) -> list:
    """Pasos que cita la columna «Fuente»: los del PR1 con su id sin prefijo («P7», como siempre) y los de otro proceso calificados
    («PR2.P7»). Una cita «Mapa PR1 P7» es lo mismo que «Mapa P7»."""
    salida = []
    for canonica in refs.canonicas_de_texto(fuente):
        proceso, paso = refs.partes(canonica)
        salida.append(paso if proceso == "PR1" else canonica)
    return salida


def _vacio() -> dict:
    return {"codigo": "", "version": "", "gamp": "", "requisitos": [], "fuera_de_alcance": [], "sin_dato": [], "repetidos": 0, "puntos_abiertos": []}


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
                "tipo": tipo, "criticidad": crit, "mapa": _pasos_citados(fuente)})
        salida["puntos_abiertos"] = _puntos_abiertos(doc)
    except Exception:
        return _vacio()
    return salida


def _puntos_abiertos(doc: dict) -> list:
    """[{texto, fuente}]: las filas de la tabla «PUNTOS ABIERTOS» del URS guardado (lo que las fuentes dejan abierto y el URS no resuelve)."""
    out = []
    for sec in doc.get("secciones") or []:
        if isinstance(sec, dict) and udo._txt(sec.get("titulo")) == af.TITULO_PUNTOS:
            for f in sec.get("filas") or []:
                if isinstance(f, list) and len(f) >= 2 and udo._txt(f[0]):
                    out.append({"texto": udo._txt(f[0]), "fuente": udo._txt(f[1])})
    return out


def ids_en_alcance(urs: dict) -> list:
    return [r["id"] for r in urs.get("requisitos") or []]


def por_id(urs: dict) -> dict:
    return {r["id"]: r for r in urs.get("requisitos") or []}
