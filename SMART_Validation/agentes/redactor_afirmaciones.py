"""Comprobaciones deterministas de lo que un redactor afirma, comunes a HLRA, URS y FRS. Funciones puras: ninguna escribe ni llama a la red,
y los hallazgos son codigos cerrados con una referencia (id o seccion), nunca texto del documento ni de las fuentes."""
import re
import unicodedata


def norm(t) -> str:
    """Minusculas sin acentos ni espacios repetidos: la comparacion de todo este modulo."""
    s = unicodedata.normalize("NFD", str(t or "").lower())
    return " ".join("".join(c for c in s if unicodedata.category(c) != "Mn").split())


# ── Juicios de viabilidad, aptitud o recomendacion: los escribe la persona, nunca el modelo ───────────────────────────────────
_RE_JUICIO = re.compile(
    r"\b(viab\w*|factib\w*|verificables?|validables?|aptos?|aptas?|aptitud|idone\w*|recomend\w*|recomiend\w*|conviene|convenient\w*|"
    r"aconsej\w*|se sugiere|sugerimos|es posible validar|se puede validar|puede validarse|susceptibles? de validacion|"
    r"adecuad[oa]s? para (?:su|el) (?:uso|validacion))\b")
CODIGO_JUICIO = "juicio_de_aptitud"
FRASE_NEUTRA = "Las funciones, brechas y controles relevados se detallan en las secciones anteriores."   # plantilla del codigo (corrige una conclusion con juicio)


def tiene_juicio(texto) -> bool:
    """¿El texto afirma viabilidad, aptitud o hace una recomendacion? («es viable», «son verificables», «se recomienda»...)."""
    return bool(_RE_JUICIO.search(norm(texto)))
