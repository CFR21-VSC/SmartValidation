"""Propuesta de descripción del sistema a partir de páginas de un manual (lector, etapa 2).

El texto del manual es un dato no confiable: va solo en el mensaje de usuario, con los delimitadores neutralizados;
las instrucciones son fijas. La salida es cerrada y cada afirmación se verifica contra el texto de SU página, tal como
se le envió al modelo. Ninguna etiqueta, motivo ni error copia texto del manual ni del modelo.
"""
import json
import os
import re
import time
import unicodedata

from . import config, versiones
from .lector_documentos import RE_CODIGO
from .lector_entrada import normalizar_linea

AGENTE = "lector_descripcion"
VERSION_INSTRUCCIONES, VERSION_VERIFICACION = "L-DESC-INS-0.1", "L-DESC-VER-0.1"
APARTADOS = ("que_hace", "como_se_usa", "si_falla")
ROTULOS = {"que_hace": "Qué hace", "como_se_usa": "Cómo se usa", "si_falla": "Si falla"}
MAX_AFIRMACIONES, TEXTO_MIN, TEXTO_MAX, MAX_ALERTAS = 15, 20, 300, 5
MOTIVOS_DESCARTE = ("forma", "apartado", "texto", "pagina_fuera", "cita_corta", "cita_no_encontrada", "repetida", "de_mas")

_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "lector_descripcion.sistema.txt")
_DELIMITADOR = re.compile(r"<\s*/?\s*(manual|pagina)\b", re.IGNORECASE)
_CLAVES_AFIRMACION = frozenset(("apartado", "texto", "pagina", "cita"))
_CLAVES_ALERTA = frozenset(("pagina", "cita"))
_CLAVES_SALIDA = frozenset(("afirmaciones", "alertas"))
_PALABRA = re.compile(r"\w{2,}")
_REINTENTO = ("Tu respuesta anterior no cumplió el formato o ninguna cita estaba en su página. "
              "Volvé a contestar copiando cada cita tal cual de la página que indicás.")
MSG_CONTRATO = "El modelo no devolvió una propuesta con el formato pedido."
MSG_PROVEEDOR = "Falló la consulta al proveedor de IA."


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def huella_instrucciones() -> str:
    return versiones.huella_texto(texto_sistema())


def huella_verificacion() -> str:
    """Cubre el esquema y este archivo: cambiar cualquier regla de la verificación cambia la huella."""
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        parametros = json.dumps([config.CITA_MIN, config.CITA_MIN_PALABRAS, config.CITA_MAX])
        return versiones.huella_texto(json.dumps(esquema_salida(), sort_keys=True) + parametros + f.read())


def versiones_vigentes(version_reduccion: dict) -> dict:
    return {"instrucciones": versiones.pieza(VERSION_INSTRUCCIONES, huella_instrucciones()),
            "verificacion": versiones.pieza(VERSION_VERIFICACION, huella_verificacion()),
            "reduccion": version_reduccion}


def _entero(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _paginas_validas(paginas) -> list:
    if not isinstance(paginas, list) or not paginas:
        raise ValueError("paginas")
    vistos = set()
    for p in paginas:
        if not isinstance(p, dict) or not _entero(p.get("n")) or p["n"] < 1 or not isinstance(p.get("texto"), str) or p["n"] in vistos:
            raise ValueError("paginas")
        vistos.add(p["n"])
    return paginas


def _sanear(texto: str) -> str:
    """Lo que ve el modelo: líneas normalizadas (sin caracteres de formato ni de control, NFKC) y los delimitadores del
    mensaje neutralizados (el «<» pasa a «‹»), de modo que el manual no puede cerrar su página ni abrir otra."""
    lineas = [normalizar_linea(linea) for linea in texto.splitlines()]
    plano = "\n".join(linea for linea in lineas if linea)
    return _DELIMITADOR.sub(lambda m: "\u2039" + m.group(0)[1:], plano)


def mensaje_usuario(codigo: str, paginas: list[dict]) -> str:
    if not isinstance(codigo, str) or RE_CODIGO.fullmatch(codigo) is None:
        raise ValueError("codigo")
    partes = [f'<manual codigo="{codigo}">']
    for p in _paginas_validas(paginas):
        partes.append(f'<pagina n="{p["n"]}">\n{_sanear(p["texto"])}\n</pagina>')
    partes.append("</manual>")
    return "\n".join(partes)


def esquema_salida() -> dict:
    return {
        "type": "object",
        "properties": {
            "afirmaciones": {"type": "array", "items": {
                "type": "object",
                "properties": {"apartado": {"type": "string", "enum": list(APARTADOS)}, "texto": {"type": "string"},
                               "pagina": {"type": "integer"}, "cita": {"type": "string"}},
                "required": ["apartado", "texto", "pagina", "cita"], "additionalProperties": False}},
            "alertas": {"type": "array", "items": {
                "type": "object",
                "properties": {"pagina": {"type": "integer"}, "cita": {"type": "string"}},
                "required": ["pagina", "cita"], "additionalProperties": False}},
        },
        "required": ["afirmaciones", "alertas"], "additionalProperties": False,
    }


def _norm(t: str) -> str:
    return " ".join(normalizar_linea(t).casefold().split())


def _cita(cita, pagina, textos) -> str | None:
    """None si la cita sostiene; si no, el motivo de descarte. Cita con caracteres de categoría C o larga = forma."""
    if not isinstance(cita, str):
        return "cita_corta"
    if _tiene_control(cita) or len(cita.strip()) > config.CITA_MAX:
        return "forma"
    n = _norm(cita)
    if len(n) < config.CITA_MIN or len(_PALABRA.findall(n)) < config.CITA_MIN_PALABRAS:
        return "cita_corta"
    return None if _en_limites_de_palabra(n, textos[pagina]) else "cita_no_encontrada"


def _en_limites_de_palabra(n: str, texto: str) -> bool:
    """La cita está en el texto y empieza y termina en límite de palabra (no a mitad de una)."""
    i = texto.find(n)
    while i != -1:
        fin = i + len(n)
        if ((not (n[0].isalnum() or n[0] == "_") or i == 0 or not _es_palabra(texto[i - 1]))
                and (not _es_palabra(n[-1]) or fin == len(texto) or not _es_palabra(texto[fin]))):
            return True
        i = texto.find(n, i + 1)
    return False


def _es_palabra(c: str) -> bool:
    return c.isalnum() or c == "_"


def _tiene_control(t: str) -> bool:
    return any(unicodedata.category(c)[0] == "C" for c in t)


def _texto_limpio(t) -> str | None:
    if not isinstance(t, str) or _tiene_control(t):
        return None
    t = " ".join(t.split())
    return t if TEXTO_MIN <= len(t) <= TEXTO_MAX else None


def verificar(texto, paginas: list[dict]) -> dict:
    """Valida la forma y comprueba cada cita contra el texto de su página (el mismo que se le envió al modelo)."""
    vacio = {"forma_ok": False, "afirmaciones": [], "alertas": [], "descartadas": {}, "campos_fallidos": ["json"]}
    try:
        crudo = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return vacio
    if (not isinstance(crudo, dict) or set(crudo) != _CLAVES_SALIDA or not isinstance(crudo.get("afirmaciones"), list)
            or not isinstance(crudo.get("alertas"), list)):
        return vacio
    textos = {p["n"]: _norm(_sanear(p["texto"])) for p in _paginas_validas(paginas)}
    descartadas: dict = {}

    def descartar(motivo):
        descartadas[motivo] = descartadas.get(motivo, 0) + 1

    validas, vistas = [], set()
    for a in crudo["afirmaciones"]:
        if not isinstance(a, dict) or set(a) != _CLAVES_AFIRMACION:
            descartar("forma")
            continue
        if not isinstance(a["apartado"], str) or a["apartado"] not in APARTADOS:
            descartar("apartado")
            continue
        limpio = _texto_limpio(a["texto"])
        if limpio is None:
            descartar("texto")
            continue
        if not _entero(a["pagina"]) or a["pagina"] not in textos:
            descartar("pagina_fuera")
            continue
        motivo = _cita(a["cita"], a["pagina"], textos)
        if motivo:
            descartar(motivo)
            continue
        clave = (a["pagina"], _norm(a["cita"]))
        if clave in vistas:
            descartar("repetida")
            continue
        vistas.add(clave)
        if len(validas) >= MAX_AFIRMACIONES:
            descartar("de_mas")
            continue
        validas.append({"id": f"A-{len(validas) + 1:02d}", "apartado": a["apartado"], "texto": limpio,
                        "pagina": a["pagina"], "cita": normalizar_linea(a["cita"])})

    alertas, vistas = [], set()
    for a in crudo["alertas"]:
        if len(alertas) >= MAX_ALERTAS:
            break
        if (not isinstance(a, dict) or set(a) != _CLAVES_ALERTA or not _entero(a["pagina"]) or a["pagina"] not in textos
                or _cita(a["cita"], a["pagina"], textos)):
            continue   # una alerta que no se verifica se descarta sin mostrarse ni contarse
        clave = (a["pagina"], _norm(a["cita"]))
        if clave not in vistas:
            vistas.add(clave)
            alertas.append({"pagina": a["pagina"], "cita": normalizar_linea(a["cita"])})
    return {"forma_ok": True, "afirmaciones": validas, "alertas": alertas, "descartadas": descartadas,
            "campos_fallidos": []}


def _resultado(resultado, v, uso, error=None):
    dichos = {a["apartado"] for a in v["afirmaciones"]}
    return {"resultado": resultado, "afirmaciones": v["afirmaciones"], "alertas": v["alertas"],
            "descartadas": v["descartadas"], "no_dice": [] if error else [x for x in APARTADOS if x not in dichos],
            "error": error, "uso": uso}


def proponer(codigo: str, paginas: list[dict], proveedor, *, version_reduccion: dict, modelo: str | None = None,
             reloj=time.monotonic) -> dict:
    base = mensaje_usuario(codigo, paginas)   # valida código y páginas antes de gastar nada
    modelo = modelo or config.modelo_de(AGENTE)
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    sistema, esquema = texto_sistema(), esquema_salida()
    version_prompt = versiones.huella_texto(sistema)
    uso = {"modelo": modelo, "proveedor": getattr(proveedor, "nombre", "desconocido"), "version_prompt": version_prompt,
           "version_guia": None, "tokens_entrada": 0, "tokens_salida": 0, "tokens_cache_escritura": 0,
           "tokens_cache_lectura": 0, "modelo_respondio": None, "versiones": versiones_vigentes(version_reduccion),
           "costo_usd": 0.0, "latencia_ms": 0, "intentos": 0, "campos_fallidos_intento_1": []}
    inicio = time.perf_counter()
    inicio_reloj = reloj()

    def cerrar():
        uso["costo_usd"] = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"],
                                         uso["tokens_cache_escritura"], uso["tokens_cache_lectura"])
        uso["latencia_ms"] = int((time.perf_counter() - inicio) * 1000)
        return uso

    usuario, v = base, None
    for intento in (1, 2):
        if intento == 2 and reloj() - inicio_reloj > config.LECTOR_PLAZO_REINTENTO_S:
            break   # no se arranca otro intento si el primero ya consumió el plazo: la reserva vence a los 900 s
        uso["intentos"] = intento
        try:
            resp = proveedor.pedir(sistema=sistema, usuario=usuario, esquema=esquema, modelo=modelo,
                                   max_tokens=config.MAX_TOKENS_SALIDA[AGENTE], esfuerzo=config.ESFUERZO_POR_AGENTE[AGENTE],
                                   espera_s=config.ESPERA_S_POR_AGENTE[AGENTE], reintentos=0)
        except Exception as e:
            for campo in ("tokens_entrada", "tokens_salida", "tokens_cache_escritura", "tokens_cache_lectura"):
                uso[campo] += int(getattr(e, campo, 0) or 0)   # lo gastado en una respuesta cortada cuenta
            codigo_error = getattr(e, "codigo", "otro")
            mensaje = getattr(e, "mensaje", None) if isinstance(getattr(e, "codigo", None), str) else None
            vacio = {"afirmaciones": [], "alertas": [], "descartadas": {}}
            return _resultado("error_proveedor", vacio, cerrar(), error={
                "codigo": codigo_error if isinstance(codigo_error, str) else "otro",
                "mensaje": mensaje if isinstance(mensaje, str) else MSG_PROVEEDOR})
        uso["tokens_entrada"] += resp.tokens_entrada
        uso["tokens_salida"] += resp.tokens_salida
        uso["tokens_cache_escritura"] += resp.tokens_cache_escritura
        uso["tokens_cache_lectura"] += resp.tokens_cache_lectura
        uso["modelo_respondio"] = resp.modelo_respondio or uso["modelo_respondio"]
        v = verificar(resp.texto, paginas)
        if intento == 1:
            uso["campos_fallidos_intento_1"] = (list(v["campos_fallidos"]) if not v["forma_ok"]
                                                else [] if v["afirmaciones"] else ["afirmaciones"])
        if v["forma_ok"] and v["afirmaciones"]:
            break
        usuario = base + "\n\n" + _REINTENTO
    if not v["forma_ok"]:
        return _resultado("error_contrato", v, cerrar(), error={"codigo": "contrato", "mensaje": MSG_CONTRATO})
    return _resultado("propuesta" if v["afirmaciones"] else "sin_afirmaciones", v, cerrar())


def componer(afirmaciones: list[dict], codigo: str) -> str:
    """Un párrafo por apartado (en el orden fijo) con cada afirmación seguida de su código y página."""
    parrafos = []
    for apartado in APARTADOS:
        frases = []
        for a in afirmaciones:
            if a["apartado"] == apartado:
                t = a["texto"][:-1] if a["texto"].endswith(".") else a["texto"]
                frases.append(f"{t} ({codigo}, p. {a['pagina']}).")
        if frases:
            parrafos.append(f"{ROTULOS[apartado]}: " + " ".join(frases))
    return "\n\n".join(parrafos)
