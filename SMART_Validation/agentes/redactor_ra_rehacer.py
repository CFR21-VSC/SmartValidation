"""Redactor del RA: lo que se rehace de lo que la consolidacion senala. Una exclusion senalada vuelve a una tanda de repesca dirigida (el
requisito necesita un riesgo propio); un control real que una fila ignora se juzga con la lectura de residuales y, si se sostiene, lo escribe
el codigo en la fila. El modelo no escribe texto en ninguno de los dos casos fuera de lo que ya pasa por la verificacion de una tanda.
Funciones puras (las llamadas, la reserva y la base son del trabajador). Ninguna registra ni copia texto en un error.
"""
import copy

from . import config, redactor_base_almacen as alm, redactor_frs_tandas as frs_ta, redactor_ra_cobertura as cob, redactor_ra_control as ctl, redactor_ra_residual as res

MOTIVO_DIRIGIDA = "lectura_exclusion"
MOTIVO_BLOQUEO = "bloqueo_sin_riesgo"
_DIMENSIONES = (("Pres", "P", "impide"), ("Dres", "D", "detecta"))


def _urs(fila: dict) -> list:
    return [u for u in alm.campos_vigentes_de(fila).get("urs") or [] if isinstance(u, str)]


def senalada(fila: dict) -> bool:
    return any(a.get("c") == "exclusion_indebida" for a in (fila.get("campos") or {}).get("consolidacion") or [])


# ── A: la exclusion senalada ─────────────────────────────────────────────

def exclusiones_de(filas: list, urs_id: str) -> list:
    """Las exclusiones todavia propuestas y senaladas que traen ese requisito."""
    return [f for f in filas or [] if f.get("clase") == "exclusion" and f.get("estado") == "propuesto" and urs_id in _urs(f) and senalada(f)]


def filas_con_riesgo(filas: list, urs_id: str) -> set:
    return {f["id"] for f in filas or [] if f.get("clase") == "riesgo" and f.get("estado") != "descartado" and urs_id in _urs(f)}


def tanda_dirigida(urs_id: str, paquete: dict, plan: list, ya_cubierto: bool, motivo: str = MOTIVO_DIRIGIDA) -> dict:
    """Una tanda de repesca para ese requisito solo, marcada: la corre la consolidacion, no el bucle de tandas."""
    (tanda,) = frs_ta.repesca([{"id": urs_id}], paquete, plan)
    return {**tanda, "ronda": 1, "sin_marcadores": True, "dirigida": True, "motivos": {urs_id: [motivo]},
            "cubiertos": [urs_id] if ya_cubierto else []}


def campos_sin_la_exclusion(fila: dict, urs_id: str, quedan_senalados: set):
    """None si la exclusion se queda sin requisitos (se descarta); si no, sus campos sin ese requisito (y sin el aviso, si ningun otro
    requisito suyo sigue senalado)."""
    resto = [u for u in fila["campos"]["urs"] if u != urs_id]
    if not resto:
        return None
    campos = {**fila["campos"], "urs": resto}
    if not quedan_senalados & set(resto):
        campos["consolidacion"] = [a for a in campos.get("consolidacion") or [] if a.get("c") != "exclusion_indebida"]
    return campos


# ── el requisito critico que manda impedir algo y no tiene el riesgo de que no actue ──────

def bloqueos_a_pedir(filas: list, paquete: dict, entrada: dict) -> list:
    """Los que faltan y todavia no se pidieron, hasta lo que queda del cupo de repescas dirigidas (el mismo que ya deja lugar el maximo
    confirmado: lo que no entra queda como hallazgo al guardar)."""
    riesgos = [(_urs(f), [f.get("texto"), f.get("texto_original")]) for f in filas or []
               if f.get("clase") == "riesgo" and f.get("estado") != "descartado"]
    pedidos = {b["urs"] for b in entrada.get("bloqueos") or []}
    usados = len(pedidos) + sum(1 for x in entrada.get("exclusiones") or [] if x.get("r") in ("riesgo_redactado", "sin_riesgo_valido"))
    return [u for u in cob.bloqueos_sin_riesgo(riesgos, paquete) if u not in pedidos][:max(0, config.RA_REHACER_TANDAS - usados)]


# ── B: el control que la fila ignora ─────────────────────────────────────

def controles_pendientes(filas: list) -> list:
    """[(fila_id, aviso)] de los controles senalados con su fuente, todavia sin leer, en riesgos propuestos cuyo residual no espera otra
    lectura."""
    return [(f["id"], a) for f in filas or []
            if f.get("clase") == "riesgo" and f.get("estado") == "propuesto" and not res.pendiente(f.get("campos") or {})
            for a in (f.get("campos") or {}).get("consolidacion") or []
            if a.get("c") == "control_no_aprovechado" and a.get("origen") and not a.get("leido")]


def para_leer(fila: dict, aviso: dict) -> dict:
    """La fila tal como la juzga la lectura de residuales: con la cita como control y esa fuente sola."""
    c = {k: v for k, v in fila["campos"].items() if k != "recorte"}
    c["control"] = aviso["cita"]
    c["recorte"] = {"motivo": res.PENDIENTE, **{r: max(1, c[r + "_propuesta"] - 1) for r, _i, _e in _DIMENSIONES}}
    return {**fila, "origenes": [dict(aviso["origen"])], "campos": c, "confirmado": {}}


def _reemplazar_aviso(campos: dict, aviso: dict, nuevo=None) -> dict:
    avisos = [nuevo if a == aviso else a for a in campos.get("consolidacion") or []]
    return {**campos, "consolidacion": [a for a in avisos if a is not None]}


def considerar(campos: dict, control: str, origenes: list, motivo: str) -> dict:
    """Los `campos` con ese control anotado como mirado y no contado: la persona lo ve con su fuente y puede volver a escribirlo."""
    entrada = {"control": control, "origenes": [dict(o) for o in origenes], "motivo": motivo}
    previos = campos.get("control_considerado") or []
    return campos if entrada in previos else {**campos, "control_considerado": previos + [entrada]}


# ── C: el control que la cadena ya juzgo inoperante ──────────────────────

_MISMA_FUNCION = frozenset(("control_circular", "lectura_misma_funcion"))
_NO_ALCANZA = frozenset(("lectura_no_cubre", "lectura_no_revela", "lectura_no_impide"))


def retirar_inoperante(fila: dict):
    """(campos, origenes) sin el control, o None si la fila se queda como esta. Solo una fila propuesta, con control del modelo, en la que
    ningun residual baja y que la cadena juzgo inoperante: el codigo (circular), la consolidacion (circular) o la segunda lectura. Si la
    lectura de ese mismo control vio que impide o revela la falla, se queda (salvo que sea circular)."""
    campos = fila.get("campos") or {}
    control = campos.get("control") or ""
    if (fila.get("clase") != "riesgo" or fila.get("estado") != "propuesto" or not control
            or "control" in ((fila.get("confirmado") or {}).get("campos") or {})
            or any(campos[r + "_propuesta"] < campos[i + "_propuesta"] for r, i, _e in _DIMENSIONES)):
        return None
    recorte = campos.get("recorte") or {}
    motivos = {recorte.get("motivo"), (recorte.get("previo") or {}).get("motivo")}
    avisos = {a.get("c") for a in campos.get("consolidacion") or []}
    lectura = campos.get("lectura") or {}
    if lectura.get("control") != ctl.huella_control(control):
        lectura = {}
    misma = bool(motivos & _MISMA_FUNCION) or "circular" in avisos or lectura.get("misma_funcion") is True
    if not misma:
        if lectura.get("impide") or lectura.get("detecta"):
            return None
        niega = bool(lectura) and lectura.get("impide_esta_falla") != "si" and lectura.get("revela_esta_falla") != "si"
        # tras sumarse otro control, el recorte anterior habla del texto viejo: solo cuenta la lectura del texto de ahora
        if not (niega or (motivos & _NO_ALCANZA and "control_sumado" not in avisos)):
            return None
    nuevos = considerar(campos, control, fila.get("origenes") or [], "misma_funcion" if misma else "no_alcanza")
    return {**nuevos, "control": "", "respaldo_residual": "ninguno"}, []


def aplicar_control(fila: dict, aviso: dict, voto, fuente: str, paquete: dict) -> tuple:
    """(campos, origenes|None, resultado). `sumado`: el control queda escrito y baja solo lo que la lectura y los verbos permiten.
    `sin_efecto`: la fila no cambia y el aviso se retira. `sin_lectura` / `sin_respaldo` / `sin_lugar`: queda el aviso (marcado leido)."""
    campos, cita = fila["campos"], aviso["cita"]
    quieto = lambda r: (_reemplazar_aviso(campos, aviso, {**aviso, "leido": True}), None, r)      # noqa: E731
    sin_efecto = (considerar(_reemplazar_aviso(campos, aviso), cita, [aviso["origen"]], "no_alcanza"), None, "sin_efecto")
    if not isinstance(voto, dict):
        return quieto("sin_lectura")
    if voto.get("efecto") == "ninguno" or voto.get("misma_funcion") is not False:
        return sin_efecto
    if voto.get("impide_esta_falla") != "si" and voto.get("revela_esta_falla") != "si":
        return sin_efecto
    if ctl.es_circular(fila["texto"], cita, ctl.textos_de_urs(campos["urs"], paquete)):
        return sin_efecto
    if res.aplicar(para_leer(fila, aviso)["campos"], voto, fuente).get("recorte", {}).get("motivo") == "lectura_sin_cita":
        return quieto("sin_lectura")
    anterior = campos.get("control") or ""
    texto = f"{anterior.rstrip('. ')}. {cita}" if anterior else cita
    origenes = [dict(o) for o in fila.get("origenes") or []] if anterior else []
    if aviso["origen"] not in origenes:
        origenes.append(dict(aviso["origen"]))
    if len(texto) > 300 or len(origenes) > ctl.CITAS_FILA_MAX:
        return quieto("sin_lugar")
    nuevos = {**campos, "control": texto, "respaldo_residual": "control"}
    if ctl.motivo_control({**fila, "origenes": origenes, "campos": nuevos, "confirmado": {}}, paquete) is not None:
        return quieto("sin_respaldo")
    # las mismas reglas de la segunda lectura (cita, misma funcion, eludible, efecto) y despues los verbos del control
    leidos = res.aplicar(para_leer(fila, aviso)["campos"], voto, fuente)
    bajas = {r: leidos[r + "_propuesta"] for r, _i, _e in _DIMENSIONES if leidos[r + "_propuesta"] < campos[r + "_propuesta"]}
    valores = {"P": campos["P_propuesta"], "D": campos["D_propuesta"], "Pres": bajas.get("Pres", campos["P_propuesta"]),
               "Dres": bajas.get("Dres", campos["D_propuesta"])}
    indebido = ctl.residual_indebido(cita, valores, True, False)
    cambiadas = set()
    for r in bajas:
        valor = min(campos[r + "_propuesta"], indebido.get(r, bajas[r]))
        if valor < campos[r + "_propuesta"]:
            nuevos[r + "_propuesta"] = valor
            cambiadas.add(r)
    recorte = copy.deepcopy(nuevos.get("recorte"))
    if recorte and cambiadas:        # lo que antes no se habia dejado bajar ya no describe lo que quedo
        for parte in (recorte, recorte.get("previo") or {}):
            for r in cambiadas:
                parte.pop(r, None)
        if any(r in recorte for r, _i, _e in _DIMENSIONES):
            nuevos["recorte"] = recorte
        else:
            nuevos.pop("recorte")
    nuevos = res.anotar_lectura(nuevos, voto, fuente, texto)       # si lo revela, la deteccion baja aunque su verbo no este en la lista
    nuevo = {"c": "control_sumado", "fuente": aviso["fuente"], "cita": cita}
    return _reemplazar_aviso(nuevos, aviso, nuevo), origenes, "sumado"
