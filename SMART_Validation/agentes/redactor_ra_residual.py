"""Redactor del RA: segunda lectura de los residuales que bajan por un control citado.

Falla cerrada por construccion: al guardar la propuesta, todo residual que baja por un control queda en el inicial y marcado
(`recorte.motivo = "sin_segunda_lectura"`, con el valor propuesto). Solo una lectura que lo sostenga (el control, segun su fuente, impide o
detecta ESTE modo de falla, no es la funcion que falla, la fuente no dice que se pueda eludir, y trae una cita textual que esta en la fuente)
vuelve a bajarlo. Ademas cada dimension pide su «si» propio: impide ESTA falla (probabilidad) y la revela (deteccion). Un corte, el tope o una respuesta invalida dejan la marca. Lo que la persona elige despues en pantalla no pasa por aca.

Se lee toda fila con control citado, baje o no (salvo la que el codigo ya dio por circular). La respuesta queda en `campos["lectura"]`, atada
al texto del control. Si dice que el control revela la falla (con cita verificada, sin ser la misma funcion ni eludible), la deteccion residual
es 2 aunque el verbo del control no este en la lista, y una inicial de 2 pasa a 3.
Funciones puras salvo `verificar_lote` (una llamada, un reintento por forma invalida). Nada de este modulo registra ni copia texto en un error.
"""
import json
import os
import re
import time

from . import config, lector_lecturas, redactor_afirmaciones as af, redactor_base_almacen as alm, redactor_frs_modelo as fm
from . import redactor_ra_control as ctl, versiones

AGENTE = "redactor_ra_residual"
PENDIENTE = "sin_segunda_lectura"
EFECTOS = ("impide", "detecta", "impide_y_detecta", "ninguno")
CITA_MIN, CITA_MAX, FUENTE_MAX = 10, 200, 3000
_DIMENSIONES = (("Pres", "P", "impide"), ("Dres", "D", "detecta"))
ACTUA = ("si", "no", "no_aplica")
# por dimension: la pregunta sobre ESTA falla y el motivo si la respuesta no es «si»
_SOBRE_ESTA_FALLA = {"Pres": ("impide_esta_falla", "lectura_no_impide"), "Dres": ("revela_esta_falla", "lectura_no_revela")}
_CLAVES_FILA = frozenset(("id", "efecto", "misma_funcion", "eludible", "cita", "impide_esta_falla", "revela_esta_falla"))
_CAMPOS_USO = ("tokens_entrada", "tokens_salida", "tokens_cache_escritura", "tokens_cache_lectura")
_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_ra.residual.txt")
_DELIMITADOR = re.compile(r"<\s*/?\s*(lote|riesgo|peligro|control|fuente|valores)\b", re.IGNORECASE)


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def esquema_salida() -> dict:
    fila = {"type": "object",
            "properties": {"id": {"type": "string"}, "efecto": {"type": "string", "enum": list(EFECTOS)}, "misma_funcion": {"type": "boolean"},
                           "eludible": {"type": "boolean"}, "cita": {"type": "string"},
                           "impide_esta_falla": {"$ref": "#/$defs/actua"}, "revela_esta_falla": {"$ref": "#/$defs/actua"}},
            "required": sorted(_CLAVES_FILA), "additionalProperties": False}
    return {"type": "object", "properties": {"filas": {"type": "array", "items": {"$ref": "#/$defs/fila"}}}, "required": ["filas"],
            "additionalProperties": False, "$defs": {"fila": fila, "actua": {"type": "string", "enum": list(ACTUA)}}}


# ── la marca ─────────────────────────────────────────────────────────────

def pendiente(campos: dict) -> bool:
    r = (campos or {}).get("recorte")
    return isinstance(r, dict) and r.get("motivo") == PENDIENTE


def _circular(recorte) -> bool:
    r = recorte if isinstance(recorte, dict) else {}
    return "control_circular" in (r.get("motivo"), (r.get("previo") or {}).get("motivo"))


def marcar(campos: dict) -> dict:
    """Los `campos` de un riesgo con todo residual que baja por su control vuelto al inicial y lo propuesto anotado. Toda fila con control
    queda pendiente de lectura aunque no baje nada, salvo la circular o la que ya se leyo con ese control. Idempotente; si una
    fusion trajo un inicial mas alto, lo que queda por debajo vuelve a anotarse (nunca se pierde el valor mas alto propuesto)."""
    if not (campos.get("control") or pendiente(campos)):
        return campos
    anterior = campos.get("recorte")
    marca = dict(anterior) if pendiente(campos) else {}
    nuevos = dict(campos)
    for residual, inicial, _efecto in _DIMENSIONES:
        tope, actual, propuesto = campos[inicial + "_propuesta"], campos[residual + "_propuesta"], marca.get(residual)
        baja = actual if actual < tope else None
        candidatos = [v for v in (baja, propuesto) if v is not None and v < tope]
        if candidatos:
            marca[residual] = max(candidatos)
            nuevos[residual + "_propuesta"] = tope
    if not any(r in marca for r, _i, _e in _DIMENSIONES):
        if not campos.get("control") or _circular(anterior) or (campos.get("lectura") or {}).get("control") == ctl.huella_control(campos["control"]):
            return campos
    if not pendiente(campos) and isinstance(anterior, dict):
        marca["previo"] = anterior            # lo que ya habian recortado las reglas: se conserva
    nuevos["recorte"] = {**marca, "motivo": PENDIENTE}
    return nuevos


def _cita_verificada(voto: dict, fuente: str) -> bool:
    cita = af.norm(voto.get("cita"))
    return len(cita) >= CITA_MIN and cita in af.norm(fuente)


def anotar_lectura(campos: dict, voto, fuente: str, control: str, apto: bool = True) -> dict:
    """Los `campos` con la respuesta de la lectura de ese control (valores cerrados, sin texto) y, si sostiene que lo revela, la deteccion
    residual en 2. `apto`: el control esta citado y el codigo no lo da por circular."""
    if not isinstance(voto, dict) or not control:
        return campos
    opera = (apto and _cita_verificada(voto, fuente) and voto.get("misma_funcion") is False and voto.get("eludible") is False)
    nuevos = {**campos, "lectura": {"control": ctl.huella_control(control), "impide_esta_falla": str(voto.get("impide_esta_falla")),
                                    "revela_esta_falla": str(voto.get("revela_esta_falla")), "misma_funcion": voto.get("misma_funcion") is True,
                                    "impide": opera and voto.get("impide_esta_falla") == "si",
                                    "detecta": opera and voto.get("revela_esta_falla") == "si"}}
    return _bajar_por_lectura(nuevos) if nuevos["lectura"]["detecta"] else nuevos


def _bajar_por_lectura(campos: dict) -> dict:
    inicial, residual = campos["D_propuesta"], campos["Dres_propuesta"]
    if inicial < 2 or (inicial == 2 and residual < 2):      # ya baja por deteccion automatica
        return campos
    nuevos = dict(campos)
    if residual >= 2:
        nuevos["Dres_propuesta"] = 2
    if inicial == 2:        # el inicial no descontaba nada que la lectura no vea ahora como control: sin el, no se detecta
        nuevos["D_propuesta"] = 3
        nuevos["coherencia"] = (nuevos.get("coherencia") or []) + [{"c": "inicial_d_corregido", "D": inicial, "Dres": residual}]
    recorte = nuevos.pop("recorte", None)
    if recorte:             # la deteccion ya no esta recortada
        previo = {k: v for k, v in (recorte.get("previo") or {}).items() if k != "Dres"}
        resto = {k: v for k, v in recorte.items() if k not in ("Dres", "previo")}
        if not any(r in previo for r, _i, _e in _DIMENSIONES):
            previo = None
        if any(r in resto for r, _i, _e in _DIMENSIONES):
            nuevos["recorte"] = {**resto, **({"previo": previo} if previo else {})}
        elif previo:
            nuevos["recorte"] = previo
    return nuevos


def _motivo(voto, efecto: str, fuente: str):
    """None si la lectura sostiene la baja de esa dimension; si no, el motivo en codigo."""
    if not isinstance(voto, dict):
        return PENDIENTE
    if not _cita_verificada(voto, fuente):
        return "lectura_sin_cita"
    if voto.get("misma_funcion") is not False:
        return "lectura_misma_funcion"
    if voto.get("eludible") is not False:
        return "lectura_eludible"
    return None if voto.get("efecto") in (efecto, "impide_y_detecta") else "lectura_no_cubre"


def aplicar(campos: dict, voto, fuente: str, control: str | None = None, apto: bool = True) -> dict:
    """Los `campos` pendientes despues de la lectura: lo sostenido vuelve a lo propuesto; lo demas queda en el inicial con su motivo."""
    if not pendiente(campos):
        return campos
    marca, nuevos = campos["recorte"], {k: v for k, v in campos.items() if k != "recorte"}
    caidas, motivo = {}, None
    for residual, _inicial, efecto in _DIMENSIONES:
        if residual not in marca:
            continue
        falla = _motivo(voto, efecto, fuente)
        pregunta, sin_si = _SOBRE_ESTA_FALLA[residual]
        if falla is None and voto.get(pregunta) != "si":
            falla = sin_si
        if falla is None:
            nuevos[residual + "_propuesta"] = marca[residual]
        else:
            caidas[residual], motivo = marca[residual], motivo or falla
    previo = marca.get("previo")
    if caidas:
        nuevos["recorte"] = {"motivo": motivo, **caidas, **({"previo": previo} if previo else {})}
    elif previo:
        nuevos["recorte"] = previo
    return anotar_lectura(nuevos, voto, fuente, campos.get("control") if control is None else control, apto)


# ── el lote ──────────────────────────────────────────────────────────────

def _san(t) -> str:
    return _DELIMITADOR.sub(lambda m: "‹" + m.group(0)[1:], fm._san(t))


def fuente_de(fila: dict, paquete: dict) -> str:
    """Lo que dicen las fuentes del control, tal como lo ve el modelo (la cita que devuelva tiene que estar aca)."""
    return _san(" ".join(ctl.texto_del_origen(o, paquete) for o in ctl.origenes_vivos(fila, paquete)))[:FUENTE_MAX]


def armar_lote(filas: list, paquete: dict) -> dict:
    """{"items": [{"id", "fila_id", "fuente", "control", "apto"}], "mensaje"}. `filas`: riesgos pendientes de lectura."""
    items, partes = [], ["<lote>"]
    for n, f in enumerate(filas, 1):
        ident, c, fuente = f"r{n:02d}", f["campos"], fuente_de(f, paquete)
        propuesto = {r: c["recorte"].get(r, c[r + "_propuesta"]) for r, _i, _e in _DIMENSIONES}
        control = ((f.get("confirmado") or {}).get("campos") or {}).get("control") or c["control"]
        apto = ctl.control_citado(f, paquete) and not ctl.es_circular(f["texto"], control, ctl.textos_de_urs(c.get("urs"), paquete))
        items.append({"id": ident, "fila_id": f["id"], "fuente": fuente, "control": control, "apto": apto})
        partes.append(f'<riesgo id="{ident}">\n<peligro>{_san(f["texto"])}</peligro>\n<control>{_san(control)}</control>\n'
                      f'<fuente>{fuente}</fuente>\n<valores P="{int(c["P_propuesta"])}" D="{int(c["D_propuesta"])}" '
                      f'Pres="{int(propuesto["Pres"])}" Dres="{int(propuesto["Dres"])}"/>\n</riesgo>')
    partes.append("</lote>")
    return {"items": items, "mensaje": "\n".join(partes)}


def validar(lote: dict, texto):
    """{id: fila de la respuesta} o None si la respuesta no tiene la forma o los ids no son exactamente los del lote."""
    try:
        obj = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return None
    if not isinstance(obj, dict) or set(obj) != {"filas"} or not isinstance(obj["filas"], list):
        return None
    filas = obj["filas"]
    if any(not isinstance(f, dict) or set(f) != _CLAVES_FILA or not isinstance(f["id"], str) or f["efecto"] not in EFECTOS
           or not isinstance(f["misma_funcion"], bool) or not isinstance(f["eludible"], bool) or not isinstance(f["cita"], str)
           or len(f["cita"]) > 4 * CITA_MAX or f["impide_esta_falla"] not in ACTUA or f["revela_esta_falla"] not in ACTUA for f in filas):
        return None
    if sorted(f["id"] for f in filas) != sorted(i["id"] for i in lote["items"]):
        return None
    return {f["id"]: f for f in filas}


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.huella_texto(texto_sistema())}


def verificar_lote(lote: dict, proveedor, *, modelo: str, tope_usd: float | None = None, reloj=time.monotonic) -> dict:
    """Una llamada por lote y un solo reintento ante forma invalida. {"resultado": verificado|error_contrato|error_proveedor|tope,
    "veredictos": {id: fila}, "uso", "error": {"codigo"}|None}. Todo lo que no es «verificado» deja los veredictos vacios."""
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    sistema, esquema, usuario = texto_sistema(), esquema_salida(), lote["mensaje"]
    uso = {"modelo": modelo, "proveedor": getattr(proveedor, "nombre", "desconocido"), "version_prompt": versiones.huella_texto(sistema),
           "version_guia": None, **{c: 0 for c in _CAMPOS_USO}, "modelo_respondio": None, "versiones": versiones_vigentes(),
           "costo_usd": 0.0, "latencia_ms": 0, "intentos": 0}
    inicio = reloj()

    def cerrar(resultado, veredictos=None, error=None):
        uso["costo_usd"] = config.costo_usd(modelo, *(uso[c] for c in _CAMPOS_USO))
        uso["latencia_ms"] = int((reloj() - inicio) * 1000)
        return {"resultado": resultado, "veredictos": veredictos or {}, "uso": uso, "error": {"codigo": error} if error else None}

    if tope_usd is not None and lector_lecturas.techo_usd(AGENTE, modelo, len(usuario)) > tope_usd + 1e-9:
        return cerrar("tope", error="tope")
    while True:
        uso["intentos"] += 1
        try:
            resp = proveedor.pedir(sistema=sistema, usuario=usuario, esquema=esquema, modelo=modelo,
                                   max_tokens=config.MAX_TOKENS_SALIDA[AGENTE], esfuerzo=config.ESFUERZO_POR_AGENTE[AGENTE],
                                   espera_s=config.ESPERA_S_POR_AGENTE[AGENTE], reintentos=0)
        except Exception as e:      # noqa: BLE001 - la falla queda como codigo cerrado y el residual no baja
            for campo in _CAMPOS_USO:
                uso[campo] += int(getattr(e, campo, 0) or 0)
            c = getattr(e, "codigo", "otro")
            return cerrar("error_proveedor", error=c if isinstance(c, str) else "otro")
        for campo in _CAMPOS_USO:
            uso[campo] += getattr(resp, campo)
        uso["modelo_respondio"] = resp.modelo_respondio or uso["modelo_respondio"]
        veredictos = validar(lote, resp.texto)
        if veredictos is not None:
            return cerrar("verificado", veredictos)
        if uso["intentos"] >= lector_lecturas.INTENTOS_MAX:
            return cerrar("error_contrato", error="contrato")


def filas_pendientes(filas: list) -> list:
    """Los riesgos propuestos cuyo residual espera la lectura."""
    return [f for f in filas or [] if f.get("clase") == "riesgo" and f.get("estado") == "propuesto" and pendiente(alm.campos_vigentes_de(f))]
