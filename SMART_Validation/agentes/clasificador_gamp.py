"""Orquesta el clasificador GAMP: validar entrada, consultar al modelo, validar salida, un reintento y calcular con el árbol."""
import hashlib
import os
import re
import time

from . import arbol_gamp, config, contrato_gamp

AGENTE = "clasificador_gamp"
_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "clasificador_gamp.sistema.txt")
_CIERRE = re.compile(r"</\s*descripcion_sistema\s*>", re.IGNORECASE)


def texto_sistema(guia: dict) -> str:
    """Plantilla fija + bloque de preguntas en el orden de la guía (determinístico para que el caché sirva)."""
    obligatorias = arbol_gamp.preguntas_obligatorias(guia)
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        plantilla = f.read().rstrip("\n").replace("{N_PREGUNTAS}", str(len(guia["preguntas"])))
        plantilla = plantilla.replace("{OBLIGATORIAS}", ", ".join(obligatorias))
    lineas = []
    for p in guia["preguntas"]:
        if p["tipo"] == "opcion":
            lineas.append(f"{p['id']}: {p['texto']}" + (" (obligatoria)" if p["id"] in obligatorias else ""))
            for o in p["opciones"]:
                lineas.append(f"  - {o['valor']}: {o['texto']}")
        else:
            marca = " (obligatoria)" if p["id"] in obligatorias else ""
            lineas.append(f"{p['id']}: {p['texto']} (opciones: si, no){marca}")
    return plantilla + "\n" + "\n".join(lineas) + "\n"


def _mensaje_usuario(descripcion: str) -> str:
    segura = _CIERRE.sub(r"<\\/descripcion_sistema>", descripcion)
    return f"<descripcion_sistema>\n{segura}\n</descripcion_sistema>"


def _resultado(estado_resultado, *, categoria=None, respuestas=None, recorrido=None, faltantes=None, apoyo=None,
               avisos=None, piso=None, techo=None, error=None, uso):
    return {"estado": "BORRADOR_PENDIENTE_QA", "resultado": estado_resultado, "categoria_propuesta": categoria,
            "respuestas": respuestas or [], "recorrido": recorrido or [], "faltantes": faltantes or [],
            "apoyo": apoyo, "avisos": avisos or [], "piso_categoria": piso,
            "techo_categoria": techo, "error": error, "uso": uso}


def clasificar(descripcion: str, proveedor, *, modelo: str | None = None) -> dict:
    texto = contrato_gamp.validar_entrada(descripcion)  # falla antes de gastar nada
    modelo = modelo or config.modelo_de(AGENTE)
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")

    guia = arbol_gamp.cargar_guia()
    sistema = texto_sistema(guia)
    esquema = contrato_gamp.esquema_salida(guia)
    base = _mensaje_usuario(texto)
    uso = {"modelo": modelo, "proveedor": getattr(proveedor, "nombre", "desconocido"),
           "version_prompt": hashlib.sha256(sistema.encode("utf-8")).hexdigest()[:12],
           "version_guia": guia["version"], "tokens_entrada": 0, "tokens_salida": 0,
           "costo_usd": 0.0, "latencia_ms": 0, "intentos": 0, "campos_fallidos_intento_1": []}
    inicio = time.perf_counter()

    def cerrar():
        uso["costo_usd"] = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"])
        uso["latencia_ms"] = int((time.perf_counter() - inicio) * 1000)
        return uso

    usuario = base
    fallidos: list = []
    for intento in (1, 2):
        uso["intentos"] = intento
        try:
            resp = proveedor.pedir(sistema=sistema, usuario=usuario, esquema=esquema, modelo=modelo,
                                   max_tokens=config.MAX_TOKENS_SALIDA[AGENTE],
                                   esfuerzo=config.ESFUERZO_POR_AGENTE[AGENTE])
        except Exception as e:
            codigo = getattr(e, "codigo", "otro")
            mensaje = getattr(e, "mensaje", None) or "Falló la consulta al proveedor de IA."
            uso["tokens_entrada"] += int(getattr(e, "tokens_entrada", 0) or 0)   # lo gastado en una respuesta cortada cuenta
            uso["tokens_salida"] += int(getattr(e, "tokens_salida", 0) or 0)
            return _resultado("error_proveedor", uso=cerrar(),
                              error={"codigo": codigo, "mensaje": mensaje, "campos_fallidos": []})
        uso["tokens_entrada"] += resp.tokens_entrada
        uso["tokens_salida"] += resp.tokens_salida
        validas, fallidos = contrato_gamp.validar_salida(resp.texto, guia, texto)
        if intento == 1:
            uso["campos_fallidos_intento_1"] = list(fallidos)   # qué falló al primer intento, aunque el reintento salga bien
        if not fallidos:
            break
        usuario = (base + "\n\nTu respuesta anterior tuvo campos inválidos: " + ", ".join(fallidos)
                   + f". Contestá de nuevo las {len(guia['preguntas'])} preguntas corrigiéndolos; la cita debe copiarse textual de la descripción; con sin_dato la cita y el fundamento pueden ir vacíos.")
    else:
        return _resultado("error_contrato", uso=cerrar(), error={
            "codigo": "contrato", "mensaje": "El modelo no devolvió un formulario válido; derivar a QA.",
            "campos_fallidos": fallidos})

    calculo = arbol_gamp.calcular({q: f["opcion"] for q, f in validas.items()}, guia)
    return _resultado(calculo["resultado"], categoria=calculo["categoria"],
                      respuestas=[validas[p["id"]] for p in guia["preguntas"]],
                      recorrido=calculo["recorrido"], faltantes=calculo["faltantes"], apoyo=calculo["apoyo"],
                      avisos=calculo["avisos"], piso=calculo["piso_categoria"], techo=calculo["techo_categoria"],
                      uso=cerrar())
