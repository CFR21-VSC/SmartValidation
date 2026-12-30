"""Redactor de HLRA: armado del documento por codigo. Funcion pura sobre lo aceptado y confirmado.

Produce el documento exacto que leen el renderer (js/validation-suite/templates/hlra.js), el validador (VS.validators.HLRA) y el motor
(riesgo.leer_hlra, cascade_checker, coherence_pack): las secciones del skill hlra-generator.md. El modelo solo aporto textos y
propuestas; aca el codigo pone los ids (FC-01.., GAP-001..), la norma de cada brecha (tabla tema -> punto), el arbol de la categoria,
el estado de los 20 documentos (triada inseparable), el indice S x P x D y el nivel (riesgo.clasificar_riesgo, escala v2). Nada se
inventa: lo que falta sale como «—» o vacio. Los errores llevan un codigo cerrado y nunca repiten texto de las fuentes.
"""
import copy
import hashlib
import importlib
import importlib.util
import json
import os
import re
import sys
import threading

from . import codigo_documento, nombres_documentos
from . import numeracion_secciones, redactor_afirmaciones as af, redactor_urs_documento as udoc

RAZONES = ("indice_invalido", "categoria_sin_matriz", "sin_funciones", "tema_desconocido", "norma_no_confirmada",
           "confirmacion_faltante", "modo_no_soportado", "motor_no_disponible", "catalogo_no_disponible", "norma_sin_etiqueta")
_AQUI = os.path.dirname(os.path.abspath(__file__))
_RUTA_MATRIZ = os.path.join(_AQUI, "redactor_hlra_matriz.json")
_RUTA_TEMAS = os.path.join(_AQUI, "redactor_hlra_temas.json")
_MESES = ("Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre")
CAMPO_CONTEXTO = {"Proceso": "ctx_proceso", "Dato GxP": "ctx_dato", "Impacto": "ctx_impacto", "Proveedor": "ctx_proveedor",
                  "Servicio": "ctx_servicio"}
ESTADOS_JUICIO = ("No aplica", "Opcional")
LARGO_MAX_CONCLUSION = 600
TEXTO_ESTRATEGIA_PROPUESTA = "Estrategia propuesta, a confirmar por el responsable de la validación."
MIN_ESTRATEGIA = 3     # menos viñetas aceptadas no son una estrategia: sale la plantilla de la categoria (igual que al proponer)
CRITICIDAD_ROTULO = {"CRITICO": "Crítica", "ALTO": "Alta", "MEDIO": "Media"}
CRITICIDADES_PROCESO = ("Alta", "Media", "Baja")        # lo que la persona confirma por proceso (la propuesta del modelo va en minuscula)
ANEXOS_ETIQUETA = "Anexos de evidencias de IQ y OQ"
ANEXOS_APLICACION = ("Los anexos de IQ y OQ se generan desde el gestor de evidencias con el formato vigente; no se guardan como "
                     "documento del paquete")
ESTADO_ROTULO = {"sin_validar": "Sin validar", "en_validacion": "En validación", "vigente": "Vigente",
                 "vigente_con_observaciones": "Vigente con observaciones", "vencido": "Vencido", "suspendido": "Suspendido"}
HOSTING_ROTULO = {"local": "Local (on-premise)", "nube_proveedor": "Nube del proveedor", "nube_cliente": "Nube del cliente",
                  "hibrido": "Híbrido", "otro": "Otro"}
MAX_TERMINOS_PROPIOS = 10
ANCHOS_FUNCIONES = [30, 110, 160, 80, 75]
MARCO = "ANMAT 4159/2023 Anexo 6 | ICH Q9 | GAMP 5 | 21 CFR Part 11 | EU GMP Annex 11"
MARCO_PAQUETE = "ANMAT 4159/2023 | 21 CFR Part 11 | EU Annex 11 | ICH Q9"
GAMP_CONTEXTO = {"3": "Media", "4": "Media", "5": "Alta"}
RE_ID_FUNCION = r"FC-\d{2,3}"


class ErrorDocumento(ValueError):
    """`razon` es un codigo cerrado; el mensaje nunca repite texto de los items ni de las fuentes."""

    def __init__(self, razon: str):
        super().__init__(razon)
        self.razon = razon


def matriz() -> dict:
    with open(_RUTA_MATRIZ, encoding="utf-8") as f:
        m = json.load(f)
    for d in m["documentos"]:          # el nombre de cada documento sale de la lista unica
        d["titulo"] = nombres_documentos.es(d["sigla"])
        d["etiqueta"] = f"{d['sigla']} — {d['titulo']}"
    return m


def _temas() -> dict:
    with open(_RUTA_TEMAS, encoding="utf-8") as f:
        return {k: v for k, v in json.load(f).items() if not k.startswith("_")}


# ── Motor: escala de riesgo y catalogo normativo ──────────────────────────────

_LOCK = threading.Lock()
_MOTOR = None


def _motor():
    """El paquete del motor cargado como lo hace server.py (bajo un nombre propio), una sola vez."""
    global _MOTOR
    with _LOCK:
        if _MOTOR is not None:
            return _MOTOR
        raiz = os.path.dirname(_AQUI)
        for base in (os.path.join(raiz, "analytics-service"), os.path.join(os.path.dirname(raiz), "analytics-service")):
            paquete = os.path.join(base, "app")
            if os.path.isfile(os.path.join(paquete, "motor.py")):
                nombre = "smart_motor_hlra"
                spec = importlib.util.spec_from_file_location(nombre, os.path.join(paquete, "__init__.py"), submodule_search_locations=[paquete])
                mod = importlib.util.module_from_spec(spec)
                sys.modules[nombre] = mod
                try:
                    spec.loader.exec_module(mod)
                    _MOTOR = importlib.import_module(nombre + ".riesgo")
                except Exception:
                    sys.modules.pop(nombre, None)
                    raise ErrorDocumento("motor_no_disponible") from None
                return _MOTOR
        raise ErrorDocumento("motor_no_disponible")


def indice_y_nivel(s, p, d) -> tuple:
    """(indice, nivel) con la funcion unica del motor (escala v2). ErrorDocumento si algun valor esta fuera de rango."""
    r = _motor().clasificar_riesgo(s, p, d, "v2")
    if r["nivel"] is None or r["indice"] is None:
        raise ErrorDocumento("indice_invalido")
    return int(r["indice"]), r["nivel"]


def cita_norma(tema: str) -> str:
    """Cita de la norma de un tema (tabla propia del HLRA; solo normas confirmadas y puntos que existen). «ninguno»: la cita general."""
    try:
        norma = udoc.normativa()
    except udoc.ErrorDocumento:
        raise ErrorDocumento("catalogo_no_disponible") from None
    if tema == "ninguno":
        try:
            return norma.cita_anmat()
        except (KeyError, OSError, ValueError):
            raise ErrorDocumento("catalogo_no_disponible") from None
    t = _temas().get(tema)
    if t is None:
        raise ErrorDocumento("tema_desconocido")
    try:
        ok = norma.norma(t["norma"]).get("estado") == "confirmada" and norma.punto_existe(t["norma"], t["punto"])
    except (KeyError, OSError, ValueError):
        raise ErrorDocumento("catalogo_no_disponible") from None
    if not ok:
        raise ErrorDocumento("norma_no_confirmada")
    etiqueta = udoc.ETIQUETA_NORMA.get(t["norma"])
    if etiqueta is None:
        raise ErrorDocumento("norma_sin_etiqueta")
    return etiqueta.format(p=t["punto"])


# ── Tabla de documentos ──────────────────────────────────────────────────────

def estados_de_documentos(gamp: str, juicio: dict) -> list:
    """[(sigla, estado, aplicacion)] de los 20 documentos. `juicio` = {"ppq": "No aplica"|"Opcional", "ds": ...} (solo lo que la categoria
    deja a juicio). Tríada inseparable: PIQ=IIQ=RIQ y POQ=IOQ=ROQ siempre Obligatorio; PPQ=IPQ=RPQ."""
    m = matriz()
    if gamp not in m["estados"]:
        raise ErrorDocumento("categoria_sin_matriz")
    base = dict(m["estados"][gamp])
    for clave in m["juicio"][gamp]:
        valor = (juicio or {}).get(clave)
        if valor not in ESTADOS_JUICIO:
            raise ErrorDocumento("confirmacion_faltante")
        base[clave.upper()] = valor
    base["IPQ"] = base["RPQ"] = base["PPQ"]
    salida = []
    for d in m["documentos"]:
        estado = base.get(d["sigla"], "Obligatorio")
        textos = d["aplicacion"]
        salida.append((d["sigla"], estado, textos.get(estado) or textos.get("Obligatorio")))
    return salida


# ── Secciones ────────────────────────────────────────────────────────────────

def _sec_proposito(nombre: str) -> dict:
    return {"tipo": "texto", "titulo": "PROPÓSITO", "bloques": [{"texto": (
        f"El presente documento constituye el {nombres_documentos.es('HLRA')} del sistema {nombre}. Su objetivo es determinar "
        "la categoría GAMP del sistema, calcular el Índice de Riesgo Operativo (IRO) con la escala de riesgo única, identificar los "
        "procesos y las funciones críticas GxP, registrar las brechas detectadas con sus controles compensatorios y definir los "
        "documentos que componen la validación. El análisis se apoya en GAMP 5, la Disposición ANMAT 4159/2023 (Anexo 6) e ICH Q9.")}]}


def _sec_alcance(nombre: str, version: str, incluidos: list, excluidos: list) -> dict:
    sistema = f"Sistema: {nombre}" + (f" versión {version}" if version else "")
    return {"tipo": "lista-incluido-excluido", "titulo": "ALCANCE", "subIncluido": "2.1 Incluido en el análisis",
            "incluido": [sistema] + incluidos + [f"Marco normativo: {MARCO}"], "subExcluido": "2.2 Excluido del análisis",
            "excluido": excluidos or ["Sin exclusiones declaradas en las fuentes del análisis."]}


def _numerar_subtitulos(secciones: list) -> None:
    """El «N.M» de los subtitulos sale de la posicion real de la seccion que los contiene (misma regla que el renderer)."""
    for sec, n in numeracion_secciones.secciones_numeradas(secciones, "HLRA"):
        if isinstance(sec, dict) and sec.get("tipo") == "lista-incluido-excluido" and n is not None:
            for clave in ("subIncluido", "subExcluido"):
                if sec.get(clave):
                    sec[clave] = re.sub(r"^\s*\d+\.(\d+)", lambda m: f"{n}.{m.group(1)}", sec[clave])


def _sec_responsabilidades() -> dict:
    return {"tipo": "tabla", "titulo": "RESPONSABILIDADES", "columnas": ["Rol", "Responsabilidad"], "widths": [200, 255], "filas": [
        ["Equipo de Validaciones", "Redactar y mantener este HLRA"],
        ["Process Owner", "Revisar y aprobar la categorización GAMP"],
        ["QA / Gerente de Calidad", "Aprobar el documento"],
        ["IT / Administrador del Sistema", "Proveer información técnica"]]}


def _terminos_propios(funciones: list, ids: dict, paquete: dict) -> list:
    """Terminos del sistema tomados por el codigo de los modulos de los items que respaldan las funciones criticas y de las propias
    funciones (id FC y criticidad confirmada). Sin duplicados ni texto del modelo: solo nombres que ya estan en las fuentes y en el documento."""
    por_ref = {i["ref"]: i for d in paquete["documentos"] for i in d["items"]}
    modulos = []
    for f in funciones:
        for o in f.get("origenes") or []:
            m = (por_ref.get(o.get("ref")) or {}).get("modulo") if o.get("tipo") == "manual" else None
            if isinstance(m, str) and m.strip():
                m = " ".join(m.split())
                if m not in modulos:
                    modulos.append(m)
    filas = [[m, "Módulo del sistema descrito en la documentación levantada."] for m in modulos]
    filas += [[f["texto"], f"Función crítica {ids[f['id']]} del sistema; criticidad {CRITICIDAD_ROTULO[f['confirmado']['criticidad']].lower()}."]
              for f in funciones]
    vistos, unicos = set(), []
    for t, d in filas:
        if t.casefold() not in vistos:
            vistos.add(t.casefold())
            unicos.append([t, d])
    return unicos[:MAX_TERMINOS_PROPIOS]


def _sec_definiciones(gamp: str, cat: dict, propios: list = ()) -> dict:
    return {"tipo": "tabla", "titulo": "DEFINICIONES", "columnas": ["Término", "Definición"], "widths": [110, 345], "filas": [
        ["GAMP 5", "Good Automated Manufacturing Practice — guía de validación de sistemas computarizados basada en riesgo"],
        ["HLRA", f"{nombres_documentos.es('HLRA')} — análisis de criticidad y calificación del sistema"],
        ["IRO", "Índice de Riesgo Operativo — S × P × D con la escala de riesgo única; resultado BAJO, MEDIO o ALTO"],
        [f"GAMP {gamp}", f"{cat['nombre']} — {cat['definicion']}"],
        ["GxP", "Conjunto de regulaciones de buenas prácticas (manufactura, laboratorio, distribución) aplicables al sistema"],
        ["GAP", "Brecha regulatoria que requiere un control compensatorio"]] + [list(x) for x in propios]}


def _sec_descripcion(s: dict, paquete: dict, suf: str) -> dict:
    ficha = paquete.get("ficha") or {}
    aloj = (ficha.get("instalacion") or {}).get("alojamiento")
    detalle = (ficha.get("instalacion") or {}).get("alojamiento_detalle")
    hosting = HOSTING_ROTULO.get(aloj, "—") if isinstance(aloj, str) else "—"
    if isinstance(detalle, str) and detalle.strip():
        hosting = detalle.strip() if hosting == "—" else f"{hosting} — {detalle.strip()}"
    preguntas = (paquete.get("arbol") or {}).get("preguntas") or []
    tipo = preguntas[0]["respuesta"] if preguntas else "A completar"
    estado = ESTADO_ROTULO.get((ficha.get("mantenimiento") or {}).get("estado_validado"), "—")

    def v(x):
        return x if x else "—"
    filas = [("Nombre Comercial", v(s["nombre"])), ("Cliente", v(s["cliente"])), ("Código de Inventario", v(suf)),
             ("Vendor / Proveedor", v(s["proveedor"])), ("Versión Validada", v(s["version"])), ("Tipo de Sistema", tipo),
             ("URL de Acceso", "—"), ("Hosting", hosting), ("Disponibilidad SLA", "—"), ("Estado", estado)]
    return {"tipo": "tabla-info", "titulo": "DESCRIPCIÓN DEL SISTEMA", "filas": [{"campo": c, "valor": x} for c, x in filas]}


TEXTO_DECIDIDA = {"sin_conclusion": "Categoría GAMP {gamp} definida por el responsable de la validación; el árbol de decisión no fue concluyente.",
                  "otra_categoria": "Categoría GAMP {gamp} definida por el responsable de la validación; el árbol de decisión llegó a otra categoría."}
A_COMPLETAR = "A completar por el responsable de la validación en Documentos."


def _sec_arbol(arbol: dict, gamp: str, cat: dict) -> dict:
    preguntas = [dict(p) for p in arbol["preguntas"]]
    if arbol.get("decidida_por_persona"):
        # La categoria la decidio la persona y el arbol no la concluyo: el documento no afirma lo contrario ni inventa razones.
        fijo = TEXTO_DECIDIDA.get(arbol.get("motivo_arbol"), TEXTO_DECIDIDA["sin_conclusion"]).format(gamp=gamp)
        preguntas.append({"pregunta": "Justificación de la categoría", "respuesta": f"{fijo} {A_COMPLETAR}"})
        preguntas.append({"pregunta": "¿Conclusión?", "respuesta": f"GAMP {gamp} — {cat['nombre']} (decidida por el responsable)"})
        intro = ("Se aplicó el árbol de decisión de categorización GAMP 5 a la descripción del sistema. Las respuestas corresponden a la "
                 "corrida de clasificación; la categoría no surge del árbol sino de la decisión del responsable de la validación.")
    else:
        preguntas.append({"pregunta": "¿Conclusión?", "respuesta": f"GAMP {gamp} — {cat['nombre']}"})
        intro = ("Se aplicó el árbol de decisión de categorización GAMP 5 a la descripción del sistema. Cada respuesta corresponde a la "
                 "corrida de clasificación cuya categoría quedó decidida para el proyecto.")
    return {"tipo": "arbol-decision-gamp", "titulo": "CATEGORIZACIÓN GAMP", "intro": intro, "preguntas": preguntas}


def _entradas(contexto: dict, gamp: str, cat: dict) -> list:
    out = []
    for factor in ("Proceso", "Dato GxP", "Impacto", "GAMP", "Proveedor", "Servicio"):
        if factor == "GAMP":
            out.append({"factor": "GAMP", "informaA": "P", "nivel": GAMP_CONTEXTO[gamp],
                        "descripcion": f"Categoría GAMP {gamp}: {cat['definicion'].lower()}."})
        else:
            c = contexto[factor]
            out.append({"factor": factor, "informaA": {"Proceso": "S", "Dato GxP": "S", "Impacto": "S", "Proveedor": "P", "Servicio": "D"}[factor],
                        "nivel": c["nivel"], "descripcion": c["descripcion"] or "—"})
    return out


def _sec_formula(contexto: dict, valores: dict, propuesta: dict, gamp: str, cat: dict) -> dict:
    esc = matriz()["escala"]
    nombres = {"S": ("Severidad", "1-5"), "P": ("Probabilidad", "1-3"), "D": ("Detectabilidad", "1-3")}
    factores = []
    for v in ("S", "P", "D"):
        prop = propuesta.get(v) or {}
        just = prop.get("justificacion") if prop.get("valor") == valores[v] else ""
        factores.append({"var": v, "factor": nombres[v][0], "descripcion": just or esc[v][str(valores[v])], "escala": nombres[v][1],
                         "valor": valores[v]})
    return {"tipo": "formula-rai", "titulo": "ANÁLISIS DE CRITICIDAD OPERATIVA",
            "intro": "El Índice de Riesgo Operativo (IRO) se calcula con la escala de riesgo única (S × P × D). Los factores de contexto "
                     "describen el sistema y justifican la puntuación de S, P y D.",
            "formula": "IRO = S × P × D", "entradas": _entradas(contexto, gamp, cat), "factores": factores}


def _sec_documentos_aplicables(estados: list, gamp: str, cat: dict) -> dict:
    etiquetas = {d["sigla"]: d["etiqueta"] for d in matriz()["documentos"]}
    return {"tipo": "tabla-docs-aplicables", "titulo": "Implicaciones para la Validación", "intro": cat["intro_docs"],
            "filas": [{"documento": etiquetas[sigla], "estado": estado, "aplicacion": texto} for sigla, estado, texto in estados]
            + [{"documento": ANEXOS_ETIQUETA, "estado": "Obligatorio", "aplicacion": ANEXOS_APLICACION}]}


def _sec_documentos(estados: list, suf: str) -> dict:
    por_sigla = {d["sigla"]: d["titulo"] for d in matriz()["documentos"]}
    filas = [[str(n), codigo_documento.codigo(sigla, suf), por_sigla[sigla], ""]
             for n, (sigla, estado, _t) in enumerate([e for e in estados if e[1] != "No aplica"], 1)]
    return {"tipo": "tabla", "titulo": "Documentos de la Validación", "columnas": ["#", "Código", "Documento", "Responsable"],
            "widths": [25, 110, 200, 120], "filas": filas}


def _sec_referencias(paquete: dict) -> dict:
    filas = []
    for d in paquete["documentos"][:12]:
        version = f" v{d['version']}" if d.get("version") else ""
        filas.append([f"{d['codigo']}{version}", d.get("titulo") or "—"])
    filas += [["ANMAT 4159/2023 Anexo 6", "Guía de Buenas Prácticas de Sistemas Informatizados"],
              ["GAMP 5 — 2da Ed. 2022", "Risk-Based Approach to Compliant GxP Computerized Systems (ISPE)"],
              ["ICH Q9 R1 (2023)", "Quality Risk Management"], ["21 CFR Part 11", "Electronic Records; Electronic Signatures (FDA)"],
              ["EU Annex 11", "Computerised Systems (EMA, revisión 2011)"]]
    return {"tipo": "tabla", "titulo": "REFERENCIAS", "columnas": ["Código / Referencia", "Título"], "widths": [180, 275], "filas": filas}


# ── Armado ───────────────────────────────────────────────────────────────────

def _entero(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _plural(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


def _vivos(items: list) -> list:
    """Lo que entra o puede entrar al documento: todo item que no esta descartado ni fuera de alcance."""
    return [i for i in items if isinstance(i, dict) and i.get("estado") not in ("descartado", "fuera_alcance")]


def interfaces_de(paquete) -> list:
    """Las interfaces de la ficha que tienen nombre (lo que la conclusion nombra y cuenta)."""
    ficha = (paquete or {}).get("ficha") if isinstance(paquete, dict) else None
    return [f for f in (ficha or {}).get("interfaces") or [] if isinstance(f, dict) and isinstance(f.get("nombre"), str) and f["nombre"].strip()]


def nombre_de_brecha(i: dict) -> str:
    return (i.get("campos") or {}).get("titulo") or i.get("texto")


def huella_conclusion(items: list) -> str:
    """Huella del conjunto de funciones y brechas vigentes con el nombre con que figuran: cambia si entra o sale una o si se renombra. La guarda
    la persona al editar la conclusion; si despues cambia, la conclusion editada quedo desactualizada."""
    cuerpo = [[i["clase"], i.get("id"), i.get("texto") if i["clase"] == "funcion" else nombre_de_brecha(i)] for i in _vivos(items)
              if i.get("clase") in ("funcion", "brecha")]
    return hashlib.sha256(json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def armar_conclusion(items: list, paquete: dict) -> dict:
    """{"texto", "origenes"}: la conclusion con plantilla fija a partir de lo que el documento ya tiene aceptado (cantidad y nombres de las
    funciones criticas, de las brechas y de las interfaces de la ficha). Sin juicio; los origenes son la union de los de lo que nombra."""
    vivos = _vivos(items)
    funciones = [i for i in vivos if i.get("clase") == "funcion"]
    brechas = [i for i in vivos if i.get("clase") == "brecha"]
    interfaces = interfaces_de(paquete)
    nombres = {"f": [i["texto"] for i in funciones], "b": [nombre_de_brecha(i) for i in brechas],
               "i": [f["nombre"].strip() for f in interfaces]}

    def texto(tope):
        def parte(clave, uno, varios):
            n = nombres[clave]
            if not n:
                return None
            lista = ", ".join(n[:tope]) + (" y otras" if len(n) > tope else "")
            return f"{_plural(len(n), uno, varios)}: {lista}"
        partes = [p for p in (parte("f", "función crítica", "funciones críticas"), parte("b", "brecha", "brechas"), parte("i", "interfaz", "interfaces")) if p]
        if not partes:
            return af.FRASE_NEUTRA
        return "Las fuentes relevadas describen " + "; ".join(partes) + "."
    t = texto(6)
    if len(t) > LARGO_MAX_CONCLUSION:
        t = texto(2)
    origenes, vistos = [], set()
    fuentes = [i.get("origenes") or [] for i in funciones + brechas] + ([[{"tipo": "ficha", "ref": "interfaces"}]] if interfaces else [])      # lo que nombra esta entre sus origenes: las interfaces, con el grupo de la ficha
    for og in fuentes:
        for o in og:
            k = (o.get("tipo"), o.get("ref"))
            if k not in vistos:
                vistos.add(k)
                origenes.append({"tipo": o["tipo"], "ref": o["ref"]})
    return {"texto": t, "origenes": origenes}


def armar(items: list, paquete: dict, *, inventario: dict = None, base=None, meta: dict = None, confirmaciones: dict = None,
          propuesta: dict = None) -> dict:
    """{"documento", "ids": {item_id: "FC-01"|"GAP-001"}}. `items`: los items canonicos que entran (aceptados o editados) con su
    `confirmado`; `confirmaciones`: lo que la persona fijo a nivel documento; `propuesta`: lo que propuso el modelo a nivel documento
    (su texto solo se usa si la persona confirmo el mismo valor). No muta ninguna entrada."""
    if base is not None:
        raise ErrorDocumento("modo_no_soportado")
    items, paquete = copy.deepcopy(items), copy.deepcopy(paquete)
    conf, prop, meta = confirmaciones or {}, propuesta or {}, meta or {}
    gamp = paquete["gamp"]
    m = matriz()
    cat = m["categorias"].get(gamp)
    if cat is None:
        raise ErrorDocumento("categoria_sin_matriz")
    por_clase = {}
    for it in items:
        por_clase.setdefault(it["clase"], []).append(it)
    funciones = por_clase.get("funcion", [])
    if not funciones:
        raise ErrorDocumento("sin_funciones")
    s, p, d = (conf.get(v) for v in ("S", "P", "D"))
    if not all(_entero(x) for x in (s, p, d)):
        raise ErrorDocumento("confirmacion_faltante")
    indice, nivel = indice_y_nivel(s, p, d)
    niveles = {}
    for factor, campo in CAMPO_CONTEXTO.items():
        n = conf.get(campo)
        if n not in ("Baja", "Media", "Alta") or (factor == "Proveedor" and gamp == "5" and n == "Baja"):      # piso regulatorio: a medida = Media como minimo
            raise ErrorDocumento("confirmacion_faltante")
        propio = (prop.get("contexto") or {}).get(factor) or {}
        niveles[factor] = {"nivel": n, "descripcion": propio.get("descripcion", "") if propio.get("nivel") == n else ""}
    estados = estados_de_documentos(gamp, {"ppq": conf.get("juicio_ppq"), "ds": conf.get("juicio_ds")})
    ids, filas_fc = {}, []
    for k, f in enumerate(funciones, 1):
        crit = (f.get("confirmado") or {}).get("criticidad")
        if crit not in CRITICIDAD_ROTULO:
            raise ErrorDocumento("confirmacion_faltante")
        ids[f["id"]] = f"FC-{k:02d}"
        filas_fc.append([ids[f["id"]], f["texto"], f["campos"]["impacto"], CRITICIDAD_ROTULO[crit], "Sí" if crit == "CRITICO" else "No"])
    procesos = []
    for x in por_clase.get("proceso", []):
        crit_p = (x.get("confirmado") or {}).get("criticidad_proceso")       # la propuesta del modelo no vale sin la confirmacion
        if crit_p not in CRITICIDADES_PROCESO:
            raise ErrorDocumento("confirmacion_faltante")
        procesos.append([x["texto"], x["campos"]["funcion_sistema"], crit_p])
    brechas = []
    severidades = tuple(m["severidad_etiqueta"])
    for k, b in enumerate(por_clase.get("brecha", []), 1):
        c = dict(b["campos"])
        c["severidad"] = (b.get("confirmado") or {}).get("severidad")        # idem: la severidad la confirma la persona
        if c["severidad"] not in severidades:
            raise ErrorDocumento("confirmacion_faltante")
        ids[b["id"]] = f"GAP-{k:03d}"
        brechas.append({"tipo": "tarjeta-gap", "id": ids[b["id"]], "titulo": c["titulo"], "severidad": c["severidad"],
                        "severidadLabel": m["severidad_etiqueta"][c["severidad"]], "norma": cita_norma(c["tema"]),
                        "descripcion": b["texto"], "control": c["control"], "impacto": c["impacto"]})

    sis = paquete["sistema"]
    nombre = sis["nombre"] or "el sistema"
    ident = (paquete.get("ficha") or {}).get("identificacion") or {}
    suf = codigo_documento.sufijo((meta or {}).get("codigo_sistema"), ident.get("codigo_sistema"), sis["codigo"][len("HLRA-"):])
    codigo = codigo_documento.codigo("HLRA", suf)
    fecha, autor = meta.get("fecha", ""), meta.get("autor", "")
    anio = meta.get("anio")
    secciones = [
        _sec_proposito(nombre),
        _sec_alcance(nombre, sis["version"], [x["texto"] for x in por_clase.get("alcance_incluido", [])],
                     [x["texto"] for x in por_clase.get("alcance_excluido", [])]),
        _sec_responsabilidades(), _sec_definiciones(gamp, cat, _terminos_propios(funciones, ids, paquete)),
        _sec_descripcion(sis, paquete, suf),
        _sec_arbol(paquete["arbol"], gamp, cat),
        {"tipo": "caja-resultado", "titulo": f"GAMP {gamp} — {cat['nombre']}", "subtitulo": cat["subtitulo"], "icono": "✓", "color": "primary"},
        _sec_documentos_aplicables(estados, gamp, cat),
        _sec_formula(niveles, {"S": s, "P": p, "D": d}, prop, gamp, cat),
        {"tipo": "box-resultado-rai", "titulo": "Resultado IRO", "labelCalculo": "IRO CALCULADO", "calculo": f"{s} × {p} × {d} = {indice}",
         "nivel": nivel},
        {"tipo": "tabla", "titulo": "PROCESOS GxP IMPACTADOS", "columnas": ["Proceso GxP", "Función del sistema", "Criticidad"],
         "widths": [150, 205, 100], "filas": procesos or [["—", "Sin procesos GxP identificados en las fuentes del análisis", "—"]]},
        {"tipo": "tabla", "titulo": "FUNCIONES CRÍTICAS GxP", "columnas": ["ID", "Función", "Impacto GxP", "Criticidad", "Verif. OQ"],
         "widths": list(ANCHOS_FUNCIONES), "filas": filas_fc}]
    secciones += brechas
    estrategia = [x["texto"] for x in por_clase.get("estrategia", [])]
    secciones += [
        {"tipo": "texto", "titulo": "ESTRATEGIA DE VALIDACIÓN", "bloques": [{"subtitulo": "Enfoque General", "texto": (
            f"La estrategia se define según la categoría GAMP {gamp} ({cat['nombre']}) y el nivel de riesgo operativo calculado."
            + (f" {TEXTO_ESTRATEGIA_PROPUESTA}" if len(estrategia) >= MIN_ESTRATEGIA else "")),
            "bullets": estrategia if len(estrategia) >= MIN_ESTRATEGIA else list(cat["estrategia"])}]},
        _sec_documentos(estados, suf),
        {"tipo": "caja-conclusion", "titulo": "CONCLUSIÓN", "parrafos": [
            f"El sistema {nombre} queda categorizado como GAMP {gamp} — {cat['nombre']}.",
            *[x["texto"] if x.get("estado") == "editado" or x.get("editado") else armar_conclusion(items, paquete)["texto"] for x in por_clase.get("conclusion", [])[:1]],
            f"El IRO calculado es {s} × {p} × {d} = {indice}, con nivel de riesgo {nivel}.",
            (f"Se identificaron {len(brechas)} brecha(s), cada una con su control compensatorio." if brechas
             else "No se identificaron brechas en las fuentes del análisis.")]},
        _sec_referencias(paquete)]
    _numerar_subtitulos(secciones)
    pkg = {"code": suf, "systemName": sis["nombre"], "systemVersion": sis["version"], "systemSubtitle": "",
           "client": sis["cliente"], "vendor": sis["proveedor"], "qmsLabel": "Sistema de Gestión de Calidad GxP",
           "normativeFramework": MARCO_PAQUETE}
    if _entero(anio):
        pkg["year"] = anio
    documento = {
        "schemaVersion": "1.0", "type": "HLRA", "package": pkg,
        "document": {"code": codigo, **nombres_documentos.portada("HLRA", sigla_en_encabezado=False),
                     "version": "1.0", "issueDate": fecha, "status": "Borrador", "processOwner": sis.get("dueno_proceso", ""),
                     "gampCategory": f"GAMP {gamp} — {cat['nombre']}", "normativeFramework": MARCO, "escalaRiesgo": "v2"},
        "controlCambios": [{"version": "1.0", "fecha": fecha, "autor": autor, "descripcion": "Versión inicial"}],
        "matrizAprobaciones": [{"rol": r, "nombre": "", "iniciales": "", "fecha": ""} for r in (
            "Redactor (Validador)", "Revisor (Process Owner)", "Aprobador (Jefe de Validaciones)", "Aprobador (Gerente QA)")],
        "trazabilidad": {"recibeDe": [], "alimentaA": ["VP", "URS", "RA", "IRA", "RRM", "MTR"]},
        "secciones": secciones}
    return {"documento": documento, "ids": ids}


def meta_de(documentos, pid, usuario, datos_proyecto, ahora) -> dict:
    """Portada de un HLRA nuevo: fecha (mes y año), autor y año. El resto sale del paquete de fuentes."""
    meta = {"fecha": f"{_MESES[ahora.month - 1]} {ahora.year}", "autor": usuario, "anio": ahora.year, "version": "1.0"}
    if (datos_proyecto or {}).get("codigo_sistema"):
        meta["codigo_sistema"] = datos_proyecto["codigo_sistema"]
    return meta
