"""IRA: armado del documento por codigo, desde la ficha. Funcion pura sobre el paquete de redactor_ira_fuentes; no llama a ningun modelo.

Produce el documento que lee el renderer (js/validation-suite/templates/ira.js): proposito, escalas, matriz por categoria, resumen, alcance del
IQ, conclusion y referencias. Los textos de cada fila son los del catalogo versionado, por tipo de componente; el nombre, la version y la
ubicacion son los de la ficha. El IRA no numera casos de prueba (tcIq «—»). Los errores llevan un codigo cerrado y nunca texto de la ficha.
"""
import copy

from . import codigo_documento, nombres_documentos, numeracion_secciones, redactor_base_autoverificar as ab, redactor_frs_documento as fdoc
from . import redactor_ira_reglas as rg

GUION = "—"
CATEGORIAS = ("software", "infraestructura", "seguridad")
NIVELES = ("ALTO", "MEDIO", "BAJO")
GRUPOS = ("aceptado", "al_verificar", "no_aceptado")
_GRUPO_DE_NIVEL = {"BAJO": "aceptado", "MEDIO": "al_verificar", "ALTO": "no_aceptado"}
_PROFUNDIDADES = ("basica", "estandar", "exhaustiva")
_SEC = "\x00SEC"     # marca del numero de la seccion de la matriz (misma regla que el renderer)


class ErrorDocumento(ValueError):
    """`razon` es un codigo cerrado; el mensaje nunca repite texto de la ficha."""

    def __init__(self, razon: str):
        super().__init__(razon)
        self.razon = razon


# ── Filas ────────────────────────────────────────────────────────────────────

def _calcular(paquete: dict, cat: dict) -> list:
    """[(componente, calculo)] ordenado por categoria y numero de codigo."""
    comps = paquete.get("componentes") or []
    if not comps:
        raise ErrorDocumento("sin_componentes")
    codigos = [c.get("codigo") for c in comps]
    if len(set(codigos)) != len(codigos):
        raise ErrorDocumento("codigo_repetido")
    try:
        orden = sorted(comps, key=lambda c: (CATEGORIAS.index(c["categoria"]), int(c["codigo"].rsplit("-", 1)[1])))
        return [(c, rg.calcular(c, paquete["restauracion"], cat)) for c in orden]
    except (KeyError, ValueError, AttributeError, IndexError):
        raise ErrorDocumento("componente_invalido") from None


def _descripcion(comp: dict, cat: dict) -> str:
    t = cat["tipos"][comp["tipo"]]
    return "\n".join([f"Versión: {comp.get('version') or GUION} · Ubicación: {comp.get('ubicacion') or GUION} · "
                      f"A cargo de: {cat['a_cargo'].get(comp.get('a_cargo'), GUION)}",
                      f"Modo de falla: {t['modo_de_falla']}", f"Efecto: {t['efecto']}"])


def _motivo(clave: str, cat: dict) -> str:
    return next(s["motivo"] for s in cat["severidad"] if s["clave"] == clave)


def _fila(comp: dict, c: dict, cat: dict) -> dict:
    return {"id": comp["codigo"], "tipo": cat["tipos"][comp["tipo"]]["rotulo"], "componente": comp["nombre"],
            "descripcion": _descripcion(comp, cat), "S": c["S"], "P": c["P"], "D": c["D"], "Pres": c["Pres"], "Dres": c["Dres"],
            "motivoS": _motivo(c["motivo"], cat), "tcIq": GUION}


def evidencia(comp: dict, c: dict, cat: dict) -> list:
    """La evidencia del IQ: cada profundidad suma a la anterior; la redundancia y la deteccion, solo si bajan el residual."""
    t = cat["tipos"][comp["tipo"]]
    hasta = _PROFUNDIDADES.index(c["profundidad"]) + 1
    out = [e for n in _PROFUNDIDADES[:hasta] for e in t["evidencia"][n]]
    if c["Pres"] < c["P"]:
        out.append(t["evidencia_redundancia"])
    if c["Dres"] < c["D"]:
        out.append(t["evidencia_deteccion"])
    return out


def _fila_alcance(comp: dict, c: dict, cat: dict) -> dict:
    titulo = cat["textos"]["verificacion_nivel"].format(profundidad=cat["profundidades"][c["profundidad"]])
    return {"compId": comp["codigo"], "componente": comp["nombre"], "ira": c["RI"],
            "verificacion": "\n".join([titulo] + ["• " + e for e in evidencia(comp, c, cat)]),
            "criterio": cat["textos"]["criterio_evidencia"], "tcIq": GUION}


# ── Secciones ────────────────────────────────────────────────────────────────

def _escalas(cat: dict) -> dict:
    textos = cat["textos"]
    por_p = {p["valor"]: ", ".join(t["rotulo"] for t in cat["tipos"].values() if t["p"] == p["valor"]) for p in cat["escala_p"]}
    niveles = []
    for nombre, lo, hi in ab.riesgo().ESCALAS["v2"]["niveles"]:
        prof = cat["profundidades"][{"BAJO": "basica", "MEDIO": "estandar", "ALTO": "exhaustiva"}[nombre]]
        niveles.append({"rango": f"{lo}-{hi}", "nivel": nombre, "verificacion": textos["verificacion_nivel"].format(profundidad=prof)})
    return {"tipo": "escalas-ira", "titulo": textos["seccion_escalas"], "intro": textos["escalas_intro"],
            "escalaS": [{"valor": s["valor"], "nivel": s["nivel"], "descripcion": s["motivo"]} for s in cat["severidad"]],
            "escalaP": [{"valor": p["valor"], "nivel": p["nivel"], "descripcion": textos["descripcion_p"].format(tipos=por_p[p["valor"]])}
                        for p in cat["escala_p"]],
            "escalaD": [{"valor": d["valor"], "nivel": d["nivel"], "descripcion": d["descripcion"]} for d in cat["escala_d"]],
            "niveles": niveles, "nota": textos["escalas_nota"]}


def _matriz(calculados: list, cat: dict) -> dict:
    filas, k = [], 0
    for categoria in CATEGORIAS:
        propios = [(comp, c) for comp, c in calculados if comp["categoria"] == categoria]
        if not propios:
            continue
        k += 1
        filas.append({"subheader": f"{_SEC}.{k} {cat['categorias'][categoria]}"})
        filas += [_fila(comp, c, cat) for comp, c in propios]
    return {"tipo": "tabla-componentes-ira", "titulo": cat["textos"]["seccion_matriz"], "intro": cat["textos"]["matriz_intro"], "filas": filas}


def _resumen(calculados: list, cat: dict) -> dict:
    def cuenta(items):
        return [len(items)] + [sum(1 for c in items if c[clave] == n) for clave in ("nivel", "nivel_residual") for n in NIVELES]

    def centro(v, **extra):
        return {"text": str(v), "alignment": "center", **extra}
    filas = [[cat["categorias"][k]] + [centro(v) for v in cuenta([c for comp, c in calculados if comp["categoria"] == k])] for k in CATEGORIAS]
    total = {"bold": True, "fillColor": "#EAF1F8"}
    filas.append([{"text": "TOTAL", **total}] + [centro(v, **total) for v in cuenta([c for _comp, c in calculados])])
    return {"tipo": "tabla", "titulo": cat["textos"]["seccion_resumen"], "intro": cat["textos"]["resumen_intro"],
            "columnas": ["Categoría", "Total", "Inicial ALTO", "Inicial MEDIO", "Inicial BAJO", "Residual ALTO", "Residual MEDIO",
                         "Residual BAJO"],
            "widths": [105, 38, 52, 52, 52, 52, 52, 52], "filas": filas}


def _conclusion(calculados: list, cat: dict) -> dict:
    textos = cat["textos"]
    n = len(calculados)
    iniciales = [c["nivel"] for _comp, c in calculados]
    parrafos = [textos["criterio_aceptacion"],
                textos["conclusion_inicial"].format(total=n, alto=iniciales.count("ALTO"), medio=iniciales.count("MEDIO"),
                                                    bajo=iniciales.count("BAJO"))]
    for grupo in GRUPOS:
        ids = [comp["codigo"] for comp, c in calculados if _GRUPO_DE_NIVEL[c["nivel_residual"]] == grupo]
        if not ids:
            continue
        frase = textos["grupos"][grupo][len(ids) > 1]
        sujeto = "El único componente evaluado" if n == 1 else f"{len(ids)} de los {n} componentes"
        parrafos.append(f"{sujeto} {frase}: {', '.join(ids)}.")
    return {"tipo": "caja-conclusion", "titulo": textos["seccion_conclusion"], "parrafos": parrafos}


def _secciones(calculados: list, paquete: dict, nombre: str, cat: dict) -> list:
    textos = cat["textos"]
    referencias = [[f"Ficha del sistema, revisión {paquete['ficha_rev']}", "Componentes del sistema y sus características"]]
    referencias += [list(r) for r in paquete.get("referencias") or []] + [list(r) for r in textos["referencias"]]
    secs = [{"tipo": "texto", "titulo": textos["seccion_proposito"],
             "bloques": [{"texto": t.format(nombre=nombre)} for t in textos["proposito"]]},
            _escalas(cat),
            _matriz(calculados, cat),
            _resumen(calculados, cat),
            {"tipo": "tabla-alcance-piq", "titulo": textos["seccion_alcance"], "intro": textos["alcance_intro"],
             "filas": [_fila_alcance(comp, c, cat) for comp, c in calculados]},
            _conclusion(calculados, cat),
            {"tipo": "tabla", "titulo": textos["seccion_referencias"], "columnas": ["Código / Referencia", "Título"], "widths": [180, 275],
             "filas": referencias}]
    for sec, n in numeracion_secciones.secciones_numeradas(secs, "IRA"):
        for f in sec.get("filas") or []:
            if isinstance(f, dict) and "subheader" in f:
                f["subheader"] = f["subheader"].replace(_SEC, str(n))
    return secs


# ── Documento ────────────────────────────────────────────────────────────────

def armar(paquete: dict, *, base=None, meta=None) -> dict:
    """{"documento", "ids": {}}. Con `base` (el IRA en borrador que se reemplaza) se conservan el codigo, la version, la fecha, el responsable,
    el paquete, el control de cambios y las aprobaciones; lo demas se arma de nuevo. El IRA no crea identificadores. No muta ninguna entrada."""
    cat = rg.catalogo()
    calculados = _calcular(paquete, cat)
    sistema, meta = paquete["sistema"], meta or {}
    base = copy.deepcopy(base) if isinstance(base, dict) else {}
    anterior = base.get("document") if isinstance(base.get("document"), dict) else {}
    pkg = {"code": "", "systemName": "", "systemVersion": "", "systemSubtitle": "", "client": "", "qmsLabel": "Sistema de Gestión de Calidad GxP",
           "year": None}
    pkg.update(meta.get("package") or {})
    for clave, campo in (("systemName", "nombre"), ("systemVersion", "version"), ("client", "cliente")):
        pkg[clave] = pkg.get(clave) or sistema.get(campo, "")
    if isinstance(base.get("package"), dict):
        pkg = base["package"]
    code = anterior.get("code") or meta.get("codigo") or sistema.get("codigo") or "IRA"
    version = anterior.get("version") or meta.get("version") or "1.0"
    fecha = anterior.get("issueDate") or meta.get("fecha", "")
    dueno = anterior.get("processOwner") or meta.get("proceso_owner") or sistema.get("dueno_proceso", "")
    por_categoria = [sum(1 for comp, _c in calculados if comp["categoria"] == k) for k in CATEGORIAS]
    extras = {"Componentes evaluados": f"{len(calculados)} (" + " / ".join(f"{n} {cat['categorias'][k]}" for n, k in zip(por_categoria, CATEGORIAS)) + ")",
              "Metodología": "Riesgo = S × P × D (escala de riesgo v2) | GAMP 5 (2.ª edición) | ICH Q9 R1",
              "Fuente de datos": f"Ficha del sistema, revisión {paquete['ficha_rev']}"}
    control = base.get("controlCambios") or [{"version": version, "fecha": fecha, "autor": meta.get("autor", ""), "descripcion": "Versión inicial."}]
    aprobaciones = base.get("matrizAprobaciones") or [{"rol": r, "nombre": "", "iniciales": "", "fecha": ""}
                                                      for r in ("Validador", "Process Owner", "Jefe de Validaciones", "Gerente QA")]
    documento = {
        "schemaVersion": "1.0", "type": "IRA", "package": pkg,
        "document": {"code": code, **nombres_documentos.portada("IRA"), "version": version, "issueDate": fecha, "status": "Borrador",
                     "processOwner": dueno, "gampCategory": f"GAMP {paquete['gamp']}", "normativeFramework": cat["textos"]["marco_normativo"],
                     "escalaRiesgo": "v2", "extras": extras},
        "controlCambios": control, "matrizAprobaciones": aprobaciones,
        "trazabilidad": {"recibeDe": [t for t in ("HLRA", "VP", "URS", "RA") if t in (paquete.get("documentos") or [])],
                         "alimentaA": ["PIQ", "MTR"]},
        "secciones": _secciones(calculados, paquete, sistema.get("nombre") or "evaluado", cat),
        "reglas": {"catalogo": cat["version"], "huella": rg.huella_catalogo(), "fichaRev": paquete["ficha_rev"]}}
    return {"documento": documento, "ids": {}}


def meta_de(documentos, pid, usuario, datos_proyecto, ahora) -> dict:
    """Portada de un IRA nuevo: sufijo de codigo, responsable y datos del paquete, como el resto de los documentos que salen del URS."""
    m = fdoc.meta_de(documentos, pid, usuario, datos_proyecto, ahora)
    m["codigo"] = codigo_documento.codigo("IRA", m["codigo"][len("FRS-"):])[:80]
    return m
