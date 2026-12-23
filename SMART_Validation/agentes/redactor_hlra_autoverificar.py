"""Autoverificacion del HLRA: lo que este tipo declara a la base comun (redactor_base_autoverificar). Recalcula el indice y el nivel con
`riesgo.clasificar_riesgo` desde los factores escritos en el documento, y compara los estados de los 20 documentos con la matriz por
categoria y con lo que la persona confirmo."""
import json
import os
import re

from .redactor_base_autoverificar import Afirmacion, Declaracion, generico, riesgo
from . import redactor_afirmaciones as _af
from . import redactor_procesos_verificar as _pv

# Campos de `campos` que escribe el modelo (texto libre que se verifica contra las fuentes) y los que no (los calcula el codigo o son listas
# cerradas). Todo campo o propiedad del esquema tiene que estar en una de las dos listas (o ser estructura): lo exige tests/test_redactor_terminos_campos.py.
CAMPOS_TEXTO = frozenset(("funcion_sistema", "impacto", "control", "titulo"))
CAMPOS_NO_TEXTO = frozenset(("criticidad", "criticidad_propuesta", "verif_oq", "severidad", "tema", "contradiccion", "factor", "nivel", "referencia"))
CLAVES_DE_ESTRUCTURA = frozenset(("alcance_incluido", "alcance_excluido", "procesos", "funciones", "brechas", "contexto", "indice", "estrategia",
                                  "conclusion", "texto", "origenes", "proceso", "funcion", "descripcion", "S", "P", "D", "valor", "justificacion", "tipo", "ref"))
_MATRIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "redactor_hlra_matriz.json")
_ROTULO = {"CRITICO": "Crítica", "ALTO": "Alta", "MEDIO": "Media"}
_RE_IRO = re.compile(r"(\d+) × (\d+) × (\d+) = (\d+)")


def _matriz():
    with open(_MATRIZ, encoding="utf-8") as f:
        return json.load(f)


def _secs(ctx, tipo=None, titulo=None):
    g = generico()
    return [(s, c) for s, c, _n in g._ubicaciones(ctx["doc"]) if isinstance(s, dict) and (tipo is None or s.get("tipo") == tipo)
            and (titulo is None or g._norm(s.get("titulo")) == g._norm(titulo))]


def _factores(ctx):
    for s, _c in _secs(ctx, "formula-rai"):
        return {f.get("var"): f.get("valor") for f in s.get("factores") or [] if isinstance(f, dict)}
    return {}


def _iro(ctx):
    f = _factores(ctx)
    r = riesgo().clasificar_riesgo(f.get("S"), f.get("P"), f.get("D"), "v2")
    return f, r


def _gamp(ctx):
    return str(ctx["paquete"].get("gamp", ""))


def calculos(ctx):
    out, g = [], generico()
    f, r = _iro(ctx)
    if r["nivel"] is None:
        return [("iro_fuera_de_rango", "formula-rai")]
    conf = ctx["confirmaciones"] or {}
    if any(f.get(v) != conf.get(v) for v in ("S", "P", "D")):
        out.append(("iro_factores", "formula-rai"))
    for s, _c in _secs(ctx, "box-resultado-rai"):
        correcto = f"{f['S']} × {f['P']} × {f['D']} = {r['indice']}"
        if s.get("calculo") != correcto:
            out.append(("iro_indice", "box-resultado-rai"))
            ctx["fixes"][("iro_indice", "box-resultado-rai")] = {"a": correcto, "aplicar": [("campo", "box-resultado-rai", "calculo", correcto)]}
        if s.get("nivel") != r["nivel"]:
            out.append(("iro_nivel", "box-resultado-rai"))
            ctx["fixes"][("iro_nivel", "box-resultado-rai")] = {"a": str(r["nivel"]), "aplicar": [("campo", "box-resultado-rai", "nivel", r["nivel"])]}
    if not _secs(ctx, "box-resultado-rai"):
        out.append(("iro_sin_resultado", "box-resultado-rai"))
    # categoria GAMP: la del paquete en la portada, en la caja de resultado y en la conclusion
    gamp = _gamp(ctx)
    if not re.match(rf"^GAMP {gamp}\b", str((ctx["doc"].get("document") or {}).get("gampCategory", ""))):
        out.append(("gamp_distinto", "document"))
    for s, _c in _secs(ctx, "caja-resultado"):
        if not str(s.get("titulo", "")).startswith(f"GAMP {gamp} "):
            out.append(("gamp_distinto", "caja-resultado"))
    # estados de los documentos de la validacion
    m = _matriz()
    por_etiqueta = {d["etiqueta"]: d["sigla"] for d in m["documentos"]}
    esperado = dict(m["estados"].get(gamp, {}))
    for clave in m["juicio"].get(gamp, []):
        esperado[clave.upper()] = conf.get(f"juicio_{clave}")
    esperado["IPQ"] = esperado["RPQ"] = esperado.get("PPQ", "Obligatorio")
    estado_de = {}
    for s, _c in _secs(ctx, "tabla-docs-aplicables"):
        for fila in s.get("filas") or []:
            sigla = por_etiqueta.get(fila.get("documento"))
            if sigla:
                estado_de[sigla] = fila.get("estado")
                if fila.get("estado") != esperado.get(sigla, "Obligatorio"):
                    out.append(("estado_documento", sigla))
    for sigla in ("PIQ", "IIQ", "RIQ", "POQ", "IOQ", "ROQ"):
        if estado_de.get(sigla) != "Obligatorio":
            out.append(("triada_inseparable", sigla))
    for sigla in ("IPQ", "RPQ"):
        if estado_de.get(sigla) != estado_de.get("PPQ"):
            out.append(("triada_inseparable", sigla))
    # tabla «Documentos de la Validacion»: exactamente los que no son «No aplica», numerados 1..N
    for s, _c in _secs(ctx, titulo="Documentos de la Validación"):
        siglas = [str(fila[1]).split("-", 1)[0] for fila in s.get("filas") or [] if isinstance(fila, list) and len(fila) == 4]
        if sorted(siglas) != sorted(k for k, v in estado_de.items() if v != "No aplica"):
            out.append(("documentos_de_la_validacion", "tabla"))
        if [str(fila[0]) for fila in s.get("filas") or []] != [str(k) for k in range(1, len(siglas) + 1)]:
            out.append(("documentos_de_la_validacion", "numeracion"))
    # criticidad de cada funcion, proceso y brecha = lo que la persona confirmo
    funciones = [i for i in ctx["items"] if i.get("clase") == "funcion"]
    filas_fc = [fila for s, _c in _secs(ctx, titulo="FUNCIONES CRÍTICAS GxP") for fila in s.get("filas") or []]
    for it in funciones:
        ident = ctx["ids"].get(it["id"])
        fila = next((x for x in filas_fc if isinstance(x, list) and x and g._texto_celda(x[0]) == ident), None)
        crit = (it.get("confirmado") or {}).get("criticidad")
        if fila is None or len(fila) != 5 or fila[3] != _ROTULO.get(crit) or fila[4] != ("Sí" if crit == "CRITICO" else "No"):
            out.append(("funcion_criticidad", ident or "FC"))
    return out


def _fix_conclusion(ctx, viejos):
    """La correccion de cualquier hallazgo sobre el texto de la conclusion es siempre la conclusion que calcula el codigo: dos correcciones
    distintas sobre el mismo texto se pisarian y ganaria la ultima."""
    from . import redactor_hlra_documento as hd
    calculada = hd.armar_conclusion([i for i in ctx["items"] or [] if isinstance(i, dict)], ctx["paquete"])["texto"]
    return {"a": FIX_CONCLUSION, "aplicar": [("texto", t, calculada) for t in viejos]}


def juicios(ctx):
    """2.1: ni la conclusion ni la estrategia afirman viabilidad, aptitud o recomiendan (lo decide la persona). La conclusion tiene correccion
    propuesta: la conclusion que calcula el codigo; la estrategia no (una vineta menos cambia el documento)."""
    out = []
    for s, _c in _secs(ctx, "caja-conclusion"):
        malos = [t for t in s.get("parrafos") or [] if isinstance(t, str) and _af.tiene_juicio(t)]
        if malos:
            out.append(("conclusion_con_juicio", "CONCLUSION"))
            ctx["fixes"][("conclusion_con_juicio", "CONCLUSION")] = _fix_conclusion(ctx, malos)
    for s, _c in _secs(ctx, "texto", "ESTRATEGIA DE VALIDACIÓN"):
        if any(isinstance(t, str) and _af.tiene_juicio(t) for b in s.get("bloques") or [] if isinstance(b, dict) for t in [b.get("texto"), *(b.get("bullets") or [])]):
            out.append(("estrategia_con_juicio", "ESTRATEGIA"))
    return out


def menciones_sin_cita(ctx):
    """La conclusion y el alcance solo nombran funciones o brechas que sus origenes respaldan: si el texto nombra una (por su nombre o titulo) y
    ninguno de sus origenes es de esa funcion o brecha, es una mencion sin cita. La conclusion tiene correccion (la que calcula el codigo)."""
    nombrados = []
    for it in ctx["items"] or []:
        if isinstance(it, dict) and it.get("estado") != "descartado" and it.get("clase") in ("funcion", "brecha"):
            nombre = it.get("texto") if it["clase"] == "funcion" else (it.get("campos") or {}).get("titulo")
            if isinstance(nombre, str) and len(_af.norm(nombre)) >= 8:
                nombrados.append((_af.norm(nombre), _af.claves_de_origen(it.get("origenes"))))
    out = []
    en_doc = {t for s, _c in _secs(ctx, "caja-conclusion") for t in s.get("parrafos") or [] if isinstance(t, str)}      # ya corregida: no se repite
    for it in ctx["items"] or []:
        if (not isinstance(it, dict) or it.get("estado") == "descartado" or not isinstance(it.get("texto"), str)
                or it.get("clase") not in ("conclusion", "alcance_incluido", "alcance_excluido")
                or (it["clase"] == "conclusion" and it["texto"] not in en_doc)):
            continue
        t, citados = _af.norm(it["texto"]), _af.claves_de_origen(it.get("origenes"))
        if any(re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", t) and o and not (citados & o) for n, o in nombrados):
            donde = "CONCLUSION" if it["clase"] == "conclusion" else "ALCANCE"
            out.append(("mencion_sin_cita", donde))
            if donde == "CONCLUSION":
                ctx["fixes"][("mencion_sin_cita", donde)] = _fix_conclusion(ctx, [it["texto"]])
    return sorted(set(out))


_RE_ID_CITADO = re.compile(r"(?<![a-z0-9])(fc|gap)-(\d{1,4})(?![a-z0-9])")
_RE_CONTEO = re.compile(r"(?<![a-z0-9])(\d+|" + "|".join(_af._PALABRAS_NUMERO) + r")\s+(funcion(?:es)?|brechas?|interfaz|interfaces)(?![a-z0-9])")
FIX_CONCLUSION = "conclusion calculada"


def conclusion_editada(ctx):
    """Una conclusion que la persona edito se respeta, pero tiene que seguir diciendo la verdad del documento: no cita un FC o GAP que no
    esta, sus cantidades de funciones, brechas e interfaces coinciden con las del documento y no quedo desactualizada (los items que entran
    cambiaron despues de editarla). Cada hallazgo tiene como salida volver a la conclusion que calcula el codigo (o guardar igual)."""
    from . import redactor_hlra_documento as hd
    items = [i for i in ctx["items"] or [] if isinstance(i, dict)]
    out = []
    en_doc = {t for s, _c in _secs(ctx, "caja-conclusion") for t in s.get("parrafos") or [] if isinstance(t, str)}
    for it in items:
        if it.get("clase") != "conclusion" or it.get("estado") == "descartado" or not (it.get("estado") == "editado" or it.get("editado")) \
                or not isinstance(it.get("texto"), str) or it["texto"] not in en_doc:       # ya corregida: no se repite
            continue
        hallados = set()
        guardada = (it.get("confirmado") or {}).get("_concl")
        if isinstance(guardada, dict) and isinstance(guardada.get("h"), str) and guardada["h"] != hd.huella_conclusion(items):
            hallados.add("conclusion_desactualizada")
        t = _af.norm(it["texto"])
        presentes = {(m.group(1), int(m.group(2))) for ident in ctx["ids"].values() for m in [_RE_ID_CITADO.fullmatch(str(ident).lower())] if m}
        if any((fam, int(n)) not in presentes for fam, n in _RE_ID_CITADO.findall(t)):
            hallados.add("conclusion_cita_inexistente")
        vivos = hd._vivos(items)
        reales = {"f": sum(1 for i in vivos if i.get("clase") == "funcion"), "b": sum(1 for i in vivos if i.get("clase") == "brecha"),
                  "i": len(hd.interfaces_de(ctx["paquete"]))}
        for m in _RE_CONTEO.finditer(t):
            if m.group(1) in ("una", "uno"):       # «una brecha de acceso»: articulo, no cantidad
                continue
            n = int(m.group(1)) if m.group(1).isdigit() else _af._PALABRAS_NUMERO[m.group(1)]
            if n != reales[m.group(2)[0]]:
                hallados.add("conclusion_conteo")
        for codigo in hallados:
            out.append((codigo, "CONCLUSION"))
            calculada = hd.armar_conclusion(items, ctx["paquete"])["texto"]
            ctx["fixes"][(codigo, "CONCLUSION")] = {"a": FIX_CONCLUSION, "aplicar": [("texto", it["texto"], calculada)]}
    return sorted(set(out))


def _base_de_item(it, paquete):
    """El texto de las fuentes que cita el item (manual, ficha, descripcion o proceso) y los nombres propios de esas fuentes."""
    from . import redactor_hlra_modelo as hm
    og = [o for o in it.get("origenes") or [] if isinstance(o, dict)]
    return hm._base_de_origenes(og, paquete) + " " + hm._fuente_norma(og, paquete)


def terminos(ctx):
    return (_af.hallazgos_de_terminos(ctx, _base_de_item, lambda pq: [str((pq.get("sistema") or {}).get("nombre") or "")], campos_texto=CAMPOS_TEXTO)
            + _af.hallazgos_de_controles(ctx, _base_de_item))


def completitud(ctx):
    out, g = [], generico()
    por_clase = {}
    for it in ctx["items"]:
        por_clase[it.get("clase")] = por_clase.get(it.get("clase"), 0) + 1
    fc = [i for i in ids_def(ctx, "FC")]
    if len(fc) != por_clase.get("funcion", 0):
        out.append(("conteo_distinto", "funcion"))
    if len(ids_def(ctx, "GAP")) != por_clase.get("brecha", 0):
        out.append(("conteo_distinto", "brecha"))
    n_proc = por_clase.get("proceso", 0)
    for s, _c in _secs(ctx, titulo="PROCESOS GxP IMPACTADOS"):
        reales = [f for f in s.get("filas") or [] if isinstance(f, list) and g._texto_celda(f[0]) != "—"]
        if len(reales) != n_proc:
            out.append(("conteo_distinto", "proceso"))
    for s, _c in _secs(ctx, "lista-incluido-excluido"):
        if len(s.get("incluido") or []) != por_clase.get("alcance_incluido", 0) + 2:
            out.append(("conteo_distinto", "alcance_incluido"))
        if len(s.get("excluido") or []) != max(1, por_clase.get("alcance_excluido", 0)):
            out.append(("conteo_distinto", "alcance_excluido"))
    for ident in ctx["ids"].values():
        if ident.upper() not in {i.upper() for i in fc} | {i.upper() for i in ids_def(ctx, "GAP")}:
            out.append(("fila_ausente", ident))
    return out


def ids_def(ctx, familia):
    g = generico()
    return [i.upper() for i, _c, _k in g.ids_definidos(ctx["doc"]) if g.familia_de(i.upper()) == familia]


def _tarjetas(ctx):
    return len(ids_def(ctx, "GAP"))


AFIRMACIONES = (
    Afirmacion("iro_calculo", r"(\d+) × (\d+) × (\d+) = (\d+)",
               lambda ctx, s: (lambda f, r: (f.get("S"), f.get("P"), f.get("D"), r["indice"]))(*_iro(ctx))),
    Afirmacion("iro_nivel_frase", r"con nivel de riesgo (\w+)\.$", lambda ctx, s: (_iro(ctx)[1]["nivel"],)),
    Afirmacion("brechas_total", r"^Se identificaron (\d+) brecha\(s\), cada una con su control compensatorio\.$", lambda ctx, s: (_tarjetas(ctx),)),
    Afirmacion("gamp_conclusion", r"^El sistema .+ queda categorizado como GAMP (\d) — ", lambda ctx, s: (_gamp(ctx),), corregible=False),
)

DECLARACION = Declaracion(
    prefijos=(("FC", 1), ("GAP", 1)),
    refs={"FC": None, "GAP": None},
    afirmaciones=AFIRMACIONES, calculos=(calculos, juicios, menciones_sin_cita, conclusion_editada, terminos, _pv.hlra), completitud=(completitud,),
    ignorables=(r"^\d+$", r"\b4 etapas CAPA", r"\b(?:S|P|D) \(1-\d\)|^1-\d$", r"\b1-[35]\b", r"\b\d{1,2} documentos"))
