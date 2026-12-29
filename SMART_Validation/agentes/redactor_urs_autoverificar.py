"""Autoverificacion del URS: lo que este tipo declara a la base comun (redactor_base_autoverificar). Recuenta desde las tablas del documento
final (no desde `requirementsSummary` ni con las funciones del armador) y lee el HLRA GUARDADO para las brechas."""
import re

from .redactor_base_autoverificar import Afirmacion, Declaracion, generico
from . import redactor_afirmaciones as _af, redactor_procesos_verificar as _pv, redactor_urs_integridad as _int
from . import redactor_procesos_verificar as _pv

# Campos de `campos` que escribe el modelo (texto libre que se verifica contra las fuentes) y los que no (los calcula el codigo o son listas
# cerradas). Todo campo o propiedad del esquema tiene que estar en una de las dos listas (o ser estructura): lo exige tests/test_redactor_terminos_campos.py.
CAMPOS_TEXTO = frozenset()
CAMPOS_NO_TEXTO = frozenset(("tipo_propuesto", "criticidad_propuesta", "criticidad_hlra", "tema", "hlra_ref", "nota_ref", "carencia"))
CLAVES_DE_ESTRUCTURA = frozenset(("requisitos", "puntos_abiertos", "clase", "grupo", "texto", "origenes", "tipo", "ref"))
T_FUNC, T_NF, T_EXCL = "REQUERIMIENTOS FUNCIONALES", "REQUERIMIENTOS NO FUNCIONALES", "EXCLUSIONES EXPLÍCITAS"
_RE_ID = re.compile(r"URS(?:-NF)?-\d{3,4}")
_CRIT = {"critico": "CRITICO", "critica": "CRITICO", "alto": "ALTO", "alta": "ALTO", "medio": "MEDIO", "media": "MEDIO"}


def filas_req(ctx):
    """[(id, fila, fuera, seccion)] de las filas de requisitos (primera celda con id URS) de las tablas del documento."""
    g = generico()
    cache = ctx.get("_filas_urs")
    if cache is not None:
        return cache
    out = []
    for s, cont, _n in g._ubicaciones(ctx["doc"]):
        if isinstance(s, dict) and s.get("tipo") == "tabla":
            fuera = g._norm(s.get("alcanceRequisitos")) == "fuera-del-alcance"
            for f in s.get("filas") or []:
                if isinstance(f, list) and f and _RE_ID.fullmatch(g._texto_celda(f[0]).upper()):
                    out.append((g._texto_celda(f[0]).upper(), f, fuera, s))
    ctx["_filas_urs"] = out
    return out


def recuento(ctx) -> dict:
    g = generico()
    r = {"fun": 0, "nf": 0, "fuera": 0, "M": 0, "D": 0, "CRITICO": 0, "ALTO": 0, "MEDIO": 0}
    for ident, f, fuera, _s in filas_req(ctx):
        if fuera:
            r["fuera"] += 1
            continue
        r["nf" if ident.startswith("URS-NF-") else "fun"] += 1
        t = g._texto_celda(f[3]).upper() if len(f) > 3 else ""
        r["M"] += t == "M"
        r["D"] += t == "D"
        c = _CRIT.get(g._norm(g._texto_celda(f[4]))) if len(f) > 4 else None
        if c:
            r[c] += 1
    r["total"] = r["fun"] + r["nf"]
    return r


def _filas_de_la_seccion(sec):
    return sum(1 for f in sec.get("filas") or [] if isinstance(f, list))


def calculos(ctx):
    out, g, r = [], generico(), recuento(ctx)
    res = ctx["doc"].get("requirementsSummary") or {}
    esperado = {"total": r["total"], "functional": r["fun"], "nonFunctional": r["nf"], "mandatory": r["M"], "desirable": r["D"],
                "critical": r["CRITICO"], "high": r["ALTO"], "medium": r["MEDIO"], "outOfScope": r["fuera"], "identified": r["total"] + r["fuera"]}
    for k, v in esperado.items():
        if res.get(k) != v:
            out.append(("resumen_distinto", k))
    ids_f = sorted(i for i, _f, fuera, _s in filas_req(ctx) if not fuera and not i.startswith("URS-NF-"))
    if sorted(res.get("functionalIds") or []) != ids_f:
        out.append(("resumen_distinto", "functionalIds"))
    for ident, f, _fuera, _s in filas_req(ctx):
        if len(f) < 5 or g._texto_celda(f[3]).upper() not in ("M", "D") or g._norm(g._texto_celda(f[4])) not in _CRIT:
            out.append(("celda_tipo_o_criticidad", ident))
        if not g._texto_celda(f[1]) or not g._texto_celda(f[2]):
            out.append(("fila_sin_fuente_o_texto", ident))
    # el resumen estadistico: los modulos suman el total
    for s, cont, _n in g._ubicaciones(ctx["doc"]):
        if isinstance(s, dict) and g._norm(s.get("titulo")) == g._norm("RESUMEN ESTADÍSTICO DE REQUERIMIENTOS"):
            textos = list(g._cadenas(s.get("filas")))
            modulos = [int(m.group(1)) for t in textos for m in [re.fullmatch(r"(?!TOTAL|CR|ALTO|MEDIO|Mandatory|Desirable|Total|No funcionales).+?: (\d+)", t)] if m]
            if modulos and sum(modulos) != r["total"]:
                out.append(("resumen_distinto", "modulos"))
    return out


def _base_de_item(it, paquete):
    """El texto de las fuentes que cita el requisito (detalle y citas del manual, pasos del mapa, ficha) y los nombres propios de esas fuentes."""
    from . import redactor_urs_modelo as um
    og = [o for o in it.get("origenes") or [] if isinstance(o, dict)]
    partes = []
    for o in og:
        try:
            partes.append(um._texto_del_origen(o, paquete))
        except Exception:      # noqa: BLE001 - un origen que no se puede leer no aporta texto
            pass
    return " ".join(partes + [um.fuente_norma(og, paquete)])


def _base_de_actores(it, paquete):
    og = [o for o in it.get("origenes") or [] if isinstance(o, dict)]
    return _base_de_item(it, paquete) + " " + _af.actores_declarados(og, paquete)


def _unidades(paquete):
    """Las fuentes que un requisito puede citar: items de manual, pasos del mapa y grupos de la ficha."""
    from . import redactor_urs_modelo as um
    out = _af.unidades_de_manual_y_mapa(paquete)
    ficha = paquete.get("ficha") or {}
    out += [{"tipo": "ficha", "ref": g, "doc": "", "rotulo": _af.rotulo_de_ficha(g)} for g in ficha if um._valor_ficha(ficha, g) is not None]
    return out


def _tipos_citables(fila):
    """La ficha solo se cita en un requisito no funcional (`_motivo_ref` del modelo)."""
    return ("manual", "mapa", "ficha") if fila.get("clase") == "no_funcional" else ("manual", "mapa")


def _maximo(_fila):
    from . import redactor_urs_modelo as um
    return um.ORIGENES_MAX


CITA = _af.Cita(unidades_de=_unidades, base_t=_base_de_item, base_a=_base_de_actores, campos_t=CAMPOS_TEXTO, campos_a=CAMPOS_TEXTO,
                clases=("funcional", "no_funcional"), permitidos_de=lambda pq: [str((pq.get("sistema") or {}).get("nombre") or "")],
                tipos_de=_tipos_citables, ya_citados=lambda fila, pq: (), maximo_de=_maximo)


def _origenes_de(fila, _paquete):
    return [o for o in fila.get("origenes") or [] if isinstance(o, dict)]


def _texto_de_origen(o, paquete):
    from . import redactor_urs_modelo as um
    return um._texto_del_origen(o, paquete)


TAREA = _af.Tarea(cita=CITA, origenes_de=_origenes_de, texto_de=_texto_de_origen)


def terminos(ctx):
    return (_af.hallazgos_de_terminos(ctx, _base_de_item, lambda pq: [str((pq.get("sistema") or {}).get("nombre") or "")], campos_texto=CAMPOS_TEXTO,
                                      cita=CITA)
            + _af.hallazgos_de_controles(ctx, _base_de_item)
            + _af.hallazgos_de_actores(ctx, _base_de_actores, campos_texto=CAMPOS_TEXTO, clases=("funcional", "no_funcional"), cita=CITA)
            + _af.hallazgos_de_cita(ctx, CITA)
            + _af.hallazgos_de_tarea(ctx, TAREA))


def puntos_sin_tema(ctx):
    return _af.hallazgos_de_tema_de_puntos(ctx, _base_de_item)


def _ya_marcada(ctx, ident):
    g = generico()
    return any(i == ident and len(f) > 1 and _af.FRASE_CARENCIA in g._texto_celda(f[1]) for i, f, _fu, _s in filas_req(ctx))


def _descripciones_de_brechas(ctx) -> str:
    """El texto de las brechas del HLRA guardado: el documento no guarda los origenes de cada brecha, asi que se compara por lo que dicen."""
    hlra = (ctx.get("documentos") or {}).get("HLRA")
    textos = []
    for s in (hlra.get("secciones") or []) if isinstance(hlra, dict) else []:
        if isinstance(s, dict) and s.get("tipo") == "tarjeta-gap" and isinstance(s.get("descripcion"), str):
            textos.append(s["descripcion"])
    return " ".join(textos)


def carencias(ctx):
    brechas = _descripciones_de_brechas(ctx)
    out = _af.hallazgos_de_carencias(ctx, lambda it, pq: _base_de_item(it, pq) + " " + brechas, _ya_marcada)
    for codigo, ident in out:
        for i, f, _fu, _s in filas_req(ctx):
            if i == ident:
                actual = generico()._texto_celda(f[1])
                ctx["fixes"][(codigo, ident)] = {"a": "marcar como carencia", "aplicar": [("fila", ident, 1, f"{actual} | {_af.FRASE_CARENCIA}")]}
                break
    return out


def _gaps_guardados(ctx):
    h = (ctx["documentos"] or {}).get("HLRA")
    return [s["id"] for s in (h.get("secciones") if isinstance(h, dict) else None) or []
            if isinstance(s, dict) and s.get("tipo") == "tarjeta-gap" and isinstance(s.get("id"), str)]


def completitud(ctx):
    out, g = [], generico()
    ids_fila = {i for i, _f, _x, _s in filas_req(ctx)}
    for ident in ctx["ids"].values():
        if ident.upper() not in ids_fila:
            out.append(("fila_ausente", ident))
    if ctx["base"] is None:
        for s, _c, _n in g._ubicaciones(ctx["doc"]):
            if isinstance(s, dict) and g._norm(s.get("titulo")) == g._norm(T_EXCL):
                citados = {m for t in g._cadenas(s.get("filas")) for m in re.findall(r"GAP-\d{3,4}", t)}
                out += [("gap_sin_exclusion", gid) for gid in _gaps_guardados(ctx) if gid not in citados]
    fuera_items = sum(1 for i in ctx["items"] if i.get("estado") == "fuera_alcance" and i.get("clase") != _af.CLASE_PUNTO)
    if ctx["base"] is None and fuera_items != recuento(ctx)["fuera"]:
        out.append(("conteo_distinto", "fuera_alcance"))
    return out


def integridad(ctx):
    """Temas de integridad de datos que ningun requisito en alcance toca (solo si la ficha declara registros o firma electronica)."""
    g = generico()
    textos = [g._texto_celda(f[1]) for _i, f, fuera, _s in filas_req(ctx) if not fuera and len(f) > 1]
    return [(_int.CODIGO, tema) for tema in _int.temas_faltantes(textos, ctx.get("paquete"))]


def _por_seccion(ctx, sec):
    return sum(1 for _i, f, _x, s in filas_req(ctx) if s is sec)


AFIRMACIONES = (
    Afirmacion("total_requerimientos",
               r"^(\d+) requerimientos \((\d+) Funcionales \+ (\d+) No Funcionales\)(?:; (\d+) fuera del alcance de esta versión)?$",
               lambda ctx, s: (recuento(ctx)["total"], recuento(ctx)["fun"], recuento(ctx)["nf"], recuento(ctx)["fuera"] or None)),
    Afirmacion("filas_de_la_tabla", r"^Los siguientes (\d+) requisitos se (?:retiran del alcance|agregan fuera del alcance)",
               lambda ctx, s: (_filas_de_la_seccion(s),)),
    Afirmacion("resumen_mandatory", r"^Mandatory \(M\): (\d+)$", lambda ctx, s: (recuento(ctx)["M"],)),
    Afirmacion("resumen_desirable", r"^Desirable \(D\): (\d+)$", lambda ctx, s: (recuento(ctx)["D"],)),
    Afirmacion("resumen_funcionales", r"^Total funcionales: (\d+)$", lambda ctx, s: (recuento(ctx)["fun"],)),
    Afirmacion("resumen_no_funcionales", r"^No funcionales: (\d+) \(NF\)$", lambda ctx, s: (recuento(ctx)["nf"],)),
    Afirmacion("resumen_total", r"^TOTAL: (\d+) URS$", lambda ctx, s: (recuento(ctx)["total"],)),
    Afirmacion("resumen_critico", r"^CRÍTICO: (\d+)$", lambda ctx, s: (recuento(ctx)["CRITICO"],)),
    Afirmacion("resumen_alto", r"^ALTO: (\d+)$", lambda ctx, s: (recuento(ctx)["ALTO"],)),
    Afirmacion("resumen_medio", r"^MEDIO: (\d+)$", lambda ctx, s: (recuento(ctx)["MEDIO"],)),
)

DECLARACION = Declaracion(
    prefijos=(("URS", None), ("URS-NF", None)),
    refs={"URS": None, "URS-NF": None, "GAP": "HLRA"},
    afirmaciones=AFIRMACIONES, calculos=(calculos, terminos, carencias, _af.hallazgos_de_puntos, puntos_sin_tema, _pv.urs, integridad), completitud=(completitud,),
    menciones=((r"\bsección (\d+)", T_FUNC),), cita=CITA,
    ignorables=(r"^\d+$", r"al menos 1 TC|\d+ usuarios$", r"^[^:]{1,80}: \d+$", r"\d+% de los URS|al menos 1 test case|^1 test|\d+ años"))
