"""Comprobaciones deterministas de lo que un redactor afirma, comunes a HLRA, URS y FRS. Funciones puras: ninguna escribe ni llama a la red,
y los hallazgos son codigos cerrados con una referencia (id o seccion), nunca texto del documento ni de las fuentes."""
import re
import unicodedata
from dataclasses import dataclass
from typing import Callable

from . import mapeador_refs as _refs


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
anmat fda ema cfr gmp tc fc gap nf if capa oos oot sop poe bpf qa qc""".split())
_PALABRAS_NUMERO = {"cero": 0, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10,
                    "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "veinte": 20, "treinta": 30, "sesenta": 60, "cien": 100}


def _en(base_n: str, termino_n: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(termino_n)}(?![a-z0-9])", base_n) is not None


def _raices(t: str) -> set:
    return {w[:4] for w in re.findall(r"[a-z0-9]{4,}", t)}


def _raiz_unidad(u) -> str:
    """La raiz de una unidad («intentos», «intento» -> «int»): el numero solo cuenta con la misma unidad."""
    return norm(u)[:3]


def _numero_en(b: str, texto_n: str, n: str) -> bool:
    return bool(re.search(rf"(?<![\d.,]){re.escape(texto_n)}(?![\d])", b) or re.search(rf"(?<![\d.,]){re.escape(n)}(?![\d])", b.replace(",", ".")))


_RE_COORD_ANTES = re.compile(rf"([{_ALFA}][{_ALFA}0-9]+)\s+(?:o|u|y|e)\s+$")
_RE_COORD_DESPUES = re.compile(rf"\s+(?:o|u|y|e)\s+([{_ALFA}][{_ALFA}0-9]+)(?![A-Za-z0-9áéíóúüñ])")


def _coordinada_con_la_fuente(t, m, b) -> bool:
    """¿La sigla esta coordinada («DENTRO o FUERA») con otra etiqueta en mayusculas que si figura en la fuente citada (una sigla permitida no basta)? Es una etiqueta de pantalla."""
    for v in (_RE_COORD_ANTES.search(t[:m.start()]), _RE_COORD_DESPUES.match(t[m.end():])):
        if v and _en(b, norm(v.group(1))):
            return True
    return False


def palabras_comunes(texto) -> set:
    """Las palabras del texto escritas en minuscula (o solo con inicial mayuscula), normalizadas: una sigla en mayusculas cuya forma comun esta
    aca («DENTRO» y «dentro») es una palabra, no una sigla."""
    return {norm(w) for w in re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}", str(texto or "")) if w[1:] == w[1:].lower()}


def claves_sin_fuente(texto, base, extra_permitidos=(), comunes=frozenset()) -> list:
    """[(clase, clave)] de los terminos del texto que no figuran en la base: la clase es «sigla», «numero» o «entre_marcas» y la clave es
    interna (la sigla normalizada, el numero con la raiz de su unidad, lo que va entre marcas): sirve para comparar y buscar en otras
    fuentes, nunca para mostrar ni auditar."""
    t, b = str(texto or ""), norm(base)
    permitidos = PERMITIDAS | {norm(x) for x in extra_permitidos for x in str(x).split()}
    faltan = []
    for m in _RE_SIGLA.finditer(t):
        tok = m.group(0)
        if _RE_ID_PROPIO.match(tok):
            continue
        tn = norm(tok)
        if tn in permitidos or tn in comunes or _en(b, tn) or _coordinada_con_la_fuente(t, m, b):
            continue
        partes = [p for p in re.split(r"[-/.]", tn) if p]
        if len(partes) > 1 and all(p in permitidos or p in comunes or _en(b, p) for p in partes):
            continue
        faltan.append(("sigla", tn))
    for m in _RE_NUMERO.finditer(t):
        n = m.group(1).replace(",", ".")
        palabras = [w for w, v in _PALABRAS_NUMERO.items() if str(v) == n]
        if not (_numero_en(b, m.group(1), n) or any(_en(b, w) for w in palabras)):
            faltan.append(("numero", (n, _raiz_unidad(m.group(2)))))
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
            faltan.append(("entre_marcas", c))
    return faltan


def terminos_sin_fuente(texto, base, extra_permitidos=()) -> list:
    """Clases (codigos cerrados: «sigla», «numero», «entre_marcas») de los terminos del texto que no figuran en la base (el texto de las
    fuentes citadas), comparando sin mayusculas ni acentos. Se ignoran los ids propios (URS-001, P3, PR2), las siglas de los documentos GxP y
    las palabras de `extra_permitidos` (p. ej. el nombre del sistema). No devuelve ningun fragmento del texto."""
    return [clase for clase, _clave in claves_sin_fuente(texto, base, extra_permitidos)]


CODIGO_FALLO = "autoverificacion_fallo"       # el mismo codigo con que el motor de autoverificacion avisa que no pudo verificar


def _donde_de(ctx, it) -> str:
    """El `donde` de un hallazgo de un item: su id de documento o, si no tiene, «clase-orden». El separador es un «-» porque el `donde` que
    admite el guardado (`redactor_base_guardar._DONDE`) no tiene «:» y lo reemplazaria por «0», perdiendo la ubicacion."""
    return str((ctx["ids"] or {}).get(it.get("id")) or f"{it.get('clase') or 'item'}-{it.get('orden', 0)}")


def hallazgos_de_terminos(ctx, base_de, permitidos_de=lambda paquete: (), *, campos_texto, cita=None) -> list:
    """[(termino_sin_fuente, donde)] de los items del documento (texto y campos de texto) con algun termino ausente de las fuentes que citan.
    `base_de(item, paquete)` da el texto de esas fuentes (cada tipo de documento sabe leer las suyas). `donde` es el id del documento si lo tiene.
    `campos_texto`: los campos de `campos` que ESCRIBE el modelo (cada tipo declara los suyos); lo que calcula el codigo o es una lista
    cerrada no se mira."""
    out = []
    paquete = ctx["paquete"]
    for it in ctx["items"] or []:
        if not isinstance(it, dict) or it.get("estado") == "descartado" or not isinstance(it.get("texto"), str):
            continue
        ev = evaluar_cita(ctx, it, cita) if cita is not None else None
        if ev is not None:      # con el control de cita: lo que otra fuente del proyecto trae pasa a `cita_incompleta`
            if ev["viejo_t"]:
                out.append((CODIGO_TERMINO, _donde_de(ctx, it)))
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


def hallazgos_de_actores(ctx, base_de, *, campos_texto, clases, cita=None) -> list:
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
        ev = evaluar_cita(ctx, it, cita) if cita is not None else None
        if ev is not None:      # con el control de cita: el actor que otra fuente del proyecto nombra pasa a `cita_incompleta`
            if ev["viejo_a"]:
                out.append((CODIGO_ACTOR, _donde_de(ctx, it)))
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


# ── Cita incompleta: el dato (rol, sigla o cifra con unidad) esta en otra fuente del proyecto y no en la que el item cita ──────────
CODIGO_CITA = "cita_incompleta"
_RE_ROTULO_SIGLA = re.compile(r"[A-Z0-9][A-Z0-9-]{0,11}")
_RE_ROTULO_SECCION = re.compile(r"\d{1,3}(?:\.\d{1,3}){0,3}")
_RE_ROTULO_ID = re.compile(r"[A-Za-z0-9.]{1,12}")
_RE_ROTULO_FICHA = re.compile(r"[a-z]{1,20}(?:_[a-z]{1,20})?(?:\.\d{1,3})?")


@dataclass(frozen=True)
class Cita:
    """Lo que un tipo de documento aporta al control de cita incompleta (lo arma cada perfil con sus propias funciones de lectura).
    `unidades_de(paquete)` -> [{"tipo", "ref", "doc", "rotulo"}]: cada fuente que un item puede citar; `base_t` y `base_a` -> el texto que
    respalda terminos y actores de un item (`it` con solo `origenes`); `tipos_de(fila)` -> los tipos de origen que ese item puede citar;
    `ya_citados(fila, paquete)` -> {(tipo, ref)} que el item ya tiene por herencia; `maximo_de(fila)` -> tope de origenes del item."""
    unidades_de: Callable
    base_t: Callable
    base_a: Callable
    campos_t: frozenset
    campos_a: frozenset
    clases: tuple
    permitidos_de: Callable
    tipos_de: Callable
    ya_citados: Callable
    maximo_de: Callable


def _rotulo_manual(d, i):
    """«MAN 4.2 pag 37»: sigla del documento, seccion y pagina del item, solo si tienen la forma de un codigo (nunca texto libre)."""
    sigla = str(d.get("sigla") or "")
    if not _RE_ROTULO_SIGLA.fullmatch(sigla):
        return None
    partes = [sigla]
    sec = str(i.get("seccion") or "")
    if _RE_ROTULO_SECCION.fullmatch(sec):
        partes.append(sec)
    pag = i.get("pagina")
    if isinstance(pag, int) and not isinstance(pag, bool) and 0 < pag < 10000:
        partes.append(f"pag {pag}")
    return " ".join(partes)


def rotulo_de_ficha(ref):
    """«ficha roles usuarios»: el nombre del grupo de la ficha con la forma de una clave del paquete, sin guion bajo."""
    return "ficha " + ref.replace("_", " ") if isinstance(ref, str) and _RE_ROTULO_FICHA.fullmatch(ref) else None


def unidades_de_manual_y_mapa(paquete) -> list:
    """Las unidades que comparten los perfiles: cada item de manual que se usa y cada paso del mapa."""
    out = []
    if not isinstance(paquete, dict):
        return out
    for d in paquete.get("documentos") or []:
        for i in d.get("items") or []:
            if isinstance(i, dict) and isinstance(i.get("ref"), str) and i.get("decision", "usa") == "usa":
                out.append({"tipo": "manual", "ref": i["ref"], "doc": str(d.get("documento_id") or d.get("codigo") or ""), "rotulo": _rotulo_manual(d, i)})
    for p in (paquete.get("mapa") or {}).get("pasos") or []:
        if isinstance(p, dict) and isinstance(p.get("id"), str):
            out.append({"tipo": "mapa", "ref": p["id"], "doc": "", "rotulo": "paso " + p["id"] if _RE_ROTULO_ID.fullmatch(p["id"]) else None})
    return out


def _unidades_con_texto(cache, cfg, paquete) -> list:
    k = ("unidades", id(cfg))
    if k not in cache:
        lst = []
        try:
            unidades = cfg.unidades_de(paquete)
        except Exception:      # noqa: BLE001 - sin poder armar las fuentes del proyecto no se propone nada
            unidades = []
        for u in unidades:
            try:
                falso = {"origenes": [{"tipo": u["tipo"], "ref": u["ref"]}], "campos": {}}
                crudo = cfg.base_t(falso, paquete)
                tn = norm(crudo)
                lst.append({**u, "tn": tn, "an": norm(cfg.base_a(falso, paquete)), "tr": frozenset(_troncos(tokens(tn)))})
            except Exception:      # noqa: BLE001 - una fuente que no se puede leer no es candidata
                continue
        cache[k] = lst
    return cache[k]


def _cubre(clave, u) -> bool:
    """¿La unidad trae esta clave (rol, sigla o cifra con la misma unidad)? Es el mismo criterio con que se juzga la base citada."""
    clase, v = clave
    if clase == "actor":
        return all(_RE_ACTOR[k][1].search(u["an"]) is not None for k in v.split("+"))
    tn = u["tn"]
    if clase == "sigla":
        partes = [p for p in re.split(r"[-/.]", v) if p]
        return _en(tn, v) or (len(partes) > 1 and all(p in PERMITIDAS or _en(tn, p) for p in partes))
    n, raiz = v
    if any(m.group(1).replace(",", ".") == n and _raiz_unidad(m.group(2)) == raiz for m in _RE_NUMERO.finditer(tn)):
        return True
    return any(_raiz_unidad(m.group(1)) == raiz for w, val in _PALABRAS_NUMERO.items() if str(val) == n
               for m in re.finditer(rf"(?<![a-z0-9]){w}\s+({_UNIDADES})\b", tn))


def _contexto_de_actores(paquete):
    """(texto que se suma a la base de actores: el nombre del sistema y el proveedor declarado, claves que no se juzgan)."""
    sistema = str((paquete.get("sistema") or {}).get("nombre") or "") if isinstance(paquete, dict) else ""
    viaja, declarado = _proveedor_del_paquete(paquete)
    return (sistema + " " + declarado).strip(), () if viaja else ("proveedor",)


def _rotulo_de_correccion(elegidas) -> str:
    """El texto seguro de la correccion («agregar MAN 4.2 pag 37»): solo piezas con forma de codigo; si no hay una sola fuente o el rotulo
    no es seguro, «agregar N fuentes»."""
    if len(elegidas) == 1 and elegidas[0].get("rotulo"):
        return f"agregar {elegidas[0]['rotulo']}"[:40]
    return f"agregar {len(elegidas)} " + ("fuente" if len(elegidas) == 1 else "fuentes")


_CLAVES_DE_AREA = ("produccion", "deposito", "mantenimiento", "ingenieria", "sistemas_ti", "laboratorio")
_CARGOS_DE_AREA = ("jefe", "supervisor", "analista")      # «jefe de deposito», «supervisor de produccion»: el cargo y el area son un solo rol


def _fusionar_cargo_y_area(t, claves) -> list:
    """Las claves de actor que el texto escribe como una sola frase («jefe de deposito») pasan a ser una clave compuesta «jefe+deposito»."""
    out = list(claves)
    for area in claves:
        if area not in _CLAVES_DE_AREA:
            continue
        for m in _RE_ACTOR[area][0].finditer(t):
            primera = m.group(0).split()[0]
            cargo = next((k for k in _CARGOS_DE_AREA if k in out and re.fullmatch(_ACTORES[k][0], primera)), None)
            if cargo:
                out.remove(cargo)
                out[out.index(area)] = f"{cargo}+{area}"
                break
    return out


def _actor_con_accion(t, clave) -> bool:
    """¿El texto (normalizado) pone un verbo de persona o de deber a continuacion del rol?"""
    return any(_RE_VERBO_DE_PERSONA.search(t[m.end():m.end() + _VENTANA_VERBO])
               for k in clave.split("+") for m in _RE_ACTOR[k][0].finditer(t))


def _es_lista_de_roles(u) -> bool:
    """¿La unidad solo enumera roles (tres o mas, sin ningun verbo de persona)?"""
    return sum(1 for _t, b in _RE_ACTOR.values() if b.search(u["an"])) >= 3 and not _RE_VERBO_DE_PERSONA.search(u["an"])


def _proponible(c, u, acciones) -> bool:
    """Una ficha o una lista de roles dicen que el rol existe, no que haga una accion: no se propone para un rol con accion. `acciones` es
    {clave de rol con accion: raices de contenido del item distintas del rol}: la fuente tiene ademas que compartir al menos una (la accion
    o su objeto); un parrafo que solo nombra al rol no completa una cita que le atribuye una accion."""
    return c not in acciones or (u["tipo"] != "ficha" and not _es_lista_de_roles(u) and bool(u["tr"] & acciones[c]))


def origenes_en_punto(items) -> frozenset:
    """{(tipo, ref)} que un punto abierto del documento da por contradictorios: ninguna correccion suma una fuente que ya es una postura."""
    out = set()
    for i in items or []:
        if isinstance(i, dict) and i.get("clase") in CLASES_DE_PUNTO and i.get("estado") != "descartado":
            out |= claves_de_origen(i.get("origenes"))
    return frozenset(out)


def _procesos_del_item(citados, paquete):
    """None si el proyecto no tiene varios procesos; si los tiene, los procesos del item: el de cada paso del mapa que cita o hereda y los
    duenios de cada funcion de manual que cita (puede quedar vacio: sin proceso conocido ningun paso se propone)."""
    procesos = paquete.get("procesos") if isinstance(paquete, dict) else None
    if not isinstance(procesos, list) or len(procesos) < 2:
        return None
    duenios = {}
    for p in procesos:
        if isinstance(p, dict) and isinstance(p.get("funciones"), list):
            for r in p["funciones"]:
                duenios.setdefault(r, set()).add(p.get("codigo"))
    out = set()
    for tipo, ref in citados:
        if tipo == "mapa":
            c = _refs.canonica(ref)
            if c:
                out.add(_refs.partes(c)[0])
        elif tipo == "manual":
            out |= duenios.get(ref, set())
    return out


def _admite(u, en_punto, procesos_item) -> bool:
    """¿La unidad puede proponerse como fuente a sumar? No si es postura de un punto abierto ni si es un paso de otro proceso del proyecto."""
    if (u["tipo"], u["ref"]) in en_punto:
        return False
    if procesos_item is not None and u["tipo"] == "mapa":
        c = _refs.canonica(u["ref"])
        return bool(c) and _refs.partes(c)[0] in procesos_item
    return True


def analizar_item(it, paquete, cfg, cache, en_punto=frozenset()) -> dict | None:
    """Reparte lo que un item agrega y la fuente que cita no trae: {"viejo_t", "viejo_a", "cita", "claves", "fix"}. Cada clave (un rol, una sigla
    o una cifra con unidad) tiene tres destinos: la trae la fuente citada (nada), no la trae ninguna fuente que el item pueda citar (sigue el
    hallazgo viejo: `termino_sin_fuente` o `actor_sin_fuente`) o la trae otra fuente (`cita_incompleta`). `fix` es la correccion estructurada
    {"a", "aplicar": [("origen", fila_id, tipo, ref)]} y solo existe si cada clave de esas tiene una unica fuente candidata (entre varias del
    mismo documento ya citado gana la que mas raices comparte con el texto del item; si siguen empatadas, ninguna), la fuente puede respaldar
    la clave (una ficha, una lista de roles o un parrafo que solo nombra al rol no respaldan a un rol con una accion), no es postura de un
    punto abierto (`en_punto`) ni un paso de otro proceso, los tipos son validos para el item y entran en el tope.
    None si el item no se juzga con este control."""
    if (not isinstance(it, dict) or it.get("estado") == "descartado" or it.get("clase") not in cfg.clases or not isinstance(it.get("texto"), str)
            or es_punto_neutro(it["texto"]) or not isinstance(it.get("origenes") or [], list)):
        return None
    sistema, ignorar = _contexto_de_actores(paquete)
    campos = it.get("campos") or {}
    piezas_t = [it["texto"]] + [v for k, v in campos.items() if isinstance(v, str) and k in cfg.campos_t]
    piezas_a = [it["texto"]] + [v for k, v in campos.items() if isinstance(v, str) and k in cfg.campos_a]
    try:
        base_t, base_a = cfg.base_t(it, paquete), cfg.base_a(it, paquete) + " " + sistema
    except Exception:          # noqa: BLE001 - sin poder leer sus fuentes no se juzga el item (el control viejo lo senala)
        return None
    permitidos = cfg.permitidos_de(paquete)
    try:
        comunes = palabras_comunes(cfg.base_t(it, paquete))      # solo las de las fuentes que el item cita
    except Exception:          # noqa: BLE001
        return None
    claves, resto_t = [], False
    for p in piezas_t:
        for clase, clave in claves_sin_fuente(p, base_t, permitidos, comunes):
            if clase in ("sigla", "numero"):
                claves.append((clase, clave))
            else:
                resto_t = True
    for p in piezas_a:
        claves += [("actor", k) for k in _fusionar_cargo_y_area(norm(p), actores_sin_fuente(p, base_a, ignorar))]
    claves = list(dict.fromkeys(claves))
    texto_completo = " ".join([it["texto"]] + [v for k, v in campos.items() if isinstance(v, str) and k in (cfg.campos_t | cfg.campos_a)])
    propios_item = _troncos(tokens(norm(texto_completo)))
    acciones = {}
    for c in claves:
        if c[0] == "actor" and any(_actor_con_accion(norm(p), c[1]) for p in piezas_a):
            del_rol = set()
            for k in c[1].split("+"):
                for m in _RE_ACTOR[k][0].finditer(norm(texto_completo)):
                    del_rol |= _troncos(tokens(m.group(0)))
            acciones[c] = frozenset(propios_item - del_rol)
    res = {"viejo_t": resto_t, "viejo_a": False, "cita": False, "claves": claves, "acciones": acciones, "fix": None}
    if not claves:
        return res
    citados = {(o.get("tipo"), o.get("ref")) for o in it.get("origenes") or [] if isinstance(o, dict)}
    herencia_ok = True
    try:
        citados |= set(cfg.ya_citados(it, paquete))
    except Exception:          # noqa: BLE001 - sin saber que hereda el item no se le propone nada (el servidor tampoco lo aplicaria)
        herencia_ok = False
    try:
        tipos, maximo = cfg.tipos_de(it), cfg.maximo_de(it)
    except Exception:          # noqa: BLE001
        tipos, maximo = None, None
    todas = _unidades_con_texto(cache, cfg, paquete)
    unidades = [u for u in todas if (u["tipo"], u["ref"]) not in citados and (tipos is None or u["tipo"] in tipos)]     # solo las que el item puede citar
    candidatas = {c: [u for u in unidades if _cubre(c, u)] for c in claves}
    for c, cs in candidatas.items():
        if cs:
            res["cita"] = True
        elif c[0] == "actor":
            res["viejo_a"] = True
        else:
            res["viejo_t"] = True
    if not res["cita"]:
        return res
    procesos_item = _procesos_del_item(citados, paquete)
    res["admite"] = lambda u: _admite(u, en_punto, procesos_item)
    docs_citados = {u["doc"] for u in todas if (u["tipo"], u["ref"]) in citados and u["doc"]}
    elegidas, ambiguas = [], []
    for c, cs in candidatas.items():
        cs = [u for u in cs if _proponible(c, u, acciones) and res["admite"](u)]
        if not cs:
            if candidatas[c]:
                ambiguas.append(c)                                 # solo la trae una fuente que no puede respaldarla: sin correccion
            continue
        if len(cs) > 1:
            cs = [u for u in cs if u["doc"] in docs_citados]       # en varias fuentes: la del mismo documento que ya cita
        if len(cs) > 1:                                            # y si son varias: la que mas raices comparte con el texto del item
            puntos = [len(u["tr"] & propios_item) for u in cs]
            cs = [u for u, n in zip(cs, puntos) if n == max(puntos)]
        if len(cs) == 1:
            if (cs[0]["tipo"], cs[0]["ref"]) not in {(e["tipo"], e["ref"]) for e in elegidas}:
                elegidas.append(cs[0])
        else:
            ambiguas.append(c)
    elegidas_claves = {(e["tipo"], e["ref"]) for e in elegidas}
    if any(not any((u["tipo"], u["ref"]) in elegidas_claves and _proponible(c, u, acciones) for u in candidatas[c]) for c in ambiguas):
        return res                                                 # una clave en varias fuentes sin una que desempate: sin correccion
    propios = [o for o in it.get("origenes") or [] if isinstance(o, dict)]
    if (herencia_ok and tipos is not None and elegidas and isinstance(it.get("id"), str) and all(e["tipo"] in tipos for e in elegidas)
            and len(propios) + len(elegidas) <= maximo):
        res["fix"] = {"a": _rotulo_de_correccion(elegidas), "aplicar": [("origen", it["id"], e["tipo"], e["ref"]) for e in elegidas]}
    return res


def evaluar_cita(ctx, it, cfg):
    """`analizar_item` una sola vez por item y por verificacion (lo comparten los tres controles)."""
    cache = ctx.setdefault("_cita", {})
    k = ("item", id(cfg), id(it))
    if k not in cache:
        k_punto = ("en_punto", id(ctx["items"]))
        if k_punto not in cache:
            cache[k_punto] = origenes_en_punto(ctx["items"])
        cache[k] = analizar_item(it, ctx["paquete"], cfg, cache, cache[k_punto])
    return cache[k]


def hallazgos_de_cita(ctx, cfg) -> list:
    """[(cita_incompleta, donde)]: items cuyo rol, sigla o cifra esta en otra fuente del proyecto y no en la que citan. Si la correccion es
    inequivoca queda en `ctx["fixes"]` como paso estructurado; si no, el hallazgo solo ofrece volver a editar o guardar igual."""
    out = []
    for it in ctx["items"] or []:
        ev = evaluar_cita(ctx, it, cfg)
        if ev and ev["cita"]:
            donde = _donde_de(ctx, it)
            out.append((CODIGO_CITA, donde))
            if ev["fix"] and isinstance(ctx.get("fixes"), dict):
                ctx["fixes"][(CODIGO_CITA, donde)] = ev["fix"]
    return out


def origen_aporta(fila, tipo, ref, paquete, cfg, cache, en_punto=frozenset()) -> bool:
    """¿La fuente (tipo, ref) trae alguna de las claves que a la fila le faltan en las fuentes que ya cita, y puede proponerse (no es postura de
    un punto abierto ni un paso de otro proceso)?"""
    ev = analizar_item(fila, paquete, cfg, cache, en_punto)
    if not ev:
        return False
    u = next((u for u in _unidades_con_texto(cache, cfg, paquete) if u["tipo"] == tipo and u["ref"] == ref), None)
    admite = ev.get("admite")
    return (u is not None and (admite is None or admite(u))
            and any(_cubre(c, u) and _proponible(c, u, ev["acciones"]) for c in ev["claves"]))


# ── Tarea de una persona o regla de un procedimiento redactada como funcion del sistema ──────────────────────────────────────────
CODIGO_TAREA = "tarea_de_persona_como_funcion"
_RE_SISTEMA_EN_FUENTE = re.compile(r"(?<![a-z0-9])(?:sistema|modulo|aplicacion|software|plataforma|automaticamente)(?![a-z0-9])")
_RE_VERBO_DE_PERSONA = re.compile(
    r"(?<![a-z0-9])(?:deb\w*|tien\w+\s+que|hay\s+que|(?:realiz|verific|registr|revis|aprueb|aprob|autoriz|liber|firm|complet|control|separ|tom|prepar|"
    r"inform|notific|comunic|asegur|asign|ejecut|efectu|archiv|carg|ingres|etiquet|identific|entreg|solicit|defin|supervis|valid|conserv|guard|"
    r"retir|rotul|calibr|limpi)(?:a|an|ar|ara|aran|e|en)(?![a-z0-9]))")
_VENTANA_VERBO = 40


@dataclass(frozen=True)
class Tarea:
    """Lo que un tipo de documento aporta al control de tarea de persona: la `Cita` del tipo (clases, unidades, tipos de origen y lo que ya
    hereda), `origenes_de(fila, paquete)` -> los origenes que respaldan al item (los que cita mas los que hereda) y `texto_de(origen, paquete)` ->
    el texto de un origen (el detalle y las citas del item de manual)."""
    cita: Cita
    origenes_de: Callable
    texto_de: Callable


def funciones_fuera_del_sistema(paquete):
    """(hay, fuera, dentro): `hay` si los pasos del mapa traen sus funciones (el FRS no las trae); `fuera` y `dentro` son los refs de items de
    manual que figuran en las funciones de algun paso fuera del sistema y de algun paso dentro. Lo que una persona hace fuera del sistema es
    `fuera - dentro`."""
    fuera, dentro, hay = set(), set(), False
    pasos = (paquete.get("mapa") or {}).get("pasos") if isinstance(paquete, dict) and isinstance(paquete.get("mapa"), dict) else None
    for p in pasos if isinstance(pasos, list) else []:
        if not isinstance(p, dict) or not isinstance(p.get("funciones"), list):
            continue
        hay = True
        (fuera if p.get("fuera_sistema") else dentro).update(r for r in p["funciones"] if isinstance(r, str))
    return hay, fuera, dentro


def refs_solo_fuera_del_sistema(paquete) -> set:
    """Los refs de items de manual cuya funcion solo figura en pasos fuera del sistema (la marca que ve el modelo del URS)."""
    _hay, fuera, dentro = funciones_fuera_del_sistema(paquete)
    return fuera - dentro


def _sigla_por_ref(paquete) -> dict:
    out = {}
    for d in paquete.get("documentos") or [] if isinstance(paquete, dict) else []:
        for i in d.get("items") or [] if isinstance(d, dict) else []:
            if isinstance(i, dict) and isinstance(i.get("ref"), str):
                out[i["ref"]] = str(d.get("sigla") or "")
    return out


_RE_SIGLA_PROCEDIMIENTO = re.compile(r"(?:SOP|POE|PNO|PON|POS|INS|IT)(?:[-\d].*)?")


def _es_procedimiento(sigla) -> bool:
    """¿La sigla del documento es la de un procedimiento? El paquete trae solo la sigla (MAN, SOP, SOP-<tipo> o DOC, por el prefijo del
    codigo), no el tipo del documento: lista cerrada exacta (SOP, POE, PNO, PON, POS, INS, IT), sola o seguida de guion o digito. «DOC» no."""
    return isinstance(sigla, str) and _RE_SIGLA_PROCEDIMIENTO.fullmatch(sigla.strip().upper()) is not None


def _sujeto_humano_en(oraciones, propios) -> bool:
    """¿Alguna oracion de la fuente que comparte contenido con el item tiene un rol con un verbo de deber o de accion a continuacion y ninguna
    palabra que ponga al sistema como sujeto?"""
    for o in oraciones:
        if len(_troncos(tokens(o)) & propios) < 2 or _RE_SISTEMA_EN_FUENTE.search(o):
            continue
        for _k, (en_texto, _b) in _RE_ACTOR.items():        # el patron estricto del rol: «la aprobacion del lote» no es una persona
            for m in en_texto.finditer(o):
                if _RE_VERBO_DE_PERSONA.search(o[m.end():m.end() + _VENTANA_VERBO]):
                    return True
    return False


def _oraciones_de(origenes, paquete, cfg) -> list:
    out = []
    for o in origenes:
        out += [x for x in re.split(r"[.;]", norm(cfg.texto_de(o, paquete))) if x.strip()]      # si un origen no se lee, sube: el item da autoverificacion_fallo
    return out


def tarea_de_persona(it, paquete, cfg, cache) -> str | None:
    """«A» (el item cita solo funciones que el mapa hace fuera del sistema), «B» (cita solo procedimientos, sin respaldo del sistema, y la fuente
    pone a una persona como sujeto) o None. Calla si es otro tipo de item, si una fuente que no es de procedimiento trae el concepto (esa es
    `cita_incompleta`) o si el paquete no trae lo que la senal necesita."""
    if (not isinstance(it, dict) or it.get("estado") == "descartado" or it.get("clase") not in cfg.cita.clases or not isinstance(it.get("texto"), str)
            or es_punto_neutro(it["texto"])):
        return None
    origenes = [o for o in cfg.origenes_de(it, paquete) if isinstance(o, dict) and isinstance(o.get("ref"), str)]
    if not origenes or any(o.get("tipo") not in ("manual", "mapa") for o in origenes):
        return None                                     # sin fuentes, o con la ficha: la ficha no es un procedimiento
    hay, fuera, dentro = funciones_fuera_del_sistema(paquete)
    siglas = _sigla_por_ref(paquete)
    pasos = {p.get("id"): p for p in (paquete.get("mapa") or {}).get("pasos") or [] if isinstance(p, dict)}
    manuales = [o["ref"] for o in origenes if o["tipo"] == "manual"]
    if not manuales or any(o["tipo"] == "mapa" and not (pasos.get(o["ref"]) or {}).get("fuera_sistema") for o in origenes):
        return None                                     # un paso dentro del sistema (o desconocido) respalda al item
    senal = None
    propios = _troncos(tokens(norm(it["texto"])))
    if hay and all(r in fuera and r not in dentro for r in manuales):
        # La fuente tiene que poner a una persona como sujeto (si dice «el sistema envia…» el paso fuera del sistema es otra cosa: una interfaz).
        if _sujeto_humano_en(_oraciones_de(origenes, paquete, cfg), propios):
            senal = "A"
    elif (all(o["tipo"] == "manual" for o in origenes) and all(_es_procedimiento(siglas.get(r, "")) for r in manuales)
          and not any(r in dentro for r in manuales)):
        if _sujeto_humano_en(_oraciones_de(origenes, paquete, cfg), propios):
            senal = "B"
    if senal is None:
        return None
    # La Familia de cita va primero: si una fuente que no es de procedimiento (ni de lo que el mapa hace fuera) trae el concepto, el
    # item esta mal citado, no es una tarea de persona.
    ev = analizar_item(it, paquete, cfg.cita, cache)
    if ev and ev["cita"]:
        return None
    # Solo cuentan las raices que la fuente citada NO trae: si ya las contiene, la cita no esta incompleta y no hay motivo para callar.
    propios = set(propios)
    for o in origenes:
        k = ("tr_origen", id(cfg), o["tipo"], o["ref"])
        if k not in cache:
            cache[k] = frozenset(_troncos(tokens(norm(cfg.texto_de(o, paquete)))))      # si un origen no se lee, sube: autoverificacion_fallo
        propios -= cache[k]
    citados = {(o.get("tipo"), o.get("ref")) for o in origenes} | set(cfg.cita.ya_citados(it, paquete))
    for u in _unidades_con_texto(cache, cfg.cita, paquete):
        if (u["tipo"], u["ref"]) in citados or u["tipo"] == "ficha":
            continue
        if u["tipo"] == "manual" and (_es_procedimiento(siglas.get(u["ref"], "")) or (u["ref"] in fuera and u["ref"] not in dentro)):
            continue
        if u["tipo"] == "mapa" and (pasos.get(u["ref"]) or {}).get("fuera_sistema"):
            continue
        if len(u["tr"] & propios) >= 2:
            return None
    return senal


def hallazgos_de_tarea(ctx, cfg) -> list:
    """[(tarea_de_persona_como_funcion, donde)]: items que redactan como funcion del sistema lo que una persona hace o lo que dice un
    procedimiento. Sin correccion (reescribir un requisito es contenido): solo volver a editar o guardar igual. Si el calculo de un item
    falla, el item da `autoverificacion_fallo`: no se saltea en silencio."""
    out = []
    cache = ctx.setdefault("_cita", {})
    for it in ctx["items"] or []:
        try:
            if tarea_de_persona(it, ctx["paquete"], cfg, cache):
                out.append((CODIGO_TAREA, _donde_de(ctx, it)))
        except Exception:      # noqa: BLE001
            out.append((CODIGO_FALLO, _donde_de(ctx, it)))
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
