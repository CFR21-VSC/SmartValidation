"""Autoverificacion del VP: lo que este tipo declara a la base comun (redactor_base_autoverificar). El documento armado no puede
contradecir al HLRA guardado (categoria GAMP, documentos, alcance de PQ, IRO), cada afirmacion del modelo tiene que citar una fuente que
exista y nada de lo aceptado puede faltar. Cada hallazgo se puede volver a editar o guardar igual con la decision registrada: los datos
regulatorios nunca se corrigen solos."""
from . import codigo_documento, redactor_afirmaciones as _af
from . import redactor_vp_documento as vd, redactor_vp_modelo as mod
from .redactor_base_autoverificar import Declaracion


def _vivos(ctx, clases=mod.CLASES):
    return [i for i in ctx["items"] or [] if isinstance(i, dict) and i.get("estado") not in ("descartado", "fuera_alcance")
            and i.get("clase") in clases]


def _secciones(ctx, tipo=None, titulo=None):
    return [s for s in ctx["doc"].get("secciones") or [] if isinstance(s, dict) and (tipo is None or s.get("tipo") == tipo)
            and (titulo is None or s.get("titulo") == titulo)]


def contra_el_hlra(ctx):
    paquete = ctx["paquete"]
    gamp, h = str(paquete["gamp"]), paquete["hlra"]
    doc = ctx["doc"]
    out = []
    referencia = _secciones(ctx, "tabla-info", vd.TITULO_REFERENCIA)
    valores = {f.get("campo"): f.get("valor") for s in referencia for f in s.get("filas") or []}
    categoria = str((doc.get("document") or {}).get("gampCategory", ""))
    if not categoria.startswith(f"GAMP {gamp}") or valores.get("Categoría GAMP") != h["categoria"]:
        out.append(("gamp_distinto", "document"))
    iro = h["iro"]
    esperado = f"{iro['indice']} — Nivel {iro['nivel']}" if iro["indice"] else "—"
    if valores.get("IRO Calculado") != esperado:
        out.append(("iro_distinto", "HLRA"))
    suf = str((doc.get("package") or {}).get("code") or "")      # el sufijo con que se armo (ficha o codigo del proyecto)
    en_doc = [str(f[1]) for s in _secciones(ctx, "tabla", vd.TITULO_DOCUMENTOS) for f in s.get("filas") or []]
    if sorted(en_doc) != sorted(codigo_documento.codigo(d["sigla"], suf) for d in vd.aplican(paquete)):
        out.append(("documentos_distintos_del_hlra", "DOCUMENTOS"))
    if (doc.get("validationScope") or {}).get("pq") is not vd.hay_pq(paquete):
        out.append(("alcance_pq_distinto", "PQ"))
    if gamp in ("4", "5") and not vd.hay_pq(paquete):
        out.append(("hlra_ppq_no_obligatorio", "PQ"))
    return out


def citas(ctx):
    """Cada afirmacion del modelo cita al menos una fuente y todas existen."""
    conocidas = set(mod.unidades_por_clave(ctx["paquete"]))
    out = []
    for it in _vivos(ctx, mod.CLASES_MODELO):
        origenes = [o for o in it.get("origenes") or [] if isinstance(o, dict)]
        if not origenes or any((o.get("tipo"), o.get("ref")) not in conocidas for o in origenes):
            out.append(("cita_inexistente", f"{it['clase']}-{it.get('orden', 0)}"))
    return out


def textos(ctx):
    """Lo que la persona pudo cambiar al editar: categoria contradicha, juicios de aptitud, terminos y controles que la fuente no trae."""
    paquete = ctx["paquete"]
    out = []
    for it in _vivos(ctx, mod.CLASES_MODELO):
        donde = f"{it['clase']}-{it.get('orden', 0)}"
        if mod.gamp_contradicho(it.get("texto", ""), paquete):
            out.append(("gamp_distinto", donde))
        if _af.tiene_juicio(it.get("texto")):
            out.append(("texto_con_juicio", donde))
    solo = {**ctx, "items": _vivos(ctx, mod.CLASES_MODELO)}
    base_de = lambda it, pq: mod.base_de_origenes(it.get("origenes") or [], pq)      # noqa: E731
    return out + _af.hallazgos_de_terminos(solo, base_de, mod.permitidos, campos_texto=frozenset()) + _af.hallazgos_de_controles(solo, base_de)


def completitud(ctx):
    """Nada de lo aceptado queda fuera en silencio."""
    n = {c: len([i for i in _vivos(ctx) if i["clase"] == c]) for c in mod.CLASES}
    out = []
    proposito = _secciones(ctx, "texto", "PROPÓSITO")
    if not proposito or len(proposito[0].get("bloques") or []) != n["proposito"] + 2:
        out.append(("conteo_distinto", "proposito"))
    for s in _secciones(ctx, "lista-incluido-excluido"):
        if len(s.get("incluido") or []) != n["alcance_incluido"] + 3:
            out.append(("conteo_distinto", "alcance_incluido"))
        if len(s.get("excluido") or []) != max(1, n["alcance_excluido"]):
            out.append(("conteo_distinto", "alcance_excluido"))
    calificacion = [s for s in _secciones(ctx, "texto") if str(s.get("titulo", "")).startswith("ALCANCE DE CALIFICACIÓN")]
    if not calificacion or len(calificacion[0].get("bloques") or []) != n["estrategia"] + 1:
        out.append(("conteo_distinto", "estrategia"))
    for clase, titulo in (("responsable", "RESPONSABILIDADES"), ("cronograma", "CRONOGRAMA DEL PROYECTO")):
        filas = [s for s in _secciones(ctx, "tabla", titulo)]
        if not filas or len(filas[0].get("filas") or []) != max(1, n[clase]):
            out.append(("conteo_distinto", clase))
    return out


DECLARACION = Declaracion(calculos=(contra_el_hlra, citas, textos), completitud=(completitud,),
                          ignorables=(r"\b\d{2,3}%", r"\bv\d+(?:\.\d+)*"))
