"""Redactor del RA: citas del RA al FRS que quedaron viejas. El RA guarda en `frsReferencia` con que requisitos del FRS se redacto (id,
URS de origen y huella); aca se compara con el FRS vigente: un id citado que ya no existe, o cuyo texto o URS de origen cambio, queda
desactualizado. Sin referencia guardada (un RA anterior o escrito a mano) solo se puede saber si el id existe. «Guardar igual» deja el
id y la huella vigente en `autoverificacion_aceptada`: si el FRS vuelve a cambiar ese requisito, se avisa otra vez. Funciones puras; solo
salen ids y codigos.
"""
import copy
import hashlib
import json
import re

from . import redactor_base_autoverificar as ab, redactor_frs_documento as fdoc

CODIGO = "cita_frs_desactualizada"
CLAVE = "frsReferencia"
_RE_FRS = re.compile(r"(?<![A-Za-z0-9])FRS(?:-IF)?-\d{2,4}(?![A-Za-z0-9])")
_COLUMNAS_DE_FILA = ("peligro", "control", "mitigacion", "origen")


def requisitos_de(frs_doc) -> list:
    return fdoc.frs_de_documento(frs_doc)["requisitos"] if isinstance(frs_doc, dict) else []


def _huella(req: dict) -> str:
    dato = [sorted(req.get("urs") or []), " ".join(str(req.get("texto") or "").split())]
    return hashlib.sha256(json.dumps(dato, ensure_ascii=False).encode("utf-8", "replace")).hexdigest()[:16]


def _orden(ident: str) -> tuple:
    prefijo, numero = ident.rsplit("-", 1)
    return prefijo, int(numero)


def citados(doc) -> list:
    """Ids FRS que nombran las filas de la matriz FMEA y la tabla de exclusiones del RA."""
    textos = []
    secciones = doc.get("secciones") if isinstance(doc, dict) else None
    for s in secciones if isinstance(secciones, list) else []:
        if not isinstance(s, dict) or not (s.get("tipo") == "tabla-fmea" or s.get("exclusionesRiesgo")):
            continue
        for f in s.get("filas") if isinstance(s.get("filas"), list) else []:
            if isinstance(f, dict):
                textos += [f[k] for k in _COLUMNAS_DE_FILA if isinstance(f.get(k), str)]
            elif isinstance(f, list):
                textos += [ab.generico()._texto_celda(c) for c in f]
    return sorted({i for t in textos for i in _RE_FRS.findall(t.upper())}, key=_orden)


def referencia(doc, requisitos) -> dict:
    """Lo que el RA guarda de los requisitos que cita, tal como estan hoy."""
    vigentes = {r["id"]: r for r in requisitos or []}
    return {"revision": None, "requisitos": [{"id": i, "urs": sorted(vigentes[i].get("urs") or []), "huella": _huella(vigentes[i])}
                                             for i in citados(doc) if i in vigentes]}


def con_revision(doc: dict, revisiones: dict) -> dict:
    """El RA armado con la revision del FRS contra la que se redacto (la que leyo el trabajo)."""
    ref, rev = doc.get(CLAVE), (revisiones or {}).get("FRS")
    return {**doc, CLAVE: {**ref, "revision": rev}} if isinstance(ref, dict) else doc


def desactualizadas(doc, requisitos) -> list:
    """[(id, huella vigente o «» si ya no existe)] de las citas que ya no corresponden al FRS vigente."""
    vigentes = {r["id"]: r for r in requisitos or []}
    ref = doc.get(CLAVE) if isinstance(doc, dict) else None
    guardadas = ref.get("requisitos") if isinstance(ref, dict) else None
    antes = {x.get("id"): x.get("huella") for x in (guardadas if isinstance(guardadas, list) else []) if isinstance(x, dict)}
    out = []
    for i in citados(doc):
        if i not in vigentes:
            out.append((i, ""))
        elif i in antes and antes[i] != _huella(vigentes[i]):
            out.append((i, _huella(vigentes[i])))
    return out


def pendientes(doc, requisitos) -> list:
    """Las desactualizadas sobre las que todavia no hay una decision «Guardar igual» registrada para ese estado del FRS."""
    registro = doc.get(ab.CLAVE_ACEPTADOS) if isinstance(doc, dict) else None
    decididas = {(x.get("donde"), x.get("huella")) for x in (registro if isinstance(registro, list) else [])
                 if isinstance(x, dict) and x.get("codigo") == CODIGO}
    return [(i, h) for i, h in desactualizadas(doc, requisitos) if (i, h) not in decididas]


def asentar(doc: dict, lista: list, fecha: str) -> dict:
    """El documento con la decision registrada; no toca ninguna otra cosa."""
    previas = [x for x in (doc.get(ab.CLAVE_ACEPTADOS) or []) if isinstance(x, dict)]
    ids = {i for i, _h in lista}
    previas = [x for x in previas if not (x.get("codigo") == CODIGO and x.get("donde") in ids)]
    nuevas = [{"codigo": CODIGO, "donde": i, "fecha": fecha, "huella": h} for i, h in lista]
    return {**copy.deepcopy(doc), ab.CLAVE_ACEPTADOS: previas + nuevas}
