"""Verificador interno de items: segunda lectura de cada item contra SUS fuentes (diseno aprobado, Parte 2).

Recibe items ya escritos por un modelo (cada uno con el texto exacto de las fuentes que cita) y devuelve, por item, un veredicto de
esquema cerrado: sostenido | parcial | no_sostenido | sin_verificar. Su unico poder es SENALAR: nunca reescribe ni corrige.
Todo lo que devuelve el modelo lo valida el codigo (ids exactos, fragmentos que son subcadena literal del texto visto, reglas
entre veredicto, motivo y fragmentos); un item invalido queda `sin_verificar` (falla cerrada), jamas `sostenido`.

Este modulo es el nucleo: no esta conectado a ninguna ruta, almacen, reserva ni flujo (eso es de las etapas siguientes).
Ningun resultado, error ni uso copia texto de un item, de un fragmento ni de una fuente: solo codigos, conteos y desplazamientos.
"""
import json
import os
import re
import time

from . import config, lector_lecturas, versiones
from .lector_entrada import normalizar_linea

AGENTE = "verificador"
VERSION_INSTRUCCIONES, VERSION_VERIFICACION = "VERIF-INS-0.2", "VERIF-VER-0.3"
_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "verificador.sistema.txt")

LOTE_MAX = 15                     # items por llamada
FUENTES_MAX = 20                  # fuentes citadas por item (los items de alcance del HLRA citan hasta 13)
TEXTO_MAX, FUENTE_MAX = 2000, 8000   # caracteres; mas que eso se rechaza (no se recorta: recortar escondería respaldo)
FRAGMENTO_MIN, FRAGMENTO_MAX, FRAGMENTOS_MAX = 2, 120, 3
VEREDICTOS_MODELO = ("sostenido", "parcial", "no_sostenido", "no_juzgable")
VEREDICTOS = ("sostenido", "parcial", "no_sostenido", "sin_verificar")
MOTIVOS = ("ninguno", "termino_de_otra_fuente", "juicio_o_generalizacion", "ausencia_o_exclusividad", "valor_distinto",
           "contradice_la_fuente")
# Por que un item quedo sin_verificar (codigo cerrado, nunca texto).
CAUSAS = ("no_juzgable", "respuesta_invalida", "error_proveedor", "tope")

_RE_ID = re.compile(r"i[0-9]{2,3}", re.ASCII)
_DELIMITADOR = re.compile(r"<\s*/?\s*(lote|item|texto|fuente)\b", re.IGNORECASE)
_REINTENTO = "Tu respuesta anterior no cumplió el formato pedido. Volvé a contestar solo con el objeto JSON, con exactamente los ids del lote."
_CAMPOS_USO = ("tokens_entrada", "tokens_salida", "tokens_cache_escritura", "tokens_cache_lectura")
_EPS = 1e-9
_CLAVES_SALIDA = frozenset(("resultados",))
_CLAVES_RESULTADO = frozenset(("id", "veredicto", "motivo", "fragmentos"))


# ── Instrucciones, esquema y versiones ───────────────────────────────────────────────────────────────────────

def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def esquema_salida() -> dict:
    """Objeto cerrado. El resultado va una sola vez en `$defs` y se referencia (lección del proveedor real: objetos repetidos en
    linea dan «gramatica demasiado grande»). Sin minLength/maxLength/maxItems: los largos los controla validar_respuesta."""
    resultado = {"type": "object",
                 "properties": {"id": {"type": "string"},
                                "veredicto": {"type": "string", "enum": list(VEREDICTOS_MODELO)},
                                "motivo": {"type": "string", "enum": list(MOTIVOS)},
                                "fragmentos": {"type": "array", "items": {"type": "string"}}},
                 "required": ["id", "veredicto", "motivo", "fragmentos"], "additionalProperties": False}
    return {"type": "object", "properties": {"resultados": {"type": "array", "items": {"$ref": "#/$defs/resultado"}}},
            "required": ["resultados"], "additionalProperties": False, "$defs": {"resultado": resultado}}


def huella_verificacion() -> str:
    """Cubre el esquema, los parametros de la llamada y las reglas (este archivo entero)."""
    partes = [json.dumps(esquema_salida(), sort_keys=True),
              json.dumps([config.MODELO_POR_AGENTE[AGENTE], config.ESFUERZO_POR_AGENTE[AGENTE], config.MAX_TOKENS_SALIDA[AGENTE],
                          config.ESPERA_S_POR_AGENTE[AGENTE], LOTE_MAX, FUENTES_MAX, TEXTO_MAX, FUENTE_MAX, FRAGMENTO_MIN,
                          FRAGMENTO_MAX, FRAGMENTOS_MAX])]
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        partes.append(f.read())
    return versiones.huella_texto("\n".join(partes))


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.pieza(VERSION_INSTRUCCIONES, versiones.huella_texto(texto_sistema())),
            "verificacion": versiones.pieza(VERSION_VERIFICACION, huella_verificacion())}


# ── Mensaje ──────────────────────────────────────────────────────────────────────────────────────────────────

def _san(t) -> str:
    """Una linea sin caracteres de formato ni de control y con los delimitadores del mensaje neutralizados (un caracter por otro:
    el largo no cambia, asi los desplazamientos de los fragmentos valen para el texto tal como lo vio el modelo)."""
    plano = normalizar_linea("" if t is None else str(t))
    return _DELIMITADOR.sub(lambda m: "\u2039" + m.group(0)[1:], plano)


def armar_lote(items: list) -> dict:
    """items: [{"id": "i01", "texto": str, "fuentes": [str, ...]}] (de 1 a LOTE_MAX; ids unicos; al menos una fuente por item).
    Devuelve {"items": [{"id", "texto_visto", "fuentes"}], "mensaje": str}. `texto_visto` es el texto saneado: los desplazamientos
    de los fragmentos se miden sobre el. Lo que no cumple los limites levanta ValueError (con un mensaje sin texto de los items)."""
    if not isinstance(items, list) or not 1 <= len(items) <= LOTE_MAX:
        raise ValueError("lote_tamano")
    vistos, armados, partes = set(), [], ["<lote>"]
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str) or not _RE_ID.fullmatch(it["id"]) or it["id"] in vistos:
            raise ValueError("lote_id")
        vistos.add(it["id"])
        fuentes = it.get("fuentes")
        if not isinstance(fuentes, list) or not 1 <= len(fuentes) <= FUENTES_MAX or not all(isinstance(f, str) for f in fuentes):
            raise ValueError("lote_fuentes")
        texto = _san(it.get("texto") if isinstance(it.get("texto"), str) else "")
        fuentes_vistas = [_san(f) for f in fuentes]
        if not texto or len(texto) > TEXTO_MAX or any(not f or len(f) > FUENTE_MAX for f in fuentes_vistas):
            raise ValueError("lote_largo")
        armados.append({"id": it["id"], "texto_visto": texto, "fuentes": fuentes_vistas})
        partes.append(f'<item id="{it["id"]}">\n<texto>{texto}</texto>')
        partes += [f"<fuente>{f}</fuente>" for f in fuentes_vistas]
        partes.append("</item>")
    partes.append("</lote>")
    return {"items": armados, "mensaje": "\n".join(partes)}


# ── Validacion de la respuesta ───────────────────────────────────────────────────────────────────────────────

def _sin_verificar(id_: str, causa: str, motivo: str = "ninguno") -> dict:
    return {"id": id_, "veredicto": "sin_verificar", "motivo": motivo, "fragmentos": [], "causa": causa}


def _validar_resultado(texto_visto: str, r) -> dict | None:
    """El resultado limpio de un item, o None si no cumple las reglas."""
    if not isinstance(r, dict) or set(r) != _CLAVES_RESULTADO:
        return None
    v, motivo, frags = r["veredicto"], r["motivo"], r["fragmentos"]
    if v not in VEREDICTOS_MODELO or motivo not in MOTIVOS or not isinstance(frags, list) or len(frags) > FRAGMENTOS_MAX:
        return None
    desplazamientos = []
    for f in frags:
        if not isinstance(f, str):
            return None
        f = " ".join(f.split())
        if not FRAGMENTO_MIN <= len(f) <= FRAGMENTO_MAX:
            return None
        inicio = texto_visto.find(f)
        if inicio < 0:
            return None
        desplazamientos.append([inicio, inicio + len(f)])
    if v == "sostenido":
        if motivo != "ninguno" or desplazamientos:
            return None
    elif v == "parcial":
        if motivo == "ninguno" or not desplazamientos:
            return None
    elif v == "no_sostenido":
        if motivo == "ninguno":
            return None
    if v == "no_juzgable":
        return _sin_verificar(r["id"], "no_juzgable", motivo)
    return {"id": r["id"], "veredicto": v, "motivo": motivo, "fragmentos": desplazamientos, "causa": None}


def validar_respuesta(lote: dict, respuesta) -> dict:
    """Valida lo que devolvio el modelo (texto JSON o dict) contra el lote. Devuelve {"forma_ok": bool, "resultados": {id: resultado}}.
    `forma_ok` es False si el objeto no tiene la forma o los ids no son exactamente los del lote (una vez cada uno). Aun con
    forma_ok, un item invalido (fragmento que no es subcadena literal, veredicto incoherente con motivo o fragmentos...) queda
    `sin_verificar` con causa `respuesta_invalida`; nunca `sostenido`. Un item sin resultado propio tambien queda sin_verificar."""
    ids = [it["id"] for it in lote["items"]]
    vacio = {i: _sin_verificar(i, "respuesta_invalida") for i in ids}
    try:
        obj = json.loads(respuesta) if isinstance(respuesta, (str, bytes)) else respuesta
    except ValueError:
        return {"forma_ok": False, "resultados": vacio}
    if not isinstance(obj, dict) or set(obj) != _CLAVES_SALIDA or not isinstance(obj["resultados"], list):
        return {"forma_ok": False, "resultados": vacio}
    crudos = obj["resultados"]
    pedidos = [r["id"] if isinstance(r, dict) and isinstance(r.get("id"), str) else None for r in crudos]
    if len(pedidos) != len(ids) or sorted(map(str, pedidos)) != sorted(ids) or len(set(pedidos)) != len(ids):
        return {"forma_ok": False, "resultados": vacio}
    por_id = {r["id"]: r for r in crudos}
    resultados = {}
    for it in lote["items"]:
        limpio = _validar_resultado(it["texto_visto"], por_id[it["id"]])
        resultados[it["id"]] = limpio or _sin_verificar(it["id"], "respuesta_invalida")
    return {"forma_ok": True, "resultados": resultados}


def _completa(v: dict) -> bool:
    """True si todos los items quedaron con un veredicto real o con `no_juzgable` (que es una respuesta valida del modelo)."""
    return v["forma_ok"] and all(r["causa"] != "respuesta_invalida" for r in v["resultados"].values())


# ── Llamada ──────────────────────────────────────────────────────────────────────────────────────────────────

def verificar_lote(lote: dict, proveedor, *, modelo: str, tope_usd: float | None = None, reloj=time.monotonic) -> dict:
    """Una llamada por lote y, si la respuesta no es valida, UN solo reintento del lote (nunca mas). Devuelve
    {"resultado": verificado|error_proveedor|tope, "items": [resultado por item, en el orden del lote], "uso", "error": {"codigo"}|None}.
    Un error del proveedor o el tope dejan todos los items `sin_verificar`. Tras el reintento, cada item usa su resultado valido
    (el del segundo intento, o si no el del primero); el que no lo tiene queda `sin_verificar`. `tope_usd` (opcional): no se llama si
    el techo de la llamada no entra."""
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    sistema, esquema = texto_sistema(), esquema_salida()
    base = lote["mensaje"]
    ids = [it["id"] for it in lote["items"]]
    uso = {"modelo": modelo, "proveedor": getattr(proveedor, "nombre", "desconocido"), "version_prompt": versiones.huella_texto(sistema),
           "version_guia": None, **{c: 0 for c in _CAMPOS_USO}, "modelo_respondio": None, "versiones": versiones_vigentes(),
           "costo_usd": 0.0, "latencia_ms": 0, "intentos": 0}
    inicio = reloj()

    def cerrar(resultado, resultados, error=None):
        uso["costo_usd"] = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"], uso["tokens_cache_escritura"],
                                            uso["tokens_cache_lectura"])
        uso["latencia_ms"] = int((reloj() - inicio) * 1000)
        return {"resultado": resultado, "items": [resultados[i] for i in ids], "uso": uso, "error": {"codigo": error} if error else None}

    def todos(causa):
        return {i: _sin_verificar(i, causa) for i in ids}

    if tope_usd is not None and lector_lecturas.techo_usd(AGENTE, modelo, len(base)) > tope_usd + _EPS:
        return cerrar("tope", todos("tope"), "tope")
    usuario, previo = base, None
    while True:
        uso["intentos"] += 1
        try:
            resp = proveedor.pedir(sistema=sistema, usuario=usuario, esquema=esquema, modelo=modelo,
                                   max_tokens=config.MAX_TOKENS_SALIDA[AGENTE], esfuerzo=config.ESFUERZO_POR_AGENTE[AGENTE],
                                   espera_s=config.ESPERA_S_POR_AGENTE[AGENTE], reintentos=0)
        except Exception as e:
            for campo in _CAMPOS_USO:
                uso[campo] += int(getattr(e, campo, 0) or 0)
            c = getattr(e, "codigo", "otro")
            return cerrar("error_proveedor", todos("error_proveedor"), c if isinstance(c, str) else "otro")
        for campo in _CAMPOS_USO:
            uso[campo] += getattr(resp, campo)
        uso["modelo_respondio"] = resp.modelo_respondio or uso["modelo_respondio"]
        v = validar_respuesta(lote, resp.texto)
        if previo is not None:   # segundo intento: el valido del segundo, si no el del primero
            v = {"forma_ok": v["forma_ok"], "resultados": {i: (v["resultados"][i] if v["resultados"][i]["causa"] != "respuesta_invalida"
                                                              else previo["resultados"][i]) for i in ids}}
        if _completa(v) or uso["intentos"] >= 2:
            return cerrar("verificado", v["resultados"])
        if tope_usd is not None:
            gastado = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"], uso["tokens_cache_escritura"],
                                       uso["tokens_cache_lectura"])
            una = lector_lecturas.techo_usd(AGENTE, modelo, len(base) + len(_REINTENTO)) / lector_lecturas.INTENTOS_MAX
            if gastado + una > tope_usd + _EPS:
                return cerrar("verificado", v["resultados"])
        previo, usuario = v, base + "\n\n" + _REINTENTO
