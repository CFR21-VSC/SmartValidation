"""Redactor de HLRA: contrato con el modelo, mensaje y verificacion de lo que devuelve (una sola tanda).

El modelo devuelve alcance, procesos, funciones criticas, brechas y propuestas de factores e indice; este modulo lo verifica contra las
fuentes (referencias, cifras literales, forma, listas cerradas, duplicados) y descarta lo que no pasa, contando por motivo. Numerar,
citar normas, calcular el indice y el nivel y armar el documento es del codigo (redactor_hlra_documento). Los datos de las fuentes van
al modelo saneados y delimitados como dato, nunca como instruccion. Ningun mensaje, motivo ni error copia texto de las fuentes ni del
modelo. Reutiliza (sin editarlas) las funciones de verificacion de redactor_urs_modelo.
"""
import json
import os
import re
from types import SimpleNamespace

from . import config, lector_descripcion as ld, redactor_base_modelo as bm, redactor_hlra_documento as doc, versiones
from . import redactor_afirmaciones as af, redactor_urs_modelo as um

AGENTE, TIPO = "redactor_hlra", "HLRA"
VERSION_INSTRUCCIONES, VERSION_VERIFICACION = "R-HLRA-INS-0.10", "R-HLRA-VER-0.42"
SEVERIDADES = ("menor", "mayor", "critico", "info")
CRIT_FUNCION, CRIT_PROCESO = ("critica", "alta", "media"), ("alta", "media", "baja")
NOTA_PISO_PROVEEDOR = "Nivel mínimo Media por regla para un desarrollo a medida (GAMP 5): el código subió la propuesta."
PISO_PROVEEDOR_GAMP = {"5": "Media"}          # el proveedor de un desarrollo a medida no es de nivel Baja: lo decide el código, la persona solo puede subirlo
FACTORES_CONTEXTO = ("Proceso", "Dato GxP", "Impacto", "Proveedor", "Servicio")      # «GAMP» lo fija el codigo
NIVELES = ("Baja", "Media", "Alta")
INFORMA_A = {"Proceso": "S", "Dato GxP": "S", "Impacto": "S", "GAMP": "P", "Proveedor": "P", "Servicio": "D"}
RANGOS = {"S": (1, 5), "P": (1, 3), "D": (1, 3)}
P_SUGERIDA = {"3": 1, "4": 2, "5": 3}
EVALUACION_SUBE_P = ("sin_evaluar", "no_aprobada")          # un proveedor sin evaluar o no aprobado sube la P sugerida un punto (maximo 3)
MAX_FUNCIONES, MAX_PROCESOS, MAX_BRECHAS, MAX_ALCANCE = 10, 7, 12, 8
MIN_ESTRATEGIA, MAX_ESTRATEGIA = doc.MIN_ESTRATEGIA, 6
CLASES = ("alcance_incluido", "alcance_excluido", "proceso", "funcion", "brecha", "estrategia", "conclusion")
GRUPOS = {"alcance_incluido": "Alcance incluido", "alcance_excluido": "Alcance excluido", "proceso": "Procesos GxP impactados",
          "funcion": "Funciones críticas GxP", "brecha": "Hallazgos y brechas", "estrategia": "Estrategia de validación",
          "conclusion": "Conclusión"}
TOPES = {"alcance_incluido": MAX_ALCANCE, "alcance_excluido": MAX_ALCANCE, "proceso": MAX_PROCESOS, "funcion": MAX_FUNCIONES,
         "brecha": MAX_BRECHAS, "estrategia": MAX_ESTRATEGIA, "conclusion": 1}
MOTIVOS_DESCARTE = ("forma", "largo", "ref_inexistente", "ref_fuera_de_tanda", "cifra_sin_origen", "id_o_norma",
                    "control_alude_a_documentos", "brecha_sin_item", "contradiccion_sin_dos_documentos", "severidad", "tema",
                    "verif_oq", "duplicado", "documento_no_aplica", "estrategia_corta", "proceso_sin_origen", "juicio_de_aptitud",
                    "estrategia_sin_referencia", "termino_sin_fuente", "elemento_en_otra_fuente")
# La estrategia no la escribe el modelo: elige un tipo de esta lista y la funcion o brecha del documento a la que se refiere; el texto lo arma el codigo.
PLANTILLAS_ESTRATEGIA = {"verificar_funcion": "Verificar en la calificación la función: {}.",
                         "verificar_interfaz": "Verificar en la calificación la interfaz: {}.",
                         "cubrir_brecha": "Cubrir la brecha: {}.",
                         "revisar_evidencia_proveedor": "Revisar la evidencia del proveedor sobre: {}."}
TIPOS_ESTRATEGIA = tuple(PLANTILLAS_ESTRATEGIA)
TIPOS_ORIGEN = ("manual", "ficha", "descripcion")
TIPOS_ORIGEN_Q = TIPOS_ORIGEN + ("proceso",)      # con varios procesos, un origen puede ser un proceso del proyecto («PR2»)
TEMAS = um.TEMAS
LARGO_NOMBRE, LARGO_TITULO, LARGO_TEXTO, LARGO_CONCLUSION = (5, 120), (8, 120), (20, 300), (60, 600)
# largo del texto que la persona puede editar en cada clase (el servidor lo publica y la pantalla lo usa; la brecha se edita por su descripcion)
LARGO_POR_CLASE = {"proceso": LARGO_NOMBRE, "funcion": LARGO_NOMBRE, "brecha": LARGO_TEXTO, "alcance_incluido": LARGO_TEXTO,
                   "alcance_excluido": LARGO_TEXTO, "estrategia": LARGO_TEXTO, "conclusion": LARGO_CONCLUSION}
ORIGENES_MIN, ORIGENES_MAX = 1, 3

_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_hlra.sistema.txt")
_RUTA_PROMPT_Q = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_hlra.calificado.txt")
_DELIMITADOR = re.compile(r"<\s*/?\s*(descripcion|gamp|arbol|sistema|pregunta|sin_documentos)\b", re.IGNORECASE)
_CLAVES_SALIDA = frozenset(("alcance_incluido", "alcance_excluido", "procesos", "funciones", "brechas", "contexto", "indice", "estrategia"))
# La conclusion la arma el codigo (hdo.armar_conclusion) con lo aceptado; si una respuesta antigua la trae, se ignora.
_CLAVES_SALIDA_CON_CONCLUSION = _CLAVES_SALIDA | {"conclusion"}
_CLAVES = {"alcance": frozenset(("texto", "origenes")), "estrategia": frozenset(("tipo", "referencia", "origenes")), "proceso": frozenset(("proceso", "funcion_sistema", "criticidad", "origenes")),
           "funcion": frozenset(("funcion", "impacto", "criticidad", "verif_oq", "origenes")),
           "brecha": frozenset(("titulo", "descripcion", "control", "impacto", "severidad", "tema", "contradiccion", "origenes")),
           "contexto": frozenset(("factor", "nivel", "descripcion")), "indice": frozenset(("valor", "justificacion"))}
_CLAVES_ORIGEN = frozenset(("tipo", "ref"))
_RE_ID_H = re.compile(r"\b(?:H|FC)-?\d{1,3}\b", re.IGNORECASE)
_RE_DOCUMENTOS = re.compile(
    r"\b(?:URS|FRS|TC|IQ|OQ|PQ|PIQ|POQ|PPQ|IIQ|IOQ|IPQ|RIQ|ROQ|RPQ|casos?\s+de\s+prueba|"
    r"protocolos?\s+de\s+(?:calificaci[oó]n|instalaci[oó]n|operaci[oó]n|desempe[ñn]o|performance))\b", re.IGNORECASE)
_RE_SIGLA_DOC = re.compile(r"\b(?:FRS|DS|PPQ|IPQ|RPQ|PQ)\b")
# los mismos documentos nombrados completos (sin distinguir mayusculas): cuentan como su sigla
_RE_NOMBRE_DOC = re.compile(
    r"(?P<FRS>especificaci[oó]n\s+de\s+requerimientos\s+funcionales|\bfrs\b)|(?P<DS>especificaci[oó]n\s+de\s+dise[ñn]o)|"
    r"(?P<PQ>(?:protocolos?\s+de\s+)?calificaci[oó]n\s+de\s+(?:desempe[ñn]o|performance))", re.IGNORECASE)


def siglas_nombradas(texto: str) -> list:
    """Siglas de los documentos (FRS, DS, PPQ, IPQ, RPQ, PQ) que el texto nombra, por sigla en mayuscula o por su nombre completo."""
    t = " ".join(str(texto).split())
    return list(dict.fromkeys(_RE_SIGLA_DOC.findall(t) + [m.lastgroup for m in _RE_NOMBRE_DOC.finditer(t)]))


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def texto_sistema_calificado() -> str:
    """Lo que se suma a las instrucciones cuando el proyecto tiene varios procesos."""
    with open(_RUTA_PROMPT_Q, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def huella_instrucciones() -> str:
    """Solo las instrucciones de siempre (lo que el modelo ve con un proceso); el apartado de varios procesos va en la verificacion."""
    return versiones.huella_texto(texto_sistema())


def huella_verificacion() -> str:
    """Cubre el esquema, los parametros y este archivo."""
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        parametros = json.dumps([LARGO_NOMBRE, LARGO_TITULO, LARGO_TEXTO, ORIGENES_MIN, ORIGENES_MAX, sorted(TOPES.items()),
                                 um.SIMILITUD_DUPLICADO])
        return versiones.huella_texto(json.dumps(esquema_salida(), sort_keys=True) + json.dumps(esquema_salida(True), sort_keys=True)
                                      + parametros + texto_sistema_calificado() + f.read() + af.texto_de_verificacion("hlra"))


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.pieza(VERSION_INSTRUCCIONES, huella_instrucciones()),
            "verificacion": versiones.pieza(VERSION_VERIFICACION, huella_verificacion())}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": sorted(props), "additionalProperties": False}


def esquema_salida(calificado: bool = False) -> dict:
    """Sin uniones: ningun tipo anulable ni anyOf; las opciones van en enum de cadenas o de enteros. La estrategia (3 a 6 vinietas, una por
    elemento) y la conclusion (a lo sumo un parrafo) son listas como el alcance."""
    cad = {"type": "string"}
    origen = _obj({"tipo": {"type": "string", "enum": list(TIPOS_ORIGEN_Q if calificado else TIPOS_ORIGEN)}, "ref": cad})
    # El origen se define una sola vez y se referencia: repetido en cada lista, el proveedor rechaza el esquema por gramatica demasiado
    # grande (400, comprobado con una llamada real el 2026-12-21).
    origenes = {"type": "array", "items": {"$ref": "#/$defs/origen"}}

    def lista(props):
        return {"type": "array", "items": _obj(props)}

    def valor(maximo):
        return _obj({"valor": {"type": "integer", "enum": list(range(1, maximo + 1))}, "justificacion": cad})

    props = {
        "alcance_incluido": lista({"texto": cad, "origenes": origenes}),
        "alcance_excluido": lista({"texto": cad, "origenes": origenes}),
        "procesos": lista({"proceso": cad, "funcion_sistema": cad, "criticidad": {"type": "string", "enum": list(CRIT_PROCESO)},
                           "origenes": origenes}),
        "funciones": lista({"funcion": cad, "impacto": cad, "criticidad": {"type": "string", "enum": list(CRIT_FUNCION)},
                            "verif_oq": {"type": "string", "enum": ["si", "no"]}, "origenes": origenes}),
        "brechas": lista({"titulo": cad, "descripcion": cad, "control": cad, "impacto": cad,
                          "severidad": {"type": "string", "enum": list(SEVERIDADES)}, "tema": {"type": "string", "enum": list(TEMAS)},
                          "contradiccion": {"type": "boolean"}, "origenes": origenes}),
        "contexto": lista({"factor": {"type": "string", "enum": list(FACTORES_CONTEXTO)},
                           "nivel": {"type": "string", "enum": list(NIVELES)}, "descripcion": cad}),
        "indice": _obj({"S": valor(5), "P": valor(3), "D": valor(3)}),
        "estrategia": lista({"tipo": {"type": "string", "enum": list(TIPOS_ESTRATEGIA)}, "referencia": cad, "origenes": origenes}),
    }
    esquema = _obj(props)
    esquema["$defs"] = {"origen": origen}
    return esquema


# ── Mensaje ──────────────────────────────────────────────────────────────

def _san(t) -> str:
    """Una linea sin caracteres de formato ni de control y con los delimitadores del mensaje (los del URS y los propios) neutralizados."""
    plano = um._sanear(t)
    return _DELIMITADOR.sub(lambda m: "‹" + m.group(0)[1:], plano)


def _attr(t) -> str:
    return re.sub(r'["<>&]', "", _san(t))


def mensaje_usuario(tanda: dict, paquete: dict) -> str:
    por_ref = um._por_ref(paquete)
    s = paquete["sistema"]
    partes = [f'<tanda id="{_attr(tanda["id"])}" clase="{_attr(tanda["clase"])}" grupo="{_attr(tanda["grupo"])}">',
              "<sistema>\n" + "\n".join(f"{k}: {_san(s.get(k))}" for k in ("nombre", "version", "cliente", "proveedor") if s.get(k))
              + "\n</sistema>",
              f"<gamp>{_san(paquete['gamp'])}</gamp>",
              f"<sin_documentos>{', '.join(sorted(no_aplican(paquete['gamp']))) or 'ninguno'}</sin_documentos>",
              f"<descripcion>\n{_san(paquete['descripcion'])}\n</descripcion>"]
    arbol = paquete.get("arbol") or {}
    if arbol.get("preguntas") or arbol.get("decidida_por_persona"):
        conclusion = ("sin conclusion del arbol; la categoria la definio el responsable de la validacion" if arbol.get("decidida_por_persona")
                      else _san(arbol.get("conclusion")))
        partes.append("<arbol>\n" + "\n".join(f"{_san(p['pregunta'])} -> {_san(p['respuesta'])}" for p in arbol["preguntas"])
                      + f"\nConclusion: {conclusion}\n</arbol>")
    for d in paquete["documentos"]:
        refs = [r for r in tanda["items"] if r in por_ref and por_ref[r][0] is d]
        if not refs:
            continue
        partes.append(f'<fuente codigo="{_attr(d["codigo"])}" sigla="{_attr(d["sigla"])}">')
        for r in refs:
            i = por_ref[r][1]
            cuerpo = [_san(i["nombre"]), _san(i["detalle"])]
            cuerpo += [f'<cita pagina="{um._pag(c.get("pagina"))}">{_san(c["cita"])}</cita>' for c in i["citas"]]
            partes.append(f'<item ref="{_attr(r)}" tipo="{_attr(i["tipo"])}" seccion="{_attr(i["seccion"])}" '
                          f'pagina="{um._pag(i.get("pagina"))}">\n' + "\n".join(cuerpo) + "\n</item>")
        partes.append("</fuente>")
    if tanda["clase"] == "procesos":
        por_codigo = {p["codigo"]: p for p in paquete.get("procesos") or []}
        lineas = []
        for c in tanda.get("procesos") or []:
            p = por_codigo.get(c)
            if p is not None:
                lineas.append(f'<proceso codigo="{_attr(c)}" nombre="{_attr(p["nombre"])}"' + (f' area="{_attr(p["area"])}"' if p.get("area") else "")
                              + ">" + ", ".join(_attr(r) for r in p.get("funciones") or []) + "</proceso>")
        partes.append("<procesos>\n" + "\n".join(lineas) + "\n</procesos>")
    if paquete.get("ficha"):
        lineas = []
        for k, v in paquete["ficha"].items():
            if isinstance(v, dict):
                lineas += [f"{k}.{c}: {_san(x)}" for c, x in v.items()]
            else:
                lineas += [f"{k}: " + _san(json.dumps(fila, ensure_ascii=False, sort_keys=True)) for fila in v]
        partes.append("<ficha>\n" + "\n".join(lineas) + "\n</ficha>")
    partes.append("</tanda>")
    return "\n".join(partes)


def no_aplican(gamp) -> frozenset:
    """Siglas de documentos que la tabla de la categoria no deja como «Obligatorio» (los que dependen del juicio de la persona o no
    aplican): el modelo no las nombra en la estrategia ni en la conclusion. PQ se cuenta junto con PPQ, IPQ y RPQ."""
    estados = doc.matriz()["estados"].get(str(gamp)) or {}
    fuera = {s for s, e in estados.items() if e != "Obligatorio"}
    if "PPQ" in fuera:
        fuera |= {"IPQ", "RPQ", "PQ"}
    return frozenset(fuera)


def p_sugerida(gamp, evaluacion=None):
    """P sugerida por el codigo: la de la categoria (3 -> 1, 4 -> 2, 5 -> 3) y un punto mas (maximo 3) si la ficha dice que el proveedor
    no esta evaluado o no fue aprobado. Es una sugerencia: la persona confirma. None si la categoria no tiene matriz."""
    base = P_SUGERIDA.get(str(gamp))
    if base is None:
        return None
    return min(3, base + 1) if evaluacion in EVALUACION_SUBE_P else base


def estimar(paquete: dict, tandas: list, modelo=None, saldo_usd=None) -> dict:
    return bm.estimar_generico(SimpleNamespace(agente=AGENTE, mensaje_usuario=mensaje_usuario), paquete, tandas, modelo, saldo_usd)


PROCESOS_POR_TANDA = 12


def tandas(paquete: dict, existentes=None) -> list:
    """Una sola tanda con todos los items del paquete, en el orden de los documentos. Con varios procesos (paquete calificado) se
    suman tandas de procesos: hasta 12 por tanda, una por area (los procesos sin area juntos), cada una con las funciones de sus procesos."""
    todas = [{"id": "T01", "clase": "hlra", "grupo": "HLRA", "items": [i["ref"] for d in paquete["documentos"] for i in d["items"]],
              "pasos": [], "existentes": []}]
    if not paquete.get("calificado"):
        return todas
    existen = {r for t in todas for r in t["items"]}
    por_area, orden = {}, []
    for p in paquete.get("procesos") or []:
        area = p.get("area")
        if area not in por_area:
            por_area[area] = []
            orden.append(area)
        por_area[area].append(p)
    for area in orden:
        for k in range(0, len(por_area[area]), PROCESOS_POR_TANDA):
            trozo = por_area[area][k:k + PROCESOS_POR_TANDA]
            refs = list(dict.fromkeys(r for p in trozo for r in p.get("funciones") or [] if r in existen))
            todas.append({"id": f"T{len(todas) + 1:02d}", "clase": "procesos", "grupo": area or "Procesos", "items": refs, "pasos": [],
                          "existentes": [], "procesos": [p["codigo"] for p in trozo]})
    return todas


def verificar_particion(tandas_: list, paquete: dict) -> None:
    refs = [i["ref"] for d in paquete["documentos"] for i in d["items"]]
    if not paquete.get("calificado"):
        if len(tandas_) != 1 or sorted(tandas_[0].get("items") or []) != sorted(refs) or len(set(refs)) != len(refs):
            raise ValueError("particion invalida")
        return
    if not tandas_ or sorted(tandas_[0].get("items") or []) != sorted(refs) or len(set(refs)) != len(refs):
        raise ValueError("particion invalida")
    cubiertos = [c for t in tandas_[1:] for c in t.get("procesos") or []]
    if sorted(cubiertos) != sorted(p["codigo"] for p in paquete.get("procesos") or []) or len(set(cubiertos)) != len(cubiertos) \
            or any(t.get("clase") != "procesos" for t in tandas_[1:]):
        raise ValueError("particion invalida")


# ── Verificacion ─────────────────────────────────────────────────────────

def _doc_de(ref: str) -> str:
    return ref.split(":", 1)[0]


def _texto_del_origen(o: dict, paquete: dict) -> str:
    """Solo el texto que respalda cifras: el detalle y las citas del item (no su nombre), el valor de la ficha o la descripcion."""
    if o["tipo"] == "manual":
        i = um._por_ref(paquete)[o["ref"]][1]
        return " ".join([str(i["detalle"] or "")] + [str(c["cita"] or "") for c in i["citas"]])
    if o["tipo"] == "ficha":
        return um._texto_de_ficha(um._valor_ficha(paquete.get("ficha") or {}, o["ref"]))
    if o["tipo"] == "proceso":
        return " ".join(str(p["nombre"]) for p in paquete.get("procesos") or [] if p["codigo"] == o["ref"])
    return paquete["descripcion"]


_RAIZ_ELEMENTO = 6            # letras de la raiz con que se compara un termino con una fuente (portal, notifi, aplica...)
_FUENTES_MAX_ELEMENTO = 2     # un termino que esta en mas fuentes que estas es de uso corriente, no un elemento propio de una


def _unidades_de_fuente(paquete: dict) -> dict:
    """{(tipo, ref): texto}: cada fuente que un item puede citar (items de manual con su nombre, grupos de la ficha, descripcion)."""
    u = {("manual", r): _texto_del_origen({"tipo": "manual", "ref": r}, paquete) + " " + str(um._por_ref(paquete)[r][1].get("nombre") or "")
         for r in um._por_ref(paquete)}
    for k, v in (paquete.get("ficha") or {}).items():
        u[("ficha", k)] = um._texto_de_ficha(v) + " " + k
    u[("descripcion", "")] = paquete["descripcion"]
    return u


def elementos_de_otra_fuente(texto: str, origenes: list, paquete: dict):
    """(fuentes a sumar, ambiguo). Los terminos del texto (raiz de 6 letras) que ninguna fuente citada trae, ni la descripcion del proyecto ni el nombre del sistema y que solo estan en una o dos
    fuentes del paquete son elementos propios de esas fuentes: si todos estan en una sola fuente cada uno, se devuelven esas fuentes; si
    alguno esta en dos, `ambiguo` (no se elige una por la persona). Sin ningun termino asi, ([], False)."""
    unidades = _unidades_de_fuente(paquete)
    citado = " ".join(unidades.get((o["tipo"], "" if o["tipo"] == "descripcion" else o["ref"]), "") for o in origenes if isinstance(o, dict))
    raices = lambda t: {w[:_RAIZ_ELEMENTO] for w in re.findall(r"[a-z0-9]{%d,}" % _RAIZ_ELEMENTO, af.norm(t))}      # noqa: E731
    propias = raices(citado) | raices(paquete["descripcion"]) | raices(str((paquete.get("sistema") or {}).get("nombre") or ""))      # lo de todo el proyecto no es de una fuente
    donde = {}
    for k, t in unidades.items():
        for r in raices(t):
            donde.setdefault(r, []).append(k)
    sumar, ambiguo = [], False
    normas = {k: af.norm(t) for k, t in unidades.items()}
    propio_n = af.norm(citado + " " + paquete["descripcion"] + " " + str((paquete.get("sistema") or {}).get("nombre") or ""))
    siglas = []
    for m in af._RE_SIGLA.finditer(str(texto)):          # una sigla (con guiones) es un elemento aunque tenga menos de 6 letras
        tn = af.norm(m.group(0))
        if tn not in af.PERMITIDAS and not af._en(propio_n, tn):
            siglas.append(tn)
            donde[tn] = [k for k, n in normas.items() if af._en(n, tn)]
    for r in sorted(raices(texto) - propias) + siglas:
        fuentes = donde.get(r) or []
        if not fuentes or len(fuentes) > _FUENTES_MAX_ELEMENTO:
            continue
        if len(fuentes) > 1:
            ambiguo = True
        elif fuentes[0] not in sumar:
            sumar.append(fuentes[0])
    return sumar, ambiguo


def _texto_de_todo(paquete: dict) -> str:
    """Todo lo que respalda cifras en el paquete: detalle y citas de cada item, la ficha y la descripcion."""
    partes = [_texto_del_origen({"tipo": "manual", "ref": r}, paquete) for r in um._por_ref(paquete)]
    return " ".join(partes + [um._texto_de_ficha(paquete.get("ficha") or {}), paquete["descripcion"]])


def _cifras_ok(texto: str, base: str) -> bool:
    del_origen = um.figuras_de(base)
    return all(any(n == n2 and (u is None or u == u2) for n2, u2 in del_origen) for n, u in um.figuras_de(texto))


def _motivo_ref(o: dict, tanda: dict, paquete: dict):
    ref = o["ref"]
    if o["tipo"] == "manual":
        if ref in tanda["items"]:
            return None
        return "ref_fuera_de_tanda" if ref in um._por_ref(paquete) else "ref_inexistente"
    if o["tipo"] == "descripcion":
        return None if ref == "D" else "ref_inexistente"
    if o["tipo"] == "proceso":
        if ref in (tanda.get("procesos") or ()):
            return None
        return "ref_fuera_de_tanda" if any(p["codigo"] == ref for p in paquete.get("procesos") or []) else "ref_inexistente"
    return None if um._valor_ficha(paquete.get("ficha") or {}, ref) is not None else "ref_inexistente"


def _fuente_norma(origenes: list, paquete: dict) -> str:
    return um.fuente_norma(origenes, paquete)


def _motivo_texto(texto, largo: tuple, base: str, documentos: bool = False, fuente_norma: str = ""):
    """Forma, largo, ausencia de documentos futuros (si se pide), de identificadores y de normas, y cifras con origen."""
    if not isinstance(texto, str) or ld._tiene_control(texto):
        return "forma"
    t = " ".join(texto.split())
    if not largo[0] <= len(t) <= largo[1]:
        return "largo"
    if documentos and _RE_DOCUMENTOS.search(t):
        return "control_alude_a_documentos"
    if um._RE_ID.search(t) or um._RE_GAP.search(t) or _RE_ID_H.search(t):
        return "id_o_norma"
    if um.norma_sin_fuente(t, fuente_norma):
        return "id_o_norma"
    if not _cifras_ok(t, base):
        return "cifra_sin_origen"
    return None


def _base_de_origenes(origenes: list, paquete: dict) -> str:
    return " ".join(_texto_del_origen(o, paquete) for o in origenes)


def _forma_origenes(o, tipos=TIPOS_ORIGEN) -> bool:
    return (isinstance(o, list) and ORIGENES_MIN <= len(o) <= ORIGENES_MAX
            and all(isinstance(x, dict) and set(x) == _CLAVES_ORIGEN and x["tipo"] in tipos and isinstance(x["ref"], str)
                    and x["ref"] for x in o))


def _cadenas(r: dict, *claves) -> bool:
    return all(isinstance(r.get(k), str) for k in claves)


def _forma(r, clase: str, tipos=TIPOS_ORIGEN) -> bool:
    """Forma exacta de un elemento de la clase («alcance», «proceso», «funcion», «brecha»)."""
    if not isinstance(r, dict) or set(r) != _CLAVES[clase] or not _forma_origenes(r["origenes"], tipos):
        return False
    if clase == "alcance":
        return _cadenas(r, "texto")
    if clase == "estrategia":
        return _cadenas(r, "tipo", "referencia") and r["tipo"] in PLANTILLAS_ESTRATEGIA
    if clase == "proceso":
        return _cadenas(r, "proceso", "funcion_sistema", "criticidad") and r["criticidad"] in CRIT_PROCESO
    if clase == "funcion":
        return (_cadenas(r, "funcion", "impacto", "criticidad", "verif_oq") and r["criticidad"] in CRIT_FUNCION
                and r["verif_oq"] in ("si", "no"))
    return _cadenas(r, "titulo", "descripcion", "control", "impacto", "severidad", "tema") and isinstance(r["contradiccion"], bool)


def _un_entero(v, minimo, maximo) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and minimo <= v <= maximo


def verificar(texto, tanda: dict, paquete: dict) -> dict:
    """{"forma_ok", "items": [item canonico sin id], "documento": {"contexto", "S", "P", "D"}, "descartados": {motivo: n}}.
    Un elemento descartado cuenta un solo motivo (el primero que falla)."""
    vacio = {"forma_ok": False, "items": [], "documento": {}, "descartados": {}}
    try:
        crudo = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return vacio
    if not isinstance(crudo, dict) or set(crudo) not in (_CLAVES_SALIDA, _CLAVES_SALIDA_CON_CONCLUSION):
        return vacio
    if any(not isinstance(crudo[k], list) for k in ("alcance_incluido", "alcance_excluido", "procesos", "funciones", "brechas", "contexto",
                                                     "estrategia")):
        return vacio
    descartados: dict = {}
    tipos = TIPOS_ORIGEN_Q if paquete.get("calificado") else TIPOS_ORIGEN
    en_procesos = tanda.get("clase") == "procesos"            # tanda de procesos: solo cuenta la lista «procesos»
    con_tandas_de_procesos = bool(paquete.get("calificado") and paquete.get("procesos"))

    def descartar(motivo, n=1):
        descartados[motivo] = descartados.get(motivo, 0) + n

    items: list = []
    todo = _texto_de_todo(paquete)

    def revisar(r, clase_forma, textos, extra=None):
        """Verifica un elemento; devuelve el item o None (ya contado el descarte)."""
        if not _forma(r, clase_forma, tipos):
            descartar("forma")
            return None
        motivo = next((m for m in (_motivo_ref(o, tanda, paquete) for o in r["origenes"]) if m), None)
        if motivo is None and extra is not None:
            motivo = extra(r)
        if motivo is None:
            base = _base_de_origenes(r["origenes"], paquete)
            for campo, largo, docs in textos:
                motivo = _motivo_texto(r[campo], largo, base, docs, _fuente_norma(r["origenes"], paquete))
                if motivo:
                    break
        if motivo is not None:
            descartar(motivo)
            return None
        return True

    def tope(lista_aceptada, clase):
        maximo = max(TOPES[clase], len(paquete.get("procesos") or [])) if clase == "proceso" and paquete.get("calificado") else TOPES[clase]
        if len(lista_aceptada) > maximo:
            descartar("largo", len(lista_aceptada) - maximo)
            return lista_aceptada[:maximo]
        return lista_aceptada

    def limpio(t):
        return " ".join(t.split())

    def duplicado(vistos, t):
        if any(um._parecido(t, x) for x in vistos):
            descartar("duplicado")
            return True
        vistos.append(t)
        return False

    if en_procesos:
        for k in ("alcance_incluido", "alcance_excluido", "funciones", "brechas", "estrategia"):
            if crudo[k]:
                descartar("ref_fuera_de_tanda", len(crudo[k]))      # lo que no es de esta tanda no se usa, pero se cuenta
    elif con_tandas_de_procesos and crudo["procesos"]:
        descartar("ref_fuera_de_tanda", len(crudo["procesos"]))    # los procesos salen de las tandas de procesos
    def termino_ajeno(r, clase):
        """El alcance no trae siglas, cifras ni terminos entre marcas que las fuentes que cita no tengan: se descarta antes de mostrarse. Es poco
        riesgo quedarse sin alcance: el documento siempre agrega sus dos lineas fijas de alcance incluido y la de excluido."""
        base = _base_de_origenes(r["origenes"], paquete) + " " + _fuente_norma(r["origenes"], paquete)
        if _motivo_texto(r["texto"], LARGO_TEXTO, _base_de_origenes(r["origenes"], paquete), False, _fuente_norma(r["origenes"], paquete)):
            return None                       # ids, normas, cifras y largo se juzgan primero, con su propio motivo
        if af.terminos_sin_fuente(r["texto"], base, [str((paquete.get("sistema") or {}).get("nombre") or "")]):
            return "termino_sin_fuente"
        if clase != "alcance_incluido":
            return None
        sumar, ambiguo = elementos_de_otra_fuente(r["texto"], r["origenes"], paquete)      # nombra algo que esta en una fuente que no cita
        if ambiguo:
            return "elemento_en_otra_fuente"
        r["origenes"] = list(r["origenes"]) + [{"tipo": t, "ref": ref} for t, ref in sumar]
        return None

    for clase in () if en_procesos else ("alcance_incluido", "alcance_excluido"):
        aceptados, vistos = [], []
        for r in crudo[clase]:
            if revisar(r, "alcance", [("texto", LARGO_TEXTO, False)], lambda x, c=clase: termino_ajeno(x, c)) and not duplicado(vistos, limpio(r["texto"])):
                aceptados.append({"clase": clase, "grupo": GRUPOS[clase], "texto": limpio(r["texto"]), "campos": {},
                                  "origenes": [dict(o) for o in r["origenes"]]})
        items += tope(aceptados, clase)

    def nombre_en_otra_fuente(campo):
        """El nombre no trae un elemento que solo esta en una fuente que el item no cita: si es una sola se suma a sus origenes; si es ambiguo se descarta."""
        def control(r):
            if any(o["tipo"] not in ("manual", "ficha", "descripcion") for o in r["origenes"]):
                return None
            sumar, ambiguo = elementos_de_otra_fuente(r[campo], r["origenes"], paquete)
            if ambiguo:
                return "elemento_en_otra_fuente"
            r["origenes"] = list(r["origenes"]) + [{"tipo": t, "ref": ref} for t, ref in sumar]
            return None
        return control

    def proceso_con_origen(r):
        return None if any(o["tipo"] == "proceso" for o in r["origenes"]) else "proceso_sin_origen"

    aceptados, vistos = [], []
    for r in (crudo["procesos"] if en_procesos or not con_tandas_de_procesos else []):
        if revisar(r, "proceso", [("proceso", LARGO_NOMBRE, False), ("funcion_sistema", LARGO_TEXTO, False)],
                   proceso_con_origen if en_procesos else nombre_en_otra_fuente("proceso")) \
                and not duplicado(vistos, limpio(r["proceso"])):
            aceptados.append({"clase": "proceso", "grupo": GRUPOS["proceso"], "texto": limpio(r["proceso"]),
                              "campos": {"funcion_sistema": limpio(r["funcion_sistema"]), "criticidad_propuesta": r["criticidad"]},
                              "origenes": [dict(o) for o in r["origenes"]]})
    items += tope(aceptados, "proceso")
    if en_procesos:
        for it in items:
            it["tanda"] = tanda["id"]
        return {"forma_ok": bool(items), "items": items, "documento": {}, "descartados": descartados}

    def verif_oq_ok(r):
        return "verif_oq" if r["verif_oq"] == "si" and r["criticidad"] != "critica" else None

    def funcion_ok(r):
        return verif_oq_ok(r) or nombre_en_otra_fuente("funcion")(r)

    aceptados, vistos = [], []
    for r in crudo["funciones"]:
        if revisar(r, "funcion", [("funcion", LARGO_NOMBRE, False), ("impacto", LARGO_TEXTO, False)], funcion_ok) \
                and not duplicado(vistos, limpio(r["funcion"])):
            crit = {"critica": "CRITICO", "alta": "ALTO", "media": "MEDIO"}[r["criticidad"]]
            aceptados.append({"clase": "funcion", "grupo": GRUPOS["funcion"], "texto": limpio(r["funcion"]),
                              "campos": {"impacto": limpio(r["impacto"]), "criticidad_propuesta": crit,
                                         "verif_oq": "Sí" if r["verif_oq"] == "si" else "No"},
                              "origenes": [dict(o) for o in r["origenes"]]})
    items += tope(aceptados, "funcion")

    def brecha_ok(r):
        if r["severidad"] not in SEVERIDADES:
            return "severidad"
        if r["tema"] not in TEMAS:
            return "tema"
        if any(o["tipo"] != "manual" for o in r["origenes"]):
            return "brecha_sin_item"
        if r["contradiccion"] and (len(r["origenes"]) < 2 or len({_doc_de(o["ref"]) for o in r["origenes"]}) < 2):
            return "contradiccion_sin_dos_documentos"
        return None

    aceptados, vistos = [], []
    for r in crudo["brechas"]:
        # la severidad y el tema se miran antes que los textos: un valor fuera de lista no se arregla con el reintento
        if isinstance(r, dict) and _forma(r, "brecha") and (r["severidad"] not in SEVERIDADES or r["tema"] not in TEMAS):
            descartar("severidad" if r["severidad"] not in SEVERIDADES else "tema")
            continue
        if revisar(r, "brecha", [("titulo", LARGO_TITULO, False), ("descripcion", LARGO_TEXTO, False),
                                           ("control", LARGO_TEXTO, True), ("impacto", LARGO_TEXTO, True)], brecha_ok) \
                and not duplicado(vistos, limpio(r["titulo"]) + " " + limpio(r["descripcion"])):
            aceptados.append({"clase": "brecha", "grupo": GRUPOS["brecha"], "texto": limpio(r["descripcion"]),
                              "campos": {"titulo": limpio(r["titulo"]), "control": limpio(r["control"]), "impacto": limpio(r["impacto"]),
                                         "severidad": r["severidad"], "tema": r["tema"], "contradiccion": r["contradiccion"]},
                              "origenes": [dict(o) for o in r["origenes"]]})
    items += tope(aceptados, "brecha")

    sin_doc = no_aplican(paquete.get("gamp"))

    def sin_documentos_ajenos(r):
        if af.tiene_juicio(r["texto"]):
            return af.CODIGO_JUICIO                   # viabilidad, aptitud o recomendacion: lo decide la persona
        return "documento_no_aplica" if any(m in sin_doc for m in siglas_nombradas(r["texto"])) else None

    nombres = {"funcion": {af.norm(i["texto"]): i["texto"] for i in items if i["clase"] == "funcion"},
               "brecha": {af.norm(i["campos"]["titulo"]): i["campos"]["titulo"] for i in items if i["clase"] == "brecha"}}
    origenes_de = {"funcion": {af.norm(i["texto"]): i["origenes"] for i in items if i["clase"] == "funcion"},
                   "brecha": {af.norm(i["campos"]["titulo"]): i["origenes"] for i in items if i["clase"] == "brecha"}}

    def referencia_valida(r):
        donde = "brecha" if r["tipo"] == "cubrir_brecha" else "funcion"
        return None if af.norm(limpio(r["referencia"])) in nombres[donde] else "estrategia_sin_referencia"

    for clase, largo in (("estrategia", LARGO_TEXTO),):
        aceptados, vistos = [], []
        for r in crudo[clase]:
            if clase == "estrategia":
                if not revisar(r, "estrategia", [], referencia_valida):
                    continue
                donde = "brecha" if r["tipo"] == "cubrir_brecha" else "funcion"
                texto = PLANTILLAS_ESTRATEGIA[r["tipo"]].format(nombres[donde][af.norm(limpio(r["referencia"]))])
                if not duplicado(vistos, texto):
                    heredados = origenes_de[donde][af.norm(limpio(r["referencia"]))]      # la estrategia cita tambien lo que cita el item que nombra
                    propios = [dict(o) for o in r["origenes"]]
                    aceptados.append({"clase": clase, "grupo": GRUPOS[clase], "texto": texto, "campos": {},
                                      "origenes": propios + [dict(o) for o in heredados if not any(o["tipo"] == p["tipo"] and o["ref"] == p["ref"] for p in propios)]})
            elif revisar(r, "alcance", [("texto", largo, False)], sin_documentos_ajenos) and not duplicado(vistos, limpio(r["texto"])):
                aceptados.append({"clase": clase, "grupo": GRUPOS[clase], "texto": limpio(r["texto"]), "campos": {},
                                  "origenes": [dict(o) for o in r["origenes"]]})
        aceptados = tope(aceptados, clase)
        if clase == "estrategia" and 0 < len(aceptados) < MIN_ESTRATEGIA:
            descartar("estrategia_corta", len(aceptados))        # menos de tres vinietas no son una estrategia: queda la plantilla
            aceptados = []
        items += aceptados
    if not en_procesos and any(i["clase"] == "funcion" for i in items):
        c = doc.armar_conclusion(items, paquete)
        items.append({"clase": "conclusion", "grupo": GRUPOS["conclusion"], "texto": c["texto"], "campos": {}, "origenes": c["origenes"]})
    for it in items:
        it["tanda"] = tanda["id"]

    forma_ok = bool(any(i["clase"] == "funcion" for i in items))
    documento = _documento(crudo, todo, descartar, paquete.get("gamp"))
    if documento is None:
        forma_ok = False
        documento = {}
    elif paquete.get("gamp") in P_SUGERIDA:
        documento["P_sugerida"] = p_sugerida(paquete["gamp"], ((paquete.get("ficha") or {}).get("proveedor") or {}).get("evaluacion"))
    return {"forma_ok": forma_ok, "items": items if forma_ok else [], "documento": documento, "descartados": descartados}


def _documento(crudo: dict, todo: str, descartar, gamp=None):
    """Lo que se propone a nivel documento: factores de contexto y S, P, D. None si la forma no cierra (dispara el reintento)."""
    contexto, vistos = {}, set()
    for c in crudo["contexto"]:
        if not isinstance(c, dict) or set(c) != _CLAVES["contexto"] or not _cadenas(c, "factor", "nivel", "descripcion"):
            return None
        if c["factor"] not in FACTORES_CONTEXTO or c["factor"] in vistos or c["nivel"] not in NIVELES:
            return None
        vistos.add(c["factor"])
        motivo = _motivo_texto(c["descripcion"], LARGO_TEXTO, todo)
        if motivo:
            descartar(motivo)
        nivel, desc = c["nivel"], "" if motivo else " ".join(c["descripcion"].split())
        if c["factor"] == "Proveedor" and gamp in PISO_PROVEEDOR_GAMP and NIVELES.index(nivel) < NIVELES.index(PISO_PROVEEDOR_GAMP[gamp]):
            nivel, desc = PISO_PROVEEDOR_GAMP[gamp], (desc + " " + NOTA_PISO_PROVEEDOR).strip()
        contexto[c["factor"]] = {"nivel": nivel, "descripcion": desc}
    if vistos != set(FACTORES_CONTEXTO):
        return None
    indice = crudo["indice"]
    if not isinstance(indice, dict) or set(indice) != {"S", "P", "D"}:
        return None
    doc = {"contexto": contexto}
    for v, (lo, hi) in RANGOS.items():
        x = indice[v]
        if not isinstance(x, dict) or set(x) != _CLAVES["indice"] or not _un_entero(x["valor"], lo, hi) or not isinstance(x["justificacion"], str):
            return None
        motivo = _motivo_texto(x["justificacion"], LARGO_TEXTO, todo)
        if motivo:
            descartar(motivo)
        doc[v] = {"valor": x["valor"], "justificacion": "" if motivo else " ".join(x["justificacion"].split())}
    return doc


def verificar_texto_editado(texto, item: dict, tanda: dict, paquete: dict):
    """Misma forma, largo, cifras y ausencia de ids y normas que verificar(): el motivo de descarte o None si el texto vale."""
    clase = item.get("clase")
    largo = LARGO_POR_CLASE.get(clase, LARGO_TEXTO)
    base = _base_de_origenes(item["origenes"], paquete)
    if clase == "conclusion" and isinstance(item.get("texto_calculado"), str):
        base += " " + item["texto_calculado"]      # los conteos de funciones, brechas e interfaces los pone el codigo: no estan en los extractos
    motivo = _motivo_texto(texto, largo, base, False, _fuente_norma(item["origenes"], paquete))
    if motivo is None and clase in ("estrategia", "conclusion") and af.tiene_juicio(texto):
        return af.CODIGO_JUICIO
    if motivo is None and clase in ("estrategia", "conclusion") and any(
            m in no_aplican(paquete.get("gamp")) for m in siglas_nombradas(texto)):
        return "documento_no_aplica"
    return motivo


def repetidos(items: list, previos, existentes, previas=()) -> tuple:
    """Una sola tanda: los duplicados ya se descartaron en verificar()."""
    return items, {}
