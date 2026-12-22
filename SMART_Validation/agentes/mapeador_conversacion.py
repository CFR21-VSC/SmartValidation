"""Un turno de Mapi: arma el mensaje (datos no confiables delimitados), llama al modelo, valida su salida de esquema
cerrado y aplica las operaciones validas. El modelo no escribe en la base ni decide la completitud.

Ninguna etiqueta, motivo ni error copia texto de la persona ni del modelo: solo codigos y conteos.
"""
import json
import os
import time

from . import config, versiones
from . import mapeador_modelo as mm

AGENTE = "mapeador"
VERSION_INSTRUCCIONES = "MAPI-INS-0.4"
VERSION_VERIFICACION = "MAPI-VER-0.5"
NOMBRE_AGENTE = "Mapi"            # nombre provisorio: se cambia aca
_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "mapeador.sistema.txt")
CAMPOS_PREGUNTA = mm.CAMPOS + ("decision",)
_CLAVES_SALIDA = frozenset(("operaciones", "pregunta", "resumen_para_confirmar"))
_CLAVES_PREGUNTA = frozenset(("texto", "sobre_paso", "campo", "opciones"))
MAX_HUECOS_EN_MENSAJE, FICHA_MAX, FUNCIONES_MAX = 8, 3000, 60
PLAZO_REINTENTO_S = 45      # no se arranca el segundo intento si el primero ya tardo tanto: peor caso del turno = 45 + 120 s
_REINTENTO = "Tu respuesta anterior no cumplió el formato pedido. Volvé a contestar solo con el objeto JSON."
MSG_CONTRATO = "El modelo no devolvió una respuesta con el formato pedido."


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def huella_verificacion() -> str:
    """Cubre el esquema de salida, los parametros del turno y las reglas (mapeador_modelo.py y este archivo enteros)."""
    partes = [json.dumps(esquema_salida(), sort_keys=True),
              json.dumps([config.MODELO_POR_AGENTE[AGENTE], config.ESFUERZO_POR_AGENTE[AGENTE], config.MAX_TOKENS_SALIDA[AGENTE],
                          config.ESPERA_S_POR_AGENTE[AGENTE], PLAZO_REINTENTO_S, mm.MAX_OPS_TURNO, VISTA_ESTADO_MAX, FICHA_MAX, FUNCIONES_MAX])]
    for ruta in (os.path.abspath(mm.__file__), os.path.abspath(__file__)):
        with open(ruta, encoding="utf-8") as f:
            partes.append(f.read())
    return versiones.huella_texto("\n".join(partes))


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.pieza(VERSION_INSTRUCCIONES, versiones.huella_texto(texto_sistema())),
            "verificacion": versiones.pieza(VERSION_VERIFICACION, huella_verificacion())}


def esquema_salida() -> dict:
    nul_str = {"type": ["string", "null"]}

    # El proveedor admite hasta 16 parametros con tipo union (null incluido): los textos opcionales van como cadena, y la
    # cadena vacia significa «no aplica» (validar_salida la convierte en None).
    opc = {"type": "string", "description": "Cadena vacía si no aplica."}

    def enum_o_nulo(valores):      # el proveedor rechaza un enum con tipo ["string", "null"]: hay que separarlo
        return {"anyOf": [{"type": "string", "enum": list(valores)}, {"type": "null"}]}
    op = {"type": "object", "additionalProperties": False, "required": list(mm.CLAVES_OP), "properties": {
        "op": {"type": "string", "enum": list(mm.OPS_MODELO)}, "paso": nul_str, "paso_b": opc,
        "campo": enum_o_nulo(mm.CAMPOS), "valor": nul_str,
        "accion_dato": enum_o_nulo(mm.ACCIONES_DATO),
        "fuera_sistema": {"type": ["boolean", "null"]}, "despues_de": opc, "hasta": opc,
        "salidas": {"type": ["array", "null"], "items": {
            "type": "object", "additionalProperties": False, "required": ["etiqueta", "destino"],
            "properties": {"etiqueta": {"type": "string"}, "destino": opc}}},
        "fuente": {"type": "string", "enum": list(mm.FUENTES_MODELO)}, "cita": opc, "funcion_id": opc,
        "motivo": opc}}
    pregunta = {"type": "object", "additionalProperties": False, "required": sorted(_CLAVES_PREGUNTA), "properties": {
        "texto": {"type": "string"}, "sobre_paso": opc,
        "campo": enum_o_nulo(CAMPOS_PREGUNTA),
        "opciones": {"type": ["array", "null"], "items": {"type": "string"}}}}
    return {"type": "object", "additionalProperties": False, "required": sorted(_CLAVES_SALIDA), "properties": {
        "operaciones": {"type": "array", "items": op}, "pregunta": {"anyOf": [pregunta, {"type": "null"}]},
        "resumen_para_confirmar": nul_str}}


_LETRA_ORIGEN = {"persona": "P", "ficha": "F", "manual": "M", "propuesto": "p", "pendiente": "?"}
VISTA_TEXTO_MAX, VISTA_TEXTO_CONFIRMADO_MAX, VISTA_ESTADO_MAX = 90, 50, 11000


def _corto(t, n):
    return t if len(t) <= n else t[:n - 1] + "…"


def _vista_mapa(mapa, tope_texto=VISTA_TEXTO_MAX) -> dict:
    """El mapa como lo ve el modelo, compacto (el mensaje crece con los pasos): sin metadatos de personas ni claves vacias.
    Cada campo con valor es [texto, origen] (P persona, F ficha, M manual, p propuesto, ? pendiente); lo que falta va en
    «falta». Las conexiones salen de cada paso en «sig». Un paso confirmado o ya completo con datos de la persona se manda resumido (solo proceso, conexiones y decision)."""
    pasos = []
    for p in mapa["pasos"]:
        d = p["decision"]
        conf = p["estado"] == "confirmado"
        asentado = conf or (all(p[c]["v"] is not None and (p[c].get("o") or {}).get("t") in ("persona", "ficha", "manual")
                                for c in ("proceso", "quien", "donde", "dato"))
                            and p["id"] != (mapa.get("pregunta_abierta") or {}).get("sobre_paso"))
        lim = min(VISTA_TEXTO_CONFIRMADO_MAX, tope_texto) if asentado else tope_texto
        v = {"id": p["id"]}
        if conf:
            v["c"] = 1
        falta = []
        for c in ("proceso", "quien", "donde", "dato"):
            cam = p[c]
            if cam["v"] is None:
                falta.append(c + ("?" if (cam.get("o") or {}).get("t") == "pendiente" else ""))
                continue
            if asentado and c != "proceso":
                continue
            v[c] = [_corto(cam["v"], lim), _LETRA_ORIGEN.get((cam.get("o") or {}).get("t"), "?")]
        if falta:
            v["falta"] = falta
        if p["donde"].get("fuera"):
            v["fuera"] = 1
        if p["dato"].get("accion") and not asentado:
            v["acc"] = p["dato"]["accion"]
        if p["fin"]:
            v["fin"] = 1
        sig = [c["hasta"] for c in mapa["conexiones"] if c["desde"] == p["id"]]
        if sig:
            v["sig"] = sig
        if d:
            v["dec"] = [_corto(d["pregunta"]["v"], lim), [[x["etiqueta"], x["destino"]] for x in d["salidas"]]]
        if p["funciones"]:
            v["fn"] = [x["id"] for x in p["funciones"]]
        pasos.append(v)
    out = {"inicio": mapa["inicio"], "estado": mapa["estado"], "pasos": pasos}
    if mapa.get("sugerencias"):
        out["sugerencias_pendientes"] = len(mapa["sugerencias"])
    return out


def _vista_anterior(anterior) -> str:
    """La pregunta que se le hizo a la persona en el turno anterior (la formulo el modelo, pero cada turno es una llamada
    nueva: sin esto no sabe a que paso y campo responde una respuesta corta ni cuantas veces ya la hizo)."""
    if not isinstance(anterior, dict) or not isinstance(anterior.get("texto"), str):
        return "(ninguna)"
    veces = anterior.get("veces")
    return mm.neutralizar(json.dumps({"sobre_paso": anterior.get("sobre_paso"), "campo": anterior.get("campo"),
                                      "texto": mm.limpiar(anterior["texto"], 300),
                                      "veces": veces if isinstance(veces, int) and 1 <= veces <= 99 else 1},
                                     ensure_ascii=False, separators=(",", ":")))


def _con_veces(pregunta, anterior):
    """Cuantas veces seguidas se hizo la misma pregunta (mismo paso y campo): la cuenta la lleva el codigo."""
    if pregunta is None:
        return None
    igual = (isinstance(anterior, dict) and pregunta.get("sobre_paso") is not None and pregunta.get("campo") is not None
             and anterior.get("sobre_paso") == pregunta["sobre_paso"] and anterior.get("campo") == pregunta["campo"])
    prev = anterior.get("veces") if igual else 0
    return {**pregunta, "veces": (prev if isinstance(prev, int) and 1 <= prev <= 98 else 1) + 1 if igual else 1}


def mensaje_usuario(mapa, lista_huecos, respuesta: str, turno: int, funciones=None, ficha: str = "") -> str:
    """Todo dato no confiable (mapa, respuesta, ficha, funciones, pregunta anterior) con los delimitadores neutralizados."""
    for tope in (VISTA_TEXTO_MAX, 60, 40, 28):       # si el estado pasa de ~12.000 caracteres se acortan los textos (no ids ni conexiones)
        est = json.dumps(_vista_mapa(mapa, tope), ensure_ascii=False, separators=(",", ":"))
        if len(est) <= VISTA_ESTADO_MAX:
            break
    est = mm.neutralizar(est)
    hs = "\n".join(f"- {h['id']}: {h['texto']}" for h in lista_huecos[:MAX_HUECOS_EN_MENSAJE]) or "(ninguno)"
    prio = lista_huecos[0]["id"] if lista_huecos else "(ninguno)"
    fs = mm.neutralizar(json.dumps([{"id": x["id"], "nombre": x.get("nombre"), "pagina": x.get("pagina")}
                                    for x in (funciones or [])[:FUNCIONES_MAX]], ensure_ascii=False, separators=(",", ":")))
    fi = mm.neutralizar((ficha or "")[:FICHA_MAX])
    return (f"<estado>\n{est}\n</estado>\n<huecos>\n{hs}\n</huecos>\n<hueco_prioritario>{prio}</hueco_prioritario>\n"
            f"<funciones>\n{fs}\n</funciones>\n<ficha>\n{fi}\n</ficha>\n<pregunta_anterior>\n{_vista_anterior(mapa.get('pregunta_abierta'))}\n</pregunta_anterior>\n<respuesta turno=\"{turno}\">\n{respuesta}\n</respuesta>")


_OPCIONALES_OP = ("paso_b", "despues_de", "hasta", "cita", "funcion_id", "motivo")


def _id_o_alias(v) -> bool:
    return v is None or (isinstance(v, str) and len(v) <= 16)


def validar_salida(texto, mapa) -> dict:
    """Forma de la salida del modelo. Devuelve {forma_ok, operaciones, pregunta, resumen, descartadas}."""
    vacio = {"forma_ok": False, "operaciones": [], "pregunta": None, "resumen": None, "descartadas": {}}
    try:
        crudo = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return vacio
    if not isinstance(crudo, dict) or set(crudo) != _CLAVES_SALIDA or not isinstance(crudo["operaciones"], list):
        return vacio
    desc = {}
    ops = crudo["operaciones"]
    for o in ops:                      # cadena vacia = «no aplica» en los textos opcionales del esquema
        if isinstance(o, dict):
            for k in _OPCIONALES_OP:
                if o.get(k) == "":
                    o[k] = None
            for sal in o.get("salidas") or []:
                if isinstance(sal, dict) and sal.get("destino") == "":
                    sal["destino"] = None
    if isinstance(crudo.get("pregunta"), dict) and crudo["pregunta"].get("sobre_paso") == "":
        crudo["pregunta"]["sobre_paso"] = None
    if len(ops) > mm.MAX_OPS_TURNO:
        desc["de_mas"] = len(ops) - mm.MAX_OPS_TURNO
        ops = ops[:mm.MAX_OPS_TURNO]
    pregunta = None
    p = crudo["pregunta"]
    if isinstance(p, dict) and set(p) == _CLAVES_PREGUNTA:
        texto_p = mm.limpiar(p["texto"], 300)
        sp, campo, op_ = p["sobre_paso"], p["campo"], p["opciones"]
        opciones = None
        if isinstance(op_, list):
            ls = [mm.limpiar(x, 80) for x in op_]
            opciones = ls if 2 <= len(ls) <= 6 and all(ls) and len({mm.norm(x) for x in ls}) == len(ls) else None
        if (texto_p and len(texto_p) >= 5 and (sp is None or (isinstance(sp, str) and len(sp) <= 16))
                and (campo is None or campo in CAMPOS_PREGUNTA)):
            pregunta = {"texto": texto_p, "sobre_paso": sp, "campo": campo, "opciones": opciones}
        else:
            desc["pregunta"] = 1
    elif p is not None:
        desc["pregunta"] = 1
    resumen = mm.limpiar(crudo["resumen_para_confirmar"], 400) if isinstance(crudo["resumen_para_confirmar"], str) else None
    return {"forma_ok": True, "operaciones": ops, "pregunta": pregunta, "resumen": resumen, "descartadas": desc}


def turno(mapa, respuesta: str, proveedor, *, numero: int, modelo=None, funciones=None, ficha: str = "",
          reloj=time.monotonic) -> dict:
    """Corre un turno. `respuesta` ya viene saneada (mm.sanear_respuesta). Devuelve:
    {resultado: ok | error_proveedor | error_contrato, mapa, pregunta, resumen, aplicadas, descartadas, degradadas, uso, error}.
    El mapa devuelto es una copia nueva; nunca se modifica el recibido."""
    modelo = modelo or config.modelo_de(AGENTE)
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    lista = mm.huecos(mapa)
    base = mensaje_usuario(mapa, lista, respuesta, numero, funciones, ficha)
    sistema, esquema = texto_sistema(), esquema_salida()
    uso = {"modelo": modelo, "proveedor": getattr(proveedor, "nombre", "desconocido"),
           "version_prompt": versiones.huella_texto(sistema), "version_guia": None, "tokens_entrada": 0, "tokens_salida": 0,
           "tokens_cache_escritura": 0, "tokens_cache_lectura": 0, "modelo_respondio": None,
           "versiones": versiones_vigentes(), "costo_usd": 0.0, "latencia_ms": 0, "intentos": 0}
    inicio = time.perf_counter()

    def cerrar():
        uso["costo_usd"] = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"],
                                         uso["tokens_cache_escritura"], uso["tokens_cache_lectura"])
        uso["latencia_ms"] = int((time.perf_counter() - inicio) * 1000)
        return uso

    def salida(resultado, error=None, **extra):
        return {"resultado": resultado, "mapa": mapa, "pregunta": None, "resumen": None, "aplicadas": 0, "descartadas": {},
                "degradadas": 0, "degradadas_por": {}, "cambios": [], "sugeridas": 0, "uso": cerrar(), "error": error, **extra}

    msg, v = base, None
    inicio_reloj = reloj()
    for intento in (1, 2):
        if intento == 2 and reloj() - inicio_reloj > PLAZO_REINTENTO_S:
            break
        uso["intentos"] = intento
        try:
            resp = proveedor.pedir(sistema=sistema, usuario=msg, esquema=esquema, modelo=modelo,
                                   max_tokens=config.MAX_TOKENS_SALIDA[AGENTE], esfuerzo=config.ESFUERZO_POR_AGENTE[AGENTE],
                                   espera_s=config.ESPERA_S_POR_AGENTE[AGENTE], reintentos=0)
        except Exception as e:
            for c in ("tokens_entrada", "tokens_salida", "tokens_cache_escritura", "tokens_cache_lectura"):
                uso[c] += int(getattr(e, c, 0) or 0)
            cod = getattr(e, "codigo", "otro")
            return salida("error_proveedor", {"codigo": cod if isinstance(cod, str) else "otro"})
        uso["tokens_entrada"] += resp.tokens_entrada
        uso["tokens_salida"] += resp.tokens_salida
        uso["tokens_cache_escritura"] += resp.tokens_cache_escritura
        uso["tokens_cache_lectura"] += resp.tokens_cache_lectura
        uso["modelo_respondio"] = resp.modelo_respondio or uso["modelo_respondio"]
        v = validar_salida(resp.texto, mapa)
        if v["forma_ok"]:
            break
        msg = base + "\n\n" + _REINTENTO
    if not v["forma_ok"]:
        return salida("error_contrato", {"codigo": "contrato", "mensaje": MSG_CONTRATO})
    nuevo, res = mm.aplicar_operaciones(mapa, v["operaciones"], autoridad="modelo", turno=numero, respuesta=respuesta,
                                        ficha=ficha, funciones=funciones, abierta=mapa.get("pregunta_abierta"))
    nuevo, de_mas = mm.registrar_turno(nuevo, res, numero)
    if de_mas:
        res["descartadas"]["sugerencias_de_mas"] = de_mas
    desc = dict(v["descartadas"])
    for k, n in res["descartadas"].items():
        desc[k] = desc.get(k, 0) + n
    # La pregunta la formula el modelo; si no hay o no sirve y quedan huecos, la formula el codigo desde el hueco prioritario.
    pregunta = v["pregunta"]
    if pregunta is not None and pregunta["sobre_paso"] is not None:
        real = res["alias"].get(pregunta["sobre_paso"], pregunta["sobre_paso"])
        if mm.buscar(nuevo, real) is None:
            desc["pregunta"] = desc.get("pregunta", 0) + 1
            pregunta = None
        else:
            pregunta = {**pregunta, "sobre_paso": real}
    pendientes = mm.huecos(nuevo)
    if pregunta is None:
        bloq = [h for h in pendientes if h["bloqueante"]]
        pregunta = mm.pregunta_de_hueco(bloq[0] if bloq else None)
    pregunta = _con_veces(pregunta, mapa.get("pregunta_abierta"))
    return {"resultado": "ok", "mapa": nuevo, "pregunta": pregunta, "resumen": v["resumen"], "aplicadas": res["aplicadas"],
            "descartadas": desc, "degradadas": res["degradadas"], "degradadas_por": res.get("degradadas_por", {}), "cambios": res["cambios"], "sugeridas": res.get("sugeridas", 0), "uso": cerrar(), "error": None}
