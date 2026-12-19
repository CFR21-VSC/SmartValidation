"""Depuración del levantamiento: agrupa repetidos, arma módulos y busca declaraciones fijas (lector).

Una sola llamada con la lista compacta de ítems (id, tipo, página, nombre, detalle; sin citas). La lista es un dato no
confiable: va saneada y delimitada solo en el mensaje de usuario. El modelo devuelve únicamente ids y rótulos; la validación,
la fusión y el orden los hace el código. Nada se borra: cada ítem absorbido queda en «apariciones» con sus citas reunidas.
Ningún mensaje, motivo ni error copia texto de la lista ni del modelo.
"""
import json
import os
import re
import time

from . import config, lector_descripcion as ld, lector_levantamiento as ll, lector_lecturas, versiones
from .lector_entrada import normalizar_linea

AGENTE = "lector_depuracion"
VERSION_INSTRUCCIONES, VERSION_VERIFICACION = "L-DEP-INS-0.2", "L-DEP-VER-0.2"
TEMAS = ("restauracion_base", "frecuencia_respaldo", "retencion_respaldo", "ubicacion_respaldo", "usuarios_ingreso",
         "roles_perfiles", "permisos_por_rol", "registro_auditoria")
ROTULOS_TEMAS = {"restauracion_base": "Restauración de la base de datos completa", "frecuencia_respaldo": "Frecuencia del respaldo",
                 "retencion_respaldo": "Retención de los respaldos", "ubicacion_respaldo": "Ubicación de los respaldos",
                 "usuarios_ingreso": "Usuarios e ingreso con contraseña", "roles_perfiles": "Roles y perfiles",
                 "permisos_por_rol": "Permisos por rol", "registro_auditoria": "Registro de auditoría (audit trail)"}
ROTULO_CONFIRMAR = "Confirmar"   # todo tema dado por declarado lo sostienen ítems que una persona tiene que confirmar
SIN_MODULO = "Sin módulo"
NOMBRE_MIN, NOMBRE_MAX, MODULO_MAX = 3, 120, 80
MOTIVOS_DESCARTE = ("forma", "id_inexistente", "id_repetido", "grupo_mezclado", "grupo_chico", "nombre", "tema")

_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "lector_depuracion.sistema.txt")
_DELIMITADOR = re.compile(r"<\s*/?\s*(lista|item)\b", re.IGNORECASE)
_RE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,19}", re.ASCII)
_CLAVES_SALIDA = frozenset(("repetidos", "modulos", "declaraciones"))
_REINTENTO = "Tu respuesta anterior no cumplió el formato pedido. Volvé a contestar con la estructura exacta."
MSG_CONTRATO = "El modelo no devolvió una depuración con el formato pedido."
MSG_PROVEEDOR = "Falló la consulta al proveedor de IA."
MSG_LARGA = "La lista de ítems es demasiado larga para depurarla de una vez."
MSG_TOPE = "El gasto previsto supera el tope indicado."
_EPS = 1e-9


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def huella_instrucciones() -> str:
    return versiones.huella_texto(texto_sistema())


def huella_verificacion() -> str:
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        parametros = json.dumps([config.DEPURACION_MAX_CAR])
        return versiones.huella_texto(json.dumps(esquema_salida(), sort_keys=True) + parametros + f.read())


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.pieza(VERSION_INSTRUCCIONES, huella_instrucciones()),
            "verificacion": versiones.pieza(VERSION_VERIFICACION, huella_verificacion())}


def esquema_salida() -> dict:
    ids = {"type": "array", "items": {"type": "string"}}
    return {
        "type": "object",
        "properties": {
            "repetidos": {"type": "array", "items": {"type": "object", "properties": {"ids": ids, "nombre": {"type": "string"}},
                                                     "required": ["ids", "nombre"], "additionalProperties": False}},
            "modulos": {"type": "array", "items": {"type": "object", "properties": {"nombre": {"type": "string"}, "ids": ids},
                                                   "required": ["nombre", "ids"], "additionalProperties": False}},
            "declaraciones": {"type": "array", "items": {"type": "object", "properties": {
                "tema": {"type": "string", "enum": list(TEMAS)}, "ids": ids},
                "required": ["tema", "ids"], "additionalProperties": False}},
        },
        "required": ["repetidos", "modulos", "declaraciones"], "additionalProperties": False,
    }


def _entero(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _items_validos(items) -> list:
    if not isinstance(items, list) or not items:
        raise ValueError("items")
    vistos = set()
    for i in items:
        if (not isinstance(i, dict) or not isinstance(i.get("id"), str) or _RE_ID.fullmatch(i["id"]) is None
                or i["id"] in vistos or i.get("tipo") not in ll.TIPOS or not isinstance(i.get("nombre"), str)
                or not isinstance(i.get("detalle"), str) or not _entero(i.get("pagina")) or not isinstance(i.get("citas"), list)):
            raise ValueError("items")
        vistos.add(i["id"])
    return items


def _sanear(t: str) -> str:
    plano = " ".join(normalizar_linea(t).split())
    return _DELIMITADOR.sub(lambda m: "‹" + m.group(0)[1:], plano)


def mensaje_usuario(codigo: str, items: list[dict]) -> str:
    if not isinstance(codigo, str) or ld.RE_CODIGO.fullmatch(codigo) is None:
        raise ValueError("codigo")
    partes = [f'<lista codigo="{codigo}">']
    for i in _items_validos(items):
        partes.append(f'<item id="{i["id"]}" tipo="{i["tipo"]}" pagina="{i["pagina"]}">\n'
                      f'{_sanear(i["nombre"])}\n{_sanear(i["detalle"])}\n</item>')
    partes.append("</lista>")
    return "\n".join(partes)


def estimar(codigo: str, items: list[dict], modelo: str | None = None) -> dict:
    modelo = modelo or config.modelo_de(AGENTE)
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    largo = len(mensaje_usuario(codigo, items))
    c = lector_lecturas.costos(AGENTE, modelo, largo)
    return {"caracteres": largo, "admitida": largo <= config.DEPURACION_MAX_CAR, **c}


# ── Validación ────────────────────────────────────────────────────────────

def _nombre(t, minimo, maximo):
    if not isinstance(t, str) or ld._tiene_control(t):
        return None
    t = " ".join(t.split())
    return t if minimo <= len(t) <= maximo else None


def verificar(texto, items: list[dict]) -> dict:
    """Forma, ids y reglas de los grupos. Devuelve repetidos, modulos y declaraciones ya limpios (ids de la lista)."""
    vacio = {"forma_ok": False, "repetidos": [], "modulos": [], "declaraciones": {}, "descartados": {}}
    try:
        crudo = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return vacio
    if (not isinstance(crudo, dict) or set(crudo) != _CLAVES_SALIDA
            or any(not isinstance(crudo[k], list) for k in _CLAVES_SALIDA)):
        return vacio
    tipo = {i["id"]: i["tipo"] for i in items}
    descartados: dict = {}

    def descartar(motivo, n=1):
        descartados[motivo] = descartados.get(motivo, 0) + n

    def limpiar_ids(ids, usados):
        """ids existentes, sin repetir dentro del grupo ni en grupos anteriores (queda en el primero)."""
        salida = []
        for x in ids:
            if not isinstance(x, str) or x not in tipo:
                descartar("id_inexistente")
            elif x in usados or x in salida:
                descartar("id_repetido")
            else:
                salida.append(x)
        return salida

    repetidos, usados = [], set()
    for g in crudo["repetidos"]:
        if not isinstance(g, dict) or set(g) != {"ids", "nombre"} or not isinstance(g["ids"], list):
            descartar("forma")
            continue
        ids = limpiar_ids(g["ids"], usados)
        if len({tipo[x] for x in ids}) > 1:
            descartar("grupo_mezclado")
            continue
        if len(ids) < 2:
            descartar("grupo_chico")
            continue
        usados.update(ids)
        repetidos.append({"ids": ids, "nombre": _nombre(g["nombre"], NOMBRE_MIN, NOMBRE_MAX)})   # None: queda el original

    modulos, usados = [], set()
    for g in crudo["modulos"]:
        if not isinstance(g, dict) or set(g) != {"nombre", "ids"} or not isinstance(g["ids"], list):
            descartar("forma")
            continue
        nombre = _nombre(g["nombre"], NOMBRE_MIN, MODULO_MAX)
        if nombre is None or nombre == SIN_MODULO:
            descartar("nombre")
            continue
        ids = limpiar_ids(g["ids"], usados)
        usados.update(ids)
        modulos.append({"nombre": nombre, "ids": ids})

    declaraciones: dict = {}   # tema ausente = sin respuesta; lista vacía = el modelo dice que no lo declara
    for g in crudo["declaraciones"]:
        if not isinstance(g, dict) or set(g) != {"tema", "ids"} or not isinstance(g["ids"], list):
            descartar("forma")
            continue
        if not isinstance(g["tema"], str) or g["tema"] not in TEMAS:
            descartar("tema")
            continue
        previos = declaraciones.setdefault(g["tema"], [])
        previos.extend(limpiar_ids(g["ids"], set(previos)))
    return {"forma_ok": True, "repetidos": repetidos, "modulos": modulos, "declaraciones": declaraciones,
            "descartados": descartados}


# ── Fusión ────────────────────────────────────────────────────────────────

def _aparicion(i):
    return {"id": i["id"], "pagina": i["pagina"], "nombre": i["nombre"], "detalle": i["detalle"]}


def fusionar(items: list[dict], v: dict) -> dict:
    """Aplica la depuración validada. Queda el ítem de primera página de cada grupo (con el nombre propuesto, si es válido,
    y su detalle original), citas reunidas sin duplicar y sin tope, y todas las apariciones. Mantiene el orden de página."""
    pos = {i["id"]: k for k, i in enumerate(items)}
    por_id = {i["id"]: i for i in items}
    absorbe = {}   # id del que queda -> ids de todos sus miembros (ordenados)
    destino = {}   # id absorbido -> id que queda
    nombre_grupo = {}
    for g in v["repetidos"]:
        miembros = sorted(g["ids"], key=lambda x: pos[x])
        absorbe[miembros[0]] = miembros
        nombre_grupo[miembros[0]] = g["nombre"]
        for x in miembros[1:]:
            destino[x] = miembros[0]
    modulo_de = {}
    for m in v["modulos"]:
        for x in m["ids"]:
            modulo_de[x] = m["nombre"]
    salida = []
    for i in items:
        if i["id"] in destino:
            continue
        miembros = absorbe.get(i["id"], [i["id"]])
        citas, vistas = [], set()
        for x in miembros:
            for c in por_id[x]["citas"]:
                k = (c["pagina"], ld._norm(c["cita"]))
                if k not in vistas:
                    vistas.add(k)
                    citas.append(dict(c))
        nuevo = {**i, "citas": citas, "paginas": sorted({c["pagina"] for c in citas}),
                 "modulo": next((modulo_de[x] for x in miembros if x in modulo_de), SIN_MODULO)}
        if len(miembros) > 1:
            nuevo["nombre"] = nombre_grupo[i["id"]] or i["nombre"]
            nuevo["apariciones"] = [_aparicion(por_id[x]) for x in miembros]
        else:
            nuevo["apariciones"] = []
        salida.append(nuevo)

    def final(x):
        return destino.get(x, x)

    modulos, orden = {}, []
    for i in salida:
        if i["modulo"] not in modulos:
            modulos[i["modulo"]] = []
            orden.append(i["modulo"])
        modulos[i["modulo"]].append(i["id"])
    if SIN_MODULO in orden:
        orden.remove(SIN_MODULO)
        orden.append(SIN_MODULO)
    decl = {}
    for t in TEMAS:
        if t not in v["declaraciones"]:
            decl[t] = {"rotulo": ROTULOS_TEMAS[t], "estado": "sin_respuesta", "ids": [], "confirmar": False}
        else:
            ids = []
            for x in v["declaraciones"][t]:
                if final(x) not in ids:
                    ids.append(final(x))
            ids.sort(key=lambda x: pos[x])
            decl[t] = {"rotulo": ROTULOS_TEMAS[t], "estado": "con_ids" if ids else "vacio", "ids": ids,
                       "confirmar": bool(ids)}   # el rótulo «Confirmar» (ROTULO_CONFIRMAR) lo muestra la hoja junto a cada ítem
    return {"items": salida, "modulos": [{"nombre": n, "ids": modulos[n]} for n in orden], "declaraciones": decl}


# ── Orquestación ──────────────────────────────────────────────────────────

def _cero_uso():
    return {"tokens_entrada": 0, "tokens_salida": 0, "tokens_cache_escritura": 0, "tokens_cache_lectura": 0}


def depurar(codigo: str, items: list[dict], proveedor, *, modelo: str | None = None, tope_usd: float | None = None,
            reloj=time.monotonic) -> dict:
    base = mensaje_usuario(codigo, items)   # valida código e ítems antes de gastar nada
    modelo = modelo or config.modelo_de(AGENTE)
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    sistema, esquema = texto_sistema(), esquema_salida()
    uso = {"modelo": modelo, "proveedor": getattr(proveedor, "nombre", "desconocido"),
           "version_prompt": versiones.huella_texto(sistema), "version_guia": None, **_cero_uso(), "modelo_respondio": None,
           "versiones": versiones_vigentes(), "costo_usd": 0.0, "latencia_ms": 0, "intentos": 0}
    inicio = reloj()
    antes = len(items)

    def sin_depurar(error, descartados=None):
        uso["costo_usd"] = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"],
                                            uso["tokens_cache_escritura"], uso["tokens_cache_lectura"])
        uso["latencia_ms"] = int((reloj() - inicio) * 1000)
        mensaje = {"lista_larga": MSG_LARGA, "tope": MSG_TOPE, "contrato": MSG_CONTRATO}.get(error, MSG_PROVEEDOR)
        return {"resultado": "sin_depurar", "items": [dict(i) for i in items], "modulos": [], "declaraciones": {},
                "agrupados": {"antes": antes, "despues": antes}, "descartados": descartados or {},
                "error": {"codigo": error, "mensaje": mensaje}, "uso": uso}

    if len(base) > config.DEPURACION_MAX_CAR:
        return sin_depurar("lista_larga")
    if tope_usd is not None and lector_lecturas.techo_usd(AGENTE, modelo, len(base)) > tope_usd + _EPS:
        return sin_depurar("tope")
    usuario, contrato_reintentado, conexion_reintentada, v = base, False, False, None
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
            if c == "conexion" and not conexion_reintentada:
                conexion_reintentada = True
                continue
            return sin_depurar(c)
        for campo in _cero_uso():
            uso[campo] += getattr(resp, campo)
        uso["modelo_respondio"] = resp.modelo_respondio or uso["modelo_respondio"]
        v = verificar(resp.texto, items)
        if v["forma_ok"]:
            break
        if contrato_reintentado:
            return sin_depurar("contrato")
        contrato_reintentado = True
        usuario = base + "\n\n" + _REINTENTO
    f = fusionar(items, v)
    uso["costo_usd"] = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"], uso["tokens_cache_escritura"],
                                        uso["tokens_cache_lectura"])
    uso["latencia_ms"] = int((reloj() - inicio) * 1000)
    return {"resultado": "depurado", "items": f["items"], "modulos": f["modulos"], "declaraciones": f["declaraciones"],
            "agrupados": {"antes": antes, "despues": len(f["items"])}, "descartados": v["descartados"], "error": None,
            "uso": uso}
