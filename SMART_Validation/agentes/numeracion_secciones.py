"""Numeracion de las secciones de un documento GxP, con la MISMA regla que el renderer (`createSectionNumberer` en
js/validation-suite/core/shared-renderers.js). Una sola funcion para los armadores y para las pruebas.

Regla del renderer, seccion por seccion y en orden:
  - `numero` entero: se usa ese y el contador sigue desde ahi;
  - tipo `subseccion`: no consume numero (su titulo trae el «N.M» escrito);
  - `numero` presente y null: sin numero;
  - con `titulo`: el contador sube y esa es su posicion (aunque la caja no imprima el titulo);
  - sin titulo: no consume.
Antes de numerar el renderer descarta las secciones `tabla-firmas-final` (tipo retirado; solo el AEX las dibuja)."""
import re

_RE_SUBTITULO = re.compile(r"^\s*(\d+)\.(\d+)\b")


def secciones_numeradas(documento_o_secciones, tipo_documento=None) -> list:
    """[(seccion, numero|None)] de las secciones que el renderer numera, en el orden en que las numera."""
    secs = documento_o_secciones.get("secciones") if isinstance(documento_o_secciones, dict) else documento_o_secciones
    if tipo_documento is None and isinstance(documento_o_secciones, dict):
        tipo_documento = documento_o_secciones.get("type")
    salida, contador = [], 0
    for s in secs or []:
        if isinstance(s, dict) and s.get("tipo") == "tabla-firmas-final" and tipo_documento != "AEX":
            continue
        if not isinstance(s, dict):
            salida.append((s, None))
            continue
        if isinstance(s.get("numero"), int) and not isinstance(s.get("numero"), bool):
            contador = s["numero"]
            salida.append((s, contador))
        elif s.get("tipo") == "subseccion" or ("numero" in s and s["numero"] is None):
            salida.append((s, None))
        elif s.get("titulo"):
            contador += 1
            salida.append((s, contador))
        else:
            salida.append((s, None))
    return salida


def numero_de(documento_o_secciones, seccion):
    """Numero que el renderer le da a `seccion` (se busca por identidad), o None."""
    for s, n in secciones_numeradas(documento_o_secciones):
        if s is seccion:
            return n
    return None


def numero_por_titulo(documento_o_secciones, titulo: str):
    for s, n in secciones_numeradas(documento_o_secciones):
        if isinstance(s, dict) and s.get("titulo") == titulo:
            return n
    return None


def partes_de_subtitulo(texto):
    """(N, M) de un titulo «N.M algo»; None si no empieza asi."""
    m = _RE_SUBTITULO.match(str(texto or ""))
    return (int(m.group(1)), int(m.group(2))) if m else None


def subtitulos_de(documento_o_secciones, tipo_documento=None) -> list:
    """[(numero_de_la_seccion_contenedora, texto)] de cada subtitulo «N.M ...» del documento, en orden de aparicion: las `subseccion`
    (cuelgan de la ultima seccion numerada que las precede), `subIncluido`/`subExcluido` y los `subheader` de las filas de una tabla
    (cuelgan de la seccion que los contiene)."""
    salida, ultima = [], None
    for s, n in secciones_numeradas(documento_o_secciones, tipo_documento):
        if not isinstance(s, dict):
            continue
        if n is not None:
            ultima = n
        if s.get("tipo") == "subseccion":
            salida.append((ultima, s.get("titulo")))
            continue
        for clave in ("subIncluido", "subExcluido"):
            if s.get(clave):
                salida.append((n, s[clave]))
        for f in s.get("filas") or []:
            if isinstance(f, dict) and "subheader" in f:
                salida.append((n, f["subheader"]))
    return salida
