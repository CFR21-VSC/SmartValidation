"""Invariantes ENTRE documentos de la cadena (HLRA, VP, URS, FRS, RA), como funciones puras sobre el JSON guardado. Cada una devuelve
la lista de fallas, con los ids en el mensaje; vacia si se cumple."""
import json
import re

RE_URS = re.compile(r"\bURS(?:-NF)?-\d{3}\b")
RE_FRS = re.compile(r"\bFRS(?:-IF)?-\d{3}\b")
CANONICOS = {"URS": re.compile(r"URS(-NF)?-\d{3}"), "FRS": re.compile(r"FRS(-IF)?-\d{3}"), "RA": re.compile(r"RA-\d{3}"),
             "FC": re.compile(r"FC-\d{2}"), "GAP": re.compile(r"GAP-\d{3}")}
_PROHIBIDAS = re.compile(r"inteligencia artificial|asistencia de ia|\bia\b|redactado con|generad[oa] (?:por|con)|revisado por una persona|"
                         r"revisi[oó]n humana|modelo de lenguaje|\bclaude\b|anthropic", re.IGNORECASE)
_RESTOS = re.compile(r"\bundefined\b|\bnull\b|\bNone\b|\bnan\b|\[object|[{}]")


def texto(celda) -> str:
    if isinstance(celda, dict):
        return str(celda.get("text", "")) if "text" in celda else " ".join(texto(x) for x in celda.get("stack", []))
    return "" if celda is None else str(celda)


def seccion(doc: dict, titulo: str = None, tipo: str = None):
    for s in doc.get("secciones") or []:
        if (titulo is None or s.get("titulo") == titulo) and (tipo is None or s.get("tipo") == tipo):
            return s
    return None


def filas(doc: dict, titulo: str) -> list:
    s = seccion(doc, titulo)
    return [f for f in (s or {}).get("filas") or [] if isinstance(f, list)]


def cadenas(nodo):
    """Todos los textos de un documento."""
    if isinstance(nodo, str):
        yield nodo
    elif isinstance(nodo, dict):
        for v in nodo.values():
            yield from cadenas(v)
    elif isinstance(nodo, list):
        for v in nodo:
            yield from cadenas(v)


# ── lo que hay en cada documento ─────────────────────────────────────────

def urs_del_urs(urs: dict) -> list:
    return [texto(f[0]) for t in ("REQUERIMIENTOS FUNCIONALES", "REQUERIMIENTOS NO FUNCIONALES") for f in filas(urs, t)]


TABLAS_FRS = ("REQUERIMIENTOS FUNCIONALES", "REQUERIMIENTOS DE INTERFAZ", "REQUERIMIENTOS FUNCIONALES DE INTERFAZ")


def frs_del_frs(frs: dict) -> dict:
    """{id: [urs de origen]} de todas las filas con identificador FRS, en cualquier tabla."""
    salida = {}
    for s in frs.get("secciones") or []:
        for f in s.get("filas") or []:
            if isinstance(f, list) and len(f) > 1 and texto(f[0]).startswith("FRS-"):
                salida[texto(f[0])] = RE_URS.findall(texto(f[1]))
    return salida


def _tabla_de_urs(frs: dict, comienzo: str) -> list:
    for s in frs.get("secciones") or []:
        if str(s.get("titulo") or "").startswith(comienzo):
            return [texto(f[0]) for f in s.get("filas") or [] if isinstance(f, list)]
    return []


def urs_con_destino(frs: dict) -> list:
    return _tabla_de_urs(frs, "REQUERIMIENTOS DE USUARIO QUE NO SE RESUELVEN")


def urs_con_logica_no_documentada(frs: dict) -> list:
    return _tabla_de_urs(frs, "REQUERIMIENTOS CON LÓGICA A CONFIRMAR")


def urs_pendientes(frs: dict) -> list:
    """Los que el FRS declara sin requisito en su criterio de aceptacion."""
    salida = []
    for f in filas(frs, "CRITERIOS DE ACEPTACIÓN DEL FRS"):
        t = " ".join(texto(c) for c in f)
        if "Pendiente" in t:
            salida += RE_URS.findall(t[t.index("Pendiente"):])
    return salida


def riesgos_del_ra(ra: dict) -> list:
    s = seccion(ra, tipo="tabla-fmea")
    return [f for f in (s or {}).get("filas") or [] if isinstance(f, dict) and f.get("id")]


def filas_de_exclusion(ra: dict) -> list:
    return [f for s in ra.get("secciones") or [] if s.get("exclusionesRiesgo") for f in s.get("filas") or [] if isinstance(f, list)]


def urs_excluidos_del_ra(ra: dict) -> list:
    return [u for f in filas_de_exclusion(ra) for u in RE_URS.findall(texto(f[1]))]


def funciones_del_hlra(hlra: dict) -> list:
    return [(texto(f[0]), texto(f[1])) for f in filas(hlra, "FUNCIONES CRÍTICAS GxP")]


def codigos_de_documentos(doc: dict, titulo: str) -> list:
    return [texto(f[1]) for f in filas(doc, titulo)]


def reglas_del_frs(frs: dict) -> list:
    """[(texto de la regla, [urs])] de la tabla de calculos y reglas."""
    return [(texto(f[2]), RE_URS.findall(texto(f[4]))) for f in filas(frs, "CÁLCULOS Y REGLAS DEL SISTEMA")]


# ── invariantes ──────────────────────────────────────────────────────────

def reglas_en_el_ra(frs: dict, mensajes: list) -> list:
    """Toda regla del FRS guardado cuyo URS esta en una tanda del RA aparece en el mensaje de esa tanda. La unica excepcion es la del URS que
    ningun requisito del FRS traza: no hay <frs> donde colgarla."""
    trazados = {u for origen in frs_del_frs(frs).values() for u in origen}
    fallas = []
    for m in mensajes:
        en_tanda = set(re.findall(r'<urs id="([^"]+)"', m))
        dentro = " ".join(re.findall(r"<regla [^>]*>(.*?)</regla>", m, re.S))
        tanda = (re.search(r'<tanda id="([^"]+)"', m) or [None, "?"])[1]
        for regla, urs in reglas_del_frs(frs):
            for u in set(urs) & en_tanda & trazados:
                if " ".join(regla.split()) not in dentro:
                    fallas.append(f"RA {tanda}: falta la regla de {u}: {regla}")
    return fallas


def _secuencia(nombre: str, ids: list) -> list:
    fallas, por_prefijo = [], {}
    for i in ids:
        m = re.fullmatch(r"(.+)-(\d+)", i)
        patron = CANONICOS.get(i.split("-")[0])
        if not m or not patron or not patron.fullmatch(i):
            fallas.append(f"{nombre}: id fuera de formato: {i!r}")
            continue
        por_prefijo.setdefault(m.group(1), []).append(int(m.group(2)))
    for prefijo, ns in por_prefijo.items():
        repetidos = sorted({n for n in ns if ns.count(n) > 1})
        faltan = sorted(set(range(1, max(ns) + 1)) - set(ns))
        if repetidos:
            fallas.append(f"{nombre}: {prefijo} repetidos: {repetidos}")
        if faltan:
            fallas.append(f"{nombre}: {prefijo} con saltos, faltan: {faltan}")
    return fallas


def ids(docs: dict) -> list:
    fallas = []
    if "URS" in docs:
        fallas += _secuencia("URS", urs_del_urs(docs["URS"]))
    if "FRS" in docs:
        ids_frs = [texto(f[0]) for s in docs["FRS"].get("secciones") or [] for f in s.get("filas") or []
                   if isinstance(f, list) and f and texto(f[0]).startswith("FRS-")]
        fallas += _secuencia("FRS", ids_frs)
    if "RA" in docs:
        fallas += _secuencia("RA", [r["id"] for r in riesgos_del_ra(docs["RA"])])
    if "HLRA" in docs:
        fallas += _secuencia("HLRA", [i for i, _ in funciones_del_hlra(docs["HLRA"])])
        fallas += _secuencia("HLRA", [s["id"] for s in docs["HLRA"]["secciones"] if s.get("tipo") == "tarjeta-gap"])
    return fallas


def referencias(docs: dict) -> list:
    fallas = []
    urs = set(urs_del_urs(docs["URS"]))
    frs = frs_del_frs(docs["FRS"])
    for i, origen in frs.items():
        if not origen:
            fallas.append(f"FRS {i}: sin URS de origen")
        fallas += [f"FRS {i} cita {u}, que no está en el URS" for u in origen if u not in urs]
    fallas += [f"FRS declara destino o pendiente de {u}, que no está en el URS"
               for u in urs_con_destino(docs["FRS"]) + urs_pendientes(docs["FRS"]) + urs_con_logica_no_documentada(docs["FRS"])
               if u not in urs]
    if "RA" in docs:
        for r in riesgos_del_ra(docs["RA"]):
            fallas += [f"RA {r['id']} cita {u}, que no está en el URS" for u in RE_URS.findall(r["urs"]) if u not in urs]
            fallas += [f"RA {r['id']} cita {f}, que no está en el FRS" for f in RE_FRS.findall(r.get("control", "")) if f not in frs]
        fallas += [f"RA excluye {u}, que no está en el URS" for u in urs_excluidos_del_ra(docs["RA"]) if u not in urs]
    hlra, vp = docs["HLRA"], docs["VP"]
    base = vp["document"]["extras"].get("Documento base (HLRA)")
    esperado = f"{hlra['document']['code']} v{hlra['document']['version']}"
    if base != esperado:
        fallas.append(f"VP dice basarse en {base!r} y el HLRA guardado es {esperado!r}")
    nombres = {n for _, n in funciones_del_hlra(hlra)}
    for s in vp["secciones"]:
        if (s.get("columnas") or [""])[0] == "Función crítica del HLRA a verificar":
            fallas += [f"VP verifica la función {texto(f[0])!r}, que no está en el HLRA" for f in s["filas"] if texto(f[0]) not in nombres]
    return fallas


def cobertura_frs(docs: dict) -> list:
    cubiertos = {u for origen in frs_del_frs(docs["FRS"]).values() for u in origen}
    cubiertos |= set(urs_con_destino(docs["FRS"])) | set(urs_pendientes(docs["FRS"]))
    return [f"{u} no tiene FRS, ni destino fuera del FRS, ni figura como pendiente" for u in urs_del_urs(docs["URS"]) if u not in cubiertos]


def cobertura_ra(docs: dict) -> list:
    cubiertos = {u for r in riesgos_del_ra(docs["RA"]) for u in RE_URS.findall(r["urs"])} | set(urs_excluidos_del_ra(docs["RA"]))
    listados = set()
    for s in docs["RA"]["secciones"]:
        if "sin riesgo" in str(s.get("titulo") or "").lower():
            listados |= set(RE_URS.findall(json.dumps(s, ensure_ascii=False)))
    return [f"{u} no tiene riesgo, ni exclusión declarada, ni figura como sin riesgo"
            for u in urs_del_urs(docs["URS"]) if u not in cubiertos | listados]


def datos_comunes(docs: dict) -> list:
    fallas = []
    for clave in ("code", "systemName", "systemVersion", "client"):
        valores = {t: d["package"].get(clave) for t, d in docs.items()}
        if len(set(valores.values())) != 1 or not all(valores.values()):
            fallas.append(f"package.{clave} difiere o falta: {valores}")
    gamp = {t: (re.search(r"GAMP (\d)", d["document"].get("gampCategory", "")) or [None, None])[1] for t, d in docs.items()}
    if len(set(gamp.values())) != 1 or None in gamp.values():
        fallas.append(f"categoría GAMP difiere o falta: {gamp}")
    de_hlra = codigos_de_documentos(docs["HLRA"], "Documentos de la Validación")
    de_vp = codigos_de_documentos(docs["VP"], "DOCUMENTOS DEL PROYECTO DE VALIDACIÓN")
    if de_hlra != de_vp:
        fallas.append(f"lista de documentos previstos: HLRA y VP difieren en {sorted(set(de_hlra) ^ set(de_vp))} o en el orden")
    for t, d in docs.items():
        if t != "HLRA" and d["document"]["code"] not in de_hlra:
            fallas.append(f"el código del {t} ({d['document']['code']}) no está en la lista de documentos previstos")
    return fallas


def conteos(docs: dict) -> list:
    fallas = []

    def igual(que, dicho, hay):
        if dicho != hay:
            fallas.append(f"{que}: el resumen dice {dicho!r} y las filas dan {hay!r}")

    urs = docs["URS"]
    func, nf = len(filas(urs, "REQUERIMIENTOS FUNCIONALES")), len(filas(urs, "REQUERIMIENTOS NO FUNCIONALES"))
    igual("URS total", urs["document"]["extras"]["Total de requerimientos"],
          f"{func + nf} requerimientos ({func} Funcionales + {nf} No Funcionales)")
    resumen = " ".join(texto(c) for f in filas(urs, "RESUMEN ESTADÍSTICO DE REQUERIMIENTOS") for c in f)
    todas = filas(urs, "REQUERIMIENTOS FUNCIONALES") + filas(urs, "REQUERIMIENTOS NO FUNCIONALES")
    for rotulo, col, valor in (("Mandatory (M)", 3, "M"), ("Desirable (D)", 3, "D"), ("CRÍTICO", 4, "CRÍTICO"), ("ALTO", 4, "ALTO"),
                               ("MEDIO", 4, "MEDIO")):
        m = re.search(rf"{re.escape(rotulo)}: (\d+)", resumen)
        igual(f"URS «{rotulo}»", int(m.group(1)) if m else None, sum(texto(f[col]) == valor for f in todas))
    igual("URS «TOTAL»", f"TOTAL: {len(todas)} URS" in resumen, True)

    frs = frs_del_frs(docs["FRS"])
    interfaz = sum(i.startswith("FRS-IF") for i in frs)
    total = docs["FRS"]["document"]["extras"]["Total de FRS"]
    igual("FRS total", total, f"{len(frs)} requerimientos funcionales ({len(frs) - interfaz} funcionales + {interfaz} de interfaz)")
    cubiertos = {u for o in frs.values() for u in o} | set(urs_con_destino(docs["FRS"]))
    sin = [u for u in urs_del_urs(urs) if u not in cubiertos]
    criterio = " ".join(texto(c) for f in filas(docs["FRS"], "CRITERIOS DE ACEPTACIÓN DEL FRS") for c in f)
    m = re.search(r"Pendiente: (\d+) URS en alcance sin FRS", criterio)
    igual("FRS «URS sin FRS»", int(m.group(1)) if m else 0, len(sin))

    if "RA" in docs:
        ra, riesgos = docs["RA"], riesgos_del_ra(docs["RA"])
        n = len(riesgos)
        igual("RA «Total riesgos evaluados»", ra["document"]["extras"]["Total riesgos evaluados"], f"{n} riesgos operativos funcionales")
        ultima = filas(ra, "RESUMEN DE RESULTADOS")[-1]
        igual("RA resumen TOTAL", int(texto(ultima[1])), n)
        aceptacion = seccion(ra, tipo="aceptacion-riesgo-residual")
        pendientes = sum(r["RR"] > 8 for r in riesgos)
        m = re.search(r"(\d+) de los (\d+) peligros", aceptacion["conclusion"])
        if m:
            igual("RA aceptación", (int(m.group(1)), int(m.group(2))), (pendientes, n))
        igual("RA urs del encabezado", ra["document"]["extras"]["Documento base (URS)"].endswith(f"{func + nf} requerimientos"), True)
        excluidos = len(urs_excluidos_del_ra(ra))
        for dicho in re.findall(r"(\d+) requisito\(s\)(?: en alcance)? sin riesgo funcional", " ".join(cadenas(ra))):
            igual("RA «requisitos sin riesgo»", int(dicho), excluidos)
    return fallas


def texto_limpio(docs: dict) -> list:
    fallas = []
    for tipo, d in docs.items():
        visibles = {k: v for k, v in d.items() if k not in ("autoverificacion_aceptada",)}
        for t in cadenas(visibles):
            for patron, que in ((_PROHIBIDAS, "declara asistencia o revisión"), (_RESTOS, "restos de formato")):
                if patron.search(t):
                    fallas.append(f"{tipo}: {que}: {t[:160]!r}")
    return fallas
