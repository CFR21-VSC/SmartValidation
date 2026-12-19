"""Levantamiento de lo que un manual declara, de punta a punta y en orden de página (lector).

El manual se parte en bloques contiguos de páginas; cada bloque es una llamada. El texto del manual es un dato no
confiable (mismo saneo y delimitadores que la propuesta de descripción) y cada cita se verifica contra el texto de SU
página tal como se le envió al modelo. La unión, el orden y la cobertura los calcula el código. Ningún mensaje, motivo ni
error copia texto del manual ni del modelo.
"""
import json
import os
import time
from collections import deque

from . import config, lector_descripcion as ld, lector_lecturas, versiones
from .lector_entrada import normalizar_linea

AGENTE = "lector_levantamiento"
VERSION_INSTRUCCIONES, VERSION_VERIFICACION = "L-LEV-INS-0.3", "L-LEV-VER-0.3"
TIPOS = ("requisitos_sistema", "funciones", "respaldo_restauracion", "accesos_roles")
ROTULOS = {"requisitos_sistema": "Requerimientos del sistema", "funciones": "Funciones del sistema",
           "respaldo_restauracion": "Respaldo y restauración", "accesos_roles": "Sectores, permisos, roles y perfiles"}
NOMBRE_MIN, NOMBRE_MAX, DETALLE_MIN, DETALLE_MAX, SECCION_MAX = 3, 120, 20, 300, 150
CITAS_MIN, CITAS_MAX, CITAS_MAX_UNION, MAX_ALERTAS, MAX_ALERTAS_TOTAL = 1, 3, 10, 5, 20
MOTIVOS_DESCARTE = ("forma", "tipo", "nombre", "detalle", "sin_cita_valida")

_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "lector_levantamiento.sistema.txt")
_CLAVES_ITEM = frozenset(("tipo", "seccion", "nombre", "detalle", "citas"))
_CLAVES_CITA = frozenset(("pagina", "cita"))
_CLAVES_SALIDA = frozenset(("items", "alertas"))
_REINTENTO = ("Tu respuesta anterior no cumplió el formato pedido. "
              "Volvé a contestar con la estructura exacta, copiando cada cita tal cual de la página que indicás.")
MSG_CONTRATO = "El modelo no devolvió un levantamiento con el formato pedido."
MSG_PROVEEDOR = "Falló la consulta al proveedor de IA."
_EPS = 1e-9


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def huella_instrucciones() -> str:
    return versiones.huella_texto(texto_sistema())


def huella_verificacion() -> str:
    """Cubre el esquema, los parámetros, este archivo y la verificación de citas de la descripción que se reutiliza."""
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        parametros = json.dumps([config.CITA_MIN, config.CITA_MIN_PALABRAS, config.CITA_MAX, config.LEVANTAMIENTO_BLOQUE_CAR])
        return versiones.huella_texto(json.dumps(esquema_salida(), sort_keys=True) + parametros
                                      + ld.huella_verificacion() + f.read())


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.pieza(VERSION_INSTRUCCIONES, huella_instrucciones()),
            "verificacion": versiones.pieza(VERSION_VERIFICACION, huella_verificacion())}


def esquema_salida() -> dict:
    cita = {"type": "object", "properties": {"pagina": {"type": "integer"}, "cita": {"type": "string"}},
            "required": ["pagina", "cita"], "additionalProperties": False}
    return {
        "type": "object",
        "properties": {
            "items": {"type": "array", "items": {
                "type": "object",
                # Las citas van ANTES del detalle: el modelo copia primero la prueba y después escribe lo que ella dice.
                "properties": {"tipo": {"type": "string", "enum": list(TIPOS)}, "seccion": {"type": "string"},
                               "citas": {"type": "array", "items": cita},
                               "nombre": {"type": "string"}, "detalle": {"type": "string"}},
                "required": ["tipo", "seccion", "citas", "nombre", "detalle"], "additionalProperties": False}},
            "alertas": {"type": "array", "items": cita},
        },
        "required": ["items", "alertas"], "additionalProperties": False,
    }


# ── Tramos ────────────────────────────────────────────────────────────────

def _largo(p: dict) -> int:
    return len(ld._sanear(p["texto"]))


def tramos(paginas: list[dict], max_car: int | None = None) -> list[list[dict]]:
    """Parte TODAS las páginas con texto en bloques contiguos, en orden, sin superponer ni omitir. Cada bloque suma hasta
    max_car caracteres (ya saneados); una página más larga va sola. Las páginas sin texto no entran en ningún bloque."""
    max_car = max_car or config.LEVANTAMIENTO_BLOQUE_CAR
    bloques, actual, suma = [], [], 0
    for p in sorted(ld._paginas_validas(paginas), key=lambda x: x["n"]):
        largo = _largo(p)
        if largo == 0:
            continue
        if actual and suma + largo > max_car:
            bloques.append(actual)
            actual, suma = [], 0
        actual.append(p)
        suma += largo
    if actual:
        bloques.append(actual)
    return bloques


def _mensaje(codigo: str, bloque: list[dict]) -> str:
    return ld.mensaje_usuario(codigo, bloque)


def estimar(codigo: str, paginas: list[dict], modelo: str | None = None) -> dict:
    """Estimado (para mostrar) y techo (conservador, dos intentos por bloque) del manual completo."""
    modelo = modelo or config.modelo_de(AGENTE)
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    bloques = tramos(paginas)
    estimado = techo = 0.0
    for b in bloques:
        c = lector_lecturas.costos(AGENTE, modelo, len(_mensaje(codigo, b)))
        estimado += c["estimado_usd"]
        techo += c["techo_usd"]
    return {"bloques": len(bloques), "estimado_usd": round(estimado, 6), "techo_usd": round(techo, 6)}


# ── Verificación de un bloque ─────────────────────────────────────────────

def _limpio(t, minimo: int, maximo: int) -> str | None:
    if not isinstance(t, str) or ld._tiene_control(t):
        return None
    t = " ".join(t.split())
    return t if minimo <= len(t) <= maximo else None


_FIN_ORACION = ".;:!?"
_VINETAS = "\u25cf\u2022\u25aa\u25e6\u2023\u2043"


def completar_cita(cita: str, visible: str, norm: str) -> str:
    """Si la cita quedó cortada en un salto de línea (termina sin cierre de oración), la extiende con el texto literal
    que sigue en la página hasta el fin de la oración o la próxima viñeta, sin pasar de config.CITA_MAX. `visible` es el
    texto saneado de la página en una sola línea y `norm` el mismo texto normalizado. Ante cualquier duda no toca nada."""
    if len(norm) != len(visible) or not cita or cita[-1] in _FIN_ORACION:
        return cita
    n = ld._norm(cita)
    i = norm.find(n)
    if i == -1 or norm.find(n, i + 1) != -1:
        return cita      # ausente o ambigua: no se adivina cuál es
    fin = i + len(n)
    tope = min(len(visible), i + config.CITA_MAX)
    j = fin
    def cierra(k):       # un signo de cierre seguido de espacio o del final (no el punto de «0.96»)
        return visible[k] in _FIN_ORACION and (k + 1 == len(visible) or visible[k + 1] == " ")
    while j < tope and not cierra(j) and visible[j] not in _VINETAS:
        j += 1
    if j >= len(visible):
        nuevo_fin = len(visible)                     # la página termina ahí
    elif j < tope and visible[j] in _VINETAS:
        nuevo_fin = j                                # empieza otra viñeta
    elif j < tope:
        nuevo_fin = j + 1                            # cierre de oración (incluye el signo)
    else:
        return cita                                  # no hay cierre dentro del largo permitido
    extendida = visible[i:nuevo_fin].strip()
    if nuevo_fin <= fin or len(extendida) > config.CITA_MAX or ld._cita(extendida, 0, {0: norm}):
        return cita
    return extendida


def verificar(texto, paginas: list[dict], previos: str = "") -> dict:
    """Valida la forma y comprueba cada cita contra el texto saneado de su página. `previos` es el texto normalizado de los
    bloques anteriores (para aceptar una sección que viene de un bloque previo)."""
    vacio = {"forma_ok": False, "items": [], "alertas": [], "descartados": {}, "citas_incompletas": 0}
    try:
        crudo = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return vacio
    if (not isinstance(crudo, dict) or set(crudo) != _CLAVES_SALIDA or not isinstance(crudo["items"], list)
            or not isinstance(crudo["alertas"], list)):
        return vacio
    planos = {p["n"]: " ".join(ld._sanear(p["texto"]).split()) for p in ld._paginas_validas(paginas)}
    textos = {n: ld._norm(t) for n, t in planos.items()}
    visible = previos + "\n" + "\n".join(textos.values())
    descartados: dict = {}
    incompletas = 0

    def descartar(motivo):
        descartados[motivo] = descartados.get(motivo, 0) + 1

    items = []
    for it in crudo["items"]:
        if (not isinstance(it, dict) or set(it) != _CLAVES_ITEM or not isinstance(it["citas"], list)
                or not CITAS_MIN <= len(it["citas"]) <= CITAS_MAX):
            descartar("forma")
            continue
        if not isinstance(it["tipo"], str) or it["tipo"] not in TIPOS:
            descartar("tipo")
            continue
        nombre = _limpio(it["nombre"], NOMBRE_MIN, NOMBRE_MAX)
        if nombre is None:
            descartar("nombre")
            continue
        detalle = _limpio(it["detalle"], DETALLE_MIN, DETALLE_MAX)
        if detalle is None:
            descartar("detalle")
            continue
        validas, vistas, perdio = [], set(), False
        for c in it["citas"]:
            if (not isinstance(c, dict) or set(c) != _CLAVES_CITA or not ld._entero(c["pagina"]) or c["pagina"] not in textos
                    or ld._cita(c["cita"], c["pagina"], textos)):
                perdio = True
                continue
            completa = completar_cita(normalizar_linea(c["cita"]), planos[c["pagina"]], textos[c["pagina"]])
            clave = (c["pagina"], ld._norm(completa))
            if clave in vistas:
                continue   # la misma cita dos veces no suma ni cuenta como perdida
            vistas.add(clave)
            validas.append({"pagina": c["pagina"], "cita": completa,
                            "pos": textos[c["pagina"]].find(clave[1])})
        if not validas:
            descartar("sin_cita_valida")
            continue
        primera = min(validas, key=lambda c: (c["pagina"], c["pos"]))
        seccion = _limpio(it["seccion"], 0, SECCION_MAX) or ""
        if seccion and ld._norm(seccion) not in visible:
            seccion = ""
        if perdio:
            incompletas += 1
        items.append({"tipo": it["tipo"], "seccion": seccion, "nombre": nombre, "detalle": detalle,
                      "citas": [{"pagina": c["pagina"], "cita": c["cita"]} for c in validas],
                      "cita_incompleta": perdio, "pagina": primera["pagina"], "pos": primera["pos"]})

    alertas, vistas = [], set()
    for a in crudo["alertas"]:
        if len(alertas) >= MAX_ALERTAS:
            break
        if (not isinstance(a, dict) or set(a) != _CLAVES_CITA or not ld._entero(a["pagina"]) or a["pagina"] not in textos
                or ld._cita(a["cita"], a["pagina"], textos)):
            continue
        clave = (a["pagina"], ld._norm(a["cita"]))
        if clave not in vistas:
            vistas.add(clave)
            alertas.append({"pagina": a["pagina"], "cita": normalizar_linea(a["cita"])})
    return {"forma_ok": True, "items": items, "alertas": alertas, "descartados": descartados,
            "citas_incompletas": incompletas}


# ── Unión ─────────────────────────────────────────────────────────────────

def unir(items: list[dict]) -> list[dict]:
    """Ordena por (primera página, posición en el texto) y fusiona repetidos (mismo tipo y mismo nombre normalizado):
    se juntan las citas sin duplicar (hasta CITAS_MAX_UNION) y queda el primer detalle. Ids L-001..."""
    unidos: dict = {}
    for it in sorted(items, key=lambda x: (x["pagina"], x["pos"])):
        clave = (it["tipo"], ld._norm(it["nombre"]))
        if clave not in unidos:
            unidos[clave] = {**it, "citas": [dict(c) for c in it["citas"]]}
            continue
        base = unidos[clave]
        vistas = {(c["pagina"], ld._norm(c["cita"])) for c in base["citas"]}
        for c in it["citas"]:
            k = (c["pagina"], ld._norm(c["cita"]))
            if k not in vistas and len(base["citas"]) < CITAS_MAX_UNION:
                vistas.add(k)
                base["citas"].append(dict(c))
        if not base["seccion"] and it["seccion"]:
            base["seccion"] = it["seccion"]
    salida = []
    for i, it in enumerate(unidos.values(), 1):
        paginas = sorted({c["pagina"] for c in it["citas"]})
        salida.append({"id": f"L-{i:03d}", "tipo": it["tipo"], "seccion": it["seccion"], "nombre": it["nombre"],
                       "detalle": it["detalle"], "citas": it["citas"], "paginas": paginas, "pagina": it["pagina"],
                       "cita_incompleta": it["cita_incompleta"]})
    return salida


def cobertura(paginas: list[dict], items: list[dict], leidas: set, bloques: list[dict]) -> dict:
    total = sorted(p["n"] for p in paginas)
    sin_texto = sorted(p["n"] for p in paginas if _largo(p) == 0)
    con_texto = [n for n in total if n not in set(sin_texto)]
    no_leidas = [n for n in con_texto if n not in leidas]
    leidas_l = [n for n in con_texto if n in leidas]
    por_pagina = {n: {t: 0 for t in TIPOS} for n in leidas_l}
    for it in items:
        for n in it["paginas"]:
            if n in por_pagina:
                por_pagina[n][it["tipo"]] += 1
    return {"total": len(total), "leidas": leidas_l, "no_leidas": no_leidas, "sin_texto": sin_texto,
            "por_pagina": {str(n): v for n, v in por_pagina.items()}, "bloques": bloques}


# ── Orquestación ──────────────────────────────────────────────────────────

def _cero_uso():
    return {"tokens_entrada": 0, "tokens_salida": 0, "tokens_cache_escritura": 0, "tokens_cache_lectura": 0}


def levantar(codigo: str, paginas: list[dict], proveedor, *, modelo: str | None = None, tope_usd: float | None = None,
             al_avanzar=None, reloj=time.monotonic) -> dict:
    cola = deque(tramos(paginas))
    _mensaje(codigo, [{"n": 1, "texto": ""}])   # valida el código antes de gastar nada
    modelo = modelo or config.modelo_de(AGENTE)
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    sistema, esquema = texto_sistema(), esquema_salida()
    uso = {"modelo": modelo, "proveedor": getattr(proveedor, "nombre", "desconocido"),
           "version_prompt": versiones.huella_texto(sistema), "version_guia": None, **_cero_uso(), "modelo_respondio": None,
           "versiones": versiones_vigentes(), "costo_usd": 0.0, "latencia_ms": 0, "intentos": 0}
    inicio_total = reloj()
    items_crudos, alertas, descartados, bloques, leidas = [], [], {}, [], set()
    previos, resultado, error = "", "levantado", None
    incompletas = 0

    def gastado():
        return config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"], uso["tokens_cache_escritura"],
                                uso["tokens_cache_lectura"])

    def armar(momento):
        """Resultado con lo levantado hasta ahora (momento: "parcial_en_curso" mientras sigue, "final" al terminar)."""
        uso["costo_usd"] = gastado()
        uso["latencia_ms"] = int((reloj() - inicio_total) * 1000)
        items = unir(items_crudos)
        vistas, alertas_u = set(), []
        for a in alertas:
            k = (a["pagina"], ld._norm(a["cita"]))
            if k not in vistas and len(alertas_u) < MAX_ALERTAS_TOTAL:
                vistas.add(k)
                alertas_u.append(a)
        return {"resultado": resultado if momento == "final" else "en_curso", "items": items, "alertas": alertas_u,
                "descartados": dict(descartados), "citas_incompletas": incompletas,
                "cobertura": cobertura(paginas, items, leidas, bloques),
                "error": ({"codigo": error, "mensaje": MSG_CONTRATO if error == "contrato" else MSG_PROVEEDOR}
                          if error else None), "uso": json.loads(json.dumps(uso))}

    while cola:
        bloque = cola.popleft()
        base = _mensaje(codigo, bloque)
        techo = lector_lecturas.techo_usd(AGENTE, modelo, len(base))
        resumen = {"indice": len(bloques) + 1, "paginas": [p["n"] for p in bloque], "items": 0, "descartados": {},
                   "alertas": 0, "citas_incompletas": 0, "costo_usd": 0.0, **_cero_uso(), "latencia_ms": 0,
                   "intentos": 0, "resultado": "ok", "error": None}
        bloques.append(resumen)
        if tope_usd is not None and gastado() + techo > tope_usd + _EPS:
            resumen["resultado"] = "tope"
            resultado = "tope"
            cola.appendleft(bloque)
            break
        inicio_bloque = reloj()
        gasto_antes = gastado()
        parado = None   # None | codigo de error
        usuario, contrato_reintentado, conexion_reintentada, v = base, False, False, None
        while True:
            resumen["intentos"] += 1
            uso["intentos"] += 1
            try:
                resp = proveedor.pedir(sistema=sistema, usuario=usuario, esquema=esquema, modelo=modelo,
                                       max_tokens=config.MAX_TOKENS_SALIDA[AGENTE], esfuerzo=config.ESFUERZO_POR_AGENTE[AGENTE],
                                       espera_s=config.ESPERA_S_POR_AGENTE[AGENTE], reintentos=0)
            except Exception as e:
                for campo in _cero_uso():
                    n = int(getattr(e, campo, 0) or 0)
                    uso[campo] += n
                    resumen[campo] += n
                c = getattr(e, "codigo", "otro")
                c = c if isinstance(c, str) else "otro"
                if c == "conexion" and not conexion_reintentada:
                    conexion_reintentada = True
                    continue
                parado = c
                break
            for campo in _cero_uso():
                n = getattr(resp, campo)
                uso[campo] += n
                resumen[campo] += n
            uso["modelo_respondio"] = resp.modelo_respondio or uso["modelo_respondio"]
            v = verificar(resp.texto, bloque, previos)
            if v["forma_ok"]:
                break
            if contrato_reintentado:
                parado = "contrato"
                break
            contrato_reintentado = True
            usuario = base + "\n\n" + _REINTENTO
        resumen["costo_usd"] = round(gastado() - gasto_antes, 6)
        resumen["latencia_ms"] = int((reloj() - inicio_bloque) * 1000)

        if parado == "cortada" and len(bloque) > 1:
            medio = len(bloque) // 2
            cola.appendleft(bloque[medio:])
            cola.appendleft(bloque[:medio])
            resumen["resultado"], resumen["error"] = "partido", "cortada"
        elif parado:
            resumen["resultado"], resumen["error"] = "error", parado
            resultado, error = "parcial", parado
            cola.appendleft(bloque)
        else:
            for it in v["items"]:
                items_crudos.append(it)
            alertas.extend(v["alertas"])
            for m, n in v["descartados"].items():
                descartados[m] = descartados.get(m, 0) + n
                resumen["descartados"][m] = n
            resumen["items"], resumen["alertas"] = len(v["items"]), len(v["alertas"])
            resumen["citas_incompletas"] = v["citas_incompletas"]
            incompletas += v["citas_incompletas"]
            leidas.update(p["n"] for p in bloque)
            previos += "\n" + "\n".join(ld._norm(ld._sanear(p["texto"])) for p in bloque)
        if al_avanzar is not None:
            al_avanzar(dict(resumen), len(cola), lambda: armar("en_curso"))
        if resultado != "levantado":
            break

    return armar("final")
