"""Redactor del RA: reglas propias de lectura del texto (no tocan las compartidas con URS, FRS y HLRA). Funciones puras; no copian ni
registran texto.

- Juicio de aptitud: en un RA «apto», «aptitud» o «verificable» dichos de un equipo, un material, un resultado o una persona son parte del
  peligro. Solo se marcan las recomendaciones y los juicios sobre el SISTEMA validado o su estado de cumplimiento.
- Cifras: los ordinales y cuantificadores de lenguaje, las referencias a la escala S/P/D y los numeros de item o seccion no son cifras.
"""
import re

from . import redactor_afirmaciones as af

# ── juicio sobre el sistema ─────────────────────────────────────────────────

# recomendaciones y juicios de viabilidad: se marcan siempre
_SIEMPRE = re.compile(r"\b(viab\w*|factib\w*|idone\w*|recomend\w*|recomiend\w*|conviene|convenient\w*|aconsej\w*|se sugiere|sugerimos|"
                      r"es posible validar|se puede validar|puede validarse|susceptibles? de validacion)\b")
_COPULA = (r"(?:es|esta|resulta|queda|quedo|sera|seria|fue|se considera|se encuentra|se declara|puede considerarse|puede declararse|"
           r"puede ser considerad[oa])")
_ADVERBIO = r"(?:(?:no|ya|si|tampoco|tambien|plenamente|completamente|totalmente|considerad[oa]|declarad[oa])\s+){0,3}"
_JUICIO = r"(?:apt[oa]s?|validad[oa]|validables?|verificables?|conforme|adecuad[oa] para|en cumplimiento)\b"
_MARCO = (r"(?:(?:la|las|los|el|todos los|todas las)\s+)?(?:norma|normas|normativa|regulacion|regulaciones|reglamentacion|disposicion|"
          r"requisitos regulatorios|requisitos normativos|exigencias regulatorias|gxp|gmp|bpm|buenas practicas|anexo)\b")


def _patrones(nombre: str) -> list:
    """Sujeto = el sistema validado: «el/este sistema», «el software»... o su nombre. «al sistema», «en el sistema», «del sistema» no lo son."""
    sujetos = [r"(?<!en )(?<!por )(?<!con )(?<!a )\b(?:el|este|dicho)\s+(?:sistema(?:\s+informatico|\s+computarizado)?|software|aplicativo|lims|erp|qms|lms)",
               r"(?<!en )(?<!por )(?<!con )\bla\s+(?:aplicacion|plataforma)"]
    n = af.norm(nombre)
    if len(n) >= 3:
        sujetos.append(r"\b" + re.escape(n))
    sujeto = "(?:" + "|".join(sujetos) + ")"
    return [re.compile(sujeto + r"\s+" + _ADVERBIO + _COPULA + r"\s+" + _ADVERBIO + _JUICIO),
            re.compile(sujeto + r"\s+" + _ADVERBIO + r"(?:cumple|cumpliria|cumplira)\s+(?:con\s+)?" + _MARCO),
            re.compile(r"(?:^|[.;:]\s*)(?:(?:no|si)\s+)?cumple\s+(?:con\s+)?" + _MARCO),
            re.compile(r"(?:^|[.;:]\s*)(?:(?:no|ya)\s+)?(?:esta|queda)\s+validad[oa]\b"),
            re.compile(r"\b(?:es|resulta)\s+(?:no\s+)?apt[oa]\s+el\s+(?:sistema|software)\b"),
            re.compile(r"\baptitud del (?:sistema|software) (?:informatico |computarizado )?para (?:su )?(?:uso|operar|validacion)\b")]


def juicio_sobre_el_sistema(texto, nombre_sistema: str = "") -> bool:
    t = af.norm(texto)
    return bool(_SIEMPRE.search(t)) or any(p.search(t) for p in _patrones(nombre_sistema))


# ── expresiones que no son cifras ───────────────────────────────────────────

_UNIDAD_DESPUES = (r"(?!\s*(?:%|por ciento|veces|dias?\b|d[ií]as?\b|horas?\b|minutos?\b|segundos?\b|semanas?\b|mes(?:es)?\b|a[ñn]os?\b|"
                   r"usuarios?\b|registros?\b|intentos?\b))")
_ESCALA = re.compile(r"\b(?:S|P|D|Pres|Dres|RI|RR)\s*=?\s*[1-9]\d?(?![\d.,]\d)\b" + _UNIDAD_DESPUES)
_ESCALA_EN_LETRAS = re.compile(r"\b((?:severidad|probabilidad|detectabilidad)(?:\s+residual)?)\s+(?:de\s+)?[1-5](?![\d.,]*\d)\b" + _UNIDAD_DESPUES,
                               re.IGNORECASE)
_DEL_DOCUMENTO = re.compile(r"\b([ií]tem|punto|secci[oó]n|apartado|versi[oó]n|revisi[oó]n)\s+(?:n(?:ro\.?|°|º|\.)\s*)?\d+(?:\.\d+)*(?![\d])"
                            + _UNIDAD_DESPUES, re.IGNORECASE)
# «un segundo analista» es un ordinal; «un segundo de demora», «un segundo despues» es tiempo
_SEGUNDO = re.compile(r"\b(un|el|al|del)\s+segundo\s+(?!(?:de|despues|antes|y|o|como|por|para|a|en|tras|mas|menos|completo|entero|luego|desde|"
                      r"hasta|que|sin|con)\b)(?=[^\W\d_])", re.IGNORECASE)
_DOBLE = re.compile(r"\b(?:doble|triple)\s+(?=(?:control|verificaci|chequeo|firma|revisi|ingreso|entrada|carga|validaci|confirmaci|"
                    r"autorizaci|digitaci|pesada|lectura|registro))", re.IGNORECASE)
# «los dos registros» es como «ambos»; «los dos dias» es un plazo
_LOS_DOS = re.compile(r"\b(los|las)\s+dos\b(?!\s*(?:%|por ciento|veces|d[ií]as?\b|horas?\b|minutos?\b|segundos?\b|semanas?\b|mes(?:es)?\b|"
                      r"a[ñn]os?\b))", re.IGNORECASE)


def sin_expresiones_de_lenguaje(texto: str) -> str:
    """El texto sin lo que parece un numero y no es una cantidad. Solo sirve para volver a mirar las cifras, nunca se guarda."""
    t = _ESCALA.sub("la escala", texto)
    t = _ESCALA_EN_LETRAS.sub(r"\1", t)
    t = _DEL_DOCUMENTO.sub(r"\1", t)
    t = _SEGUNDO.sub(r"\1 otro ", t)
    t = _DOBLE.sub("", t)
    return _LOS_DOS.sub(r"\1", t)


# ── lo que el mensaje de una tanda mostro ───────────────────────────────────

# bloques que no son datos del sistema: el motivo de una repesca, la referencia «MAN §3 (pag. 2)» del URS y la categoria GAMP
_BLOQUES_FUERA = re.compile(r"<(repesca|fuente_urs|gamp)\b[^<>]*>.*?</\1>", re.DOTALL)
_ETIQUETA = re.compile(r"</?(?:tanda|sistema|gamp|urs|fuente_urs|frs|fuente|item|cita|paso|interfaz|roles|funcion|gap)\b[^<>]*>")
_IDS = re.compile(r"\b(?:URS-NF|URS|FRS-IF|FRS|GAP|FC|PA)-\d{1,4}\b|\bPR\d{1,3}(?:\.P\d{1,3})?\b")


def contenido_del_mensaje(mensaje: str) -> str:
    """Solo el texto de los datos: sin etiquetas, atributos (ids, paginas, secciones) ni identificadores, que no respaldan ninguna cifra."""
    return _IDS.sub(" ", _ETIQUETA.sub("\n", _BLOQUES_FUERA.sub(" ", mensaje)))


# ── terminos ────────────────────────────────────────────────────────────────

_PARENTESIS = re.compile(r"\(([^()]*)\)")


def aclaraciones(texto: str) -> set:
    """Los contenidos entre parentesis, normalizados."""
    return {af.norm(m.group(1).strip()) for m in _PARENTESIS.finditer(texto)}


def siglas_definidas(texto: str) -> set:
    """Siglas (normalizadas) que el propio texto define: sus letras son las iniciales de las palabras que la acompañan («Punto de Venta (PV)»)."""
    definidas = set()

    def _iniciales(palabras):
        return "".join(w[0] for w in palabras)

    def _calza(sigla, palabras):
        resto = iter(_iniciales(palabras))
        return len(palabras) >= 2 and palabras[0][0] == sigla[0] and all(c in resto for c in sigla)

    for m in _PARENTESIS.finditer(texto):
        dentro = m.group(1).strip()
        if re.fullmatch(r"[A-ZÁÉÍÓÚÜÑ]{2,8}", dentro):                       # «Expansion (SIGLA)»
            sigla = af.norm(dentro)
            antes = re.findall(r"[a-z0-9]+", af.norm(texto[:m.start()]))[-(len(sigla) + 2):]
            if any(_calza(sigla, antes[k:]) for k in range(len(antes))):
                definidas.add(sigla)
        else:                                                                  # «SIGLA (expansion)»
            previa = re.search(r"\b([A-ZÁÉÍÓÚÜÑ]{2,8})\s*$", texto[:m.start()])
            if previa and _calza(af.norm(previa.group(1)), re.findall(r"[a-z0-9]+", af.norm(dentro))):
                definidas.add(af.norm(previa.group(1)))
    return definidas
