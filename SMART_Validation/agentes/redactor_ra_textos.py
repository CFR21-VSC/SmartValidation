"""Redactor del RA: reglas propias de lectura del texto (no tocan las compartidas con URS, FRS y HLRA). Funciones puras; no copian ni
registran texto.

- Juicio de aptitud: en un RA «apto», «aptitud» o «verificable» dichos de un equipo, un material, un resultado o una persona son parte del
  peligro. Solo se marcan las recomendaciones y los juicios sobre el SISTEMA validado o su estado de cumplimiento.
- Cifras: los ordinales y cuantificadores de lenguaje, las referencias a la escala S/P/D y los numeros de item o seccion no son cifras.
  Tampoco un conteo en letras sin unidad de medida («dos bultos»). Una cantidad con unidad de medida (tiempo, magnitud fisica, porcentaje,
  intentos) sigue necesitando respaldo. El control existente no usa estas excepciones.
"""
import re

from . import redactor_afirmaciones as af, redactor_urs_modelo as um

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

# unidades de medida: con una de estas detras, un numero es un limite, un plazo o una frecuencia
_PALABRAS_DE_MEDIDA = ("ms milisegundo milisegundos s seg segs segundo segundos min mins minuto minutos h hs hr hrs hora horas d dia dias "
                       "semana semanas mes meses ano anos kb mb gb tb kilobytes megabytes gigabytes terabytes bit bits byte bytes "
                       "c ºc grado grados kelvin ug µg mg g kg gramo gramos miligramo miligramos microgramo microgramos kilogramo kilogramos "
                       "ul µl ml l litro litros mililitro mililitros microlitro microlitros um µm nm mm cm m km metro metros milimetro "
                       "milimetros centimetro centimetros micrometro micrometros micron micrones bar mbar psi pa kpa mpa pascal atm ppm ppb "
                       "ufc rpm hz khz mhz v mv w kw ph mol mmol lux db ui intento intentos reintento reintentos caracter caracteres "
                       "digito digitos").split()
_MEDIDAS = frozenset(um._canon_unidad(p) for p in _PALABRAS_DE_MEDIDA) | {"%"}
_SIGUE_MEDIDA = (r"(?:\s*(?:%|°|º|por\s+ciento\b|(?:" + "|".join(sorted({p for p in _PALABRAS_DE_MEDIDA} | {"días", "día", "años", "año"},
                                                                     key=len, reverse=True)) + r")\b))")

_UNIDAD_DESPUES = (r"(?!\s*(?:%|por ciento|veces|dias?\b|d[ií]as?\b|horas?\b|minutos?\b|segundos?\b|semanas?\b|mes(?:es)?\b|a[ñn]os?\b|"
                   r"usuarios?\b|registros?\b|intentos?\b))")
_ESCALA = re.compile(r"\b(?:S|P|D|Pres|Dres|RI|RR)\s*=?\s*[1-9]\d?(?![\d.,]\d)\b" + _UNIDAD_DESPUES)
_ESCALA_EN_LETRAS = re.compile(r"\b((?:severidad|probabilidad|detectabilidad)(?:\s+residual)?)\s+(?:de\s+)?[1-5](?![\d.,]*\d)\b" + _UNIDAD_DESPUES,
                               re.IGNORECASE)
_DEL_DOCUMENTO = re.compile(r"\b([ií]tem|punto|secci[oó]n|apartado|versi[oó]n|revisi[oó]n)\s+(?:n(?:ro\.?|°|º|\.)\s*)?\d+(?:\.\d+)*(?![\d])"
                            + _UNIDAD_DESPUES, re.IGNORECASE)
# «un segundo analista» es un ordinal; «un segundo de demora», «un segundo despues» es tiempo
# la escala del propio analisis dicha en prosa: «P y D son 3», «la P baja a 1», «la severidad es 4», «S, P y D quedan en 4, 2 y 3»
_FACTOR = r"(?:(?-i:S|P|D|Pres|Dres|RI|RR)\b|(?:severidad|probabilidad|detectabilidad|detecci[oó]n)\b)(?:\s+residual(?:es)?)?"
_VALOR = r"(?:[1-5]|uno|dos|tres|cuatro|cinco)(?![\w]|[.,]\d)(?!" + _SIGUE_MEDIDA + ")"
_NEXO = (r"(?:\s*[=:]\s*|\s+(?:(?:se\s+)?(?:es|son|vale|valen|queda|quedan|baja|bajan|sube|suben|mantiene|mantienen|sigue|siguen|est[aá]|"
         r"est[aá]n|fija|fijan)\s+)?(?:(?:en|a|de|como)\s+)?)")
_ESCALA_EN_PROSA = re.compile(r"\b(" + _FACTOR + r"(?:(?:\s*,\s*|\s+(?:y|e)\s+)(?:(?:la|su)\s+)?" + _FACTOR + r")*)" + _NEXO + _VALOR
                              + r"(?:(?:\s*,\s*|\s+(?:y|e)\s+)" + _VALOR + r")*", re.IGNORECASE)
# «una hora errónea» o «de referencia» es un dato, no una duracion de una hora
_UNA_HORA = re.compile(r"\b(un|una)\s+(?=(?:hora|d[ií]a|minuto|segundo)\s+(?:de\s+referencia\b|err[oó]ne|equivocad|incorrect|falsa?\b|"
                       r"distint|diferent|inv[aá]lid|inexact|que\s+no\b))", re.IGNORECASE)
# «un/una» + unidad de tiempo es articulo («pierde un dia de registros») salvo que un gatillo de plazo lo vuelva cantidad («durante un mes»,
# «un dia despues»). Solo se aplica al texto evaluado de la prosa del RA, nunca a la base ni al control
_TIEMPO = r"(?:milisegundo|segundo|minuto|hora|d[ií]a|semana|mes|a[ñn]o)"
_ARTICULO_DE_TIEMPO = re.compile(r"\b(?:un|una)\b(?=\s+" + _TIEMPO + r"\b)", re.IGNORECASE)
_GATILLO_ANTES = re.compile(r"\b(?:durante|cada|por|en|tras|hasta|m[aá]s de|menos de|al cabo de|luego de|despu[eé]s de|dentro de|antes de|s[oó]lo|"
                            r"pasad[oa]s?|m[aá]ximo|m[ií]nimo|quedan?|esperan?|duran?|demoran?|tardan?|llegan?|se entrega|abiert[oa])\s+$",
                            re.IGNORECASE)
_GATILLO_DESPUES = re.compile(r"\s+" + _TIEMPO + r"\s+(?:despu[eé]s|antes|m[aá]s tarde|de m[aá]s|de atraso|de demora|de retraso|entero|"
                              r"y medi[oa]|de inactividad|fuera|sin)\b", re.IGNORECASE)
_CONTEO = re.compile(r"\b(?:dos|tres|cuatro|cinco|seis|siete|ocho|nueve)\b(?!" + _SIGUE_MEDIDA + r")(?!\s+(?:mil\b|millon))", re.IGNORECASE)
_ANTES_DE_UN_NUMERO_LARGO = re.compile(r"(?:(?:treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|veinte)\s+y|mil|cientos?)\s+$",
                                       re.IGNORECASE)


def _sin_conteos(texto: str) -> str:
    """Los numeros en letras del uno al nueve que solo cuentan cosas. No toca el final de un numero compuesto («treinta y cinco»)."""
    return _CONTEO.sub(lambda m: m.group(0) if _ANTES_DE_UN_NUMERO_LARGO.search(texto[:m.start()]) else "varios", texto)


def sin_respaldo(texto: str, base: str) -> list:
    """Las cantidades [(numero, unidad|None)] del texto que no figuran en la base. Con una unidad de medida tiene que ser la misma unidad; si
    la palabra que sigue no es una unidad de medida («80 frente a 85»), alcanza con el numero."""
    del_origen = um.figuras_de(base)
    return [(n, u) for n, u in um.figuras_de(_sin_conteos(sin_expresiones_de_lenguaje(texto)))
            if not any(n == n2 and (u is None or u == u2 or u not in _MEDIDAS) for n2, u2 in del_origen)]


def cifras_respaldadas(texto: str, base: str) -> bool:
    return not sin_respaldo(texto, base)


def nombre_de_cifra(figura: tuple) -> str:
    """La cifra con su unidad normalizada; una palabra que no es unidad de medida es texto del riesgo y no se repite."""
    n, u = figura
    return f"{n} {u}" if u in _MEDIDAS else n


def _articulos_sin_gatillo(texto: str) -> str:
    def cambiar(m):
        antes = texto[:m.start()]
        if (_GATILLO_ANTES.search(antes) or _ANTES_DE_UN_NUMERO_LARGO.search(antes)          # «treinta y un dias» es un numero
                or _GATILLO_DESPUES.match(texto, m.end())):
            return m.group(0)
        return "la"
    return _ARTICULO_DE_TIEMPO.sub(cambiar, texto)


_SEGUNDO = re.compile(r"\b(un|el|al|del)\s+segundo\s+(?!(?:de|despues|antes|y|o|como|por|para|a|en|tras|mas|menos|completo|entero|luego|desde|"
                      r"hasta|que|sin|con)\b)(?=[^\W\d_])", re.IGNORECASE)
_DOBLE = re.compile(r"\b(?:doble|triple)\s+(?=(?:control|verificaci|chequeo|firma|revisi|ingreso|entrada|carga|validaci|confirmaci|"
                    r"autorizaci|digitaci|pesada|lectura|registro))", re.IGNORECASE)
# «los dos registros» es como «ambos»; «los dos dias» es un plazo
_LOS_DOS = re.compile(r"\b(los|las)\s+dos\b(?!\s*(?:%|por ciento|veces|d[ií]as?\b|horas?\b|minutos?\b|segundos?\b|semanas?\b|mes(?:es)?\b|"
                      r"a[ñn]os?\b))", re.IGNORECASE)


def sin_expresiones_de_lenguaje(texto: str) -> str:
    """El texto sin lo que parece un numero y no es una cantidad. Solo sirve para volver a mirar las cifras, nunca se guarda."""
    t = _articulos_sin_gatillo(_UNA_HORA.sub("la ", texto))       # `_UNA_HORA`: con gatillo, «en una hora equivocada» sigue siendo un dato
    t = _ESCALA_EN_PROSA.sub("la escala", t)
    t = _ESCALA.sub("la escala", t)
    t = _ESCALA_EN_LETRAS.sub(r"\1", t)
    t = _DEL_DOCUMENTO.sub(r"\1", t)
    t = _SEGUNDO.sub(r"\1 otro ", t)
    t = _DOBLE.sub("", t)
    return _LOS_DOS.sub(r"\1", t)


# ── lo que el mensaje de una tanda mostro ───────────────────────────────────

# bloques que no son datos del sistema: el motivo de una repesca, la referencia «MAN §3 (pag. 2)» del URS y la categoria GAMP
_BLOQUES_FUERA = re.compile(r"<(repesca|fuente_urs|gamp|solo_fuentes)\b[^<>]*>.*?</\1>", re.DOTALL)
_ETIQUETA = re.compile(r"</?(?:tanda|sistema|gamp|urs|urs_relacionado|fuente_urs|frs|regla|fuente|item|cita|paso|interfaz|roles|funcion|gap)\b[^<>]*>")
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
