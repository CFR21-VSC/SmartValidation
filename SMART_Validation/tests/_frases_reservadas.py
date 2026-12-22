"""Frases reservadas del conjunto de referencia: ninguna instruccion de los redactores puede traerlas (si no, los casos que se miden dejan de ser
independientes de las instrucciones). La lista no vive como texto: son huellas SHA-256 (12 hex) de trigramas normalizados, sin acentos ni
mayusculas, con al menos dos palabras de contenido. Las genera tests/_generar_frases_reservadas.py desde las carpetas de casos."""
import hashlib
import os
import re
import unicodedata

AQUI = os.path.dirname(os.path.abspath(__file__))
RUTA_HUELLAS = os.path.join(AQUI, "datos", "frases_reservadas.sha256")
N = 3
MIN_CONTENIDO = 2
LARGO_CONTENIDO = 5            # una palabra de contenido tiene al menos 5 letras y no es una de las comunes de abajo
COMUNES = frozenset("""sistema sistemas debe deben deber desde entre sobre cuando donde ambos cada otros otras estos estas para como tambien
hasta puede pueden segun mismo misma datos dato texto textos fuente fuentes item items caso casos documento documentos registro registrar""".split())


def tokens(texto) -> list:
    t = unicodedata.normalize("NFKD", str(texto or "").casefold())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", t)


def _contenido(p: str) -> bool:
    return len(p) >= LARGO_CONTENIDO and p not in COMUNES and not p.isdigit()


def ngramas(texto) -> set:
    """Los trigramas con al menos dos palabras de contenido, normalizados."""
    ts = tokens(texto)
    return {" ".join(ts[i:i + N]) for i in range(len(ts) - N + 1) if sum(_contenido(p) for p in ts[i:i + N]) >= MIN_CONTENIDO}


def huella(ngrama: str) -> str:
    return hashlib.sha256(ngrama.encode("utf-8")).hexdigest()[:12]


def huellas_de(texto) -> set:
    return {huella(g) for g in ngramas(texto)}


def cargar() -> set:
    if not os.path.isfile(RUTA_HUELLAS):
        return set()
    with open(RUTA_HUELLAS, encoding="utf-8") as f:
        return {l.strip() for l in f if re.fullmatch(r"[0-9a-f]{12}", l.strip())}


def choques(texto, reservadas) -> list:
    """Los trigramas del texto cuya huella esta reservada (solo para mostrar el choque en una instruccion, que es texto del repo)."""
    return sorted(g for g in ngramas(texto) if huella(g) in reservadas)
