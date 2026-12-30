"""Redactor de URS: contrato con el modelo, mensaje, verificacion de cada requisito y orquestacion de una tanda.

El modelo devuelve requisitos sueltos con su origen; este modulo los verifica contra las fuentes de la tanda (referencias,
cifras literales, forma, listas cerradas, duplicados) y descarta lo que no pasa, contando por motivo. Numerar, citar normas
y armar el documento es del codigo (redactor_urs_documento). Los datos de las fuentes van al modelo saneados y delimitados
como dato, nunca como instruccion. Ningun mensaje, motivo ni error copia texto de las fuentes ni del modelo.
"""
import difflib
import json
import os
import re
import time
import unicodedata

from . import config, lector_descripcion as ld, lector_lecturas, redactor_afirmaciones as af, redactor_urs_tandas as ta, versiones
from .lector_entrada import normalizar_linea

AGENTE = "redactor_urs"
VERSION_INSTRUCCIONES, VERSION_VERIFICACION = "R-URS-INS-0.14", "R-URS-VER-0.34"
TEMAS = ("control_acceso", "contrasenas", "sesion", "auditoria", "integridad_datos", "respaldo_restauracion", "desempeno",
         "disponibilidad", "firma_electronica", "segregacion_funciones", "cifrado_transmision", "validacion_entrada", "ninguno")
CLASES = ("funcional", "no_funcional")
TIPOS_ORIGEN = ("manual", "mapa", "ficha")
CRITICIDADES = ("CRITICO", "ALTO", "MEDIO")
MOTIVOS_DESCARTE = ("forma", "clase", "grupo", "ref_inexistente", "ref_fuera_de_tanda", "cifra_sin_origen", "largo",
                    "duplicado", "existente", "tema", "hlra_ref", "nota_ref", "contiene_id", "norma_citada", "punto_sin_dos_fuentes",
                    "punto_no_neutro", "juicio_de_aptitud", "demasiados_puntos")
TEXTO_MIN, TEXTO_MAX = 20, 300
ORIGENES_MIN, ORIGENES_MAX = 1, 3
SIMILITUD_DUPLICADO = 0.97
# Solo articulos, preposiciones y conjunciones comunes: «no», «sin», «solo» o los verbos cambian el requisito y cuentan.
PALABRAS_VACIAS = frozenset(("el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al", "a", "en", "y", "e", "o", "u",
                             "con", "su", "sus", "por", "para", "que", "se", "lo", "le", "les"))
_EPS = 1e-9

_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_urs.sistema.txt")
_RUTA_PROMPT_Q = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_urs.calificado.txt")
_DELIMITADOR = re.compile(r"<\s*/?\s*(tanda|grupos|fuente|item|cita|paso|ficha|hlra|funcion|gap|vp|limitacion|existente)\b",
                          re.IGNORECASE)
_CLAVES_SALIDA = frozenset(("requisitos", "puntos_abiertos"))
_CLAVES_PUNTO = frozenset(("texto", "origenes"))
_CLAVES_REQ_BASE = frozenset(("clase", "grupo", "texto", "origenes", "tipo_propuesto", "criticidad_propuesta", "tema", "hlra_ref",
                              "nota_ref"))
_CLAVES_REQ = _CLAVES_REQ_BASE | {"carencia"}      # `carencia`: el requisito corrige algo que la fuente documenta como faltante o mal
_CLAVES_ORIGEN = frozenset(("tipo", "ref"))
_RE_CIFRA = re.compile(r"\d+(?:[.,]\d+)*")
_RE_HORA_DE_RELOJ = re.compile(r"(?<!\d)(?:[01]?\d|2[0-3]):([0-5]\d)(?!\d)")
_RE_INFINITIVO = re.compile(r"[a-záéíóúñ]+(?:ar|er|ir|ír)\b")
_RE_NEGACION_INICIAL = re.compile(r"^no\s+")
# sustantivos y adjetivos comunes que terminan como un infinitivo pero no lo son
_NO_INFINITIVOS = frozenset((
    "primer", "tercer", "postrer", "cualquier", "lugar", "mujer", "taller", "hogar", "azúcar", "azucar", "cáncer", "cancer",
    "carácter", "caracter", "mar", "par", "bar", "radar", "avatar", "pilar", "lunar", "solar", "polar", "pulgar", "collar", "dólar",
    "dolar", "militar", "particular", "singular", "similar", "popular", "peculiar", "familiar", "titular", "elixir", "ayer", "cadáver",
    "cadaver", "líder", "lider", "mártir", "martir", "poder", "haber", "placer", "deber", "ser", "mester", "alcázar", "escalar"))
_RE_NORMA = re.compile(r"\b(?:CFR|ANMAT|GAMP|ICH|PIC/S|(?:EU\s*)?GMP|(?:Annex|Anexo)\s*11|ISO\s*\d{3,}|Part\s*11|"
                       r"Disposici[oó]n\s*\d+|Disp(?:\.|\s)\s*N?[°º]?\s*\d{1,5}\s*/\s*\d{2,4}|USP|BPF|(?:OMS|WHO)\s*TRS|TRS\s*\d+)(?!\w)",
                       re.IGNORECASE)
_RE_ANEXO = re.compile(r"\b(?:Annex|Anexo)\s*\d+(?!\w)", re.IGNORECASE)
_RE_MARCO_ANEXO = re.compile(r"\b(?:EU|UE|ANMAT|GMP)\b", re.IGNORECASE)
_RE_ID = re.compile(r"\b(?:URS|FRS|TC|RA|COMP)(?:-[A-Z]{1,3})?-\d{1,4}\b", re.IGNORECASE)
_RE_GAP = re.compile(r"GAP-\d{1,4}", re.ASCII)
_RE_VP = re.compile(r"VP:([1-9]\d{0,2})", re.ASCII)
_REINTENTO = "Tu respuesta anterior no cumplió el formato pedido. Volvé a contestar con la estructura exacta."
MSG_CONTRATO = "El modelo no devolvió requisitos con el formato pedido."
MSG_PROVEEDOR = "Falló la consulta al proveedor de IA."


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
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_urs_integridad.py"), encoding="utf-8") as f:
        integridad = f.read()
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        parametros = json.dumps([TEXTO_MIN, TEXTO_MAX, ORIGENES_MIN, ORIGENES_MAX, SIMILITUD_DUPLICADO, sorted(PALABRAS_VACIAS), ta.TANDA_MAX_CAR])
        return versiones.huella_texto(json.dumps(esquema_salida(), sort_keys=True) + parametros + texto_sistema_calificado() + f.read() + af.texto_de_verificacion("urs") + integridad)


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.pieza(VERSION_INSTRUCCIONES, huella_instrucciones()),
            "verificacion": versiones.pieza(VERSION_VERIFICACION, huella_verificacion())}


def esquema_salida() -> dict:
    """Sin uniones: «ninguno» (tema) y la cadena vacia (hlra_ref, nota_ref) reemplazan al nulo."""
    origen = {"type": "object", "properties": {"tipo": {"type": "string", "enum": list(TIPOS_ORIGEN)}, "ref": {"type": "string"}},
              "required": ["tipo", "ref"], "additionalProperties": False}
    origenes = {"type": "array", "items": {"$ref": "#/$defs/origen"}}
    req = {"type": "object",
           "properties": {"clase": {"type": "string", "enum": list(CLASES)}, "grupo": {"type": "string"},
                          "texto": {"type": "string"}, "origenes": origenes,
                          "tipo_propuesto": {"type": "string", "enum": ["M", "D"]},
                          "criticidad_propuesta": {"type": "string", "enum": list(CRITICIDADES)},
                          "tema": {"type": "string", "enum": list(TEMAS)}, "hlra_ref": {"type": "string"},
                          "nota_ref": {"type": "string"}, "carencia": {"type": "boolean"}},
           "required": sorted(_CLAVES_REQ), "additionalProperties": False}
    punto = {"type": "object", "properties": {"texto": {"type": "string"}, "origenes": origenes},
             "required": ["texto", "origenes"], "additionalProperties": False}
    return {"type": "object", "properties": {"requisitos": {"type": "array", "items": req},
                                             "puntos_abiertos": {"type": "array", "items": punto}},
            "required": ["requisitos", "puntos_abiertos"], "additionalProperties": False, "$defs": {"origen": origen}}


# ── Mensaje ──────────────────────────────────────────────────────────────

def _sanear(t) -> str:
    """Una linea sin caracteres de formato ni de control y con los delimitadores del mensaje neutralizados."""
    plano = " ".join(normalizar_linea("" if t is None else str(t)).split())
    return _DELIMITADOR.sub(lambda m: "\u2039" + m.group(0)[1:], plano)


def _attr(t) -> str:
    return re.sub(r'["<>&]', "", _sanear(t))


def _pag(v) -> str:
    try:
        return str(int(v))
    except (TypeError, ValueError):
        return ""


def _por_ref(paquete: dict) -> dict:
    return {i["ref"]: (d, i) for d in paquete["documentos"] for i in d["items"]}


def mensaje_usuario(tanda: dict, paquete: dict) -> str:
    por_ref = _por_ref(paquete)
    pasos = {p["id"]: p for p in paquete["mapa"]["pasos"]}
    fuera = af.refs_solo_fuera_del_sistema(paquete)       # funciones que el proceso hace solo fuera del sistema: el modelo lo tiene que saber
    partes = [f'<tanda id="{_attr(tanda["id"])}" clase="{_attr(tanda["clase"])}" grupo="{_attr(tanda["grupo"])}">',
              f'<grupos>\n{_sanear(tanda["grupo"])}\n</grupos>']
    for d in paquete["documentos"]:
        refs = [r for r in tanda["items"] if r in por_ref and por_ref[r][0] is d]
        if not refs:
            continue
        partes.append(f'<fuente codigo="{_attr(d["codigo"])}" sigla="{_attr(d["sigla"])}">')
        for r in refs:
            i = por_ref[r][1]
            cuerpo = [_sanear(i["nombre"]), _sanear(i["detalle"])]
            cuerpo += [f'<cita pagina="{_pag(c.get("pagina"))}">{_sanear(c["cita"])}</cita>' for c in i["citas"]]
            marca = ' fuera_sistema="si"' if r in fuera else ""
            partes.append(f'<item ref="{_attr(r)}" tipo="{_attr(i["tipo"])}" seccion="{_attr(i["seccion"])}" '
                          f'pagina="{_pag(i.get("pagina"))}"{marca}>\n' + "\n".join(cuerpo) + "\n</item>")
        partes.append("</fuente>")
    for pid in tanda["pasos"]:
        p = pasos.get(pid)
        if p is None:
            continue
        lineas = [f"proceso: {_sanear(p['proceso'])}", f"quien: {_sanear(p['quien'])}", f"donde: {_sanear(p['donde'])}"]
        if p.get("dato"):
            lineas.append(f"dato: {_sanear(p['dato'])}" + (f" ({_sanear(p['dato_accion'])})" if p.get("dato_accion") else ""))
        d = p.get("decision")
        if d:
            lineas.append("decision: " + _sanear(d["pregunta"]) + " -> " + "; ".join(
                f"{_sanear(s['etiqueta'])}" for s in d["salidas"]))
        con_proceso = f' proceso="{_attr(p["proceso_codigo"])}"' if paquete.get("calificado") and p.get("proceso_codigo") else ""
        partes.append(f'<paso id="{_attr(pid)}"{con_proceso}>\n' + "\n".join(lineas) + "\n</paso>")
    if tanda.get("procesos"):             # tanda de funciones transversales: que procesos usan esas funciones
        por_codigo = {p["codigo"]: p for p in paquete.get("procesos") or []}
        partes.append("<procesos>\n" + "\n".join(f'<proceso codigo="{_attr(c)}">{_sanear(por_codigo[c]["nombre"])}</proceso>'
                                                 for c in tanda["procesos"] if c in por_codigo) + "\n</procesos>")
    ficha = {k: v for k, v in (paquete.get("ficha") or {}).items() if k != "integridad"}      # la declaracion la usa solo el control
    if tanda["clase"] == "no_funcional" and ficha:
        lineas = []
        for k, v in ficha.items():
            if isinstance(v, dict):
                lineas += [f"{k}.{c}: {_sanear(x)}" for c, x in v.items()]
            else:
                lineas += [f"{k}: " + _sanear(json.dumps(fila, ensure_ascii=False, sort_keys=True)) for fila in v]
        partes.append("<ficha>\n" + "\n".join(lineas) + "\n</ficha>")
    hl = paquete["hlra"]
    lineas = [f'<funcion ref="{_attr(f["ref"])}" criticidad="{_attr(f["criticidad"] or "sin dato")}">{_sanear(f["funcion"])}</funcion>'
              for f in hl["funciones"]]
    if tanda["clase"] == "no_funcional":
        lineas += [f'<gap id="{_attr(g["id"])}" severidad="{_attr(g["severidad"])}">{_sanear(g["titulo"])}</gap>' for g in hl["gaps"]]
    if lineas:
        partes.append("<hlra>\n" + "\n".join(lineas) + "\n</hlra>")
    if paquete.get("vp") and paquete["vp"]["limitaciones"]:
        partes.append("<vp>\n" + "\n".join(f'<limitacion ref="VP:{n}">{_sanear(t)}</limitacion>'
                                           for n, t in enumerate(paquete["vp"]["limitaciones"], 1)) + "\n</vp>")
    for e in tanda.get("existentes") or []:
        partes.append(f'<existente id="{_attr(e["id"])}">{_sanear(e["texto"])}</existente>')
    partes.append("</tanda>")
    return "\n".join(partes)


def estimar(paquete: dict, tandas: list, modelo: str | None = None, saldo_usd: float | None = None) -> dict:
    """Estimado (para mostrar) y techo (conservador, dos intentos por tanda) de redactar todo; `maximo_usd` es el techo
    acotado por lo que le queda al proyecto (como lector_levantamientos.estimar_total)."""
    modelo = modelo or config.modelo_de(AGENTE)
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    estimado = techo = 0.0
    for t in tandas:
        c = lector_lecturas.costos(AGENTE, modelo, len(mensaje_usuario(t, paquete)))
        estimado += c["estimado_usd"]
        techo += c["techo_usd"]
    estimado, techo = round(estimado, 4), round(techo, 4)
    maximo = techo if saldo_usd is None else round(min(techo, saldo_usd), 4)
    return {"tandas": len(tandas), "estimado_usd": estimado, "techo_usd": techo, "maximo_usd": maximo}


# ── Verificacion ─────────────────────────────────────────────────────────

_MILES = re.compile(r"[1-9]\d{0,2}(?:[.,]\d{3})+")
_UNIDAD = re.compile(r"\s?(%|[^\W\d_]+)")
_SIN_UNIDAD = frozenset(("y", "o", "e", "u", "a", "al", "de", "del", "la", "el", "los", "las", "lo", "en", "con", "por", "para", "que", "se",
                         "un", "una", "uno", "sin", "tras", "si", "no", "ni", "es", "son", "su", "sus", "como", "hasta", "desde", "ya",
                         "mas", "menos", "x", "veces", "vez"))
# Unidades de la lista cerrada, normalizadas a una sola forma (el texto ya viene sin acentos y en minuscula).
_EQUIV_UNIDADES = {"min": ("min", "mins", "minuto", "minutos"), "h": ("h", "hs", "hr", "hrs", "hora", "horas"),
                   "s": ("s", "seg", "segs", "segundo", "segundos"), "ms": ("ms", "milisegundo", "milisegundos"),
                   "d": ("d", "dia", "dias"), "sem": ("semana", "semanas"), "mes": ("mes", "meses"), "ano": ("ano", "anos"),
                   "mb": ("mb", "megabyte", "megabytes"), "gb": ("gb", "gigabyte", "gigabytes"), "kb": ("kb", "kilobyte", "kilobytes"),
                   "tb": ("tb", "terabyte", "terabytes"), "%": ("%",)}
_CANON_UNIDAD = {forma: canon for canon, formas in _EQUIV_UNIDADES.items() for forma in formas}
_UNIDAD = re.compile(r"\s?(%|por\s+ciento\b|[^\W\d_]+)")
_UNIDAD_LISTA = re.compile(r"\s+(%|[^\W\d_]+)")
_SIN_UNIDAD = frozenset(("y", "o", "e", "u", "a", "al", "de", "del", "la", "el", "los", "las", "lo", "en", "con", "por", "para", "que", "se",
                         "un", "una", "uno", "sin", "tras", "si", "no", "ni", "es", "son", "su", "sus", "como", "hasta", "desde", "ya",
                         "mas", "menos", "x", "veces", "vez", "entre", "segun", "sobre", "bajo", "ante", "hacia", "mediante", "durante", "cada",
                         "pero", "cuando", "donde", "tanto", "cual"))
_UNO_A_NUEVE = {"uno": 1, "un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9}
_PALABRAS_NUM = {"cero": (0, "u"), "diez": (10, "e"), "once": (11, "e"), "doce": (12, "e"), "trece": (13, "e"), "catorce": (14, "e"),
                 "quince": (15, "e"), "dieciseis": (16, "e"), "diecisiete": (17, "e"), "dieciocho": (18, "e"), "diecinueve": (19, "e"),
                 "veinte": (20, "d"), "veintiun": (21, "e"), "veintiuno": (21, "e"), "veintiuna": (21, "e"), "veintidos": (22, "e"),
                 "veintitres": (23, "e"), "veinticuatro": (24, "e"), "veinticinco": (25, "e"), "veintiseis": (26, "e"),
                 "veintisiete": (27, "e"), "veintiocho": (28, "e"), "veintinueve": (29, "e"), "treinta": (30, "d"), "cuarenta": (40, "d"),
                 "cincuenta": (50, "d"), "sesenta": (60, "d"), "setenta": (70, "d"), "ochenta": (80, "d"), "noventa": (90, "d"),
                 "cien": (100, "c"), "ciento": (100, "c"), "mil": (1000, "m"), "millon": (1000000, "M"), "millones": (1000000, "M")}
_PALABRAS_NUM.update({k: (v, "u") for k, v in _UNO_A_NUEVE.items()})
for _c, _v in (("doscientos", 200), ("trescientos", 300), ("cuatrocientos", 400), ("quinientos", 500), ("seiscientos", 600),
               ("setecientos", 700), ("ochocientos", 800), ("novecientos", 900)):
    _PALABRAS_NUM[_c] = _PALABRAS_NUM[_c[:-2] + "as"] = (_v, "c")
_MULTIPLOS = {"doble": 2, "triple": 3, "docena": 12}
_DECENAS = ("treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa", "veinte")
_RE_TOKEN_NUM = re.compile(r"\b(?:" + "|".join(sorted([*_PALABRAS_NUM, *_MULTIPLOS, "medio", "media", "y"], key=len, reverse=True)) + r")\b")
_RE_UNA_VEZ = re.compile(r"\buna\s+vez\s+(?:por|al|cada)\s+([^\W\d_]+)")


def _sin_acentos(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


def _num(tok: str) -> str:
    """Un numero escrito con puntos y comas, en una sola forma: «1.000» y «1000» valen lo mismo; «99,9» y «99.9» tambien."""
    if _MILES.fullmatch(tok):
        return re.sub(r"[.,]", "", tok)
    if "," in tok and "." in tok:
        k = max(tok.rfind(","), tok.rfind("."))
        return re.sub(r"[.,]", "", tok[:k]) + "." + re.sub(r"[.,]", "", tok[k + 1:])
    return tok.replace(",", ".")


def _canon_unidad(palabra: str):
    u = _sin_acentos(palabra.casefold())
    if u in _SIN_UNIDAD:
        return None
    if u in _CANON_UNIDAD:
        return _CANON_UNIDAD[u]
    return u if len(u) <= 3 else u.rstrip("s")


def _unidad(t: str, fin: int):
    m = _UNIDAD.match(t, fin)
    if m is None:
        return None
    if m.group(1).startswith("por"):
        return "%"
    return _canon_unidad(m.group(1))


def _unidad_de_lista(t: str, fin: int):
    """La unidad que sigue, solo si es de la lista cerrada («media hora», «una hora»); None si no."""
    m = _UNIDAD_LISTA.match(t, fin)
    if m is None:
        return None
    u = _sin_acentos(m.group(1).casefold())
    return _CANON_UNIDAD.get(u)


def _valor_de_corrida(tokens: list) -> int:
    total = cur = 0
    for v, tipo in tokens:
        if tipo == "m":
            total += max(cur, 1) * 1000
            cur = 0
        elif tipo == "M":
            total += max(cur, 1) * 1000000
            cur = 0
        else:
            cur += v
    return total + cur


def _palabras_numericas(t: str) -> list:
    """[(valor, unidad|None)] de los numeros en letras de `t` (sin acentos, en minuscula). Corridas como «treinta y cinco» o
    «dos mil quinientos» valen un numero; «un/una/uno», «medio/media» solo cuentan delante de una unidad de la lista."""
    t = re.sub(r"\bpor\s+ciento\b", "%", t)                      # «por ciento» no es «ciento»
    out, toks = [], list(_RE_TOKEN_NUM.finditer(t))
    i = 0
    while i < len(toks):
        w = toks[i].group(0)
        if w in _MULTIPLOS:
            out.append((str(_MULTIPLOS[w]), None))
            i += 1
        elif w in ("medio", "media"):
            u = _unidad_de_lista(t, toks[i].end())
            if u:
                out.append(("0.5", u))
            i += 1
        elif w in _PALABRAS_NUM:
            corrida, j = [_PALABRAS_NUM[w]], i
            while j + 1 < len(toks) and not t[toks[j].end():toks[j + 1].start()].strip():
                sig = toks[j + 1].group(0)
                if sig == "y" and j + 2 < len(toks) and toks[j].group(0) in _DECENAS and toks[j + 2].group(0) in _UNO_A_NUEVE \
                        and not t[toks[j + 1].end():toks[j + 2].start()].strip():
                    corrida.append(_PALABRAS_NUM[toks[j + 2].group(0)])
                    j += 2
                elif sig in _PALABRAS_NUM:
                    corrida.append(_PALABRAS_NUM[sig])
                    j += 1
                else:
                    break
            fin = toks[j].end()
            suelto = len(corrida) == 1 and w in ("un", "una", "uno")
            u = _unidad(t, fin)
            if suelto:
                u = _unidad_de_lista(t, fin)
                if u:
                    out.append(("1", u))
            else:
                out.append((str(_valor_de_corrida(corrida)), u))
            i = j + 1
        else:
            i += 1                                              # una «y» suelta
    for m in _RE_UNA_VEZ.finditer(t):
        if m.group(1) in _CANON_UNIDAD:
            out.append(("1", None))
    return out


def figuras_de(texto) -> frozenset:
    """{(numero, unidad|None)}: las cifras escritas con digitos y los numeros en letras (cuarenta y ocho -> 48, doble -> 2,
    «media hora» -> 0.5 h), con la unidad que les sigue normalizada (min/minutos, h/hs/horas, % / por ciento)."""
    if not isinstance(texto, str):
        return frozenset()
    minutos = {m.start(1) for m in _RE_HORA_DE_RELOJ.finditer(texto)}
    figuras = set()
    for m in _RE_CIFRA.finditer(texto):
        u = _unidad(texto, m.end())
        if m.start() in minutos and u not in _CANON_UNIDAD.values():      # tras una hora («00:00 promedia») la palabra no es su unidad
            u = None
        figuras.add((_num(m.group(0)), u))
    figuras.update(_palabras_numericas(_sin_acentos(texto.casefold())))
    return frozenset(figuras)


def cifras_de(texto) -> frozenset:
    """Numeros escritos con cifras en un texto, en una sola forma (coma decimal como punto, sin separador de miles)."""
    return frozenset(_num(m.group(0)) for m in _RE_CIFRA.finditer(texto)) if isinstance(texto, str) else frozenset()


def _norm(t: str) -> str:
    base = unicodedata.normalize("NFKD", t.casefold())
    sin = "".join(c for c in base if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]", " ", sin).split())


def _texto_de_ficha(valor) -> str:
    return json.dumps(valor, ensure_ascii=False, sort_keys=True)


def _valor_ficha(ficha: dict, ref: str):
    """El valor del grupo de la ficha («ia») o de uno de sus campos («ia.detalle»); None si no existe."""
    grupo, _, campo = ref.partition(".")
    v = None if grupo == "integridad" else ficha.get(grupo)      # la declaracion de integridad la usa el control: no es una fuente
    if v is None:
        return None
    if not campo:
        return v
    return v.get(campo) if isinstance(v, dict) else None


def _texto_del_origen(o: dict, paquete: dict) -> str:
    """Solo el texto que respalda cifras: el detalle y las citas del item (no su nombre), los campos de texto del paso del mapa
    (no su id ni los ids de destino) y el valor de la ficha."""
    if o["tipo"] == "manual":
        i = _por_ref(paquete)[o["ref"]][1]
        return " ".join([str(i["detalle"] or "")] + [str(c["cita"] or "") for c in i["citas"]])
    if o["tipo"] == "mapa":
        p = next(p for p in paquete["mapa"]["pasos"] if p["id"] == o["ref"])
        d = p.get("decision") if isinstance(p.get("decision"), dict) else {}
        salidas = d.get("salidas") if isinstance(d.get("salidas"), list) else []
        partes = [p.get(k) for k in ("proceso", "quien", "donde", "dato")] + [d.get("pregunta")]
        partes += [s.get("etiqueta") for s in salidas if isinstance(s, dict)]
        return " ".join(x for x in partes if isinstance(x, str))
    v = _valor_ficha(paquete["ficha"], o["ref"])
    texto = _texto_de_ficha(v)
    if o["ref"] == "roles_usuarios" and isinstance(v, list):        # «cantidad» de un rol es la cantidad de usuarios: la cifra lleva su unidad
        texto += " " + "; ".join(f"{r['rol']}: {r['cantidad']} usuarios" for r in v if isinstance(r, dict) and isinstance(r.get("rol"), str)
                                 and isinstance(r.get("cantidad"), int) and not isinstance(r.get("cantidad"), bool))
    return texto


def _cifras_ok(texto: str, origenes: list, paquete: dict) -> bool:
    """Cada numero del texto (cifra o letras) esta en alguno de los origenes citados, con la misma unidad cuando el texto trae
    una. Un numero del origen sin unidad no habilita el mismo numero con cualquier unidad: solo con la que el origen le ponga en
    otra aparicion. Un numero del texto sin unidad vale con cualquier aparicion del origen."""
    del_origen = set()
    for o in origenes:
        del_origen |= figuras_de(_texto_del_origen(o, paquete))
    return all(any(n == n2 and (u is None or u == u2) for n2, u2 in del_origen) for n, u in figuras_de(texto))


def _motivo_ref(o: dict, tanda: dict, paquete: dict):
    """None si el origen existe y es de esta tanda; si no, ref_inexistente o ref_fuera_de_tanda."""
    ref = o["ref"]
    if o["tipo"] == "manual":
        if ref in ta.refs_de_tanda(tanda):
            return None
        return "ref_fuera_de_tanda" if ref in _por_ref(paquete) else "ref_inexistente"
    if o["tipo"] == "mapa":
        if ref in (tanda.get("pasos") or []):
            return None
        return "ref_fuera_de_tanda" if any(p["id"] == ref for p in paquete["mapa"]["pasos"]) else "ref_inexistente"
    if _valor_ficha(paquete.get("ficha") or {}, ref) is None:
        return "ref_inexistente"
    return None if tanda["clase"] == "no_funcional" else "ref_fuera_de_tanda"


def _menciones_norma(t: str) -> list:
    """Cada mencion de una norma que el filtro reconoce en el texto (el patron de normas y, si trae anexo con marco, ambos)."""
    ms = [m.group(0) for m in _RE_NORMA.finditer(t)]
    if _RE_ANEXO.search(t) and _RE_MARCO_ANEXO.search(t):
        ms += [m.group(0) for m in _RE_ANEXO.finditer(t)] + [m.group(0) for m in _RE_MARCO_ANEXO.finditer(t)]
    return ms


def norma_sin_fuente(t: str, fuente: str) -> bool:
    """True si el texto cita una norma que no aparece literal (sin mayusculas ni acentos, como palabra completa) en la fuente que cita.
    Una mencion que la propia fuente trae (el nombre de una funcion, un paso del mapa, un URS) no cuenta como norma citada."""
    f = _norm(fuente or "")
    return any(re.search(r"(?<!\w)" + re.escape(_norm(m)) + r"(?!\w)", f) is None for m in _menciones_norma(t) if _norm(m))


def fuente_norma(origenes: list, paquete: dict, valor_ficha=None, extra: str = "") -> str:
    """Los NOMBRES propios de los origenes citados: el nombre del item del manual, el del paso del mapa y el de la interfaz o del sistema
    de la ficha. El detalle, las citas y los demas campos no entran: una norma que el manual afirma no pasa a ser requisito si la cita
    el modelo. `extra` es texto que el llamador ya verifico (el FRS pasa el texto de los URS de origen). Un origen inexistente se ignora."""
    partes = [extra]
    for o in origenes if isinstance(origenes, list) else []:
        try:
            if o.get("tipo") == "manual":
                partes.append(str(_por_ref(paquete)[o["ref"]][1].get("nombre") or ""))
            elif o.get("tipo") == "mapa":
                partes.append(str(next(p for p in paquete["mapa"]["pasos"] if p["id"] == o["ref"]).get("proceso") or ""))
            else:
                v = (valor_ficha or (lambda pq, ref: _valor_ficha(pq.get("ficha") or {}, ref)))(paquete, o["ref"])
                partes.append(str(v.get("nombre") or "") if isinstance(v, dict) else "")
                partes.append(str((paquete.get("sistema") or {}).get("nombre") or ""))
        except (KeyError, StopIteration, TypeError, AttributeError):
            continue
    return " ".join(p for p in partes if p)


def _es_infinitivo(t: str) -> bool:
    m = _RE_INFINITIVO.match(_RE_NEGACION_INICIAL.sub("", t.casefold(), count=1))   # «No permitir…»: un bloqueo en negativo
    return m is not None and m.group(0) not in _NO_INFINITIVOS


def _motivo_texto(texto, origenes: list, paquete: dict):
    """Forma, largo, ausencia de identificadores y cifras con origen. Devuelve el motivo de descarte o None."""
    if not isinstance(texto, str) or ld._tiene_control(texto):
        return "forma"
    t = " ".join(texto.split())
    if not TEXTO_MIN <= len(t) <= TEXTO_MAX:
        return "largo"
    if _RE_ID.search(t):
        return "contiene_id"
    if norma_sin_fuente(t, fuente_norma(origenes, paquete)):
        return "norma_citada"
    if not _es_infinitivo(t):
        return "forma"
    if not _cifras_ok(t, origenes, paquete):
        return "cifra_sin_origen"
    return None


def _motivo_punto(texto, origenes: list, paquete: dict):
    """Un punto abierto describe, con las palabras neutras de siempre, algo en lo que dos fuentes difieren: forma, largo, neutralidad,
    sin ids, sin juicio, sin normas ni cifras que las fuentes citadas no traigan y al menos dos fuentes distintas."""
    if not isinstance(texto, str) or ld._tiene_control(texto):
        return "forma"
    t = " ".join(texto.split())
    if not max(TEXTO_MIN, af.PUNTO_MIN) <= len(t) <= TEXTO_MAX:
        return "largo"
    if len(af.claves_de_origen(origenes)) < 2:
        return "punto_sin_dos_fuentes"
    if not af.es_punto_neutro(t):
        return "punto_no_neutro"
    if _RE_ID.search(t):
        return "contiene_id"
    if af.tiene_juicio(t):
        return "juicio_de_aptitud"
    if norma_sin_fuente(t, fuente_norma(origenes, paquete)):
        return "norma_citada"
    if not _cifras_ok(t, origenes, paquete):
        return "cifra_sin_origen"
    return None


def _forma_punto(p) -> bool:
    o = p.get("origenes") if isinstance(p, dict) else None
    return (isinstance(p, dict) and set(p) == _CLAVES_PUNTO and isinstance(p["texto"], str)
            and isinstance(o, list) and ORIGENES_MIN <= len(o) <= ORIGENES_MAX
            and all(isinstance(x, dict) and set(x) == _CLAVES_ORIGEN and x["tipo"] in TIPOS_ORIGEN and isinstance(x["ref"], str)
                    and x["ref"] for x in o))


def _forma_req(r) -> bool:
    if not isinstance(r, dict) or set(r) not in (_CLAVES_REQ_BASE, _CLAVES_REQ) or not isinstance(r.get("carencia", False), bool):
        return False
    o = r["origenes"]
    return (all(isinstance(r[k], str) for k in ("clase", "grupo", "texto", "tipo_propuesto", "criticidad_propuesta", "tema",
                                                "hlra_ref", "nota_ref"))
            and isinstance(o, list) and ORIGENES_MIN <= len(o) <= ORIGENES_MAX
            and all(isinstance(x, dict) and set(x) == _CLAVES_ORIGEN and x["tipo"] in TIPOS_ORIGEN and isinstance(x["ref"], str)
                    and x["ref"] for x in o)
            and r["tipo_propuesto"] in ("M", "D") and r["criticidad_propuesta"] in CRITICIDADES)


def _nota_valida(nota: str, paquete: dict) -> bool:
    if nota == "":
        return True
    if _RE_GAP.fullmatch(nota):
        return any(g["id"] == nota for g in paquete["hlra"]["gaps"])
    m = _RE_VP.fullmatch(nota)
    return bool(m) and bool(paquete.get("vp")) and 1 <= int(m.group(1)) <= len(paquete["vp"]["limitaciones"])


def _palabras_de_contenido(normalizado: str) -> frozenset:
    return frozenset(w for w in normalizado.split() if w not in PALABRAS_VACIAS)


def _parecido(a: str, b: str) -> bool:
    """Mismo contenido: igualdad tras normalizar, o casi igual (>= SIMILITUD_DUPLICADO) y con las mismas palabras de contenido.
    Dos textos con distinto conjunto de cifras o de palabras de contenido nunca lo son («tras 3 intentos» y «tras 5 intentos»;
    «crear usuarios» y «eliminar usuarios»)."""
    if cifras_de(a) != cifras_de(b):
        return False
    na, nb = _norm(a), _norm(b)
    if na == nb:
        return True
    if _palabras_de_contenido(na) != _palabras_de_contenido(nb):    # una palabra distinta («crear» y «eliminar») es otro requisito
        return False
    sm = difflib.SequenceMatcher(None, na, nb)
    return (sm.real_quick_ratio() >= SIMILITUD_DUPLICADO and sm.quick_ratio() >= SIMILITUD_DUPLICADO
            and sm.ratio() >= SIMILITUD_DUPLICADO)


def descartar_repetidos(requisitos: list, previos, existentes, previas=()) -> tuple:
    """Pasada global al unir tandas: descarta los requisitos casi iguales a uno ya aceptado en otra tanda (`previos`, textos), a
    otro de esta lista o a cualquier requisito del URS existente (`existentes`, textos). Devuelve (aceptados, {motivo: n})."""
    descartados, aceptados, vistos = {}, [], [t for t in previos if isinstance(t, str)]
    ya = [t for t in existentes if isinstance(t, str)]
    for r in requisitos:
        if any(_parecido(r["texto"], x) for x in vistos):
            motivo = "duplicado"
        elif any(_parecido(r["texto"], x) for x in ya):
            motivo = "existente"
        else:
            vistos.append(r["texto"])
            aceptados.append(r)
            continue
        descartados[motivo] = descartados.get(motivo, 0) + 1
    return aceptados, descartados


_PAR_ALOJAMIENTO = ("instalacion.alojamiento", "instalacion.alojamiento_detalle")


def _completar_alojamiento(origenes: list, paquete: dict) -> list:
    """Quien cita el tipo de alojamiento o su detalle de la ficha cita los dos (si la ficha trae ambos y hay lugar): la fuente mostrada
    tiene que decir todo lo que el requisito afirma, no solo el detalle."""
    citados = {o["ref"] for o in origenes if o["tipo"] == "ficha"}
    if not citados & set(_PAR_ALOJAMIENTO) or "instalacion" in citados:
        return origenes
    for ref in _PAR_ALOJAMIENTO:
        if ref not in citados and len(origenes) < ORIGENES_MAX and _valor_ficha(paquete.get("ficha") or {}, ref) is not None:
            origenes.append({"tipo": "ficha", "ref": ref})
    return origenes


def verificar(texto, tanda: dict, paquete: dict) -> dict:
    """{"forma_ok", "requisitos": [Req], "descartados": {motivo: n}}. Un requisito descartado cuenta un solo motivo (el
    primero que falla). Req = lo del esquema, con el texto en una linea, y «tanda»: id de la tanda."""
    vacio = {"forma_ok": False, "requisitos": [], "descartados": {}}
    try:
        crudo = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return vacio
    if (not isinstance(crudo, dict) or set(crudo) not in (_CLAVES_SALIDA, _CLAVES_SALIDA - {"puntos_abiertos"})
            or not isinstance(crudo["requisitos"], list) or not isinstance(crudo.get("puntos_abiertos", []), list)):
        return vacio
    descartados: dict = {}
    aceptados, normas = [], []
    hlra_refs = {f["ref"] for f in paquete["hlra"]["funciones"]}
    clase_tanda = "no_funcional" if tanda["clase"] == "no_funcional" else "funcional"
    existentes = [e["texto"] for e in tanda.get("existentes") or [] if isinstance(e.get("texto"), str)]

    def descartar(motivo):
        descartados[motivo] = descartados.get(motivo, 0) + 1

    for r in crudo["requisitos"]:
        if not _forma_req(r):
            descartar("forma")
            continue
        if r["clase"] not in CLASES or r["clase"] != clase_tanda:
            descartar("clase")
            continue
        if _norm(r["grupo"]) != _norm(tanda["grupo"]):
            descartar("grupo")
            continue
        if r["tema"] not in TEMAS or (r["clase"] == "no_funcional") == (r["tema"] == "ninguno"):
            descartar("tema")
            continue
        motivo = next((m for m in (_motivo_ref(o, tanda, paquete) for o in r["origenes"]) if m), None)
        if motivo is None:
            motivo = _motivo_texto(r["texto"], r["origenes"], paquete)
        if motivo is None and r["hlra_ref"] != "" and r["hlra_ref"] not in hlra_refs:
            motivo = "hlra_ref"
        if motivo is None and not _nota_valida(r["nota_ref"], paquete):
            motivo = "nota_ref"
        if motivo is not None:
            descartar(motivo)
            continue
        limpio = " ".join(r["texto"].split())
        if any(_parecido(limpio, x) for x in normas):
            descartar("duplicado")
            continue
        if any(_parecido(limpio, x) for x in existentes):
            descartar("existente")
            continue
        normas.append(limpio)
        aceptados.append({**r, "texto": limpio, "origenes": _completar_alojamiento([dict(o) for o in r["origenes"]], paquete), "tanda": tanda["id"], "carencia": bool(r.get("carencia"))})
    # Puntos abiertos: lo que las fuentes dicen distinto. Con la misma verificacion de fuentes que un requisito, sin tipo ni criticidad.
    for k, p in enumerate(crudo.get("puntos_abiertos", [])):
        if not _forma_punto(p):
            descartar("forma")
            continue
        motivo = next((m for m in (_motivo_ref(o, tanda, paquete) for o in p["origenes"]) if m), None) or _motivo_punto(p["texto"], p["origenes"], paquete)
        if motivo is None and k >= af.PUNTO_MAX:
            motivo = "demasiados_puntos"
        limpio = " ".join(p["texto"].split()) if motivo is None else ""
        if motivo is None and any(_parecido(limpio, x) for x in normas):
            motivo = "duplicado"
        if motivo is not None:
            descartar(motivo)
            continue
        normas.append(limpio)
        aceptados.append({"clase": af.CLASE_PUNTO, "grupo": tanda["grupo"], "texto": limpio, "origenes": [dict(o) for o in p["origenes"]],
                          "tanda": tanda["id"]})
    return {"forma_ok": True, "requisitos": aceptados, "descartados": descartados}


def verificar_texto_editado(texto, req: dict, tanda: dict, paquete: dict):
    """Misma forma, largo, cifras y ausencia de ids que verificar(): el motivo de descarte o None si el texto vale."""
    if req.get("clase") == af.CLASE_PUNTO:
        return _motivo_punto(texto, req["origenes"], paquete)
    return _motivo_texto(texto, req["origenes"], paquete)


# ── Orquestacion ─────────────────────────────────────────────────────────

def _cero_uso():
    return {"tokens_entrada": 0, "tokens_salida": 0, "tokens_cache_escritura": 0, "tokens_cache_lectura": 0}


def redactar_tanda(tanda: dict, paquete: dict, proveedor, *, modelo: str, tope_usd: float, reloj=time.monotonic) -> dict:
    """Una tanda: pide, verifica (un reintento ante forma invalida o corte de conexion) y devuelve
    {"resultado": redactado|error_contrato|error_proveedor|tope, "requisitos", "descartados", "uso", "error": {"codigo"}|None}."""
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    base = mensaje_usuario(tanda, paquete)
    sistema, esquema = texto_sistema(), esquema_salida()
    if paquete.get("calificado"):         # varios procesos: se suma el apartado de ids calificados (con uno solo, las instrucciones de siempre)
        sistema = sistema + "\n\n" + texto_sistema_calificado()
    uso = {"modelo": modelo, "proveedor": getattr(proveedor, "nombre", "desconocido"),
           "version_prompt": versiones.huella_texto(sistema), "version_guia": None, **_cero_uso(), "modelo_respondio": None,
           "versiones": versiones_vigentes(), "costo_usd": 0.0, "latencia_ms": 0, "intentos": 0}
    inicio = reloj()

    def cerrar(resultado, requisitos=(), descartados=None, error=None):
        uso["costo_usd"] = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"], uso["tokens_cache_escritura"],
                                            uso["tokens_cache_lectura"])
        uso["latencia_ms"] = int((reloj() - inicio) * 1000)
        return {"resultado": resultado, "requisitos": list(requisitos), "descartados": descartados or {}, "uso": uso,
                "error": {"codigo": error} if error else None}

    if lector_lecturas.techo_usd(AGENTE, modelo, len(base)) > tope_usd + _EPS:
        return cerrar("tope", error="tope")
    usuario, contrato_reintentado, conexion_reintentada = base, False, False

    def hay_lugar(siguiente: str) -> bool:
        """Otra llamada solo si el techo la contempla (nunca mas de INTENTOS_MAX) y lo gastado mas lo que puede costar entra en el tope."""
        if uso["intentos"] >= lector_lecturas.INTENTOS_MAX:
            return False
        gastado = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"], uso["tokens_cache_escritura"],
                                   uso["tokens_cache_lectura"])
        una = lector_lecturas.techo_usd(AGENTE, modelo, len(siguiente)) / lector_lecturas.INTENTOS_MAX
        return gastado + una <= tope_usd + _EPS

    while True:
        uso["intentos"] += 1
        try:
            resp = proveedor.pedir(sistema=sistema, usuario=usuario, esquema=esquema, modelo=modelo,
                                   max_tokens=config.MAX_TOKENS_SALIDA[AGENTE], esfuerzo=config.ESFUERZO_POR_AGENTE[AGENTE],
                                   espera_s=config.ESPERA_S_POR_AGENTE[AGENTE], reintentos=0)
        except Exception as e:
            for campo in _cero_uso():
                uso[campo] += int(getattr(e, campo, 0) or 0)
            c = getattr(e, "codigo", "otro")
            c = c if isinstance(c, str) else "otro"
            if c == "conexion" and not conexion_reintentada and hay_lugar(usuario):
                conexion_reintentada = True
                continue
            return cerrar("error_proveedor", error=c)
        for campo in _cero_uso():
            uso[campo] += getattr(resp, campo)
        uso["modelo_respondio"] = resp.modelo_respondio or uso["modelo_respondio"]
        v = verificar(resp.texto, tanda, paquete)
        if v["forma_ok"]:
            return cerrar("redactado", v["requisitos"], v["descartados"])
        reintento = base + "\n\n" + _REINTENTO
        if contrato_reintentado or not hay_lugar(reintento):
            return cerrar("error_contrato", error="contrato")
        contrato_reintentado = True
        usuario = reintento
