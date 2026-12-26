"""Redactor del RA: coherencia de cada fila con su estado FINAL. El fundamento se escribe al redactar y despues el servidor puede cambiar la fila
(recorte del residual, control sumado, fusion, control circular, piso): este paso, el ultimo, marca en codigo las filas que cambiaron y le pide
al modelo una lectura por lotes. El modelo solo devuelve valores cerrados y un fundamento acotado; que se aplica lo decide este modulo:

- `inicial_descuenta` con D: la deteccion inicial pasa a 3 (sin controles nada lo detecta) y queda registrado; con P: solo un aviso.
- `deteccion_inicial`: una inicial 2 (o menor) solo se sostiene si la falla es `evidente` por si sola; con cualquier otra respuesta pasa a 3.
- `requisitos_ajenos`: el requisito sale de la fila solo si ella conserva otro y el que sale sigue con riesgo o exclusion en otra fila.
- la fila que cuelga solo de requisitos que delimitan el alcance o el entorno, con todos ellos declarados ajenos y sin brecha, contradiccion
  ni funcion critica, se descarta a la vista (recuperable) y el requisito que queda sin nada se excluye con el motivo fijo.
- `fundamento`: reemplaza al anterior (que se conserva) solo si pasa las validaciones de un fundamento de tanda y no afirma ni niega controles
  distintos de los de la fila; si no, queda el anterior con aviso.

Falla cerrada: sin la lectura, el guardado muestra `coherencia_no_realizada` (con su salida «guardar igual»).
Funciones puras salvo `verificar_lote` (una llamada, un reintento por forma invalida). Nada de este modulo registra ni copia texto en un error.
"""
import copy
import json
import os
import re
import time

from . import config, lector_descripcion as ld, lector_lecturas, redactor_afirmaciones as af, redactor_base_almacen as alm, redactor_frs_modelo as fm
from . import redactor_frs_urs as fu_urs, redactor_ra_consolidar as cons, redactor_ra_control as ctl, redactor_ra_infra as infra
from . import redactor_ra_pisos as pisos, redactor_ra_tandas as tr, versiones

AGENTE = "redactor_ra_coherencia"
PASO = "COHERENCIA"                  # la entrada del progreso del trabajo
DESCUENTA = ("ninguno", "P", "D", "P_y_D")
DETECCION = ("evidente", "por_revision", "no_se_nota", "no_aplica")      # como se notaria la falla sin ningun control
FUENTE_MAX = 1500
_CLAVES_FILA = frozenset(("id", "inicial_descuenta", "deteccion_inicial", "requisitos_ajenos", "fundamento"))
_CAMPOS_USO = ("tokens_entrada", "tokens_salida", "tokens_cache_escritura", "tokens_cache_lectura")
_VALORES = ("S", "P", "D", "Pres", "Dres")
_RUTA_PROMPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "redactor_ra.coherencia.txt")
_DELIMITADOR = re.compile(r"<\s*/?\s*(lote|riesgo|requisito|peligro|valores|control|fundamento|fuente)\b", re.IGNORECASE)


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def esquema_salida() -> dict:
    fila = {"type": "object",
            "properties": {"id": {"type": "string"}, "inicial_descuenta": {"type": "string", "enum": list(DESCUENTA)},
                           "deteccion_inicial": {"type": "string", "enum": list(DETECCION)},
                           "requisitos_ajenos": {"type": "array", "items": {"type": "string"}}, "fundamento": {"type": "string"}},
            "required": sorted(_CLAVES_FILA), "additionalProperties": False}
    return {"type": "object", "properties": {"filas": {"type": "array", "items": {"$ref": "#/$defs/fila"}}}, "required": ["filas"],
            "additionalProperties": False, "$defs": {"fila": fila}}


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.huella_texto(texto_sistema())}


# ── la marca de fila cambiada ────────────────────────────────────────────

def marcada(fila: dict, paquete: dict) -> bool:
    """La fila ya no es la que se redacto (S/P/D, residual, control u origenes), o quedo bajo el piso de su tema."""
    campos = fila.get("campos") or {}
    antes = campos.get("redactado")
    if antes and antes != ctl.huella_redaccion(campos, fila.get("origenes")):
        return True
    piso = pisos.piso_de(fila, paquete)
    return bool(piso and campos.get("S_propuesta", piso["piso"]) < piso["piso"])


def pendientes(filas: list, progreso: list) -> list:
    """Los riesgos propuestos que ninguna corrida anterior llego a leer."""
    leidas = {i for p in progreso or [] if p.get("tanda") == PASO for i in p.get("leidas") or []}
    return [f for f in filas or [] if f.get("clase") == "riesgo" and f.get("estado") == "propuesto" and f["id"] not in leidas]


# ── el pedido ────────────────────────────────────────────────────────────

def _san(t) -> str:
    return _DELIMITADOR.sub(lambda m: "‹" + m.group(0)[1:], fm._san(t))


def _attr(t) -> str:
    return re.sub(r'["<>&]', "", _san(t))


def _citas(fila: dict) -> list:
    """Las fuentes que la fila cita: las del control y las del peligro (sin los requisitos, que van aparte)."""
    out = [("control", o) for o in fila.get("origenes") or []]
    out += [("peligro", o) for o in alm.campos_vigentes_de(fila).get("origen_peligro") or [] if o.get("tipo") != "urs"]
    return out


def _texto_de_fuente(o: dict, paquete: dict) -> str:
    return ctl.texto_de_cita(o, paquete).strip()[:FUENTE_MAX]


def _bloque(rid: str, fila: dict, paquete: dict) -> str:
    c, por_id = alm.campos_vigentes_de(fila), fu_urs.por_id(paquete["urs"])
    piso = pisos.piso_de(fila, paquete)
    partes = [f'<riesgo id="{rid}" marcada="{"si" if marcada(fila, paquete) else "no"}" piso="{piso["piso"] if piso else ""}">']
    partes += [f'<requisito urs="{_attr(u)}">{_san((por_id.get(u) or {}).get("texto") or "")}</requisito>' for u in c.get("urs") or []]
    partes.append(f'<peligro>{_san(fila["texto"])}</peligro>')
    partes.append("<valores " + " ".join(f'{k}="{int(c[k + "_propuesta"])}"' for k in _VALORES) + "/>")
    partes.append(f'<control>{_san(c.get("control") or "")}</control>')
    partes.append(f'<fundamento>{_san(c.get("fundamento") or "")}</fundamento>')
    partes += [f'<fuente de="{rol}" tipo="{_attr(o.get("tipo"))}">{_san(_texto_de_fuente(o, paquete))}</fuente>'
               for rol, o in _citas(fila) if _texto_de_fuente(o, paquete)]
    partes.append("</riesgo>")
    return "\n".join(partes)


def armar_lote(filas: list, paquete: dict) -> dict:
    """{"items": [{"id", "fila_id"}], "mensaje"}."""
    items = [{"id": f"r{n:02d}", "fila_id": f["id"]} for n, f in enumerate(filas, 1)]
    bloques = [_bloque(i["id"], f, paquete) for i, f in zip(items, filas)]
    return {"items": items, "mensaje": "\n".join(["<lote>"] + bloques + ["</lote>"])}


def validar(lote: dict, texto):
    """{id: fila de la respuesta} o None si la respuesta no tiene la forma o los ids no son exactamente los del lote."""
    try:
        obj = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return None
    if not isinstance(obj, dict) or set(obj) != {"filas"} or not isinstance(obj["filas"], list):
        return None
    filas = obj["filas"]
    if any(not isinstance(f, dict) or set(f) != _CLAVES_FILA or not isinstance(f["id"], str) or f["inicial_descuenta"] not in DESCUENTA
           or f["deteccion_inicial"] not in DETECCION
           or not isinstance(f["requisitos_ajenos"], list) or len(f["requisitos_ajenos"]) > 10
           or not all(isinstance(u, str) and len(u) <= 20 for u in f["requisitos_ajenos"])
           or not isinstance(f["fundamento"], str) or len(f["fundamento"]) > 2000 for f in filas):
        return None
    if sorted(f["id"] for f in filas) != sorted(i["id"] for i in lote["items"]):
        return None
    return {f["id"]: f for f in filas}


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
        except Exception as e:      # noqa: BLE001 - la falla queda como codigo cerrado y el guardado lo muestra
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


# ── controles que un fundamento afirma o niega ───────────────────────────

_NIEGA_CONTROL = re.compile(r"\b(?:sin|ningun\w*|no (?:hay|existe\w*|se describe\w*|tiene|cuenta con))\s+(?:\w+\s+){0,2}?control(?:es)?\b")
_NIEGA_DETECCION = re.compile(r"\b(?:nada|nadie|ningun\w*(?:\s+\w+){0,2}?)\s+(?:(?:lo|la|los|las|se)\s+)?(?:\w+\s+){0,3}?(?:detect|revel|advierte|avisa|alert)\w*|"
                              r"\bno\s+se\s+detecta|\bno\s+(?:hay|existe\w*)\s+(?:revision|verificacion|deteccion|alerta|aviso)\b")
_NIEGA_PREVENCION = re.compile(r"\b(?:nada|nadie|ningun\w*(?:\s+\w+){0,2}?)\s+(?:(?:lo|la|los|las|se)\s+)?(?:\w+\s+){0,3}?(?:impid|imped|bloque|frena|evita)\w*|"
                               r"\bno\s+(?:se\s+)?(?:impide|bloquea)\b")
# mecanismos de control que un texto puede afirmar (raices sobre el texto normalizado)
_FAMILIAS = {nombre: re.compile(r"\b" + patron) for nombre, patron in (
    ("revision", r"revis(?:a|an|ado|ada|ion)\b"), ("verificacion", r"verific"), ("conciliacion", r"concili"), ("cotejo", r"cotej"),
    ("supervision", r"supervis(?:a|an|ado|ada|ion)\b"), ("auditoria", r"audit"), ("alerta", r"(?:alert|avis|notific)"),
    ("deteccion", r"detecta"), ("bloqueo", r"bloque"), ("impedimento", r"(?:impid|imped)"), ("restriccion", r"(?:restring|restrinj|restric)"),
    ("control", r"control(?:a|an|es)?\b"))}
# lo que la clausula «sin controles ...» dice es el riesgo inicial: no niega el control que la fila cita
_SIN_CONTROLES = re.compile(r"\bsin (?:ningun )?control(?:es)?\b\s*,?(?:(?!\b(?:pero|aunque)\b)[^.,;:])*")
_NEGACION = re.compile(r"\b(?:no|sin|ni|nunca|nada|nadie|ningun\w*)\b")


def _afirmadas(texto: str) -> set:
    """Los mecanismos que el texto afirma: lo que viene despues de una negacion y lo que describe la falla («si ... falla») no cuenta."""
    out = set()
    for clausula in re.split(r"[.;,:]|\b(?:pero|aunque|y)\b", texto):
        if re.search(r"\bfall\w+|^\s*(?:si|aunque)\b", clausula):
            continue
        m = _NEGACION.search(clausula)
        visto = clausula[:m.start()] if m else clausula
        out |= {nombre for nombre, rx in _FAMILIAS.items() if rx.search(visto)}
    return out


def contradice_controles(fundamento: str, *, peligro: str, control: str, fuentes: str, valores: dict) -> bool:
    """El fundamento afirma un control que la fila no tiene, o niega el que la fila cita (o la baja que hace). En la duda, True: queda el
    fundamento anterior, con aviso."""
    t = af.norm(fundamento)
    afirmadas = _afirmadas(t)
    if not control:
        return bool(afirmadas)
    negado = _SIN_CONTROLES.sub(" ", t)
    if _NIEGA_CONTROL.search(negado) or (valores["Dres"] < valores["D"] and _NIEGA_DETECCION.search(negado)) \
            or (valores["Pres"] < valores["P"] and _NIEGA_PREVENCION.search(negado)):
        return True
    base = af.norm(f"{control} . {fuentes}")
    preventivo, detectivo, automatico = ctl.tipos_de_control(control)
    permitidas = {nombre for nombre, rx in _FAMILIAS.items() if rx.search(base)} | {"control"}
    permitidas |= {"deteccion"} if detectivo or automatico else set()
    permitidas |= {"bloqueo", "impedimento", "restriccion"} if preventivo else set()
    return bool(afirmadas - permitidas)


# ── lo que hace el servidor ──────────────────────────────────────────────

def _fundamento_vale(texto: str, fila: dict, paquete: dict, plan: list) -> bool:
    """Las mismas validaciones que el fundamento de una tanda, mas los controles: solo los de la fila."""
    from . import redactor_ra_modelo as mod      # import local: el modelo importa este modulo
    if ld._tiene_control(texto) or not mod._dentro(texto, mod.LARGO_FUNDAMENTO):
        return False
    c = alm.campos_vigentes_de(fila)
    origenes = [o for _rol, o in _citas(fila) if ctl.origen_existe(o, paquete)]
    tanda = next((t for t in plan or [] if t["id"] == fila.get("tanda")), None)
    mostrado = mod.respaldo_del_mensaje(tanda, paquete) if tanda else ""
    mostrado += " " + " ".join(_texto_de_fuente(o, paquete) for _rol, o in _citas(fila))
    if mod._motivo_textos([texto], c["urs"], origenes, paquete, mostrado=mostrado):
        return False
    control = c.get("control") or ""
    fuentes = " ".join(_texto_de_fuente(o, paquete) for o in fila.get("origenes") or [])
    return not contradice_controles(texto, peligro=fila["texto"], control=control, fuentes=fuentes,
                                    valores={k: c[k + "_propuesta"] for k in _VALORES})


def _corregir_deteccion(fila: dict, campos: dict, paquete: dict):
    """La deteccion inicial ya descontaba un control: pasa a 3. El residual que no bajaba la sigue; el que bajaba por un control leido se
    conserva, sin pasar de lo que ese control permite."""
    antes, residual = campos["D_propuesta"], campos["Dres_propuesta"]
    leida = ctl.deteccion_leida(campos, campos.get("control") or "")
    campos["D_propuesta"] = 3
    if residual >= antes:
        campos["Dres_propuesta"] = 2 if leida else 3
    nueva = {**fila, "campos": campos, "confirmado": {}}
    if ctl.control_citado(nueva, paquete):
        valores = {"P": campos["P_propuesta"], "D": 3, "Pres": campos["Pres_propuesta"], "Dres": campos["Dres_propuesta"]}
        for clave, valor in ctl.residual_indebido(campos["control"], valores, True, False, leida).items():
            campos[clave + "_propuesta"] = valor
    return {"c": "inicial_d_corregido", "D": antes, "Dres": residual}


# lo que un fundamento dice cuando la falla se nota por si sola (texto normalizado, sin acentos)
_SE_NOTA = re.compile(r"\bse (?:nota|notaria|notara|veria|vera|advierte|advertiria|advertira)\b|\bse ve\b(?!\s+\w+[ai]d[oa]s?\b)|"
                      r"\bevidentes?\b|\ba (?:la|simple) vista\b")
_SOLO_SIN_CONTROLES = re.compile(r"\bsin (?:ningun )?control(?:es)?\b")       # habla del riesgo inicial: no niega que se note


def _afirma_que_se_nota(fundamento: str) -> bool:
    for clausula in re.split(r"[.;,:]|\b(?:pero|aunque)\b", _SOLO_SIN_CONTROLES.sub(" ", af.norm(fundamento))):
        m = _SE_NOTA.search(clausula)
        if m and not _NEGACION.search(clausula[:m.start()]):
            return True
    return False


def preparar(filas: list, paquete: dict) -> dict:
    """{fila_id: campos nuevos} de los riesgos propuestos con deteccion inicial 2 cuyo fundamento no dice que la falla se note por si sola:
    sin ese sustento la inicial es 3. Va antes de armar los lotes, asi la misma lectura reescribe el fundamento. La residual sube con ella
    salvo que la segunda lectura haya visto que el control revela la falla."""
    out = {}
    for fila in filas or []:
        if fila.get("clase") != "riesgo" or fila.get("estado") != "propuesto" or fila["campos"].get("D_propuesta") != 2 \
                or _afirma_que_se_nota(fila["campos"].get("fundamento") or ""):
            continue
        campos = copy.deepcopy(fila["campos"])
        aviso = {**_corregir_deteccion(fila, campos, paquete), "por": "sin_sustento"}      # no descontaba un control: falta el como
        campos["coherencia"] = (campos.get("coherencia") or []) + [aviso]
        out[fila["id"]] = campos
    return out


def con_inicial_corregida(fila: dict) -> bool:
    """La fila muestra el aviso de deteccion inicial corregida (por esta lectura, por el codigo o por la lectura de residuales)."""
    return any(a.get("c") == "inicial_d_corregido" for a in (fila.get("campos") or {}).get("coherencia") or [])


def _quitar_requisito(campos: dict, urs_id: str, fila: dict, vigentes: dict, filas: list, paquete: dict) -> bool:
    """Sale de la fila solo si ella conserva otro requisito (y otra cita del peligro), el que sale sigue con riesgo o exclusion en otra y la
    fila no pierde ni baja el piso de severidad de su tema. A un requisito de criticidad alta que pide una funcion solo lo cubre otro riesgo,
    no una exclusion."""
    fid = fila["id"]
    resto = [u for u in campos["urs"] if u != urs_id]
    antes, despues = pisos.piso_de({**fila, "campos": campos}, paquete), pisos.piso_de({**fila, "campos": {**campos, "urs": resto}}, paquete)
    if antes and (not despues or despues["piso"] < antes["piso"]):
        return False
    citas = campos.get("origen_peligro") or []
    quedan = [o for o in citas if o != {"tipo": "urs", "ref": urs_id}]
    requisito = fu_urs.por_id(paquete["urs"]).get(urs_id) or {}
    pide_riesgo = requisito.get("criticidad") in cons.CRITICIDAD_ALTA and not infra.delimita_alcance(requisito)
    cubierto = any(f["id"] != fid and f.get("estado") != "descartado" and urs_id in (vigentes.get(f["id"], f["campos"]).get("urs") or [])
                   and (not pide_riesgo or f.get("clase") == "riesgo")
                   for f in filas)
    if not resto or not cubierto or (citas and not quedan):
        return False
    campos["urs"] = resto
    if citas:
        campos["origen_peligro"] = quedan
    return True


def _sobre_alcance(campos: dict, ajenos: list, paquete: dict) -> bool:
    """El riesgo describe como falla del sistema algo ajeno a un limite de alcance o de entorno, y nada mas lo sostiene."""
    if campos.get("gap") or campos.get("contradiccion") or campos.get("fc"):
        return False
    return infra.cuelga_solo_de_delimitacion(campos.get("urs"), paquete) and set(campos["urs"]) <= set(ajenos)


def _exclusiones_de_alcance(filas: list, descartar: list, cambios: dict, paquete: dict) -> list:
    """Las exclusiones con el motivo fijo de los requisitos que, al descartar esas filas, quedan sin riesgo ni exclusion."""
    from . import redactor_ra_modelo as mod      # import local: el modelo importa este modulo
    cubiertos = {u for f in filas if f.get("estado") != "descartado" and f["id"] not in descartar
                 for u in (cambios.get(f["id"]) or f["campos"]).get("urs") or []}
    out = []
    for fila in filas:
        if fila["id"] not in descartar:
            continue
        for urs_id in fila["campos"]["urs"]:
            if urs_id not in cubiertos:
                cubiertos.add(urs_id)
                out.append(mod._item_exclusion({"urs": [urs_id], "motivo": infra.MOTIVO_SOLO_DELIMITA},
                                               {"id": fila["tanda"], "grupo": fila.get("grupo")}))
    return out


def aplicar(filas: list, lote: dict, veredictos: dict, paquete: dict, plan: list = ()) -> dict:
    """Determinista. Devuelve {"campos": {fila_id: campos nuevos}, "descartar": [fila_id], "excluir": [items de exclusion], "informe":
    {"reescritos", "corregidos", "avisos": {codigo: n}}}. Solo cambia filas todavia propuestas."""
    por_id = {f["id"]: f for f in filas}
    cambios, avisos, descartar = {}, {}, []
    for item in lote["items"]:
        fila, voto = por_id.get(item["fila_id"]), veredictos.get(item["id"])
        if not fila or fila.get("estado") != "propuesto" or voto is None:
            continue
        if _sobre_alcance(fila["campos"], voto["requisitos_ajenos"], paquete):
            descartar.append(fila["id"])
            continue
        campos = copy.deepcopy(fila["campos"])
        nuevos = []
        antes = {a["c"] for a in campos.get("coherencia") or []}       # lo que el codigo ya corrigio antes de esta lectura
        descuenta, corregida = voto["inicial_descuenta"], "inicial_d_corregido" in antes
        if descuenta in ("D", "P_y_D") and campos["D_propuesta"] < 3:
            nuevos.append(_corregir_deteccion(fila, campos, paquete))
            corregida = True
        deteccion = voto["deteccion_inicial"]
        if campos["D_propuesta"] < 3 and deteccion != "evidente":       # las palabras de `preparar` son la primera barrera; decide la lectura
            por = "por_revision" if deteccion == "por_revision" else "sin_sustento"
            nuevos.append({**_corregir_deteccion(fila, campos, paquete), "por": por})
            corregida = True
        if descuenta in ("P", "P_y_D") and campos["P_propuesta"] < 3:
            nuevos.append({"c": "inicial_p_descontado"})
        for urs_id in dict.fromkeys(voto["requisitos_ajenos"]):
            if urs_id not in campos["urs"]:
                continue
            quitado = _quitar_requisito(campos, urs_id, fila, cambios, filas, paquete)
            nuevos.append({"c": "requisito_quitado" if quitado else "requisito_ajeno", "urs": urs_id})
        texto, anterior = " ".join(voto["fundamento"].split()), campos["fundamento"]
        if texto and texto != anterior:
            if _fundamento_vale(texto, {**fila, "campos": campos}, paquete, plan):
                campos["fundamento_previo"], campos["fundamento"] = anterior, texto
                nuevos.append({"c": "fundamento_reescrito"})
            else:
                nuevos.append({"c": "fundamento_desactualizado"})
        elif corregida or (campos.get("control_considerado") and not campos.get("control")
                           and contradice_controles(anterior, peligro=fila["texto"], control="", fuentes="",
                                                    valores={k: campos[k + "_propuesta"] for k in _VALORES})):
            # el valor cambio despues de la lectura, o el texto sigue hablando de un control retirado, y no hay texto nuevo
            nuevos.append({"c": "fundamento_desactualizado"})
        if not nuevos:
            continue
        campos["coherencia"] = (campos.get("coherencia") or []) + nuevos
        cambios[fila["id"]] = campos
        for a in nuevos:
            avisos[a["c"]] = avisos.get(a["c"], 0) + 1
    return {"campos": cambios, "descartar": descartar, "excluir": _exclusiones_de_alcance(filas, descartar, cambios, paquete),
            "informe": {"reescritos": avisos.get("fundamento_reescrito", 0),
                                           "corregidos": avisos.get("inicial_d_corregido", 0), "avisos": avisos}}


# ── el guardado ──────────────────────────────────────────────────────────

def entrada(progreso: list):
    return next((p for p in reversed(progreso or []) if p.get("tanda") == PASO), None)


def hecha(progreso: list) -> bool:
    return (entrada(progreso) or {}).get("resultado") == "leida"


def hallazgos(trabajo: dict, items: list) -> list:
    """[(codigo, donde)] que este paso suma a la autoverificacion del guardado. Tiene la salida «guardar igual»."""
    return [] if hecha((trabajo or {}).get("progreso")) else [("coherencia_no_realizada", "0")]
