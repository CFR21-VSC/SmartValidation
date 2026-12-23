"""Comprobaciones deterministas de lo que un redactor afirma, comunes a HLRA, URS y FRS. Funciones puras: ninguna escribe ni llama a la red,
y los hallazgos son codigos cerrados con una referencia (id o seccion), nunca texto del documento ni de las fuentes."""
import re
import unicodedata


def texto_de_verificacion(tipo: str) -> str:
    """El codigo de las reglas de autoverificacion de un tipo (`urs`, `frs`, `hlra`) y de las reglas compartidas: lo cubre la huella de
    verificacion, asi que cambiar una regla cambia la version que queda anotada en cada corrida."""
    import os
    aqui = os.path.dirname(os.path.abspath(__file__))
    partes = []
    for nombre in (os.path.basename(__file__), f"redactor_{tipo}_autoverificar.py"):
        with open(os.path.join(aqui, nombre), encoding="utf-8") as f:
            partes.append(f.read())
    return "\n".join(partes)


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


# ── Terminos que el item agrega y la fuente que cita no trae ──────────────────────────────────────────────────────────────────
CODIGO_TERMINO = "termino_sin_fuente"
_ALFA = "A-ZÁÉÍÓÚÜÑ"
_RE_SIGLA = re.compile(rf"(?<![A-Za-z0-9{_ALFA.lower()}])[{_ALFA}][{_ALFA}0-9]+(?:[-/.][{_ALFA}0-9]+)*(?![A-Za-z0-9áéíóúüñ])")
_RE_ID_PROPIO = re.compile(r"^(?:URS-NF|URS|FRS-IF|FRS|RA|TC-IQ|TC-OQ|TC-PQ|COMP|FC|GAP)-\d{1,4}$|^PR?\d{1,3}$")
_UNIDADES = ("caracter\\w*|intento\\w*|dias?|horas?|minutos?|segundos?|semanas?|mes\\w*|años?|anos?|usuarios?|registros?|veces|copias?|"
             "mb|gb|kb|tb|mg|ml|kg|mm|cm|hz|ms|dpi|bits?|bytes?|campos?|filas?|columnas?|archivos?|paginas?|niveles?|roles?|pasos?|firmas?")
_RE_NUMERO = re.compile(rf"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(%|(?:{_UNIDADES})\b)", re.IGNORECASE)
_RE_ENTRE_MARCAS = re.compile(r"\(([^()]{2,80})\)|«([^»]{2,80})»|\"([^\"]{2,80})\"|“([^”]{2,80})”")
# Siglas del propio idioma de los documentos GxP (nombres de documentos, fases y marcos): no son terminos que la fuente deba traer.
PERMITIDAS = frozenset("""urs frs hlra vp ds ra ira rrm mtr piq poq ppq iiq ioq ipq riq roq rpq evra evprot evir ncr vsr iq oq pq gamp gxp
anmat fda ema cfr gmp tc fc gap nf if""".split())
_PALABRAS_NUMERO = {"cero": 0, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10,
                    "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "veinte": 20, "treinta": 30, "sesenta": 60, "cien": 100}


def _en(base_n: str, termino_n: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(termino_n)}(?![a-z0-9])", base_n) is not None


def _raices(t: str) -> set:
    return {w[:4] for w in re.findall(r"[a-z0-9]{4,}", t)}


def terminos_sin_fuente(texto, base, extra_permitidos=()) -> list:
    """Clases (codigos cerrados: «sigla», «numero», «entre_marcas») de los terminos del texto que no figuran en la base (el texto de las
    fuentes citadas), comparando sin mayusculas ni acentos. Se ignoran los ids propios (URS-001, P3, PR2), las siglas de los documentos GxP y
    las palabras de `extra_permitidos` (p. ej. el nombre del sistema). No devuelve ningun fragmento del texto."""
    t, b = str(texto or ""), norm(base)
    permitidos = PERMITIDAS | {norm(x) for x in extra_permitidos for x in str(x).split()}
    faltan = []

    def sin(tn: str) -> bool:
        return tn not in permitidos and not _en(b, tn)
    for m in _RE_SIGLA.finditer(t):
        tok = m.group(0)
        if _RE_ID_PROPIO.match(tok):
            continue
        tn = norm(tok)
        if tn in permitidos or _en(b, tn):
            continue
        partes = [p for p in re.split(r"[-/.]", tn) if p]
        if len(partes) > 1 and all(p in permitidos or _en(b, p) for p in partes):
            continue
        faltan.append("sigla")
    for m in _RE_NUMERO.finditer(t):
        n = m.group(1).replace(",", ".")
        palabras = [w for w, v in _PALABRAS_NUMERO.items() if str(v) == n]
        if not (re.search(rf"(?<![\d.,]){re.escape(m.group(1))}(?![\d])", b) or re.search(rf"(?<![\d.,]){re.escape(n)}(?![\d])", b.replace(",", "."))
                or any(_en(b, w) for w in palabras)):
            faltan.append("numero")
    for m in _RE_ENTRE_MARCAS.finditer(t):
        original = next(g for g in m.groups() if g).strip()
        c = norm(original)
        if _RE_SIGLA.fullmatch(original):
            continue                                   # una sigla entre marcas ya se juzga como sigla
        if re.fullmatch(r"[\W\d_]*", c) or c in b or all(p in permitidos for p in re.findall(r"[a-z0-9]+", c)):
            continue
        raices_b = {w[:4] for w in re.findall(r"[a-z0-9]{4,}", b)}
        palabras = re.findall(r"[a-z0-9]+", c)
        largas_sin_fuente = {r for r in _raices(c) if r not in raices_b}
        solo_cortas = not any(len(w) >= 4 for w in palabras)
        if largas_sin_fuente or (solo_cortas and len(palabras) == 1 and not _en(b, c)):
            faltan.append("entre_marcas")
    return faltan


CODIGO_FALLO = "autoverificacion_fallo"       # el mismo codigo con que el motor de autoverificacion avisa que no pudo verificar


def _donde_de(ctx, it) -> str:
    """El `donde` de un hallazgo de un item: su id de documento o, si no tiene, «clase-orden». El separador es un «-» porque el `donde` que
    admite el guardado (`redactor_base_guardar._DONDE`) no tiene «:» y lo reemplazaria por «0», perdiendo la ubicacion."""
    return str((ctx["ids"] or {}).get(it.get("id")) or f"{it.get('clase') or 'item'}-{it.get('orden', 0)}")


def hallazgos_de_terminos(ctx, base_de, permitidos_de=lambda paquete: (), *, campos_texto) -> list:
    """[(termino_sin_fuente, donde)] de los items del documento (texto y campos de texto) con algun termino ausente de las fuentes que citan.
    `base_de(item, paquete)` da el texto de esas fuentes (cada tipo de documento sabe leer las suyas). `donde` es el id del documento si lo tiene.
    `campos_texto`: los campos de `campos` que ESCRIBE el modelo (cada tipo declara los suyos); lo que calcula el codigo o es una lista
    cerrada no se mira."""
    out = []
    paquete = ctx["paquete"]
    for it in ctx["items"] or []:
        if not isinstance(it, dict) or it.get("estado") == "descartado" or not isinstance(it.get("texto"), str):
            continue
        piezas = [it["texto"]] + [v for k, v in (it.get("campos") or {}).items() if isinstance(v, str) and k in campos_texto]
        try:
            base = base_de(it, paquete)
        except Exception:          # noqa: BLE001 - sin poder leer sus fuentes no se juzga el item (otra comprobacion lo senala)
            continue
        if any(terminos_sin_fuente(p, base, permitidos_de(paquete)) for p in piezas):
            out.append((CODIGO_TERMINO, _donde_de(ctx, it)))
    return out


# ── «No debe» (regla para la persona) no es un control del sistema ────────────────────────────────────────────────────────────
CODIGO_CONTROL = "control_sin_fuente"
_RE_CONTROL = re.compile(r"\b(?:impid\w*|imped\w*|bloque(?!s?\b)\w*|restring\w*|restrinj\w*|restric\w*|prohib\w*|inhabilit\w*)")      # «bloques» (sustantivo) no
# La fuente que niega la posibilidad dice lo mismo que un control con otras palabras: «no se puede editar», «no permite», «solo X puede», «inaccesible».
_RE_NEGACION_POSIBLE = re.compile(r"\bno\s+(?:se\s+)?(?:puede|pueden|permite|permiten|admite|admiten)\b|\bno\s+es\s+posible\b|\bsolo\b[^.;]{0,60}\bpuede\w*|\binaccesib\w*|\bimposible\b")


# «Permisos diferenciados», «acceso restringido por rol»…: un control de acceso que una simple lista de roles no dice.
_RE_PERMISOS_POR_ROL = re.compile(r"\b(?:permisos?|accesos?|perfiles?|privilegios?|autorizaci\w+)\s+(?:\w+\s+){0,2}?(?:diferenciad\w+|segregad\w+|restringid\w+|distint\w+|por\s+rol\w*|"
                                  r"segun\s+(?:el\s+)?rol\w*)|\b(?:diferenciar|segregar)\s+(?:los\s+)?(?:permisos|accesos)\b")


def control_sin_fuente(texto, base) -> bool:
    """¿El texto dice que el sistema impide, bloquea, restringe o prohibe algo y ninguna de esas ideas figura en la fuente? (Si la fuente
    solo dice que una persona «no debe» hacerlo, convertirlo en un control del sistema es agregar algo que la fuente no trae)."""
    b, t = norm(base), norm(texto)
    if _RE_PERMISOS_POR_ROL.search(t) and not _RE_PERMISOS_POR_ROL.search(b):       # la fuente solo enumera roles y el texto les inventa permisos
        return True
    return bool(_RE_CONTROL.search(t)) and not _RE_CONTROL.search(b) and not _RE_NEGACION_POSIBLE.search(b)


def hallazgos_de_controles(ctx, base_de) -> list:
    out = []
    for it in ctx["items"] or []:
        if not isinstance(it, dict) or it.get("estado") == "descartado" or not isinstance(it.get("texto"), str):
            continue
        try:
            base = base_de(it, ctx["paquete"])
        except Exception:          # noqa: BLE001
            continue
        if control_sin_fuente(it["texto"], base):
            out.append((CODIGO_CONTROL, _donde_de(ctx, it)))
    return out


# ── Actor (rol o area) que el item agrega y la fuente que cita no nombra ─────────────────────────────────────────────────────
CODIGO_ACTOR = "actor_sin_fuente"
_ART = r"(?:el|un|los|unos|del|al|cada|otro|otros|dicho)"
# Contexto que vuelve «area» a un sustantivo corriente (produccion, mantenimiento, sistemas...): sin el, «mantenimiento del sistema» no es un actor.
_AREA = (r"(?:areas?|departamentos?|sectores?|sector|personal|gerencias?|jefaturas?|jefes?|servicios?|divisiones?|direcciones?|coordinaciones?|"
         r"responsables?|supervisor(?:es|a|as)?|tecnicos?|analistas?)\s+de(?:l|\s+la|\s+los|\s+las)?\s+")
# clave -> (patron en el texto del item, patron en la fuente). Sobre texto normalizado (sin acentos ni mayusculas). El de la fuente es mas amplio:
# cualquier variante de la misma raiz la habilita. Lista cerrada; la aprueba el dueño.
_ACTORES = {
    "analista": (r"analistas?", r"analistas?"),
    "supervisor": (r"supervisor(?:es|a|as)?", r"supervis\w*"),
    "operador": (r"operador(?:es|a|as)?", r"operador(?:es|a|as)?"),
    "operario": (r"operari[oa]s?", r"operari[oa]s?"),
    "administrador": (r"administrador(?:es|a|as)?", r"administrador(?:es|a|as)?"),
    "auditor": (r"auditor(?:es|a|as)?", r"auditor(?:es|a|as)?|auditan?|auditad[oa]s?\s+por"),
    "revisor": (r"revisor(?:es|a|as)?", r"revisor(?:es|a|as)?|revisan?|revisad[oa]s?\s+por|revision\s+por"),
    "aprobador": (r"aprobador(?:es|a|as)?", r"aprob\w*|aprueb\w*"),
    "tecnico": (rf"(?<!director )(?<!directora )(?<!directores )(?<!directoras )(?:{_ART}\s+)tecnic[oa]s?", r"tecnic[oa]s?"),
    "jefe": (r"jef[ea]s?", r"jef[ea]s?"),
    "gerente": (r"gerentes?", r"gerentes?"),
    "direccion_tecnica": (r"director(?:es|a|as)?\s+tecnic[oa]s?|direccion\s+tecnica", r"director(?:es|a|as)?\s+tecnic[oa]s?|direccion\s+tecnica"),
    "farmaceutico": (rf"{_ART}\s+farmaceuticos?|farmaceutic[oa]s?\s+(?:responsable|director|directora|de turno|a cargo)", r"farmaceutic[oa]s?"),
    "responsable": (r"responsables?\s+de(?:l|\s+la|\s+los|\s+las)?\s+[a-z]+", r"responsables?"),
    "inspector": (r"inspector(?:es|a|as)?", r"inspector(?:es|a|as)?"),
    "verificador": (r"verificador(?:es|a|as)?(?!\s+de\b)", r"verificador(?:es|a|as)?|verifican?|verificad[oa]s?\s+por"),
    "usuario_clave": (r"usuarios?\s+claves?", r"usuarios?\s+claves?"),
    "calidad_qc": (r"control(?:es)?\s+de\s+(?:la\s+)?calidad|qc", r"control(?:es)?\s+de\s+(?:la\s+)?calidad|qc"),
    "calidad_qa": (r"garantia\s+de\s+(?:la\s+)?calidad|aseguramiento\s+de\s+(?:la\s+)?calidad|qa", r"garantia\s+de\s+(?:la\s+)?calidad|aseguramiento\s+de\s+(?:la\s+)?calidad|qa"),
    "produccion": (rf"{_AREA}produccion", r"produccion"),
    "deposito": (rf"{_AREA}(?:depositos?|almacen(?:es)?)", r"depositos?|almacen(?:es)?"),
    "mantenimiento": (rf"{_AREA}mantenimiento", r"mantenimiento"),
    "ingenieria": (rf"{_AREA}ingenieria", r"ingenieri[ao]\w*|ingenier[oa]s?"),
    "sistemas_ti": (rf"{_AREA}(?:sistemas|ti|tecnologias?\s+de\s+(?:la\s+)?informacion)", r"sistemas|ti|tecnologias?\s+de\s+(?:la\s+)?informacion"),
    "asuntos_regulatorios": (r"asuntos\s+regulatorios", r"asuntos\s+regulatorios"),
    "laboratorio": (rf"{_AREA}laboratorios?", r"laboratorios?"),
    "proveedor": (r"proveedor(?:es|a|as)?", r"proveedor(?:es|a|as)?"),
}
_LIM = r"(?<![a-z0-9-])(?:{})(?![a-z0-9-])"
_RE_ACTOR = {k: (re.compile(_LIM.format(t)), re.compile(_LIM.format(b))) for k, (t, b) in _ACTORES.items()}
ACTORES = tuple(_ACTORES)
# Lo que el item dice para declarar justo que el actor NO esta definido («un aprobador no definido», «sin revisor asignado», «no esta definido el
# aprobador»): no es un actor que el item agrega. Se quita del texto antes de buscar al actor; el resto del texto se sigue mirando.
_SIN_DEFINIR = r"(?:definid|identificad|asignad|designad|especificad)\w*"
_RE_ACTOR_INDEFINIDO = {k: re.compile(
    rf"(?<![a-z0-9-])(?:(?:{t})\s+(?:\w+\s+)?(?:no\s+(?:esta\s+|ha\s+sido\s+|fue\s+)?{_SIN_DEFINIR}|sin\s+(?:definir|asignar|identificar|designar))"
    rf"|sin\s+(?:(?:{t})\s+{_SIN_DEFINIR})"
    rf"|no\s+(?:esta\s+|ha\s+sido\s+)?{_SIN_DEFINIR}\s+(?:(?:el|la|un|una)\s+)?(?:{t})"
    rf"|no\s+se\s+(?:define|asigna|identifica|designa|especifica)\s+(?:(?:el|la|un|una)\s+)?(?:{t}))(?![a-z0-9-])") for k, (t, _b) in _ACTORES.items()}


def actores_sin_fuente(texto, base, ignorar=()) -> list:
    """Claves cerradas (de `ACTORES`) de los actores (roles o areas) que el texto nombra y la base (el texto de las fuentes que cita el item) no
    nombra en ninguna variante de genero ni numero. Palabra completa, sin acentos ni mayusculas; «QA» es garantia o aseguramiento de la calidad,
    «QC» es control de calidad. «Usuario», «el sistema», «personal» y «la empresa» no son actores, ni «responsable» sin «de <algo>». No devuelve
    ningun fragmento del texto. `ignorar`: claves que no se juzgan."""
    t, b = norm(texto), norm(base)
    out = []
    for k, (en_texto, en_base) in _RE_ACTOR.items():
        if k in ignorar or not en_texto.search(t):
            continue
        t_k = _RE_ACTOR_INDEFINIDO[k].sub(" ", t)       # «un aprobador no definido» declara que no hay actor, no lo agrega
        if en_texto.search(t_k) and not en_base.search(b):
            out.append(k)
    return out


def actores_declarados(origenes, paquete) -> str:
    """Los actores que declaran la ficha (`roles_usuarios`) y el mapa (el «quien» de cada paso) cuando el item cita la ficha o el mapa."""
    partes = []
    tipos = {o.get("tipo") for o in origenes or [] if isinstance(o, dict)}
    try:
        if "ficha" in tipos:
            partes += [str(r.get("rol") or "") for r in (paquete.get("ficha") or {}).get("roles_usuarios") or [] if isinstance(r, dict)]
        if "mapa" in tipos:
            partes += [str(p.get("quien") or "") for p in (paquete.get("mapa") or {}).get("pasos") or [] if isinstance(p, dict)]
    except (AttributeError, TypeError):
        pass
    return " ".join(x for x in partes if x)


def _proveedor_del_paquete(paquete):
    """(¿el paquete trae el dato del proveedor?, el texto que lo declara). Si la clave `sistema.proveedor` no viaja en el paquete (el del URS)
    no hay con que juzgar al actor «proveedor» y no se mira; si viaja y esta declarado, el nombre y la palabra «proveedor» son base."""
    sis = paquete.get("sistema") if isinstance(paquete, dict) else None
    if not isinstance(sis, dict) or "proveedor" not in sis:
        return False, ""
    nombre = str(sis.get("proveedor") or "").strip()
    return True, (f"proveedor {nombre}" if nombre else "")


def hallazgos_de_actores(ctx, base_de, *, campos_texto, clases) -> list:
    """[(actor_sin_fuente, donde)]: items de las `clases` (los que afirman algo del sistema o del proceso) con algun actor ausente de las fuentes que
    citan. `base_de(item, paquete)` da esa base (cada tipo la arma con sus fuentes y lo que hereda). Los puntos abiertos y los descartados no se miran."""
    out = []
    paquete = ctx["paquete"]
    sistema = str((paquete.get("sistema") or {}).get("nombre") or "") if isinstance(paquete, dict) else ""
    viaja, declarado = _proveedor_del_paquete(paquete)
    sistema = (sistema + " " + declarado).strip()
    ignorar = () if viaja else ("proveedor",)
    for it in ctx["items"] or []:
        if (not isinstance(it, dict) or it.get("estado") == "descartado" or it.get("clase") not in clases or not isinstance(it.get("texto"), str)
                or es_punto_neutro(it["texto"])):
            continue
        piezas = [it["texto"]] + [v for k, v in (it.get("campos") or {}).items() if isinstance(v, str) and k in campos_texto]
        try:
            base = base_de(it, paquete) + " " + sistema
        except Exception:          # noqa: BLE001 - sin poder leer sus fuentes no se juzga el item: se avisa que no se pudo verificar
            out.append((CODIGO_FALLO, _donde_de(ctx, it)))
            continue
        if any(actores_sin_fuente(p, base, ignorar) for p in piezas):
            out.append((CODIGO_ACTOR, _donde_de(ctx, it)))
    return out


# ── Carencia sin marcar: el requisito pide lo contrario de algo que la fuente documenta como ausente ──────────────────────────────
CODIGO_CARENCIA = "carencia_sin_marcar"
FRASE_CARENCIA = "Surge de una carencia documentada"
_RE_AUSENCIA = re.compile(r"\b(?:no\s+(?:tiene|tienen|posee|poseen|hay|existe|existen|cuenta\s+con|se\s+(?:conserva|conservan|cifra|cifran|registra|registran|"
                          r"guarda|guardan|almacena|almacenan))|no\s+(?:describe|describen|documenta|documentan|define|definen|especifica|especifican|menciona|mencionan|incluye|incluyen)|sin|carece\w*\s+de|falta\w*\s+de|ausencia\s+de)\b")
_RE_NEGATIVO = re.compile(r"\b(?:no|sin|nunca|evitar|impedir|prohibir)\b|impid\w*|imped\w*|prohib\w*|restring\w*|bloque(?!s?\b)\w*")


_COMUNES_CARENCIA = {"sistema", "debe", "deben", "poder", "puede", "mediante", "cuando", "desde", "hacia", "entre", "sobre", "datos", "forma", "todos",
                     "todas", "cada", "otros", "otras", "tiene", "tienen"}


def tokens(t: str) -> list:
    return re.findall(r"[a-z0-9]+", t)


def _contenido(w: str) -> bool:
    return len(w) >= 5 and not w.isdigit() and w not in _COMUNES_CARENCIA


def _troncos(toks) -> set:
    return {t[:5] for t in toks if _contenido(t)}


def carencia_sin_marcar(texto, base) -> bool:
    """¿La fuente documenta una ausencia («sin conservar…», «no tiene…», «carece de…») y el requisito, afirmativo, pide justo eso? El concepto
    de la ausencia son las palabras de contenido que siguen a la negacion (hasta el signo de puntuacion o seis palabras); coincide si el
    requisito comparte al menos dos de ellas (por su raiz de cinco letras)."""
    t = norm(texto)
    if _RE_NEGATIVO.search(t):
        return False
    propios = _troncos(tokens(t))
    for seg in re.split(r"[.;:,()\n]", norm(base)):
        for m in _RE_AUSENCIA.finditer(seg):
            concepto = _troncos(tokens(seg[m.end():])[:6])
            if len(concepto) >= 2 and len(concepto & propios) >= 2:
                return True
    return False


CODIGO_PUNTO_SIN_TEMA = "punto_sin_tema_comun"


def punto_sin_tema_comun(texto, bases) -> bool:
    """¿Ninguna palabra del tema del punto abierto (lo que sigue a «Las fuentes difieren sobre») figura en TODAS las fuentes que cita? Dos
    fuentes difieren sobre un hecho solo si hablan de lo mismo; si no comparten ni el sustantivo central, no hay contradiccion."""
    t = norm(texto)
    tema = _troncos(tokens(t[len(norm(PUNTO_PREFIJO)):] if t.startswith(norm(PUNTO_PREFIJO)) else t))
    comunes = None
    for b in bases:
        s = _troncos(tokens(norm(b)))
        comunes = s if comunes is None else comunes & s
    return bool(tema) and comunes is not None and not (tema & comunes)


def hallazgos_de_tema_de_puntos(ctx, base_de) -> list:
    """[(punto_sin_tema_comun, donde)] por cada punto abierto cuyas fuentes no comparten el tema; la salida es guardarlo igual."""
    out, n = [], 0
    for it in ctx["items"] or []:
        if not isinstance(it, dict) or it.get("clase") not in CLASES_DE_PUNTO or it.get("estado") == "descartado" or not isinstance(it.get("texto"), str):
            continue
        n += 1
        try:
            bases = [base_de({"origenes": [o]}, ctx["paquete"]) for o in it.get("origenes") or [] if isinstance(o, dict)]
        except Exception:          # noqa: BLE001
            continue
        if len(bases) >= 2 and punto_sin_tema_comun(it["texto"], bases):
            out.append((CODIGO_PUNTO_SIN_TEMA, f"PUNTO-{n}"))
    return out


def hallazgos_de_carencias(ctx, base_de, ya_marcada) -> list:
    """Requisitos funcionales o no funcionales cuya fuente documenta una ausencia y que piden lo contrario sin la marca de carencia.
    `ya_marcada(ctx, id_del_documento)` dice si la fila del documento ya lleva la marca (la correccion se aplica sobre el documento)."""
    out = []
    for it in ctx["items"] or []:
        if (not isinstance(it, dict) or it.get("estado") == "descartado" or it.get("clase") not in ("funcional", "no_funcional")
                or not isinstance(it.get("texto"), str) or (it.get("campos") or {}).get("carencia")):
            continue
        ident = (ctx["ids"] or {}).get(it.get("id"))
        if not ident or ya_marcada(ctx, ident):
            continue
        try:
            base = base_de(it, ctx["paquete"])
        except Exception:          # noqa: BLE001
            continue
        if carencia_sin_marcar(it["texto"], base):
            out.append((CODIGO_CARENCIA, str(ident)))
    return out


# ── Puntos abiertos: lo que las fuentes dicen distinto no lo resuelve el agente ni se calla ──────────────────────────────────────
CLASE_PUNTO = "punto_abierto"
# El FRS no crea puntos abiertos (solo hereda los del URS): lo que ve incompatible y el URS no declaro es un aviso para la persona.
CLASE_CONTRADICCION = "contradiccion_no_declarada"
CLASES_DE_PUNTO = (CLASE_PUNTO, CLASE_CONTRADICCION)
PUNTO_PREFIJO = "Las fuentes difieren"
PUNTO_MIN = 35                      # «Las fuentes difieren sobre» y el tema: sin el tema no es un punto
PUNTO_MAX = 5                       # por tanda: mas que eso es un indicio de que el agente no esta leyendo, no de que las fuentes chocan
TITULO_PUNTOS = "PUNTOS ABIERTOS"
INTRO_PUNTOS = ("Las fuentes del sistema difieren sobre los puntos que siguen. El documento no elige entre ellas: "
                "queda a decisión del responsable del proceso.")
CODIGO_ORIGEN_EN_PUNTO = "origen_en_punto_abierto"


def es_punto_neutro(texto) -> bool:
    """El punto abierto describe la diferencia («Las fuentes difieren sobre…») sin elegir una de las partes."""
    return isinstance(texto, str) and norm(texto).startswith(norm(PUNTO_PREFIJO))


def claves_de_origen(origenes) -> set:
    return {(o.get("tipo"), o.get("ref")) for o in origenes or [] if isinstance(o, dict)}


def deduplicar_puntos(puntos: list) -> list:
    """El mismo conjunto de origenes es el mismo punto abierto (aunque vengan de otra tanda o con otras palabras): se conserva el primero."""
    vistos, out = set(), []
    for p in puntos:
        clave = frozenset(claves_de_origen(p.get("origenes")))
        if clave and clave in vistos:
            continue
        vistos.add(clave)
        out.append(p)
    return out


def hallazgos_de_puntos(ctx) -> list:
    """[(origen_en_punto_abierto, donde)]: un item que no es punto abierto y cita un origen que un punto abierto da por contradictorio
    toma partido por una de las fuentes; el punto ya dice que no hay una sola respuesta."""
    items = [i for i in ctx["items"] or [] if isinstance(i, dict) and i.get("estado") != "descartado"]
    en_punto = set()
    for i in items:
        if i.get("clase") in CLASES_DE_PUNTO:
            en_punto |= claves_de_origen(i.get("origenes"))
    out = []
    for i in items:
        if i.get("clase") not in CLASES_DE_PUNTO and claves_de_origen(i.get("origenes")) & en_punto:
            out.append((CODIGO_ORIGEN_EN_PUNTO, _donde_de(ctx, i)))
    return out
