"""Redactor de FRS: armado del documento por codigo. Funcion pura sobre lo aceptado por la persona.

El modelo solo aporto el texto de cada requisito y los URS que lo originan; aca el codigo hereda el tipo (M/D) y la criticidad de esos URS,
numera `FRS-NNN` y `FRS-IF-NNN` desde el inventario del pack (de a uno, sin saltos ni choques), escribe las filas de 5 celdas que leen el
renderer (templates/frs.js), el validador y el motor, calcula los totales y la cobertura y numera los subencabezados por la posicion real
de cada seccion (numeracion_secciones). Nada se inventa: el protocolo que ninguna fuente dio sale «A definir» y las secciones de
desempeño y de errores se omiten si no hay ninguna fila. Los errores llevan un codigo cerrado y nunca repiten texto de los requisitos.
"""
import re

from . import redactor_frs_urs as fu_urs
from .redactor_urs_documento import AZUL, CRITICIDAD_COLOR, CRITICIDAD_ROTULO, GRIS

RAZONES = ("inventario_invalido", "item_invalido", "urs_inexistente", "sin_items", "herencia_sin_dato", "modo_no_soportado")
ORDEN_CRITICIDAD = ("MEDIO", "ALTO", "CRITICO")
SEPARADOR_URS = " | "
A_DEFINIR = "A definir"
_RE_NUM_ID = re.compile(r"(FRS(?:-IF)?)-(\d{3,4})", re.ASCII)
_RE_PREFIJO_SISTEMA = re.compile(r"^\s*el\s+sistema\s+(?:implementar[aá]|deber[aá]|debe|permitir[aá])\s+", re.IGNORECASE)


class ErrorDocumento(ValueError):
    """`razon` es un codigo cerrado; el mensaje nunca repite texto de los requisitos ni de las fuentes."""

    def __init__(self, razon: str):
        super().__init__(razon)
        self.razon = razon


# ── Herencia ─────────────────────────────────────────────────────────────────

def heredar(urs_ids: list, urs: dict) -> dict:
    """{"tipo", "criticidad"} del requisito: M si algun URS de origen es M (D solo si todos son D) y la criticidad mas alta."""
    if not isinstance(urs_ids, (list, tuple)) or not urs_ids:
        raise ErrorDocumento("herencia_sin_dato")
    por_id = fu_urs.por_id(urs)
    origen = []
    for i in urs_ids:
        if i not in por_id:
            raise ErrorDocumento("urs_inexistente")
        origen.append(por_id[i])
    return {"tipo": "M" if any(r["tipo"] == "M" for r in origen) else "D",
            "criticidad": max((r["criticidad"] for r in origen), key=ORDEN_CRITICIDAD.index)}


# ── Numeracion ───────────────────────────────────────────────────────────────

def _numero(nextid, prefijo: str) -> int:
    m = _RE_NUM_ID.fullmatch(nextid if isinstance(nextid, str) else "")
    if m is None or m.group(1) != prefijo:
        raise ErrorDocumento("inventario_invalido")
    return int(m.group(2))


def _rango_de_grupos(urs: dict) -> dict:
    """{grupo: posicion} en el orden del URS: primero los grupos funcionales y despues los no funcionales (el orden de las tandas)."""
    rango = {}
    for clase in ("funcional", "no_funcional"):
        for r in urs.get("requisitos") or []:
            if r["clase"] == clase:
                rango.setdefault(r["grupo"] or "", len(rango))
    return rango


def _orden_numeracion(items: list, urs: dict) -> list:
    """Funcionales por grupo del URS (y, dentro, por tanda y orden) y despues las interfaces por tanda y orden."""
    rango = _rango_de_grupos(urs)
    pos = {id(it): k for k, it in enumerate(items)}

    def clave(it):
        return (it.get("tanda") or "", it.get("orden") if isinstance(it.get("orden"), int) else 0, pos[id(it)])
    funcionales = sorted((i for i in items if i["clase"] == "funcional"), key=lambda i: (rango.get(i["grupo"], len(rango)),) + clave(i))
    interfaces = sorted((i for i in items if i["clase"] == "interfaz"), key=clave)
    return funcionales + interfaces


def numerar(items: list, urs: dict, inventario: dict, ocupados=()) -> dict:
    """{item_id: «FRS-0NN» | «FRS-IF-0NN»} desde nextId de a 1 en orden estable; nunca un id de `ocupados`. Solo clases funcional e interfaz."""
    ocupados = set(ocupados or ())
    ordenados = _orden_numeracion([i for i in items if i["clase"] in ("funcional", "interfaz")], urs)
    siguiente = {}
    for clase, prefijo in (("funcional", "FRS"), ("interfaz", "FRS-IF")):
        if any(i["clase"] == clase for i in ordenados):
            siguiente[clase] = (prefijo, _numero(((inventario or {}).get(prefijo) or {}).get("nextId"), prefijo))
    ids = {}
    for it in ordenados:
        prefijo, n = siguiente[it["clase"]]
        while f"{prefijo}-{n:03d}" in ocupados:
            n += 1
        ids[it["id"]] = f"{prefijo}-{n:03d}"
        ocupados.add(ids[it["id"]])
        siguiente[it["clase"]] = (prefijo, n + 1)
    return ids


# ── Filas de 5 celdas ────────────────────────────────────────────────────────

def _texto(t: str) -> str:
    """Sin «El sistema implementará/debe…» al inicio y con la primera letra en minuscula (como el URS)."""
    t = _RE_PREFIJO_SISTEMA.sub("", str(t).strip(), count=1).strip()
    return t[:1].lower() + t[1:]


def _celda_id(ident: str) -> dict:
    return {"text": ident, "bold": True, "color": AZUL}


def _celda_urs(urs_ids: list) -> dict:
    return {"text": SEPARADOR_URS.join(urs_ids), "italics": True, "fontSize": 8}


def _celda_crit(crit: str) -> dict:
    return {"text": CRITICIDAD_ROTULO[crit], "bold": True, "alignment": "center", "color": CRITICIDAD_COLOR[crit]}


def fila_requisito(ident: str, urs_ids: list, texto: str, tipo: str, crit: str) -> list:
    return [_celda_id(ident), _celda_urs(urs_ids), _texto(texto),
            {"text": tipo, "bold": True, "alignment": "center", "color": AZUL if tipo == "M" else GRIS}, _celda_crit(crit)]


def fila_interfaz(ident: str, urs_ids: list, texto: str, protocolo: str, crit: str) -> list:
    return [_celda_id(ident), _celda_urs(urs_ids), _texto(texto), {"text": (protocolo or "").strip() or A_DEFINIR, "fontSize": 9}, _celda_crit(crit)]
