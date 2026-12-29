"""Las palabras con que el codigo reconoce un tema en el texto de un requisito (controles del FRS). Sin modelo, sin base ni red.

Todo se compara sin tildes ni mayusculas y por palabra completa (o por raiz desde el comienzo de la palabra). Son listas conservadoras a
proposito: es preferible no senalar un requisito que senalar de mas.
"""
import re
import unicodedata

# Control de acceso: quien entra, que puede hacer, claves, sesiones, firmas y registro de los cambios.
RAICES_ACCESO = (r"rol(?:es)?", r"perfil(?:es)?", r"permisos?", r"accesos?", r"usuarios?", r"contrasenas?", r"sesion(?:es)?", r"firmas?",
                 r"firmar", r"autentic\w*", r"autoriz\w*", r"bloque\w* (?:de )?(?:la |las )?cuentas?", r"cuentas? bloquead\w*",
                 r"registro de (?:los )?cambios", r"pistas? de auditoria", r"audit trail")
# Un calculo o una decision del sistema.
RAICES_CALCULO = (r"calcul\w*", r"formulas?", r"promedi\w*", r"correg\w*", r"corrig\w*", r"correccion(?:es)?", r"redonde\w*", r"umbral(?:es)?",
                  r"limites?", r"tolerancias?", r"criterios? de aceptacion", r"rechaz\w*", r"valid\w* (?:de (?:forma|manera) )?automatic\w*",
                  r"automaticamente valid\w*")
# Palabras que no dicen de que trata un requisito (se comparan ya cortadas a LARGO_RAIZ).
LARGO_RAIZ, LARGO_MINIMO = 6, 4
PALABRAS_VACIAS = ("para", "desde", "sobre", "entre", "como", "cuando", "donde", "segun", "este", "esta", "estos", "estas", "cada", "todo",
                   "toda", "todos", "todas", "tras", "antes", "despues", "durante", "mediante", "sistema", "debera", "debe", "permite",
                   "permitir", "realizar", "registrar", "registro", "informar", "informe", "usuario", "valor", "valores", "dato", "datos",
                   "resultado", "forma", "manera")
# Cuantas raices tienen que compartir dos textos, y que parte de las del requisito, para decir que tratan de lo mismo.
AFINIDAD_MINIMA, AFINIDAD_PARTE = 3, 0.5


def normalizar(texto) -> str:
    """Sin tildes, en minuscula y solo letras y numeros separados por un espacio."""
    plano = "".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.findall(r"[a-z0-9]+", plano))


def _compilar(raices):
    return re.compile(r"\b(?:" + "|".join(raices) + r")\b")


_RE_ACCESO, _RE_CALCULO = _compilar(RAICES_ACCESO), _compilar(RAICES_CALCULO)
_VACIAS = frozenset(p[:LARGO_RAIZ] for p in PALABRAS_VACIAS)


def trata_de_acceso(texto) -> bool:
    return _RE_ACCESO.search(normalizar(texto)) is not None


def trata_de_calculo(texto) -> bool:
    return _RE_CALCULO.search(normalizar(texto)) is not None


def raices(texto) -> set:
    """Las raices significativas de un texto."""
    return {p[:LARGO_RAIZ] for p in normalizar(texto).split() if len(p) >= LARGO_MINIMO and not p.isdigit()} - _VACIAS


def afinidad(requisito, otro) -> int:
    """Cuantas raices comparten los dos textos, o 0 si no llegan a lo que se pide para decir que tratan de lo mismo."""
    propias = raices(requisito)
    comunes = len(propias & raices(otro))
    return comunes if comunes >= AFINIDAD_MINIMA and comunes >= AFINIDAD_PARTE * len(propias) else 0
