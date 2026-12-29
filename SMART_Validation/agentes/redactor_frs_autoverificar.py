"""Autoverificacion del FRS: lo que este tipo declara a la base comun (redactor_base_autoverificar). Todo se recalcula desde el FRS
armado y desde el URS GUARDADO del proyecto (su JSON), no desde el paquete ni con las funciones del armador."""
import re

from .redactor_base_autoverificar import Afirmacion, Declaracion, _h, generico
from . import redactor_afirmaciones as _af
from . import redactor_frs_raices as _rz
from . import redactor_procesos_verificar as _pv

_ORDEN = {"MEDIO": 0, "ALTO": 1, "CRITICO": 2}
MAX_OBLIGATORIOS_LISTADOS = 100      # «Guardar igual» devuelve a lo sumo 200 hallazgos: la lista no puede llenar ese tope
_CRIT = {"critico": "CRITICO", "critica": "CRITICO", "alto": "ALTO", "alta": "ALTO", "medio": "MEDIO", "media": "MEDIO"}
_RE_URS = re.compile(r"(?<![A-Za-z0-9])(URS(?:-NF)?-\d{3,4})(?![A-Za-z0-9])")
COLS_ORIGEN = ("urs origen", "justificacion / origen")
# Campos de `campos` que escribe el modelo (texto libre que se verifica contra las fuentes) y los que no (los calcula el codigo o son listas
# cerradas). Todo campo o propiedad del esquema tiene que estar en una de las dos listas (o ser estructura): lo exige tests/test_redactor_terminos_campos.py.
CAMPOS_TEXTO = frozenset(("protocolo", "rotulo", "notificacion", "entradas", "resultado"))
# `cita` es texto copiado de la fuente (cita_no_literal lo verifica contra ella) y `hecho` es el dato en disputa en pocas palabras: ninguno de los
# dos llega a un item ni al documento, solo sirven para aceptar o descartar la contradiccion (el hecho debe figurar en todas las citas literales);
# lo que si se publica de la contradiccion, su `texto`, ya pasa por el control de terminos como el de cualquier item.
CAMPOS_NO_TEXTO = frozenset(("urs_origen", "cita", "hecho", "urs", "destino", "paginas"))      # `paginas`: referencias que pone el codigo
CLAVES_DE_ESTRUCTURA = frozenset(("requisitos", "sin_funcion", "logica_no_documentada", "puntos_abiertos", "contradicciones", "clase", "texto", "origenes", "tipo", "ref"))
T_FUNC, T_IF, T_DES, T_ERR, T_CRIT = ("REQUERIMIENTOS FUNCIONALES", "REQUERIMIENTOS DE INTERFAZ", "REQUERIMIENTOS DE PERFORMANCE",
                                      "MANEJO DE ERRORES Y EXCEPCIONES", "CRITERIOS DE ACEPTACIÓN DEL FRS")


def _crit(c):
    g = generico()
    return _CRIT.get(g._norm(g._texto_celda(c)), "")


def urs_guardado(ctx) -> dict:
    """{id: {"tipo","crit","nf","en_alcance","legible","texto"}} leido del JSON del URS guardado (filas con un id URS en la primera celda)."""
    g = generico()
    cache = ctx.setdefault("_urs", None)
    if cache is not None:
        return cache
    doc = (ctx["documentos"] or {}).get("URS")
    out = {}
    for s in (doc.get("secciones") if isinstance(doc, dict) else None) or []:
        if not isinstance(s, dict) or s.get("tipo") != "tabla":
            continue
        fuera = g._norm(s.get("alcanceRequisitos")) == "fuera-del-alcance"
        for f in s.get("filas") or []:
            if isinstance(f, list) and f and re.fullmatch(r"URS(?:-NF)?-\d{3,4}", g._texto_celda(f[0]).upper()):
                ident = g._texto_celda(f[0]).upper()
                tipo = g._texto_celda(f[3]).upper() if len(f) > 3 else ""
                crit = _crit(f[4]) if len(f) > 4 else ""
                out[ident] = {"tipo": tipo, "crit": crit, "nf": ident.startswith("URS-NF-"), "en_alcance": not fuera,
                              "legible": tipo in ("M", "D") and bool(crit),
                              "texto": g._texto_celda(f[2]) if len(f) > 2 else ""}
    ctx["_urs"] = out
    return out


def _base_de_item(it, paquete):
    """El texto de los URS que cita el requisito mas lo que dicen los origenes que cita y sus nombres propios."""
    from . import redactor_frs_modelo as fm
    urs = (it.get("campos") or {}).get("urs_origen") or []
    og = [o for o in it.get("origenes") or [] if isinstance(o, dict)]
    return fm._base(urs, og, paquete) + " " + fm._fuente_norma(urs, og, paquete)


def puntos_sin_tema(ctx):
    return _af.hallazgos_de_tema_de_puntos(ctx, _base_de_item)


def _base_de_actores(it, paquete):
    """La base del requisito mas lo que hereda del URS que traza: el texto de las fuentes primarias que cita ese URS y los actores de la ficha y del mapa."""
    from . import redactor_frs_modelo as fm
    og = [o for o in it.get("origenes") or [] if isinstance(o, dict)]
    h = fm.origenes_heredados(it, paquete)
    textos = []
    for o in h["refs"]:
        try:
            textos.append(fm._texto_del_origen(o, paquete))
        except Exception:      # noqa: BLE001 - un origen heredado que no se puede leer no aporta texto
            pass
    return " ".join([_base_de_item(it, paquete)] + textos + h["piezas"] + [_af.actores_declarados(og + h["refs"], paquete)])


def _unidades(paquete):
    """Las fuentes que un requisito puede citar: items de manual, pasos del mapa y las partes de la ficha que el modelo resuelve."""
    from . import redactor_frs_modelo as fm
    out = _af.unidades_de_manual_y_mapa(paquete)
    for grupo in ("roles_usuarios", "interfaces", "instalacion", "ia"):
        out += [{"tipo": "ficha", "ref": r, "doc": "", "rotulo": _af.rotulo_de_ficha(r)} for r in fm._refs_de_ficha(grupo, paquete)]
    return out


def _heredados(fila, paquete):
    """Lo que el requisito ya recibe del URS que traza: no se sugiere de nuevo."""
    from . import redactor_frs_modelo as fm
    return {(o["tipo"], o["ref"]) for o in fm.origenes_heredados(fila, paquete)["refs"]}


def _maximo(_fila):
    from . import redactor_frs_modelo as fm
    return fm.ORIGENES_MAX


CLASES_CITA = ("funcional", "interfaz", "desempeno", "error", "regla")
CITA = _af.Cita(unidades_de=_unidades, base_t=_base_de_item, base_a=_base_de_actores, campos_t=CAMPOS_TEXTO, campos_a=CAMPOS_TEXTO,
                clases=CLASES_CITA, permitidos_de=lambda pq: [str((pq.get("sistema") or {}).get("nombre") or "")],
                tipos_de=lambda fila: ("manual", "mapa", "ficha"), ya_citados=_heredados, maximo_de=_maximo)


def _origenes_de(fila, paquete):
    """Lo que el requisito cita mas lo que hereda del URS que traza (el FRS no trae las funciones de los pasos: se apoya en lo heredado)."""
    from . import redactor_frs_modelo as fm
    return [o for o in fila.get("origenes") or [] if isinstance(o, dict)] + fm.origenes_heredados(fila, paquete)["refs"]


def _texto_de_origen(o, paquete):
    from . import redactor_frs_modelo as fm
    return fm._texto_del_origen(o, paquete)


TAREA = _af.Tarea(cita=CITA, origenes_de=_origenes_de, texto_de=_texto_de_origen)


def terminos(ctx):
    return (_af.hallazgos_de_terminos(ctx, _base_de_item, lambda pq: [str((pq.get("sistema") or {}).get("nombre") or "")], campos_texto=CAMPOS_TEXTO,
                                      cita=CITA)
            + _af.hallazgos_de_controles(ctx, _base_de_item)
            + _af.hallazgos_de_actores(ctx, _base_de_actores, campos_texto=CAMPOS_TEXTO, clases=CLASES_CITA, cita=CITA)
            + _af.hallazgos_de_cita(ctx, CITA)
            + _af.hallazgos_de_tarea(ctx, TAREA))


def _tablas(ctx, titulo=None, col0=None):
    g = generico()
    for s, cont, _n in g._ubicaciones(ctx["doc"]):
        if isinstance(s, dict) and s.get("tipo") == "tabla" and (titulo is None or g._norm(s.get("titulo")) == g._norm(titulo)):
            if col0 is None or (s.get("columnas") and g._norm(s["columnas"][0]) in col0):
                yield s, cont


def _filas_frs(ctx):
    """[(id, ids_urs, fila, columnas, seccion)] de las filas de requisitos del FRS (funcionales y de interfaz)."""
    g = generico()
    out = []
    for s, cont in _tablas(ctx, col0=("frs-id", "frs-if-id")):
        for f in s.get("filas") or []:
            if isinstance(f, list) and f:
                out.append((g._texto_celda(f[0]).upper(), _RE_URS.findall(g._texto_celda(f[1]).upper() if len(f) > 1 else ""), f, cont))
    return out


def _citados_en_origen(ctx) -> set:
    return {u for _i, urs, _f, _c in _filas_frs(ctx) for u in urs}


def _en_alcance(ctx) -> set:
    return {i for i, d in urs_guardado(ctx).items() if d["en_alcance"]}


T_SIN_FUNCION = "REQUERIMIENTOS DE USUARIO QUE NO SE RESUELVEN CON UNA FUNCIÓN DEL SISTEMA"


def _con_destino(ctx) -> set:
    """Los URS que el documento declara fuera del FRS (la tabla de destinos)."""
    g = generico()
    return {g._texto_celda(f[0]).upper() for s, _c in _tablas(ctx, titulo=T_SIN_FUNCION) for f in s.get("filas") or []
            if isinstance(f, list) and f}


T_REGLAS = "CÁLCULOS Y REGLAS DEL SISTEMA"
T_LOGICA = "REQUERIMIENTOS CON LÓGICA A CONFIRMAR"


def _con_logica_pendiente(ctx) -> set:
    """Los URS que el documento declara con logica no documentada."""
    g = generico()
    return {g._texto_celda(f[0]).upper() for s, _c in _tablas(ctx, titulo=T_LOGICA) for f in s.get("filas") or []
            if isinstance(f, list) and f}


# ── 6. calculos ──────────────────────────────────────────────────────────────

def calculos(ctx):
    out, g, urs = [], generico(), urs_guardado(ctx)
    if not urs:
        return [("fuente_ausente", "URS")]
    for i, d in urs.items():
        if d["en_alcance"] and not d["legible"]:
            out.append(("urs_ilegible", i))
    alcance = _en_alcance(ctx)
    for ident, origen, fila, cont in _filas_frs(ctx):
        if not origen:
            out.append(("fila_sin_urs_origen", ident))
            continue
        if any(u not in urs for u in origen):
            continue                                    # la referencia inexistente la informa `ref_inexistente`
        for u in origen:
            if u not in alcance:
                out.append(("urs_fuera_de_alcance", u))
        tipo = "M" if any(urs[u]["tipo"] == "M" for u in origen) else "D"
        crit = max((urs[u]["crit"] for u in origen), key=lambda c: _ORDEN.get(c, -1))
        if len(fila) == 5:
            if not ident.startswith("FRS-IF-") and g._texto_celda(fila[3]).upper() != tipo:
                out.append(("herencia_tipo", ident))
            if _crit(fila[4]) != crit:
                out.append(("herencia_criticidad", ident))
    for s, cont in _tablas(ctx, titulo=T_DES):
        for k, f in enumerate(s.get("filas") or [], 1):
            if isinstance(f, list) and len(f) == 3:
                for u in _RE_URS.findall(g._texto_celda(f[2]).upper()):
                    if u not in alcance:
                        out.append(("urs_fuera_de_alcance", u))
    for u in sorted(_con_destino(ctx) | _con_logica_pendiente(ctx)):
        if u in urs and u not in alcance:
            out.append(("urs_fuera_de_alcance", u))
    d = ctx["doc"].get("document") or {}
    esperado = f"{(urs_doc(ctx).get('document') or {}).get('code', '')} v{(urs_doc(ctx).get('document') or {}).get('version', '')}".strip()
    if (d.get("extras") or {}).get("Documento base (URS)") != esperado:
        out.append(("documento_base", "extras"))
    return out


def urs_doc(ctx) -> dict:
    d = (ctx["documentos"] or {}).get("URS")
    return d if isinstance(d, dict) else {}


# ── 8. nada en alcance queda fuera en silencio ───────────────────────────────

_RE_RANGO_URS = re.compile(r"(?<![A-Za-z0-9])(URS(?:-NF)?-)(\d{3,4})\s+A\s+(URS(?:-NF)?-)(\d{3,4})(?![A-Za-z0-9])")


def ids_declarados(texto: str) -> set:
    """Los ids que la lista declara, completa: los sueltos y los rangos «URS-021 a URS-034» (mismo tipo y ancho, hasta 5000 ids)."""
    texto = texto.upper()
    ids = set()
    for pre, a, pre2, b in _RE_RANGO_URS.findall(texto):
        if pre == pre2 and int(a) <= int(b) and int(b) - int(a) < 5000:
            ids |= {f"{pre}{n:0{len(a)}d}" for n in range(int(a), int(b) + 1)}
    return ids | set(_RE_URS.findall(texto))


def completitud(ctx):
    out, g = [], generico()
    alcance = _en_alcance(ctx)
    citados = _citados_en_origen(ctx)
    destinos = _con_destino(ctx)
    sin = sorted(alcance - citados - destinos)
    declarados = set()
    for s, cont in _tablas(ctx, titulo=T_CRIT):
        for f in s.get("filas") or []:
            if isinstance(f, list) and len(f) == 3 and g._texto_celda(f[2]).startswith("Pendiente:"):
                m = re.search(r"\(([^)]*)\)", g._texto_celda(f[2]))
                declarados = ids_declarados(m.group(1) if m else "")
                n = re.match(r"Pendiente: (\d+) URS", g._texto_celda(f[2]))
                if n and int(n.group(1)) != len(declarados):
                    out.append(("cobertura_declarada_falsa", "total_pendientes"))
    for u in sin:
        if u not in declarados:
            out.append(("urs_en_alcance_fuera_en_silencio", u))
    # declarado como pendiente o no, un obligatorio o un critico sin requisito lo decide la persona
    urs = urs_guardado(ctx)
    graves = [u for u in sin if urs[u]["tipo"] == "M" or urs[u]["crit"] == "CRITICO"]
    out += [("urs_obligatorio_sin_frs", u) for u in graves[:MAX_OBLIGATORIOS_LISTADOS]]
    if len(graves) > MAX_OBLIGATORIOS_LISTADOS:
        out.append(("urs_obligatorio_sin_frs_resto", "0"))
    for u in sorted(destinos & citados):
        out.append(("destino_y_frs_a_la_vez", u))
    for u in sorted(destinos & alcance):
        if urs[u]["crit"] == "CRITICO":          # cerrarlo sin funcion del sistema lo decide la persona a conciencia
            out.append(("critico_sin_funcion", u))
    for u in sorted(_con_logica_pendiente(ctx) & alcance):
        if urs[u]["crit"] == "CRITICO":          # probar un critico sin saber su logica lo decide la persona a conciencia
            out.append(("critico_con_logica_no_documentada", u))
    for u in sorted(declarados & citados):
        out.append(("cobertura_declarada_falsa", u))
    ids_fila = {i for i, _u, _f, _c in _filas_frs(ctx)}
    for ident in ctx["ids"].values():
        if ident.upper() not in ids_fila:
            out.append(("fila_ausente", ident))
    por_clase = {}
    for it in ctx["items"]:
        por_clase[it.get("clase")] = por_clase.get(it.get("clase"), 0) + 1
    for clase, titulo in (("desempeno", T_DES), ("error", T_ERR), ("regla", T_REGLAS), ("logica_no_documentada", T_LOGICA)):
        filas = sum(len([f for f in (s.get("filas") or []) if isinstance(f, list)]) for s, _c in _tablas(ctx, titulo=titulo))
        if filas != por_clase.get(clase, 0):
            out.append(("conteo_distinto", clase))
    return out


# ── 9. logica, acceso y calculos: cada hallazgo se puede guardar igual; la correccion, donde el codigo puede calcularla ──

LOGICA_EN_REGLA, ACCESO_A_PROCEDIMIENTO, CALCULO_SIN_REGLA = "logica_posible_en_otra_regla", "acceso_a_procedimiento", "calculo_sin_regla"
# pasos ("item", referencia, clave, valor) que cambian las filas del trabajo para armar el documento (ver `corregir_filas`)
VINCULAR_LOGICA, QUITAR_DESTINO, AGREGAR_LOGICA = "vincular_logica", "quitar_destino", "agregar_logica"


def _ofrecer(ctx, codigo, donde, a, ref, clave, valor=""):
    ctx["fixes"][(codigo, donde)] = {"a": a, "aplicar": [("item", ref, clave, valor)]}


def _filas_de_tabla(ctx, titulo):
    return [f for s, _c in _tablas(ctx, titulo=titulo) for f in s.get("filas") or [] if isinstance(f, list) and f]


def _logica_en_otra_regla(ctx, urs) -> list:
    """Un URS con logica a confirmar que trata de lo mismo que una regla del FRS que cita otro URS. Solo la regla mas afin."""
    g, out = generico(), []
    reglas = [f for f in _filas_de_tabla(ctx, T_REGLAS) if len(f) > 4]
    if not reglas:
        return out
    from . import redactor_frs_documento as dfr, redactor_frs_modelo as fm
    items = dfr._ordenados_por_tanda([i for i in ctx["items"] if i.get("clase") == fm.CLASE_REGLA], fm.CLASE_REGLA)     # el orden de la tabla
    for u in sorted(_con_logica_pendiente(ctx) & set(urs)):
        candidatas = [(_rz.afinidad(urs[u].get("texto"), " ".join(g._texto_celda(c) for c in f[:4])), -k)
                      for k, f in enumerate(reglas, 1) if u not in _RE_URS.findall(g._texto_celda(f[4]).upper())]
        mejor, k = max(candidatas, default=(0, 0))
        if not mejor:
            continue
        donde = f"{u}.regla-{-k}"
        out.append((LOGICA_EN_REGLA, donde))
        it = items[-k - 1] if -k <= len(items) else None
        if it is not None and fm._union_urs(it["campos"]["urs_origen"], [u]) is not None:
            _ofrecer(ctx, LOGICA_EN_REGLA, donde, "vincular a la regla", it["id"], VINCULAR_LOGICA, u)
    return out


def _acceso_a_procedimiento(ctx, urs) -> list:
    from . import redactor_frs_modelo as fm
    g, out = generico(), []
    for f in _filas_de_tabla(ctx, T_SIN_FUNCION):
        u = g._texto_celda(f[0]).upper()
        if len(f) > 3 and u in urs and g._texto_celda(f[3]) == fm.DESTINOS["procedimiento"] and _rz.trata_de_acceso(urs[u].get("texto")):
            out.append((ACCESO_A_PROCEDIMIENTO, u))
            _ofrecer(ctx, ACCESO_A_PROCEDIMIENTO, u, "quitar el destino", u, QUITAR_DESTINO)
    return out


def _calculo_sin_regla(ctx, urs) -> list:
    """Solo criticos: el texto trata de un calculo o de una decision y no tiene regla, ni logica a confirmar, ni destino (ese lo decide
    la persona con `critico_sin_funcion`)."""
    g = generico()
    con_regla = {u for f in _filas_de_tabla(ctx, T_REGLAS) if len(f) > 4 for u in _RE_URS.findall(g._texto_celda(f[4]).upper())}
    tratados = con_regla | _con_logica_pendiente(ctx) | _con_destino(ctx)
    out = []
    for u in sorted(_en_alcance(ctx) - tratados):
        if urs[u]["crit"] == "CRITICO" and _rz.trata_de_calculo(urs[u].get("texto")):
            out.append((CALCULO_SIN_REGLA, u))
            _ofrecer(ctx, CALCULO_SIN_REGLA, u, "sumar a logica a confirmar", u, AGREGAR_LOGICA)
    return out


def logica_y_destinos(ctx):
    urs = urs_guardado(ctx)
    return _logica_en_otra_regla(ctx, urs) + _acceso_a_procedimiento(ctx, urs) + _calculo_sin_regla(ctx, urs)


def _fila_de_logica(filas, urs_id, paquete):
    """La fila de «logica a confirmar» de un URS, con las paginas de su tanda solo si esa tanda respondio. None si el URS no existe."""
    from . import redactor_frs_modelo as fm, redactor_frs_tandas as tn
    r = next((r for r in paquete["urs"]["requisitos"] if r["id"] == urs_id), None)
    tanda = next((t for t in tn.particionar(paquete, max_urs=tn.TANDA_MAX_URS) if urs_id in t["items"]), None)
    if r is None or tanda is None:
        return None
    campos = {"urs_origen": [urs_id]}
    consultas = (paquete.get("consultas") or {}).get(urs_id)      # todo lo que consulto: tandas, repescas y segunda busqueda
    if consultas is not None:
        campos["paginas"] = list(consultas)
    elif any(f.get("tanda") == tanda["id"] for f in filas):
        campos["paginas"] = tn.contexto_de_tanda(tanda, paquete, por_citas=True)["paginas"]
    if urs_id in (paquete.get("descartadas") or {}):
        campos["descartada"] = paquete["descartadas"][urs_id]
    return {"id": f"agregada-{urs_id}", "tanda": tanda["id"], "orden": 0, "clase": fm.CLASE_LOGICA, "grupo": tanda["grupo"],
            "texto": fm._plano(r["texto"]), "origenes": [], "campos": campos, "estado": "aceptado", "confirmado": {}}


def corregir_filas(filas, ref, clave, valor, paquete):
    """Las filas con la correccion aplicada, o None si el paso no es de estos o no se puede aplicar. No muta las entradas. Cada paso se
    vuelve a validar aca con las filas y el paquete del propio trabajo."""
    from . import redactor_frs_modelo as fm

    def de(f, clase, urs_id):
        return f.get("clase") == clase and urs_id in ((f.get("campos") or {}).get("urs_origen") or [])

    if clave == VINCULAR_LOGICA:
        regla = next((f for f in filas if f.get("id") == ref and f.get("clase") == fm.CLASE_REGLA), None)
        if regla is None or not any(de(f, fm.CLASE_LOGICA, valor) for f in filas):
            return None
        union = fm._union_urs(regla["campos"]["urs_origen"], [valor])
        if union is None:
            return None
        nueva = {**regla, "campos": {**regla["campos"], "urs_origen": union}}
        return [nueva if f is regla else f for f in filas if not de(f, fm.CLASE_LOGICA, valor)]
    if clave == QUITAR_DESTINO:
        return [f for f in filas if not de(f, fm.CLASE_SIN_FUNCION, ref)]
    if clave == AGREGAR_LOGICA:
        if any(de(f, fm.CLASE_LOGICA, ref) or de(f, fm.CLASE_REGLA, ref) for f in filas):
            return None
        nueva = _fila_de_logica(filas, ref, paquete)
        return None if nueva is None else list(filas) + [nueva]
    return None


# ── 5. afirmaciones ──────────────────────────────────────────────────────────

def _n_frs(ctx):
    todos = {i for i, _u, _f, _c in _filas_frs(ctx)}
    return sum(1 for i in todos if not i.startswith("FRS-IF-")), sum(1 for i in todos if i.startswith("FRS-IF-"))


def _totales_urs(ctx):
    urs = urs_guardado(ctx)
    ent = [d for d in urs.values() if d["en_alcance"]]
    nf = sum(1 for d in ent if d["nf"])
    return len(ent) - nf, nf, len(ent)


AFIRMACIONES = (
    Afirmacion("total_frs", r"^(\d+) requerimientos funcionales \((\d+) funcionales \+ (\d+) de interfaz\)$",
               lambda ctx, s: (sum(_n_frs(ctx)), *_n_frs(ctx))),
    Afirmacion("total_urs", r"^(\d+) URS funcionales \+ (\d+) URS no funcionales = (\d+) URS$", lambda ctx, s: _totales_urs(ctx)),
    Afirmacion("frs_generados", r"^(\d+) FRS; (\d+) de (\d+) URS con al menos un requisito$",
               lambda ctx, s: (sum(_n_frs(ctx)), len(_en_alcance(ctx) & _citados_en_origen(ctx)), len(_en_alcance(ctx)))),
    Afirmacion("ratio_urs_frs", r"^1:(\d+\.\d)$",
               lambda ctx, s: (f"{sum(_n_frs(ctx)) / len(_en_alcance(ctx)):.1f}" if _en_alcance(ctx) else "",)),
    Afirmacion("urs_fuera_de_alcance_total", r"^(\d+) requisito\(s\) de usuario fuera del alcance del URS de referencia",
               lambda ctx, s: (sum(1 for d in urs_guardado(ctx).values() if not d["en_alcance"]),)),
    Afirmacion("pendientes_total", r"^Pendiente: (\d+) URS en alcance sin FRS",
               lambda ctx, s: (len(_en_alcance(ctx) - _citados_en_origen(ctx) - _con_destino(ctx)),)),
    Afirmacion("interfaces_total", r"^Interfaces con otros sistemas: (\d+) requerimiento\(s\) de interfaz\.$", lambda ctx, s: (_n_frs(ctx)[1],)),
)

DECLARACION = Declaracion(
    prefijos=(("FRS", None), ("FRS-IF", None)),
    refs={"URS": "URS", "URS-NF": "URS", "FRS": None, "FRS-IF": None},
    afirmaciones=AFIRMACIONES, calculos=(calculos, terminos, _af.hallazgos_de_puntos, puntos_sin_tema, _pv.frs), completitud=(completitud, logica_y_destinos), filas=corregir_filas,
    menciones=((r"^Sección (\d+)$", T_IF),), cita=CITA,
    ignorables=(r"^\d+$", r"tiene al menos 1 FRS", r"^interfaces\.\d{1,3}$"))     # el ultimo: la referencia de la ficha en el anexo de origenes
