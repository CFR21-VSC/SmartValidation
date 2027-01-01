"""Autoverificacion del RA: lo que este tipo declara a la base comun (redactor_base_autoverificar). Todo se recalcula desde el RA armado
(las filas de la matriz FMEA tal como quedaron) y desde el URS y el HLRA GUARDADOS del proyecto; este modulo no usa las cuentas con que el
armador calculo cada dato (el nivel y el residual se vuelven a sacar con la escala unica del motor, `riesgo.clasificar_riesgo`).

Controles (codigo -> donde): peligro con terminos que no estan en las fuentes que cita ni en sus URS (`premisa_sin_fuente`, id RA-NNN); contradiccion marcada sin citas de dos documentos distintos (`contradiccion_un_solo_lado`, id RA-NNN); requisito en alcance sin riesgo ni exclusion escrita (`urs_sin_riesgo`, id URS), requisito de un tema con piso cerrado con una exclusion (`exclusion_con_piso`, id URS), riesgo con un URS que no esta
en alcance o fuera de 1 a 3 (`riesgo_urs_invalido`), severidad bajo el piso fijo (`severidad_bajo_piso`), severidad que contradice una
funcion critica del HLRA o un HLRA ALTO sin ningun riesgo ALTO (`severidad_contradice_hlra`, `hlra_alto_sin_riesgo_alto`), control sin la
fuente que lo respalda, aunque la persona lo haya editado (`control_sin_fuente`), residual que baja sin control citado ni mitigacion
aceptada (`residual_sin_control`) o mas de lo que permite el tipo de control (`residual_no_corresponde_al_control`: la probabilidad pide un
control preventivo, la deteccion uno detectivo, y deteccion 1 un aviso automatico; el inicial es sin controles y no pide ninguno), residual que baja
apoyado en la misma funcion cuya falla describe el peligro (`control_circular`), mitigacion que cita un caso, un procedimiento o un requisito que no existe (`mitigacion_ref_inexistente`), mitigacion que deriva una
averiguacion al proveedor del sistema, que no la entrega (`mitigacion_deriva_al_proveedor`, id RA-NNN; si ademas cita algo inexistente manda lo
anterior; relaciones como un acuerdo de servicio, la calificacion, la auditoria, el soporte o pedir una correccion no cuentan),
residual mayor que el inicial o RR mal calculado (`residual_mayor_que_inicial`, `rr_calculo`), residual esperado con la mitigacion
propuesta que no coincide con el recalculado, que falta o que sobra (`esperado_calculo`, sin correccion; corresponde solo a una mitigacion escrita
que no baja el residual), matriz plana (`aplanamiento`) y los ids
RA-NNN (duplicados, secuencia desde el inventario, ids asignados sin fila o filas sin id asignado). `donde` es siempre un id (RA-NNN, URS) o
«0»: nunca texto del documento. Toda brecha del HLRA y todo punto
abierto del URS queda vinculado a un riesgo (`brecha_sin_riesgo`, id). Un URS sin ningun requisito de registro de auditoria se informa
(`sin_registro_de_auditoria`); riesgos que no cumplen el criterio de aceptacion que el documento declara (BAJO se acepta, MEDIO al verificar su
mitigacion en OQ, ALTO no): residual MEDIO sin mitigacion, o en ALTO aun con ella (`criterio_de_aceptacion_incumplido`); la cantidad y los ids
que el texto da por grupo de aceptacion se recalculan (`rr_pendientes_total`) y riesgos de RI ALTO sin control ni mitigacion (`riesgo_alto_sin_control_ni_mitigacion`), los dos
informativos, con los ids (a lo sumo MAX_IDS y el resto en «_resto»); un requisito CRITICO que manda impedir algo sin el riesgo de que no actue, `bloqueo_sin_riesgo` (id URS). Una exclusion no se sostiene sobre un requisito con riesgos, de roles o permisos, o «al
IRA» sin ser de copia de seguridad ni de infraestructura (`exclusion_indebida`, id URS). Una excepcion al calcular un control es `autoverificacion_fallo` en su «donde», nunca un salto silencioso.

Las correcciones son pasos ("item", fila_id, clave, valor) con un valor cerrado (un entero, una lista de ids de URS, vaciar un campo o la
mitigacion con su arranque «Confirmar con el proveedor» llevado al manual o a la prueba OQ) que
`corregir_item` vuelve a calcular con el paquete del propio proyecto: solo vale lo que el codigo recalcula, nunca una severidad menor ni un
residual menor. Los controles de juicio (contradiccion con el HLRA, aplanamiento) no proponen correccion.
"""
import functools
import json
import re
import types

from .redactor_base_autoverificar import Afirmacion, Declaracion, generico, riesgo
from . import redactor_afirmaciones as _af
from . import redactor_base_almacen as alm
from . import redactor_base_autoverificar as _ab
from . import redactor_ra_citas as citas
from . import redactor_frs_urs as _fu_urs
from . import redactor_ra_cobertura as cob
from . import redactor_ra_control as ctl
from . import redactor_ra_infra as infra
from . import redactor_ra_modelo as mod
from . import redactor_ra_pisos as pisos
from . import redactor_ra_tandas as tr
from . import redactor_ra_textos as tx
from . import redactor_urs_fuentes as _fu

# Campos de `campos` que escribe el modelo (texto libre que se verifica contra las fuentes) y los que no (los calcula el codigo o son listas
# cerradas). Todo campo o propiedad del esquema tiene que estar en una de las dos listas (o ser estructura): lo exige tests/test_redactor_terminos_campos.py.
CAMPOS_TEXTO = frozenset(("peligro", "control", "mitigacion", "fundamento", "motivo"))
CAMPOS_NO_TEXTO = frozenset(("origen_peligro", "contradiccion", "urs", "S", "P", "D", "Pres", "Dres", "S_propuesta", "P_propuesta", "D_propuesta", "Pres_propuesta", "Dres_propuesta",
                             "respaldo_residual", "gap", "fc", "marcador", "recorte", "redactado", "coherencia", "fundamento_previo", "lectura", "control_considerado"))
CLAVES_DE_ESTRUCTURA = frozenset(("riesgos", "exclusiones", "origenes", "tipo", "ref"))

URS_MAX = 3
UMBRAL_PLANO = 0.7
MIN_PARA_JUZGAR = 5
MAX_IDS = 100
_NADA = object()            # «no hay un valor correcto que proponer»
_RE_ID_RA = re.compile(r"RA-\d{3,4}")
_RE_TC = re.compile(r"(?<![A-Za-z0-9])TC-(?:IQ|OQ|PQ)-\d{2,4}(?![A-Za-z0-9])")
_RE_FRS = re.compile(r"(?<![A-Za-z0-9])FRS(?:-IF)?-\d{2,4}(?![A-Za-z0-9])")
_RE_SOP = re.compile(r"(?<![A-Za-z0-9-])SOP-[A-Z0-9]+(?:-[A-Z0-9]+)*(?![A-Za-z0-9-])")
# Las frases de cada grupo de aceptacion (la cantidad y el total; los ids van despues de los dos puntos, ver `_RE_LOS_IDS`).
_RE_LOS_IDS = r"[^:]*: (.*)$"
_RE_GRUPOS = {g: r"^(\d+) de los (\d+) riesgos " + frase for g, frase in (
    ("aceptado", "se aceptan con RR BAJO"), ("al_verificar", "se aceptan cuando su mitigación se verifique"),
    ("falta_mitigacion", "quedan con RR MEDIO sin mitigación registrada"), ("no_aceptado", "no se aceptan, porque siguen en ALTO"))}
TITULO_EXCLUSIONES = "REQUISITOS SIN RIESGO FUNCIONAL"


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _txt(c) -> str:
    return generico()._texto_celda(c)


# ── lo que dice el item (para los pasos y para ubicar la correccion) ─────────────────────────────

def _vig(item: dict, clave: str) -> str:
    """Control o mitigacion tal como valen hoy (lo propuesto con lo que la persona corrigio por encima), sin espacios de borde."""
    v = alm.campos_vigentes_de(item).get(clave)
    return v.strip() if isinstance(v, str) else ""


def _valores(item: dict) -> dict:
    conf = item.get("confirmado") if isinstance(item.get("confirmado"), dict) else {}
    campos = item.get("campos") if isinstance(item.get("campos"), dict) else {}
    return {k: conf[k] if conf.get(k) is not None else campos.get(k + "_propuesta") for k in ("S", "P", "D", "Pres", "Dres")}


_citado = ctl.control_citado       # la misma definicion que usa el calculo (modulo hoja: este modulo no importa el calculo ni el armado)


def _mit_aceptada(item: dict) -> bool:
    return (item.get("confirmado") or {}).get("mitigacion") == "aceptada" and bool(_vig(item, "mitigacion"))


def _refs_inexistentes(texto: str, paquete: dict) -> list:
    """Casos de prueba, procedimientos y requisitos FRS que el texto cita y no existen: al redactar el RA todavia no hay casos de prueba."""
    t = str(texto or "").upper()
    frs = {str(r.get("id") or "").upper() for r in (paquete.get("frs") or {}).get("requisitos") or []}
    sop = {str(d.get("codigo") or "").upper() for d in paquete.get("documentos") or []}
    return (list(dict.fromkeys(_RE_TC.findall(t))) + [x for x in dict.fromkeys(_RE_FRS.findall(t)) if x not in frs]
            + [x for x in dict.fromkeys(_RE_SOP.findall(t)) if x not in sop])


# ── averiguaciones que se derivan al proveedor ───────────────────────────────────────────────────
# Se buscan sobre el texto normalizado (`_af.norm`) y dentro de una misma clausula. En la duda, no se marca.

_PROVEEDOR = r"(?:proveedor|fabricante|vendor|desarrollador)\b"
# «proveedor de insumos» no es el del sistema
_DEL_SISTEMA = r"(?! de (?!l (?:sistema|software)\b))(?: del (?:sistema|software)\b)?"
_A_QUIEN = r"(?:con|al|a|del) (?:(?:el|la|los|un|su|sus) )?" + _PROVEEDOR + _DEL_SISTEMA
_AVERIGUAR = (r"\b(?:confirm(?:ar|e|en|a|an|ando)|consult(?:ar|e|en|a|an|ando)|pregunt(?:ar|e|en|a|an|ando)|averigu(?:ar|e|en|a|an|ando)|"
              r"aclar(?:ar|e|en|a|an|ando))(?:le)?\b")
_PEDIR = r"\b(?:pedir|pide|piden|pida|pidan|solicit(?:ar|e|en|a|an|ando)|requerir|requiera|requieran)(?:le)?\b"
_INFO = r"(?:informacion|documentacion|especificacion|detalle|explicacion|descripcion|logica|algoritmo|formula|regla)(?:es|s)?\b"
_ART = r"(?:(?:el|la|los|las|un|una|su|sus|mas|cada|toda|todo|correspondiente|por escrito) )*"
_OBJETO_INFO = _ART + _INFO + r"(?: (?:de|del|sobre) " + _ART + r"\w+){0,3}"
# lo que se le puede pedir o confirmar al proveedor sin que sea una averiguacion sobre como funciona el sistema
_RELACION = (r"(?! ?,? ?(?:(?:que|si|sobre|por) )?" + _ART + r"(?:(?:fecha|plazo|alcance|vigencia|condiciones) (?:de |del )?" + _ART + r")?"
             r"(?:acuerdo|contrat|sla\b|soporte|calificacion|evaluacion|capacitacion|correccion|parche|actualizacion|version|nuevas? version|"
             r"cambio|ajuste|modificacion|presupuesto|cotizacion|visita|auditoria (?:al|del) |fecha\b|ante\b|en caso de\b))")
_RE_DERIVA = tuple(re.compile(p) for p in (
    _AVERIGUAR + r" (?:" + _OBJETO_INFO + r" (?=(?:con|al) ))?" + _A_QUIEN + _RELACION,
    _PEDIR + r" " + _A_QUIEN + r" (?:que (?:nos )?\w+ )?(?=" + _ART + _INFO + r")",
    _PEDIR + r" " + _OBJETO_INFO + r" (?:al|a) (?:(?:el|la|su) )?" + _PROVEEDOR + _DEL_SISTEMA,
    r"\bque (?:el |la |su )?" + _PROVEEDOR + _DEL_SISTEMA + r" (?:nos )?(?:(?:confirme|informe|aclare|explique)\b" + _RELACION
    + r"|entregue (?=" + _ART + _INFO + r"))",
))
# antes del verbo: si la clausula habla de acordar o contratar algo, la consulta es parte de esa relacion
_RE_PREVIO = re.compile(r"\b(?:acuerd\w*|acord\w*|contrat\w*|sla|sin)\b")
# el unico arranque que se reescribe, sobre el texto original, y solo si lo que sigue se lee igual despues del nuevo comienzo
_RE_ARRANQUE = re.compile(r"^(\s*)(confirmar|consultar|preguntar|averiguar|aclarar)(?:le)?\s+(?:con|al|a)\s+(?:(?:el|su)\s+)?"
                          r"(?:proveedor|fabricante|vendor|desarrollador)(?:\s+del\s+(?:sistema|software))?,?\s+"
                          r"(?=(?:cómo|como|qué|que|si|cuál|cual|cuáles|cuales|cuándo|cuando|dónde|donde|cuánto|cuanto|el|la|los|las)\b)", re.IGNORECASE)
_NUEVO_ARRANQUE = "onfirmar en el manual completo o verificar en la prueba OQ "
_RE_QUEDA_COLGADO = re.compile(r"\b(?:" + _PROVEEDOR + r"|respuesta\b)")


def _clausula_deriva(clausula: str) -> bool:
    c = _af.norm(clausula)
    return any(not _RE_PREVIO.search(c[:m.start()]) for rx in _RE_DERIVA for m in rx.finditer(c))


def _deriva_al_proveedor(texto) -> bool:
    return any(_clausula_deriva(c) for c in re.split(r"[.;]", str(texto or "")))


def _sin_proveedor(texto: str, paquete: dict):
    """La mitigacion con cada clausula que arranca derivando al proveedor llevada al manual o a la prueba OQ; `_NADA` si alguna no se puede
    reescribir sin romper la frase, si el resultado cita algo inexistente o si no entra en el largo de la mitigacion."""
    partes = re.split(r"([.;])", texto)
    for k in range(0, len(partes), 2):
        if not _clausula_deriva(partes[k]):
            continue
        m = _RE_ARRANQUE.match(partes[k])
        if m is None or _RE_QUEDA_COLGADO.search(_af.norm(partes[k][m.end():])):
            return _NADA
        partes[k] = m.group(1) + ("C" if m.group(2)[0].isupper() else "c") + _NUEVO_ARRANQUE + partes[k][m.end():]
    nuevo = "".join(partes)
    if nuevo == texto or len(nuevo) > mod.LARGO_MITIGACION[1] or _deriva_al_proveedor(nuevo) or _refs_inexistentes(nuevo, paquete):
        return _NADA
    return nuevo


def _correcto(item: dict, clave: str, paquete: dict):
    """El unico valor que el codigo da por bueno para ese paso, o `_NADA`. Lo usan el validador de los pasos y la propuesta de correccion:
    asi nada se propone que despues no se pueda aplicar, y nada se aplica que el codigo no recalcule."""
    if item.get("clase") != "riesgo":
        return _NADA                                                    # las exclusiones se validan en `corregir_item`
    v = _valores(item)
    if clave == "S":
        piso = pisos.piso_de(item, paquete)
        return piso["piso"] if piso and _int(v["S"]) and v["S"] < piso["piso"] else _NADA
    if clave in ("Pres", "Dres"):
        inicial, residual = v["P" if clave == "Pres" else "D"], v[clave]
        if not _int(inicial) or not _int(residual):
            return _NADA
        citado, mitigacion = _citado(item, paquete), _mit_aceptada(item)
        if residual > inicial:
            return inicial                                              # nunca mayor que el inicial
        requisitos = ctl.textos_de_urs(alm.campos_vigentes_de(item).get("urs"), paquete)
        leida = ctl.deteccion_leida(item.get("campos"), _vig(item, "control"))
        return ctl.recorte(item.get("texto"), _vig(item, "control"), v, citado, mitigacion, requisitos, leida)[0].get(clave, _NADA)
    if clave == "control":
        return "" if _vig(item, "control") and not _citado(item, paquete) else _NADA
    if clave == "mitigacion":
        texto = _vig(item, "mitigacion")
        if texto and _refs_inexistentes(texto, paquete):
            return ""
        return _sin_proveedor(texto, paquete)
    if clave == "urs":
        actuales = [u for u in alm.campos_vigentes_de(item).get("urs") or [] if isinstance(u, str)]
        en_alcance = {r["id"] for r in (paquete.get("urs") or {}).get("requisitos") or []}
        validos = [u for u in actuales if u in en_alcance]
        return validos if 0 < len(validos) < len(actuales) else _NADA
    return _NADA


def corregir_item(fila, clave, valor, paquete) -> bool:
    """Valida un paso ("item", fila_id, clave, valor): True solo si `valor` es exactamente lo que el codigo recalcula para esa fila."""
    try:
        if not isinstance(fila, dict) or not isinstance(clave, str):
            return False
        if fila.get("clase") == "exclusion":          # solo se le pueden sacar requisitos (y queda al menos uno): nunca sumar
            actuales = (fila.get("campos") or {}).get("urs") or []
            return (clave == "urs" and isinstance(valor, list) and 0 < len(valor) < len(actuales)
                    and valor == [u for u in actuales if u in valor])
        esperado = _correcto(fila, clave, paquete)
        if esperado is _NADA:
            return False
        if isinstance(esperado, list):
            return isinstance(valor, list) and valor == esperado and all(isinstance(x, str) for x in valor)
        return type(valor) is type(esperado) and valor == esperado
    except Exception:      # noqa: BLE001 - un paso que no se puede validar no se aplica
        return False


# ── lo que dice el documento y lo guardado ───────────────────────────────────────────────────────

def _filas_de(doc) -> list:
    """[{"id", "f", "sub"}] de las filas de la matriz FMEA (objetos con `id`) y el subheader de su modulo."""
    out = []
    for s, _c, _n in generico()._ubicaciones(doc):
        if isinstance(s, dict) and s.get("tipo") == "tabla-fmea":
            sub = ""
            for f in s.get("filas") or []:
                if isinstance(f, dict):
                    if isinstance(f.get("subheader"), str):
                        sub = f["subheader"]
                    elif isinstance(f.get("id"), str):
                        out.append({"id": f["id"].strip().upper(), "f": f, "sub": sub})
    return out


def ids_propios(doc) -> list:
    return [r["id"] for r in _filas_de(doc)]


def _cache(ctx) -> dict:
    return ctx.setdefault("_ra", {})


def _filas(ctx) -> list:
    c = _cache(ctx)
    if "filas" not in c:
        c["filas"] = _filas_de(ctx["doc"])
    return c["filas"]


def _por_ra(ctx) -> dict:
    """{RA-NNN: item} de los riesgos que el documento arma (por el mapa de ids del armado)."""
    c = _cache(ctx)
    if "por_ra" not in c:
        ids = ctx["ids"] or {}
        c["por_ra"] = {str(ids[i["id"]]).upper(): i for i in ctx["items"] or [] if isinstance(i, dict) and i.get("id") in ids}
    return c["por_ra"]


def _urs_guardado(ctx) -> dict:
    c = _cache(ctx)
    if "urs" not in c:
        doc = (ctx["documentos"] or {}).get("URS")
        c["urs"] = _fu_urs.urs_de_documento(doc) if isinstance(doc, dict) else {"requisitos": [], "fuera_de_alcance": []}
    return c["urs"]


def _paquete(ctx) -> dict:
    """El paquete con el URS GUARDADO: los pasos se proponen y se validan contra lo mismo que se verifica."""
    c = _cache(ctx)
    if "paquete" not in c:
        urs = _urs_guardado(ctx)
        c["paquete"] = {**(ctx["paquete"] or {}), "urs": urs} if urs.get("requisitos") else (ctx["paquete"] or {})
    return c["paquete"]


def _hlra(ctx):
    doc = (ctx["documentos"] or {}).get("HLRA")
    return doc if isinstance(doc, dict) else None


def _urs_de_fila(f: dict) -> list:
    return [u.strip().upper() for u in re.split(r"\|", _txt(f.get("urs"))) if u.strip()]


def _vals(f: dict) -> dict:
    return {k: (f.get(k) if _int(f.get(k)) else None) for k in ("S", "P", "D", "Pres", "Dres", "RR")}


def _nivel(S, P, D):
    r = riesgo().clasificar_riesgo(S, P, D, "v2")
    return r["indice"], r["nivel"]


def _fijar(ctx, codigo: str, donde: str, a: str, pasos: list) -> None:
    if pasos:
        ctx["fixes"][(codigo, donde)] = {"a": a, "aplicar": pasos}


def _por_fila(ctx, fn) -> list:
    out = []
    for r in _filas(ctx):
        try:
            out += fn(ctx, r)
        except Exception:      # noqa: BLE001 - un control que no se pudo calcular es un hallazgo, nunca un salto
            out.append(("autoverificacion_fallo", r["id"]))
    return out


def _global(ctx, fn) -> list:
    try:
        return fn(ctx)
    except Exception:      # noqa: BLE001
        return [("autoverificacion_fallo", "0")]


# ── controles por fila ───────────────────────────────────────────────────────────────────────────

def _c_urs(ctx, r) -> list:
    urs = _urs_de_fila(r["f"])
    en_alcance = {x["id"] for x in _urs_guardado(ctx)["requisitos"]}
    validos = [u for u in urs if u in en_alcance]
    if urs and len(urs) <= URS_MAX and len(validos) == len(urs):
        return []
    item = _por_ra(ctx).get(r["id"])
    if item is not None:
        nuevo = _correcto(item, "urs", _paquete(ctx))
        if nuevo is not _NADA:
            _fijar(ctx, "riesgo_urs_invalido", r["id"], "quitar referencia", [("item", item["id"], "urs", nuevo)])
    return [("riesgo_urs_invalido", r["id"])]


def _c_severidad(ctx, r) -> list:
    v = _vals(r["f"])
    if v["S"] is None:
        return []
    item = _por_ra(ctx).get(r["id"])
    pseudo = {"campos": {"urs": _urs_de_fila(r["f"])}, "grupo": item["grupo"] if item and isinstance(item.get("grupo"), str) else r["sub"],
              "texto": _txt(r["f"].get("peligro")), "texto_original": item.get("texto_original") if item else None}
    piso = pisos.piso_de(pseudo, {"urs": _urs_guardado(ctx)})
    if not piso or v["S"] >= piso["piso"]:
        return []
    if item is not None and _correcto(item, "S", _paquete(ctx)) == piso["piso"]:
        _fijar(ctx, "severidad_bajo_piso", r["id"], f"S = {piso['piso']}", [("item", item["id"], "S", piso["piso"])])
    return [("severidad_bajo_piso", r["id"])]


def _c_hlra_fc(ctx, r) -> list:
    hlra, item = _hlra(ctx), _por_ra(ctx).get(r["id"])
    v = _vals(r["f"])
    fc = alm.campos_vigentes_de(item).get("fc") if item else ""
    if hlra is None or not isinstance(fc, str) or not fc or v["S"] is None or v["S"] > 2:
        return []
    criticidad = next((f.get("criticidad") for f in _fu.hlra_de_documento(hlra)["funciones"] if f.get("ref") == fc), None)
    return [("severidad_contradice_hlra", r["id"])] if criticidad == "CRITICO" else []


def _c_control(ctx, r) -> list:
    control, item = _txt(r["f"].get("control")), _por_ra(ctx).get(r["id"])
    if not ((control and "(fuente:" not in control) or (item is not None and _vig(item, "control") and not control)):
        return []
    if item is not None and _correcto(item, "control", _paquete(ctx)) == "":
        sin = {**item, "confirmado": {**(item.get("confirmado") or {}), "campos": {**((item.get("confirmado") or {}).get("campos") or {}), "control": ""}}}
        pasos = [("item", item["id"], "control", "")]
        for clave in ("Pres", "Dres"):
            nuevo = _correcto(sin, clave, _paquete(ctx))
            if nuevo is not _NADA:
                pasos.append(("item", item["id"], clave, nuevo))
        _fijar(ctx, "control_sin_fuente", r["id"], "quitar control", pasos)
    return [("control_sin_fuente", r["id"])]


def _pasos_de_residual(ctx, item, objetivo: dict) -> list:
    if item is None:
        return []
    return [("item", item["id"], clave, valor) for clave, valor in objetivo.items() if _correcto(item, clave, _paquete(ctx)) == valor]


def _indebido(ctx, item, f: dict, v: dict) -> tuple:
    """(codigo, {"Pres"|"Dres": valor}) de las bajas del residual que nada permite. Se mira lo que quedo en la fila y lo que eligio la persona:
    una eleccion que el calculo no aplica tambien se dice."""
    control, mitigacion = _txt(f.get("control")), _txt(f.get("mitigacion"))
    vistos = dict(v)
    if item is None:
        citado, con_mitigacion, escrito = bool(control), bool(mitigacion), control.split(" (fuente:")[0]
    else:
        citado, con_mitigacion, escrito = _citado(item, _paquete(ctx)), _mit_aceptada(item), _vig(item, "control")
        if citado or con_mitigacion or not escrito:      # un control escrito y sin fuente ya es `control_sin_fuente`, que repone el residual
            elegidos = _valores(item)
            vistos.update({k: min(v[k], elegidos[k]) for k in ("Pres", "Dres") if _int(elegidos[k])})
    peligro = item.get("texto") if item is not None else _txt(f.get("peligro"))
    indebido, motivo = ctl.recorte(peligro, escrito, vistos, citado, con_mitigacion, ctl.textos_de_urs(_urs_de_fila(f), _paquete(ctx)),
                                   item is not None and ctl.deteccion_leida(item.get("campos"), escrito))
    if motivo == "control_circular":
        return motivo, indebido
    return "residual_no_corresponde_al_control" if citado or con_mitigacion else "residual_sin_control", indebido


def _c_residual(ctx, r) -> list:
    f, v = r["f"], _vals(r["f"])
    item = _por_ra(ctx).get(r["id"])
    out = []
    if None in (v["P"], v["D"], v["Pres"], v["Dres"]):
        return out
    codigo, indebido = _indebido(ctx, item, f, v)
    if indebido:
        out.append((codigo, r["id"]))
        _fijar(ctx, codigo, r["id"], ", ".join(f"{k[0]} = {x}" for k, x in indebido.items()), _pasos_de_residual(ctx, item, indebido))
    if v["Pres"] > v["P"] or v["Dres"] > v["D"]:
        out.append(("residual_mayor_que_inicial", r["id"]))
        tope = (min(v["Pres"], v["P"]), min(v["Dres"], v["D"]))
        _fijar(ctx, "residual_mayor_que_inicial", r["id"], f"P = {tope[0]}, D = {tope[1]}", _pasos_de_residual(ctx, item, dict(zip(("Pres", "Dres"), tope))))
    return out


def _c_mitigacion(ctx, r) -> list:
    texto = _txt(r["f"].get("mitigacion"))
    if not texto:
        return []
    item = _por_ra(ctx).get(r["id"])
    if _refs_inexistentes(texto, _paquete(ctx)):
        if item is not None and _correcto(item, "mitigacion", _paquete(ctx)) == "":
            _fijar(ctx, "mitigacion_ref_inexistente", r["id"], "quitar mitigacion", [("item", item["id"], "mitigacion", "")])
        return [("mitigacion_ref_inexistente", r["id"])]
    if not _deriva_al_proveedor(texto):
        return []
    nuevo = _correcto(item, "mitigacion", _paquete(ctx)) if item is not None else _NADA
    if nuevo is not _NADA and nuevo:
        _fijar(ctx, "mitigacion_deriva_al_proveedor", r["id"], "llevar al manual o a la prueba OQ", [("item", item["id"], "mitigacion", nuevo)])
    return [("mitigacion_deriva_al_proveedor", r["id"])]


def _c_rr(ctx, r) -> list:
    v = _vals(r["f"])
    if None in v.values():
        return [("rr_calculo", r["id"])]
    inicial, residual = _nivel(v["S"], v["P"], v["D"])[0], _nivel(v["S"], v["Pres"], v["Dres"])[0]
    if inicial is None or residual is None or v["RR"] != residual or v["RR"] < v["S"]:
        return [("rr_calculo", r["id"])]
    return []


def _esperado(f: dict, v: dict):
    """Lo que la fila tiene que llevar como residual esperado, recalculado desde ella: {} si no corresponde."""
    mitigacion = _txt(f.get("mitigacion"))
    if not mitigacion or None in (v["S"], v["P"], v["D"]) or (v["Pres"], v["Dres"]) != (v["P"], v["D"]):
        return {}
    preventivo, detectivo, automatico = ctl.tipos_de_control(mitigacion)
    P = max(1, v["Pres"] - 1) if preventivo else v["Pres"]
    D = 1 if automatico else min(v["Dres"], 2) if detectivo else v["Dres"]
    indice, nivel = _nivel(v["S"], P, D)
    return {"PresEsperado": P, "DresEsperado": D, "RREsperado": indice, "nivelEsperado": nivel}


_CAMPOS_ESPERADOS = ("PresEsperado", "DresEsperado", "RREsperado", "nivelEsperado")


def _c_esperado(ctx, r) -> list:
    escrito = {k: r["f"][k] for k in _CAMPOS_ESPERADOS if k in r["f"]}
    esperado = _esperado(r["f"], _vals(r["f"]))
    if escrito.keys() == esperado.keys() and all(type(escrito[k]) is type(x) and escrito[k] == x for k, x in esperado.items()):
        return []
    return [("esperado_calculo", r["id"])]


def _grupos(ctx) -> dict:
    """{grupo de aceptacion: [RA-NNN]} recalculado desde las filas."""
    out = {g: [] for g in _RE_GRUPOS}
    for r in sorted(_filas(ctx), key=lambda x: x["id"]):
        v = _vals(r["f"])
        if None in (v["S"], v["Pres"], v["Dres"]):
            continue
        residual = _nivel(v["S"], v["Pres"], v["Dres"])[1]
        if residual is None:
            continue
        if residual == "BAJO":
            grupo = "aceptado"
        elif _txt(r["f"].get("mitigacion")):
            grupo = "no_aceptado" if _esperado(r["f"], v).get("nivelEsperado", residual) == "ALTO" else "al_verificar"
        else:
            grupo = "falta_mitigacion" if residual == "MEDIO" else "no_aceptado"
        out[grupo].append(r["id"])
    return out


# ── controles globales ───────────────────────────────────────────────────────────────────────────

def _g_hlra_alto(ctx) -> list:
    hlra = _hlra(ctx)
    if hlra is None or riesgo().leer_hlra(hlra).get("nivel") != "ALTO":
        return []
    for r in _filas(ctx):
        v = _vals(r["f"])
        if None not in (v["S"], v["P"], v["D"]) and _nivel(v["S"], v["P"], v["D"])[1] == "ALTO":
            return []
    return [("hlra_alto_sin_riesgo_alto", "0")]


def _g_aplanamiento(ctx) -> list:
    ternas, niveles = [], set()
    for r in _filas(ctx):
        v = _vals(r["f"])
        if None in (v["S"], v["P"], v["D"]):
            continue
        indice, nivel = _nivel(v["S"], v["P"], v["D"])
        if indice is None:
            continue
        ternas.append((v["S"], v["P"], v["D"]))
        niveles.add(nivel)
    if len(ternas) < MIN_PARA_JUZGAR:
        return []
    if max(ternas.count(t) for t in set(ternas)) / len(ternas) > UMBRAL_PLANO or not niveles & {"BAJO", "ALTO"}:
        return [("aplanamiento", "0")]
    return []


def _g_ids(ctx) -> list:
    out, filas = [], _filas(ctx)
    ids_doc = [r["id"] for r in filas]
    for k, ident in enumerate(ids_doc, 1):
        if not re.fullmatch(r"RA-\d{3,4}", ident):
            out.append(("id_formato", f"fila-{k}"))
    canonicos = [i for i in ids_doc if re.fullmatch(r"RA-\d{3,4}", i)]
    for ident in sorted({i for i in canonicos if canonicos.count(i) > 1}):
        out.append(("id_duplicado", ident))
    inventario = ctx["inventario"] or {}
    existentes = {x.upper() for x in ((inventario.get("RA") or {}).get("existing") or []) if isinstance(x, str)}
    for ident in sorted(set(canonicos) & existentes):
        out.append(("id_preexistente", ident))
    nuevos = sorted({i for i in canonicos if i not in existentes}, key=lambda x: int(x.rsplit("-", 1)[1]))
    out += [(h["codigo"], h["donde"]) for h in _ab._secuencia(("RA", None), nuevos, inventario)]
    asignados = {str(v).upper() for v in (ctx["ids"] or {}).values()}
    for ident in sorted(set(ids_doc) - asignados):
        out.append(("id_sin_item", ident))
    return out


def _listados(codigo: str, ids: list) -> list:
    return [(codigo, i) for i in ids[:MAX_IDS]] + ([(codigo + "_resto", "0")] if len(ids) > MAX_IDS else [])


def _g_criterio_de_aceptacion(ctx) -> list:
    """El documento declara que BAJO se acepta, MEDIO al verificar su mitigacion en OQ y ALTO no. Quedan listados los MEDIO sin mitigacion y
    los que no se aceptan. Sin correccion automatica: la persona lo guarda igual con su decision."""
    grupos = _grupos(ctx)
    return _listados("criterio_de_aceptacion_incumplido", sorted(grupos["falta_mitigacion"] + grupos["no_aceptado"]))


def _g_alto_sin_control(ctx) -> list:
    """RI ALTO (la escala de la conclusion y del resumen) sin control existente citado ni mitigacion escrita."""
    ids = []
    for r in _filas(ctx):
        v = _vals(r["f"])
        if (None not in (v["S"], v["P"], v["D"]) and _nivel(v["S"], v["P"], v["D"])[1] == "ALTO"
                and not _txt(r["f"].get("control")) and not _txt(r["f"].get("mitigacion"))):
            ids.append(r["id"])
    return _listados("riesgo_alto_sin_control_ni_mitigacion", ids)


def _g_pendientes_citados(ctx) -> list:
    """Los riesgos que el texto nombra en cada grupo de aceptacion son los que de verdad estan en el."""
    g = generico()
    grupos = _grupos(ctx)
    out = []
    for sec, cont, _n in g._con_portada(ctx["doc"]):
        for t in g._cadenas(sec):
            for grupo, rx in _RE_GRUPOS.items():
                m = re.match(rx + _RE_LOS_IDS, t)
                if m and set(_RE_ID_RA.findall(m.group(3))) != set(grupos[grupo][:20]):
                    out.append(("rr_pendientes_total", str(cont)))
    return out


def _g_exclusion_con_piso(ctx) -> list:
    """Un URS en alcance cuyo texto cae en un tema con piso (farmacovigilancia, microbiologico, alarmas, capacitacion, trazabilidad) y que quedo cerrado con una
    exclusion, sin ningun riesgo que lo cite: el piso no se saltea (salvo un requisito accesorio del tema, ver `pisos.piso_de_requisito`).
    Sin correccion automatica; la persona lo guarda igual con su decision."""
    con_riesgo = {u for r in _filas(ctx) for u in _urs_de_fila(r["f"])}
    excluidos = {u for _n, us, motivo in _exclusiones(ctx) if motivo.strip() for u in us} - con_riesgo
    out = []
    for r in _urs_guardado(ctx)["requisitos"]:
        if r["id"] in excluidos and pisos.piso_de_requisito(r.get("texto"), r.get("grupo")):
            out.append(("exclusion_con_piso", r["id"]))
    return out


def _g_exclusion_indebida(ctx) -> list:
    """Una exclusion sobre un requisito que a la vez tiene riesgos, de roles o permisos, o «al IRA» sin ser de copia de seguridad ni de
    infraestructura. Solo la primera tiene correccion (sacar el requisito de la exclusion, si le queda otro); las demas piden un riesgo que
    el codigo no puede escribir: la persona lo guarda igual con su decision."""
    con_riesgo = {u for r in _filas(ctx) for u in _urs_de_fila(r["f"])}
    por_id = {r["id"]: r for r in _urs_guardado(ctx)["requisitos"]}
    al_ira = set((ctx["paquete"] or {}).get("urs_al_ira") or [])       # lo que el FRS mando a infraestructura: va al IRA por decision
    out = []
    for _n, urs, motivo in _exclusiones(ctx):
        for u in urs:
            r = por_id.get(u)
            if u in al_ira and u not in con_riesgo and motivo.strip() == infra.MOTIVO_AL_IRA and not cob.pide_auditoria((r or {}).get("texto")):
                continue
            if r is None or not (u in con_riesgo or ctl.exclusion_indebida(motivo, r.get("texto"), r.get("grupo"))):
                continue
            out.append(("exclusion_indebida", u))
            if u not in con_riesgo:
                continue
            for i in ctx["items"] or []:
                propios = (i.get("campos") or {}).get("urs") or []
                if i.get("clase") == "exclusion" and u in propios:
                    quedan = [x for x in propios if x not in con_riesgo]
                    if quedan and corregir_item(i, "urs", quedan, _paquete(ctx)):
                        _fijar(ctx, "exclusion_indebida", u, "quitar exclusion", [("item", i["id"], "urs", quedan)])
    return out


def _g_sin_auditoria(ctx) -> list:
    """Ningun requisito en alcance pide un registro de auditoria: se informa (no se redacta nada solo); la persona lo guarda igual con su
    decision. En categoria 1 o sin requisitos no corresponde."""
    requisitos = _urs_guardado(ctx)["requisitos"]
    if not requisitos or str((ctx["paquete"] or {}).get("gamp")) == "1" or any(cob.pide_auditoria(r.get("texto")) for r in requisitos):
        return []
    return [("sin_registro_de_auditoria", "0")]


def _g_bloqueo_sin_riesgo(ctx) -> list:
    """Un requisito CRITICO que manda impedir o limitar algo sin un riesgo de que eso no actue (tambien si quedo excluido). Sin correccion
    automatica: la persona lo guarda igual con su decision."""
    por_ra, riesgos = _por_ra(ctx), []
    for r in _filas(ctx):
        item = por_ra.get(r["id"])
        riesgos.append((_urs_de_fila(r["f"]), [_txt(r["f"].get("peligro")), item.get("texto_original") if item else None]))
    excluidos = {u for _n, us, motivo in _exclusiones(ctx) if motivo.strip() for u in us}
    return [("bloqueo_sin_riesgo", u) for u in cob.bloqueos_sin_riesgo(riesgos, {"urs": _urs_guardado(ctx)}, excluidos)]


def calculos(ctx) -> list:
    out = []
    for fn in (_c_urs, _c_severidad, _c_hlra_fc, _c_control, _c_residual, _c_mitigacion, _c_rr, _c_esperado):
        out += _por_fila(ctx, fn)
    for fn in (_g_hlra_alto, _g_aplanamiento, _g_ids, _g_pendientes_citados, _g_exclusion_con_piso,
               _g_exclusion_indebida, _g_sin_auditoria, _g_bloqueo_sin_riesgo, _g_criterio_de_aceptacion, _g_alto_sin_control):
        out += _global(ctx, fn)
    return out


# ── terminos de las fuentes ──────────────────────────────────────────────────────────────────────

def _claves_con_memoria(cache: dict):
    """`redactor_afirmaciones.claves_sin_fuente` (el mismo codigo, sin copiarlo) con una normalizacion que recuerda lo ya normalizado.
    La base puede venir como tupla de partes: cada una se normaliza una sola vez y se unen, que da lo mismo que normalizar el texto unido
    con espacios. Asi las fuentes (grandes y comunes a muchos riesgos) no se recorren caracter por caracter una vez por riesgo. La memoria
    vive en `cache`, o sea lo que dura la pasada de verificacion: nada de un proyecto queda vivo despues."""
    if "claves" not in cache:
        una = functools.lru_cache(maxsize=None)(_af.norm)

        def norm(t) -> str:
            if isinstance(t, tuple):
                return " ".join(filter(None, map(una, t)))
            return una(str(t or ""))
        fn = _af.claves_sin_fuente
        cache["claves"] = types.FunctionType(fn.__code__, {**vars(_af), "norm": norm}, fn.__name__, fn.__defaults__)
    return cache["claves"]


def _base_de_item(item, paquete) -> str:
    """El texto de los URS que cita el riesgo, los FRS que los trazan, lo que dicen los origenes que existen, la funcion y la brecha del HLRA
    que nombra y las normas de esas fuentes."""
    urs = [u for u in alm.campos_vigentes_de(item).get("urs") or [] if isinstance(u, str)]
    og = ctl.origenes_vivos(item, paquete)
    hlra = paquete.get("hlra") or {}
    fc, gap = alm.campos_vigentes_de(item).get("fc"), alm.campos_vigentes_de(item).get("gap")
    extra = [str(f.get("funcion") or "") for f in hlra.get("funciones") or [] if fc and f.get("ref") == fc]
    extra += [str(g.get("titulo") or "") for g in tr.brechas(paquete) if gap and g["id"] == gap]
    return " ".join([ctl.base(urs, og, paquete), ctl.fuente_norma(urs, og, paquete)] + extra)


def _mostrado(item, paquete, cache: dict) -> tuple:
    """Los datos que vieron las tandas de los URS que cita el riesgo (el mensaje se rearma: es determinista), una parte por tanda."""
    urs = {u for u in alm.campos_vigentes_de(item).get("urs") or [] if isinstance(u, str)}
    if "tandas" not in cache:
        cache["tandas"] = tr.particionar(paquete)
    partes = []
    for t in cache["tandas"]:       # y la que lo propuso y las finales: un riesgo suyo puede citar cualquier requisito
        if urs & set(t["items"]) or t["id"] == item.get("tanda") or tr.es_final(t):
            if t["id"] not in cache:
                cache[t["id"]] = mod.respaldo_del_mensaje(t, paquete)
            partes.append(cache[t["id"]])
    return tuple(partes)


def _fuentes_de_siglas(paquete) -> str:
    """Una sigla que figura en el URS, el FRS o la ficha del paquete no es un termino inventado."""
    partes = [str(r.get("texto") or "") for k in ("urs", "frs") for r in (paquete.get(k) or {}).get("requisitos") or []]
    return " ".join(partes + [json.dumps(paquete.get("ficha") or {}, ensure_ascii=False)])


def _tiene_termino_ajeno(item, paquete, permitidos, cache) -> bool:
    campos = item.get("campos") or {}
    claves = _claves_con_memoria(cache)
    base = _base_de_item(item, paquete)
    control = campos.get("control")
    if isinstance(control, str) and ctl.cifras_en_reglas(claves(control, base, permitidos), control, base, ctl.origenes_vivos(item, paquete),
                                                         paquete, claves, permitidos):      # el control no se afloja
        return True
    piezas = [item["texto"]] + [v for k, v in campos.items() if isinstance(v, str) and k in CAMPOS_TEXTO and k != "control"]
    vistos = (base, *_mostrado(item, paquete, cache))
    if "siglas" not in cache:
        cache["siglas"] = _fuentes_de_siglas(paquete)
    siglas_base = (*vistos, cache["siglas"])
    definidas = set().union(*(tx.siglas_definidas(p) for p in piezas)) if piezas else set()
    return any(_terminos_ajenos(claves, p, vistos, siglas_base, permitidos, definidas) for p in piezas)


def _terminos_ajenos(claves, pieza, vistos, siglas_base, permitidos, definidas=None) -> bool:
    """Cifras fuera de `vistos`, o siglas y datos entre marcas fuera de `siglas_base`; no cuentan las siglas que el texto define ni las
    aclaraciones entre parentesis (salvo sus cifras)."""
    definidas = tx.siglas_definidas(pieza) if definidas is None else definidas
    texto = tx.sin_expresiones_de_lenguaje(pieza)
    aclaradas = tx.aclaraciones(texto)
    if any(c == "numero" for c, _k in claves(texto, vistos, permitidos)):
        return True
    # una cifra entre parentesis se sigue mirando (sin acentos: «dias» y «días» son la misma unidad)
    if any(c == "numero" for a in aclaradas for c, _k in claves(a, vistos, permitidos)):
        return True
    return any((clase == "sigla" and clave not in definidas) or (clase == "entre_marcas" and clave not in aclaradas)
               for clase, clave in claves(texto, siglas_base, permitidos))


def _premisa_sin_sostener(item, paquete, permitidos, cache) -> bool:
    """Un termino (sigla, numero o dato entre marcas) del peligro que no esta ni en las fuentes que cita ni en los URS que traza. Conservador:
    solo mira terminos, no parafrasis. Una fila guardada sin citas no se juzga."""
    campos = alm.campos_vigentes_de(item)
    citas = campos.get("origen_peligro")
    if not citas:
        return False
    base = " ".join([ctl.texto_de_cita(o, paquete) for o in citas] + ctl.textos_de_urs(campos.get("urs"), paquete))
    return _terminos_ajenos(_claves_con_memoria(cache), item["texto"], (base, ctl.texto_de_reglas(citas, paquete)), base, permitidos)


def premisas(ctx):
    """El peligro afirma algo que lo que cita no sostiene. Sin correccion automatica: la persona lo guarda igual con su decision."""
    paquete, out, cache = ctx["paquete"], [], {}
    permitidos = [str((paquete.get("sistema") or {}).get("nombre") or ""), "RI RR"]
    for it in ctx["items"] or []:
        if not isinstance(it, dict) or it.get("clase") != "riesgo" or it.get("estado") == "descartado" or not isinstance(it.get("texto"), str):
            continue
        donde = str((ctx["ids"] or {}).get(it.get("id")) or f"riesgo-{it.get('orden', 0)}")
        try:
            if _premisa_sin_sostener(it, paquete, permitidos, cache):
                out.append(("premisa_sin_fuente", donde))
        except Exception:      # noqa: BLE001 - un item que no se pudo mirar es un hallazgo, nunca un salto
            out.append(("autoverificacion_fallo", donde))
    return out


_DOCUMENTO_POR_TIPO = {"urs": "URS", "frs": "FRS", "mapa": "MAPA", "ficha": "FICHA"}      # una brecha no es un lado de la contradiccion


def _documentos_citados(citas, paquete) -> set:
    """Los documentos distintos que las citas existentes nombran (dos items de un manual son el mismo)."""
    de_item = {i["ref"]: d.get("codigo") or d.get("documento_id") for d in paquete.get("documentos") or [] for i in d["items"]}
    return {de_item[o["ref"]] if o["tipo"] == "manual" else _DOCUMENTO_POR_TIPO[o["tipo"]]
            for o in citas or [] if ctl.cita_existe(o, paquete) and o["tipo"] != "gap"}


def contradicciones(ctx):
    """Un riesgo que nace de una contradiccion entre fuentes cita los dos lados (dos documentos distintos). Sin correccion automatica."""
    paquete, out = ctx["paquete"], []
    for it in ctx["items"] or []:
        if not isinstance(it, dict) or it.get("clase") != "riesgo" or it.get("estado") == "descartado":
            continue
        donde = str((ctx["ids"] or {}).get(it.get("id")) or f"riesgo-{it.get('orden', 0)}")
        try:
            campos = alm.campos_vigentes_de(it)
            if campos.get("contradiccion") and len(_documentos_citados(campos.get("origen_peligro"), paquete)) < 2:
                out.append(("contradiccion_un_solo_lado", donde))
        except Exception:      # noqa: BLE001 - un item que no se pudo mirar es un hallazgo, nunca un salto
            out.append(("autoverificacion_fallo", donde))
    return out


def terminos(ctx):
    """Los terminos se miran sobre lo vigente (lo propuesto con lo que la persona corrigio por encima). El control, contra lo que citan sus
    fuentes; lo demas tambien contra lo que vio el modelo, sin juzgar las aclaraciones entre parentesis ni las siglas definidas."""
    paquete, out, cache = ctx["paquete"], [], {}
    permitidos = [str((paquete.get("sistema") or {}).get("nombre") or ""), "RI RR"]
    for it in ctx["items"] or []:
        if not isinstance(it, dict) or it.get("estado") == "descartado" or not isinstance(it.get("texto"), str):
            continue
        donde = str((ctx["ids"] or {}).get(it.get("id")) or f"{it.get('clase') or 'item'}-{it.get('orden', 0)}")
        try:
            if _tiene_termino_ajeno({**it, "campos": alm.campos_vigentes_de(it)}, paquete, permitidos, cache):
                out.append((_af.CODIGO_TERMINO, donde))
        except Exception:      # noqa: BLE001 - un item que no se pudo mirar es un hallazgo, nunca un salto
            out.append(("autoverificacion_fallo", donde))
    return out


# ── nada en alcance queda fuera en silencio ──────────────────────────────────────────────────────

def _exclusiones(ctx) -> list:
    """[(numero, [URS], motivo)] de las filas de la tabla de exclusiones del RA."""
    g, out = generico(), []
    for s, _c, _n in g._ubicaciones(ctx["doc"]):
        if isinstance(s, dict) and s.get("tipo") == "tabla" and s.get("exclusionesRiesgo"):
            for f in s.get("filas") or []:
                if isinstance(f, list) and len(f) >= 3:
                    out.append((g._texto_celda(f[0]), _urs_de_fila({"urs": f[1]}), g._texto_celda(f[2])))
    return out


def _copia_excluida_al_ira(ctx) -> bool:
    por_id = {r["id"]: r.get("texto") or "" for r in _urs_guardado(ctx)["requisitos"]}
    return any(re.search(r"\bira\b", _af.norm(motivo)) and tr.RE_COPIA.search(_af.norm(" ".join([motivo] + [por_id.get(u, "") for u in us])))
               for _n, us, motivo in _exclusiones(ctx))


def brechas_sin_riesgo(ctx) -> list:
    """Toda brecha del HLRA guardado y todo punto abierto del URS guardado termina vinculado (`gap`) a un riesgo del documento. La brecha y
    el punto abierto que dicen lo mismo se cuentan una vez y los cubre cualquiera de los dos ids. Sin correccion automatica: la persona lo
    guarda igual con su decision."""
    hlra = _hlra(ctx)
    paquete = {"urs": _urs_guardado(ctx), "hlra": {"gaps": _fu.hlra_de_documento(hlra)["gaps"]} if hlra is not None else {}}
    pares = tr.pares_de_brechas(paquete)
    tratadas = {pares.get(g, g) for g in (alm.campos_vigentes_de(i).get("gap") for i in _por_ra(ctx).values())}
    al_ira = _copia_excluida_al_ira(ctx)
    return [("brecha_sin_riesgo", g["id"]) for g in tr.brechas(paquete) if g["id"] not in pares and g["id"] not in tratadas
            and not (al_ira and tr.RE_COPIA.search(_af.norm(g.get("titulo"))))]


def completitud(ctx) -> list:
    """Todo URS en alcance del URS guardado queda en un riesgo del RA o en una exclusion con motivo escrito."""
    urs = _urs_guardado(ctx)
    if not urs["requisitos"]:
        return [("fuente_ausente", "URS")]
    cubiertos = {u for r in _filas(ctx) for u in _urs_de_fila(r["f"])}
    cubiertos |= {u for _n, us, motivo in _exclusiones(ctx) if motivo.strip() for u in us}
    return [("urs_sin_riesgo", r["id"]) for r in urs["requisitos"] if r["id"] not in cubiertos]


def citas_frs(ctx) -> list:
    """Las citas del RA al FRS que ya no corresponden al FRS guardado. Sin correccion automatica: volver a redactar es decision de la persona."""
    frs = (ctx["documentos"] or {}).get("FRS")
    return [(citas.CODIGO, i) for i, _huella in citas.desactualizadas(ctx["doc"], citas.requisitos_de(frs))]


# ── afirmaciones: las cifras del texto contra el recuento real ───────────────────────────────────

def _n_excluidos(ctx) -> int:
    """URS distintos con exclusion escrita y sin ningun riesgo: una fila de la tabla puede nombrar varios."""
    con = {u for r in _filas(ctx) for u in _urs_de_fila(r["f"])}
    return len({u for _n, us, motivo in _exclusiones(ctx) if motivo.strip() for u in us} - con)


def _n_riesgos(ctx) -> int:
    return len(_filas(ctx))


def _n_ri_alto(ctx) -> int:
    n = 0
    for r in _filas(ctx):
        v = _vals(r["f"])
        n += 1 if None not in (v["S"], v["P"], v["D"]) and _nivel(v["S"], v["P"], v["D"])[1] == "ALTO" else 0
    return n


def _n_grupo(grupo):
    return lambda ctx, s: (len(_grupos(ctx)[grupo]), _n_riesgos(ctx))


AFIRMACIONES = (
    Afirmacion("total_riesgos", r"^(\d+) modo\(s\) de falla de las funciones del sistema", lambda ctx, s: (_n_riesgos(ctx),)),
    Afirmacion("total_riesgos", r"^(\d+) riesgos operativos funcionales$", lambda ctx, s: (_n_riesgos(ctx),)),
    Afirmacion("total_riesgos", r"^Los (\d+) riesgos identificados se trazan a casos de prueba", lambda ctx, s: (_n_riesgos(ctx),)),
    Afirmacion("total_riesgos", r"riesgo residual de los (\d+) peligros identificados es BAJO", lambda ctx, s: (_n_riesgos(ctx),)),
    Afirmacion("total_urs", r"— (\d+) requerimientos$", lambda ctx, s: (len(_urs_guardado(ctx)["requisitos"]),)),
    Afirmacion("total_fuera_de_alcance", r"^(\d+) requisito\(s\) de usuario fuera del alcance del URS de referencia",
               lambda ctx, s: (len(_urs_guardado(ctx).get("fuera_de_alcance") or []),)),
    Afirmacion("total_exclusiones", r"^(\d+) requisito\(s\) en alcance sin riesgo funcional, con su motivo en la sección",
               lambda ctx, s: (_n_excluidos(ctx),)),
    Afirmacion("total_exclusiones", r"^(\d+) requisito\(s\) sin riesgo funcional tienen su motivo escrito", lambda ctx, s: (_n_excluidos(ctx),)),
    Afirmacion("ri_alto_total", r"^(\d+) de los (\d+) riesgos presentan RI ALTO antes de los controles", lambda ctx, s: (_n_ri_alto(ctx), _n_riesgos(ctx))),
    Afirmacion("total_riesgos", r"sobre los (\d+) peligros identificados se concluye que", lambda ctx, s: (_n_riesgos(ctx),)),
) + tuple(Afirmacion("rr_pendientes_total", rx, _n_grupo(g)) for g, rx in _RE_GRUPOS.items())

DECLARACION = Declaracion(
    prefijos=(),            # los ids RA-NNN (filas-objeto) los verifica `_g_ids`: el motor no los ve en las tablas
    refs={"URS": "URS", "URS-NF": "URS", "FRS": "FRS", "FRS-IF": "FRS", "GAP": "HLRA", "FC": "HLRA", "RA": None},
    afirmaciones=AFIRMACIONES, calculos=(calculos, terminos, premisas, contradicciones, citas_frs), completitud=(completitud, brechas_sin_riesgo), items=corregir_item, ids_propios=ids_propios,
    ignorables=(r"^\d+$", r"^\d+-\d+$", r"\(≥20\)|\(9-18\)", r"S = 5 nunca queda en BAJO", r"RR ≤ 8\b|RR = 8 \(BAJO\)"))
