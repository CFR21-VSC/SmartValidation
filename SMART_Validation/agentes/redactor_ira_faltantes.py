"""IRA: que datos de la ficha faltan para armarlo. La salida es de codigos cerrados {id, campo, motivo}: nunca texto libre de la ficha.

`id`: el codigo COMP-... del componente, «inventario» o «sistema». `motivo`: «sin_responder» o «no_se». La version y la ubicacion del
componente son opcionales. `exenciones` es el punto de extension para «no aplica con motivo»: pares (id, campo) que no se informan.
"""
import re

from ficha import esquema

COLUMNAS_NECESARIAS = ("categoria", "tipo", "nombre", "a_cargo", "guarda_datos_gxp", "detiene_proceso", "redundancia", "deteccion_falla")
CAMPOS = ("componentes", "codigo", "nombre_sistema", "categoria_gamp", "restauracion_probada") + COLUMNAS_NECESARIAS
MOTIVOS = ("sin_responder", "no_se")
RE_CODIGO = re.compile(r"COMP-(SW|INF|SEC)-(\d{2,4})", re.ASCII)
_ORDEN_PREFIJO = tuple(esquema.PREFIJOS_COMPONENTE.values())
_LISTAS = {c: s["valores"] for c, s in esquema.catalogo()["listas"]["componentes"].items() if s["tipo"] == "lista"}


def _vacio(v) -> bool:
    return not isinstance(v, str) or not v.strip()


def _orden(comp: dict) -> tuple:
    codigo = comp.get("codigo")
    m = RE_CODIGO.fullmatch(codigo) if isinstance(codigo, str) else None
    return (_ORDEN_PREFIJO.index(m.group(1)), int(m.group(2))) if m else (len(_ORDEN_PREFIJO), 0)


def componentes_de(datos) -> list:
    """Los `datos` de cada fila con algo cargado de listas.componentes, ordenados por categoria y numero de codigo."""
    listas = datos.get("listas") if isinstance(datos, dict) else None
    filas = listas.get("componentes") if isinstance(listas, dict) else None
    out = []
    for f in filas if isinstance(filas, list) else []:
        d = f.get("datos") if isinstance(f, dict) else None
        if isinstance(d, dict) and any(v not in (None, "") for k, v in d.items() if k != "codigo"):
            out.append(d)
    return sorted(out, key=_orden)


def _valor(datos, area: str, clave: str):
    a = datos.get("areas") if isinstance(datos, dict) else None
    b = a.get(area) if isinstance(a, dict) else None
    c = b.get(clave) if isinstance(b, dict) else None
    return c.get("valor") if isinstance(c, dict) else None


def faltantes(datos: dict, exenciones: frozenset = frozenset()) -> list:
    out = []

    def falta(ident, campo, motivo="sin_responder"):
        if (ident, campo) not in exenciones:
            out.append({"id": ident, "campo": campo, "motivo": motivo})

    for area, campo in (("identificacion", "nombre_sistema"), ("identificacion", "categoria_gamp")):
        if _vacio(_valor(datos, area, campo)):
            falta("sistema", campo)
    restauracion = _valor(datos, "respaldo", "restauracion_probada")
    if restauracion == "no_se":
        falta("sistema", "restauracion_probada", "no_se")
    elif restauracion not in ("si", "no"):
        falta("sistema", "restauracion_probada")
    componentes = componentes_de(datos)
    if not componentes:
        falta("inventario", "componentes")
    for comp in componentes:
        codigo = comp.get("codigo")
        if isinstance(codigo, str) and RE_CODIGO.fullmatch(codigo):
            ident = codigo
        else:
            ident = "inventario"
            falta(ident, "codigo")
        for col in COLUMNAS_NECESARIAS:
            v = comp.get(col)
            if v == "no_se":
                falta(ident, col, "no_se")
            elif _vacio(v) or (col in _LISTAS and v not in _LISTAS[col]):
                falta(ident, col)
    return out
