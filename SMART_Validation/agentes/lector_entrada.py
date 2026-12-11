"""Validacion y normalizacion del texto de un manual que el navegador ya convirtio (lector, etapa 1).

Entrada: {"paginas": [{"n", "lineas": [{"t", "h"}]}], "marcadores": [{"titulo", "pagina", "nivel"}]}, claves cerradas.
Todo limite se comprueba antes de trabajar y mientras se acumula; el trabajo es lineal en el tamano de la entrada.
Los errores llevan un mensaje fijo y un campo: nunca repiten texto del documento.
"""
import math
from bisect import bisect_right
import unicodedata

from .lector_documentos import MAX_PAGINAS

MAX_LINEAS_PAGINA, MAX_CAR_LINEA, MAX_CAR_PAGINA, MAX_CAR_TOTAL = 1000, 2000, 20000, 2_000_000   # C9: el cuerpo JSON admitido es de 4 MB
MAX_CAR_TOTAL_BRUTO = 2 * MAX_CAR_TOTAL       # tope de lo recibido antes de normalizar (controles y ceros de ancho)
MAX_MARCADORES, MAX_TITULO_MARCADOR, MAX_NIVEL = 2000, 300, 9
MAX_ALTURA = 1000
MIN_CAR_PAGINA_CON_TEXTO = 20          # caracteres no blancos para que una pagina «tenga texto»
PROPORCION_MIN_CON_TEXTO = 0.8
PROPORCION_MAX_CJK = 0.2

_CLAVES_CUERPO = frozenset(("paginas", "marcadores"))
_CLAVES_PAGINA = frozenset(("n", "lineas"))
_CLAVES_LINEA = frozenset(("t", "h"))
_CLAVES_MARCADOR = frozenset(("titulo", "pagina", "nivel"))

MSG_FORMATO = "El texto recibido no tiene el formato esperado."
MSG_LIMITES = "El texto recibido supera los límites de tamaño permitidos."
MSG_PAGINAS = "El texto recibido no corresponde al documento registrado: la cantidad de páginas es distinta."
MSG_ESCANEADO = "Este PDF parece escaneado. Pedí el original con texto."
MSG_ALFABETO = "Este manual está en un alfabeto que esta versión no lee (chino, japonés o coreano)."

_RANGOS_CJK = ((0x1100, 0x11FF), (0x2E80, 0x2FDF), (0x3040, 0x30FF), (0x3130, 0x318F), (0x31F0, 0x31FF), (0x3400, 0x4DBF),
               (0x4E00, 0x9FFF), (0xA960, 0xA97F), (0xAC00, 0xD7FF), (0xF900, 0xFAFF), (0xFF66, 0xFF9F), (0x20000, 0x2FA1F))


class ErrorEntrada(Exception):
    def __init__(self, campo: str, mensaje: str, *, razon: str | None = None):
        super().__init__(mensaje)
        self.campo = campo
        self.mensaje = mensaje
        self.razon = razon       # None | "escaneado" | "alfabeto_no_soportado"


def normalizar_linea(t: str) -> str:
    """Quita los caracteres de formato (Cf) y los sustitutos sueltos (Cs), cambia los de control (Cc) por espacio,
    aplica NFKC, colapsa espacios y recorta. Puede devolver ""."""
    if t.isascii() and t.isprintable():
        return " ".join(t.split())
    partes = []
    for ch in t:
        cat = unicodedata.category(ch)
        if cat == "Cf" or cat == "Cs":
            continue
        partes.append(" " if cat == "Cc" else ch)
    return " ".join(unicodedata.normalize("NFKC", "".join(partes)).split())


_INICIOS_CJK = [a for a, _ in _RANGOS_CJK]


def _es_cjk(ch: str) -> bool:
    o = ord(ch)
    if o < 0x1100:
        return False
    i = bisect_right(_INICIOS_CJK, o) - 1
    return i >= 0 and o <= _RANGOS_CJK[i][1]


def _entero(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _error(campo: str, mensaje: str = MSG_FORMATO) -> ErrorEntrada:
    return ErrorEntrada(campo, mensaje)


def validar(cuerpo, paginas_esperadas: int) -> dict:
    if not isinstance(cuerpo, dict) or set(cuerpo) != _CLAVES_CUERPO:
        raise _error("cuerpo")
    paginas, marcadores = cuerpo["paginas"], cuerpo["marcadores"]
    if not isinstance(paginas, list) or not 1 <= len(paginas) <= MAX_PAGINAS:
        raise _error("paginas")
    if not isinstance(marcadores, list) or len(marcadores) > MAX_MARCADORES:
        raise _error("marcadores", MSG_FORMATO if not isinstance(marcadores, list) else MSG_LIMITES)
    if not _entero(paginas_esperadas) or len(paginas) != paginas_esperadas:
        raise _error("paginas", MSG_PAGINAS)

    salida_paginas = []
    total = 0
    bruto = 0
    con_texto = 0
    no_blancos = 0
    cjk = 0
    for indice, p in enumerate(paginas, start=1):
        if not isinstance(p, dict) or set(p) != _CLAVES_PAGINA:
            raise _error("paginas")
        if not _entero(p["n"]) or p["n"] != indice:
            raise _error("paginas", MSG_PAGINAS if _entero(p["n"]) else MSG_FORMATO)
        lineas = p["lineas"]
        if not isinstance(lineas, list):
            raise _error("paginas")
        if len(lineas) > MAX_LINEAS_PAGINA:
            raise _error("paginas", MSG_LIMITES)
        en_pagina = 0
        no_blancos_pagina = 0
        salida_lineas = []
        for l in lineas:
            if not isinstance(l, dict) or set(l) != _CLAVES_LINEA:
                raise _error("paginas")
            t, h = l["t"], l["h"]
            if not isinstance(t, str) or isinstance(h, bool) or not isinstance(h, (int, float)):
                raise _error("paginas")
            if len(t) > MAX_CAR_LINEA:
                raise _error("paginas", MSG_LIMITES)
            if not 0 < h <= MAX_ALTURA or not math.isfinite(h):     # comparar primero: un entero enorme no se convierte a float
                raise _error("paginas")
            bruto += len(t)
            if bruto > MAX_CAR_TOTAL_BRUTO:
                raise _error("paginas", MSG_LIMITES)
            nt = normalizar_linea(t)
            en_pagina += len(nt)
            total += len(nt)
            if en_pagina > MAX_CAR_PAGINA or total > MAX_CAR_TOTAL:
                raise _error("paginas", MSG_LIMITES)
            if nt:
                sin_blancos = len(nt) - nt.count(" ")
                no_blancos_pagina += sin_blancos
                if not nt.isascii():
                    cjk += sum(1 for ch in nt if _es_cjk(ch))
            salida_lineas.append({"t": nt, "h": float(h)})
        tiene = no_blancos_pagina >= MIN_CAR_PAGINA_CON_TEXTO
        con_texto += 1 if tiene else 0
        no_blancos += no_blancos_pagina
        salida_paginas.append({"n": indice, "lineas": salida_lineas, "con_texto": tiene})

    salida_marcadores = []
    n_paginas = len(paginas)
    for m in marcadores:
        if not isinstance(m, dict) or set(m) != _CLAVES_MARCADOR:
            raise _error("marcadores")
        titulo, pagina, nivel = m["titulo"], m["pagina"], m["nivel"]
        if not isinstance(titulo, str) or not _entero(pagina) or not _entero(nivel):
            raise _error("marcadores")
        if len(titulo) > MAX_TITULO_MARCADOR:
            raise _error("marcadores", MSG_LIMITES)
        if not 1 <= pagina <= n_paginas or not 0 <= nivel <= MAX_NIVEL:
            raise _error("marcadores")
        salida_marcadores.append({"titulo": normalizar_linea(titulo), "pagina": pagina, "nivel": nivel})

    if con_texto * 5 < n_paginas * 4:       # menos del 80 % con texto
        raise ErrorEntrada("paginas", MSG_ESCANEADO, razon="escaneado")
    if no_blancos and cjk * 5 > no_blancos:   # mas del 20 % de los caracteres no blancos
        raise ErrorEntrada("paginas", MSG_ALFABETO, razon="alfabeto_no_soportado")
    return {"paginas": salida_paginas, "marcadores": salida_marcadores}
