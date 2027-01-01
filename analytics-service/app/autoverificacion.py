"""Comprobaciones genericas de un documento GxP armado, como funciones puras (sin base de datos, sin red, sin texto libre en la salida).

Las usan dos lados: la autoverificacion de los redactores (agentes/redactor_base_autoverificar.py, que BLOQUEA el guardado) y el analisis
post-generacion del motor (coherencia_paquete.py, que solo AVISA). Cada hallazgo es {"codigo", "donde"}: `codigo` de la lista cerrada
CODIGOS y `donde` un id, un numero de seccion o un par «seccion N fila K»; nunca un trozo del documento.

Independiente de quien armo el documento: lee solo el JSON final. La regla de numeracion es la del renderer
(js/validation-suite/core/shared-renderers.js, createSectionNumberer); una prueba la compara con agentes/numeracion_secciones.py.
Solo depende de la libreria estandar y de normativa.py (hermano).
"""
import functools
import re
import unicodedata
from typing import Any, Iterable, Optional

from . import normativa

CODIGOS = ("seccion_tipo_desconocido", "tabla_fila_celdas", "tabla_widths", "celda_invalida", "texto_basura", "numeracion_salto",
           "subtitulo_otra_seccion", "subtitulo_orden", "subtitulo_sin_numero", "marca_sin_resolver", "mencion_seccion_inexistente",
           "mencion_seccion_otro_titulo", "mencion_externa_inexistente", "id_formato", "id_duplicado", "ref_inexistente",
           "norma_no_tabulada", "norma_punto_inexistente", "frase_prohibida", "autoverificacion_fallo")
MAX_HALLAZGOS = 200
# Texto legible de cada codigo (fijo: nunca lleva texto del documento). Lo usan el analisis del motor y la pantalla de los redactores.
DESCRIPCIONES = {
    "seccion_tipo_desconocido": "una seccion tiene un tipo que el renderer de ese documento no dibuja",
    "tabla_fila_celdas": "una fila de una tabla no tiene tantas celdas como columnas",
    "tabla_widths": "los anchos de una tabla no son tantos como sus columnas",
    "celda_invalida": "una celda esta vacia o no tiene texto donde tiene que haberlo",
    "texto_basura": "hay texto roto («undefined», «None», «nan» o «[object]»)",
    "numeracion_salto": "las secciones numeradas saltan un numero",
    "subtitulo_otra_seccion": "un subtitulo «N.M» cuelga de una seccion que no es la N",
    "subtitulo_orden": "los subtitulos «N.M» de una seccion no van 1, 2, 3 sin saltos",
    "subtitulo_sin_numero": "un subtitulo no empieza con su numero «N.M»",
    "marca_sin_resolver": "quedo una marca interna sin reemplazar",
    "mencion_seccion_inexistente": "el texto cita una seccion que no existe",
    "mencion_seccion_otro_titulo": "el texto cita una seccion que tiene otro titulo del que dice",
    "mencion_externa_inexistente": "el texto cita una seccion (o un id de una seccion) de otro documento que no existe",
    "id_formato": "un identificador no tiene el formato canonico",
    "id_duplicado": "un identificador esta repetido",
    "ref_inexistente": "se cita un identificador que no existe en el proyecto",
    "norma_no_tabulada": "se cita una norma que no esta en el catalogo normativo",
    "norma_punto_inexistente": "se cita un punto de una norma que el catalogo no tiene",
    "frase_prohibida": "hay una frase que no puede ir en un documento (autoria por IA o revision por una persona)",
    "autoverificacion_fallo": "una comprobacion de la verificacion no pudo completarse (el documento puede estar mal formado)",
}

# Tipos de seccion que dibuja cada plantilla (los `case` de templates/<tipo>.js). Una prueba compara estas listas con el JS.
_COMUNES = ("texto", "lista-incluido-excluido", "tabla", "tabla-info", "subseccion", "caja-nota", "caja-justificacion", "caja-criterio",
            "caja-conclusion", "firmas-horizontales")
TIPOS_SECCION = {
    "URS": _COMUNES,
    "FRS": _COMUNES + ("flujo-logico",),
    "HLRA": ("texto", "lista-incluido-excluido", "tabla", "tabla-info", "arbol-decision-gamp", "caja-resultado", "tabla-docs-aplicables",
             "formula-rai", "box-resultado-rai", "tarjeta-gap", "caja-conclusion", "firmas-horizontales"),
}
CLAVES_CELDA = ("text", "stack", "bullets", "canvas", "columns", "table", "image", "ul", "ol", "qr")

_PREFIJOS = ("URS-NF", "URS", "FRS-IF", "FRS", "RA", "TC-IQ", "TC-OQ", "TC-PQ", "COMP-SW", "COMP-INF", "COMP-SEC", "COMP", "FC", "GAP")
_DIGITOS = {"URS": "3,4", "URS-NF": "3,4", "FRS": "3,4", "FRS-IF": "3,4", "RA": "3,4", "TC-IQ": "3,4", "TC-OQ": "3,4", "TC-PQ": "3,4",
            "COMP-SW": "2,4", "COMP-INF": "2,4", "COMP-SEC": "2,4", "COMP": "3,4", "FC": "2,3", "GAP": "3"}
_ALT = "|".join(re.escape(p) for p in _PREFIJOS)
RE_ID = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(f"{re.escape(p)}-\\d{{{_DIGITOS[p]}}}" for p in _PREFIJOS) + r")(?![A-Za-z0-9])")
_RE_PARECE_ID = re.compile(r"^(" + _ALT + r")[-_ ]?\d+[A-Za-z]?$", re.IGNORECASE)
_RE_CANONICO = re.compile(r"^(?:" + "|".join(f"{re.escape(p)}-\\d{{{_DIGITOS[p]}}}" for p in _PREFIJOS) + r")$")
_RE_BASURA = re.compile(r"\bundefined\b|\[object\b|\bNone\b|\bnan\b|\bNaN\b|\bnull\b|\{\{|\}\}")
_RE_MARCA = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


@functools.lru_cache(maxsize=64)
def _es_basura(t: str) -> bool:
    """Memoizada: el mismo texto largo repetido en muchos campos o documentos se examina una sola vez."""
    return _RE_BASURA.search(t) is not None


@functools.lru_cache(maxsize=64)
def _tiene_marca(t: str) -> bool:
    return _RE_MARCA.search(t) is not None
_RE_NM = re.compile(r"^\s*(\d+)\.(\d+)\b")
_SIGLAS_DOC = r"(?:HLRA|VP|URS|FRS|DS|RA|IRA|RRM|MTR|PIQ|POQ|PPQ|IIQ|IOQ|IPQ|RIQ|ROQ|RPQ|VSR|NCR|AEX|EVRA)"
_RE_MENCION = re.compile(r"(?:(?P<doc>" + _SIGLAS_DOC + r")\s*)?(?:secci[oó]n(?:es)?|§|apartado|cap[ií]tulo)\s*(?P<n>\d{1,3})(?![\d.]*\d)(?P<resto>.{0,60})",
                         re.IGNORECASE | re.DOTALL)
_RE_TITULO_CITADO = re.compile(r"^\s*[(\[]?\s*[«\"“]([^»\"”]{2,80})[»\"”]")


def _norm(t: Any) -> str:
    base = unicodedata.normalize("NFKD", str(t or "").casefold())
    return " ".join("".join(c for c in base if not unicodedata.combining(c)).split())


# ── numeracion (misma regla que el renderer) ────────────────────────────────

def numeradas(secciones: Any, tipo_documento: Optional[str] = None) -> list:
    """[(seccion, numero|None)] con la regla del renderer."""
    salida, contador = [], 0
    for s in secciones if isinstance(secciones, list) else []:
        if isinstance(s, dict) and s.get("tipo") == "tabla-firmas-final" and tipo_documento != "AEX":
            continue
        if not isinstance(s, dict):
            salida.append((s, None))
        elif isinstance(s.get("numero"), int) and not isinstance(s.get("numero"), bool):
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


def _h(codigo: str, donde: Any) -> dict:
    return {"codigo": codigo, "donde": str(donde)}


def _cadenas(x: Any, profundidad: int = 0) -> Iterable[str]:
    if profundidad > 12:
        return
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _cadenas(v, profundidad + 1)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _cadenas(v, profundidad + 1)


def _texto_celda(c: Any) -> str:
    if isinstance(c, dict):
        c = c.get("text")
    return c.strip() if isinstance(c, str) else (str(c) if isinstance(c, (int, float)) and not isinstance(c, bool) else "")


def _ubicaciones(doc: dict):
    """(seccion, numero_contenedor) de cada seccion: las sin numero cuelgan de la ultima numerada anterior (0 si no hay)."""
    tipo = doc.get("type") if isinstance(doc.get("type"), str) else None
    ultima = 0
    for s, n in numeradas(doc.get("secciones"), tipo):
        if n is not None:
            ultima = n
        yield s, (n if n is not None else ultima), n


def _con_portada(doc: dict):
    """Como `_ubicaciones`, mas los bloques de portada (`document`, `package`, `controlCambios`, `matrizAprobaciones`) como seccion 0."""
    yield from _ubicaciones(doc)
    for clave in ("document", "package", "controlCambios", "matrizAprobaciones", "requirementsSummary"):
        if doc.get(clave) is not None:
            yield {"_portada": doc[clave]}, 0, None


# ── 1. estructura ───────────────────────────────────────────────────────────

def verificar_estructura(doc: dict, tipo: Optional[str] = None) -> list:
    out = []
    tipo = tipo or doc.get("type")
    permitidos = TIPOS_SECCION.get(tipo)
    for s, cont, _n in _ubicaciones(doc):
        if not isinstance(s, dict):
            out.append(_h("seccion_tipo_desconocido", cont))
            continue
        if permitidos is not None and s.get("tipo") not in permitidos and s.get("tipo") != "tabla-firmas-final":
            out.append(_h("seccion_tipo_desconocido", cont))
        if s.get("tipo") == "tabla":
            cols, widths, filas = s.get("columnas"), s.get("widths"), s.get("filas")
            esperado = len(cols) if isinstance(cols, list) and cols else (len(widths) if isinstance(widths, list) and widths else None)
            if isinstance(cols, list) and cols and isinstance(widths, list) and len(widths) != len(cols):
                out.append(_h("tabla_widths", cont))
            for k, f in enumerate(filas if isinstance(filas, list) else [], 1):
                if isinstance(f, dict):
                    continue
                if not isinstance(f, list):
                    out.append(_h("tabla_fila_celdas", f"{cont} fila {k}"))
                    continue
                if esperado is not None and len(f) != esperado:
                    out.append(_h("tabla_fila_celdas", f"{cont} fila {k}"))
                for c in f:
                    if c is None or (isinstance(c, dict) and not any(k2 in c for k2 in CLAVES_CELDA)) or isinstance(c, (list, tuple, bool)):
                        out.append(_h("celda_invalida", f"{cont} fila {k}"))
                        break
                    if isinstance(c, dict) and "text" in c and not isinstance(c["text"], (str, int, float)):
                        out.append(_h("celda_invalida", f"{cont} fila {k}"))
                        break
        for t in _cadenas(s):
            if _es_basura(t):
                out.append(_h("texto_basura", cont))
                break
        for t in _cadenas(s):
            if _tiene_marca(t):
                out.append(_h("marca_sin_resolver", cont))
                break
    for s, cont, _n in _con_portada(doc):
        if isinstance(s, dict) and "_portada" in s and any(_es_basura(t) or _tiene_marca(t) for t in _cadenas(s)):
            out.append(_h("texto_basura", 0))
    return out


# ── 2. numeracion y menciones ───────────────────────────────────────────────

def subtitulos(doc: dict) -> list:
    """[(numero_contenedor, texto)] de cada subtitulo «N.M ...»: `subseccion`, subIncluido/subExcluido y subheader de las tablas."""
    out = []
    for s, cont, n in _ubicaciones(doc):
        if not isinstance(s, dict):
            continue
        if s.get("tipo") == "subseccion":
            out.append((cont, s.get("titulo")))
            continue
        for clave in ("subIncluido", "subExcluido"):
            if s.get(clave):
                out.append((cont, s[clave]))
        for f in s.get("filas") or []:
            if isinstance(f, dict) and "subheader" in f:
                out.append((cont, f["subheader"]))
    return out


def titulos_numerados(doc: dict) -> dict:
    """{numero: titulo} de las secciones numeradas."""
    return {n: s.get("titulo") for s, n in numeradas(doc.get("secciones"), doc.get("type")) if n is not None and isinstance(s, dict)}


@functools.lru_cache(maxsize=64)
def _menciones(t: str) -> tuple:
    """((n, SIGLA, resto), ...) de las menciones de seccion de un texto (memoizada por texto)."""
    return tuple((int(m.group("n")), (m.group("doc") or "").upper(), m.group("resto")) for m in _RE_MENCION.finditer(t[:20000]))


def verificar_numeracion(doc: dict, documentos: Optional[dict] = None) -> list:
    out = []
    nums = [n for _s, n in numeradas(doc.get("secciones"), doc.get("type")) if n is not None]
    if nums != list(range(1, len(nums) + 1)):
        for k, n in enumerate(nums, 1):
            if n != k:
                out.append(_h("numeracion_salto", n))
                break
    por_seccion = {}
    for cont, texto in subtitulos(doc):
        m = _RE_NM.match(str(texto or ""))
        if not m:
            out.append(_h("subtitulo_sin_numero", cont))
            continue
        if int(m.group(1)) != cont:
            out.append(_h("subtitulo_otra_seccion", f"{m.group(1)}.{m.group(2)}"))
        por_seccion.setdefault(cont, []).append(int(m.group(2)))
    for cont, ms in por_seccion.items():
        if ms != list(range(1, len(ms) + 1)):
            out.append(_h("subtitulo_orden", cont))
    titulos = titulos_numerados(doc)
    for s, cont, _n in _con_portada(doc):
        for t in _cadenas(s):
            if len(out) >= MAX_HALLAZGOS:
                return out[:MAX_HALLAZGOS]
            for n, sigla, resto in _menciones(t):
                if sigla and sigla != str(doc.get("type") or "").upper():
                    ajeno = (documentos or {}).get(sigla)
                    if isinstance(ajeno, dict):
                        out.extend(_mencion_externa(ajeno, n, resto, cont))
                    continue
                if n not in titulos:
                    out.append(_h("mencion_seccion_inexistente", f"{cont} -> {n}"))
                    continue
                citado = _RE_TITULO_CITADO.match(resto or "")
                if citado and _norm(citado.group(1)) != _norm(titulos[n]):
                    out.append(_h("mencion_seccion_otro_titulo", f"{cont} -> {n}"))
    return out[:MAX_HALLAZGOS]


def _mencion_externa(ajeno: dict, n: int, resto: str, cont: Any) -> list:
    """«HLRA §13 GAP-002»: la seccion 13 del HLRA guardado existe y, si la mencion trae un id, es la que lo define."""
    secs = {num: s for s, num in numeradas(ajeno.get("secciones"), ajeno.get("type")) if num is not None and isinstance(s, dict)}
    if n not in secs:
        return [_h("mencion_externa_inexistente", f"{cont} -> {n}")]
    m = RE_ID.search(resto or "")
    if m and m.group(1) not in _ids_de_seccion(secs[n]):
        return [_h("mencion_externa_inexistente", f"{cont} -> {n} {m.group(1)}")]
    return []


def _ids_de_seccion(s: dict) -> set:
    out = set()
    if isinstance(s.get("id"), str):
        out.add(s["id"].strip().upper())
    if s.get("tipo") in ("tabla", "tabla-fmea", "tabla-componentes-ira"):
        for f in s.get("filas") or []:
            if isinstance(f, list) and f:
                out.add(_texto_celda(f[0]).upper())
    return out


# ── 3. identificadores (formato y duplicados) ──────────────────────────────

def ids_definidos(doc: dict) -> list:
    """[(id, numero_contenedor, clave_de_tabla)] de lo que el documento DEFINE: la primera celda de las filas de las tablas, el `id`
    de las tarjetas y el `tcId` de los casos de prueba. Lo que solo se cita no entra."""
    out = []
    for s, cont, _n in _ubicaciones(doc):
        if not isinstance(s, dict):
            continue
        if isinstance(s.get("id"), str) and s["id"].strip():
            out.append((s["id"].strip(), cont, "tarjeta"))
        for f in s.get("filas") if isinstance(s.get("filas"), list) else []:
            if isinstance(f, list) and f:
                t = _texto_celda(f[0])
                if t and _RE_PARECE_ID.match(t):
                    out.append((t, cont, id(s)))
            elif isinstance(f, dict) and isinstance(f.get("tcId"), str):
                out.append((f["tcId"].strip(), cont, id(s)))
        for tc in s.get("testCases") if isinstance(s.get("testCases"), list) else []:
            if isinstance(tc, dict) and isinstance(tc.get("tcId"), str):
                out.append((tc["tcId"].strip(), cont, id(s)))
    return out


def verificar_ids(doc: dict) -> list:
    out, vistos = [], set()
    for ident, cont, clave in ids_definidos(doc):
        if not _RE_CANONICO.match(ident):
            out.append(_h("id_formato", cont))
            continue
        k = (ident, clave if clave != "tarjeta" else "tarjeta")
        if k in vistos:
            out.append(_h("id_duplicado", ident))
        vistos.add(k)
    return out[:MAX_HALLAZGOS]


@functools.lru_cache(maxsize=64)
def _ids_en(t: str) -> tuple:
    return tuple(m.group(1) for m in RE_ID.finditer(t[:20000]))


def ids_citados(doc: dict) -> list:
    """[(id, numero_contenedor)] de cada id canonico que aparece en cualquier texto del documento."""
    out = []
    for s, cont, _n in _con_portada(doc):
        for t in _cadenas(s):
            for ident in _ids_en(t):
                out.append((ident, cont))
    return out


def familia_de(ident: str) -> str:
    for p in _PREFIJOS:
        if ident.startswith(p + "-") and re.fullmatch(r"\d+", ident[len(p) + 1:]):
            return p
    return ""


# ── 4. referencias ──────────────────────────────────────────────────────────

def verificar_referencias(doc: dict, universo: Iterable[str], familias: Optional[Iterable[str]] = None) -> list:
    """Todo id citado de una de las `familias` existe en el documento o en `universo` (ids definidos en el resto del proyecto).
    Sin `familias`: las familias de las que el universo conoce al menos un id (un documento que cita RA-007 sin que haya ningun RA
    en el proyecto no es un aviso de este tipo)."""
    universo = set(universo) | {i for i, _c, _k in ids_definidos(doc)}
    conocidas = {familia_de(i) for i in universo} if familias is None else set(familias)
    out, vistos = [], set()
    for ident, cont in ids_citados(doc):
        if familia_de(ident) in conocidas and ident not in universo and (ident, cont) not in vistos:
            vistos.add((ident, cont))
            out.append(_h("ref_inexistente", ident))
    return out[:MAX_HALLAZGOS]


# ── 7. normas y frases prohibidas ──────────────────────────────────────────

_RE_ANMAT_NUM = re.compile(r"ANMAT\s*(?:\(?\s*)?(?:Disposici[oó]n\s*)?(\d{3,5}\s*/\s*\d{4})", re.IGNORECASE)
_RE_ANMAT_PTO = re.compile(r"ANMAT\s+Pto\.?\s*(\d+(?:\.\d+)*)", re.IGNORECASE)
_RE_ANMAT_ANEXO5 = re.compile(r"ANMAT[^|;\n]{0,40}Anexo\s*5\b", re.IGNORECASE)
_RE_CFR = re.compile(r"\b(\d{1,2})\s*CFR\s*(?:Part\s*)?(\d+(?:\.\d+)?)", re.IGNORECASE)
_RE_EU = re.compile(r"\bEU\s*(?:GMP\s*)?Annex\s*(\d+)(?:\s*§\s*(\d+(?:\.\d+)*))?", re.IGNORECASE)
_RE_ICH = re.compile(r"\bICH\s*Q\s*(\d+)", re.IGNORECASE)
_RE_PICS = re.compile(r"PIC/S\s*(P[EI])\s*(\d+)", re.IGNORECASE)
_RE_AJENAS = re.compile(r"\b(?:ISO|IEC|ASTM|EN)\s*\d{3,6}|\bUSP\s*<\s*\d+|\bFDA\s+Guidance|\bANSI\b|\bIEEE\s*\d", re.IGNORECASE)


@functools.lru_cache(maxsize=64)
def _normas_de_texto(t: str) -> tuple:
    """Codigos de hallazgo de las citas normativas de un texto (memoizada por texto)."""
    t = t[:20000]
    out = []
    for m in _RE_ANMAT_NUM.finditer(t):
        if re.sub(r"\s", "", m.group(1)) != "4159/2023":
            out.append("norma_no_tabulada")
    if _RE_ANMAT_ANEXO5.search(t):
        out.append("norma_no_tabulada")
    for m in _RE_ANMAT_PTO.finditer(t):
        if not _punto("ar-anmat-4159-anexo6", m.group(1)):
            out.append("norma_punto_inexistente")
    for m in _RE_CFR.finditer(t):
        if m.group(1) != "21" or (m.group(2) != "11" and not _punto("us-fda-21cfr11", m.group(2))):
            out.append("norma_no_tabulada" if m.group(1) != "21" or not m.group(2).startswith("11") else "norma_punto_inexistente")
    for m in _RE_EU.finditer(t):
        if m.group(1) != "11":
            out.append("norma_no_tabulada")
        elif m.group(2) and not _punto("eu-gmp-anexo11-2011", m.group(2)):
            out.append("norma_punto_inexistente")
    for m in _RE_ICH.finditer(t):
        if m.group(1) != "9":
            out.append("norma_no_tabulada")
    for m in _RE_PICS.finditer(t):
        if (m.group(1).upper(), m.group(2)) not in (("PE", "009"), ("PI", "011")):
            out.append("norma_no_tabulada")
    if _RE_AJENAS.search(t):
        out.append("norma_no_tabulada")
    return tuple(out)


def verificar_normas(doc: dict) -> list:
    """Toda cita normativa sale del catalogo (normativa.py): la disposicion ANMAT 4159/2023 Anexo 6 y sus puntos, 21 CFR Part 11 y sus
    secciones, EU GMP Anexo 11 y sus puntos, ICH Q9 y PIC/S PI 011 / PE 009. Otra norma citada, o un punto que el catalogo no tiene, es un hallazgo."""
    out = []
    for s, cont, _n in _con_portada(doc):
        for t in _cadenas(s):
            for codigo in _normas_de_texto(t):
                out.append(_h(codigo, cont))
    return _unicos(out)[:MAX_HALLAZGOS]


def _punto(id_norma: str, valor: str) -> bool:
    try:
        return normativa.punto_existe(id_norma, valor)
    except Exception:  # noqa: BLE001 - un catalogo ilegible no inventa citas validas
        return False


_FRASES = (r"asistencia de ia\b", r"asistid[oa] por (?:ia|inteligencia artificial)", r"(?:generad|redactad|elaborad)[oa]s? (?:con|por|mediante) (?:ia|inteligencia artificial|asistencia)",
           r"revisad[oa]s? (?:y confirmad[oa]s? )?por una persona", r"(?:redact|gener|asist|elabor|revis)\w{0,10}\W.{0,40}inteligencia artificial",
           r"inteligencia artificial\W.{0,40}(?:redact|gener|asist|elabor|revis)")
_RE_FRASES = re.compile("|".join(_FRASES))


@functools.lru_cache(maxsize=64)
def _tiene_frase(t: str) -> bool:
    return _RE_FRASES.search(_norm(t[:20000])) is not None


def verificar_frases(doc: dict) -> list:
    out = []
    for s, cont, _n in _con_portada(doc):
        if any(_tiene_frase(t) for t in _cadenas(s)):
            out.append(_h("frase_prohibida", cont))
    return out


def _unicos(hs: list) -> list:
    vistos, out = set(), []
    for h in hs:
        k = (h["codigo"], h["donde"])
        if k not in vistos:
            vistos.add(k)
            out.append(h)
    return out


def vaciar_memo() -> None:
    """Suelta los textos memoizados. Quien verifica un paquete la llama al terminar: la memo sirve dentro de un pedido
    (el mismo texto largo repetido) y no debe retener textos de un pedido para el siguiente."""
    for f in (_es_basura, _tiene_marca, _menciones, _ids_en, _normas_de_texto, _tiene_frase):
        f.cache_clear()


# ── conjunto ────────────────────────────────────────────────────────────────

def verificar_documento(doc: Any, *, documentos: Optional[dict] = None, universo: Optional[Iterable[str]] = None,
                        familias: Optional[Iterable[str]] = None) -> list:
    """Las comprobaciones genericas 1, 2, 3 (formato y duplicados), 4 y 7 sobre un documento. `documentos` ({SIGLA: documento}) permite
    resolver «HLRA §13 GAP-002»; `universo` son los ids definidos en el resto del proyecto. Nunca lanza."""
    if not isinstance(doc, dict) or not isinstance(doc.get("secciones"), list):
        return [_h("seccion_tipo_desconocido", 0)]
    out = []
    comprobaciones = (("verificar_estructura", lambda: verificar_estructura(doc)), ("verificar_numeracion", lambda: verificar_numeracion(doc, documentos)),
                      ("verificar_ids", lambda: verificar_ids(doc)),
                      ("verificar_referencias", lambda: verificar_referencias(doc, universo or (), familias)
                       if (universo is not None or familias is not None) else []),
                      ("verificar_normas", lambda: verificar_normas(doc)), ("verificar_frases", lambda: verificar_frases(doc)))
    for nombre, fn in comprobaciones:
        try:
            out.extend(fn())
        except Exception:  # noqa: BLE001 - una comprobacion rota no tira las demas, pero no desaparece: queda un hallazgo con su nombre
            out.append(_h("autoverificacion_fallo", nombre))
    return _unicos(out)[:MAX_HALLAZGOS]
