"""Redactor del Plan de Validacion (VP): armado del documento por codigo. Funcion pura sobre lo aceptado y confirmado.

Produce el documento que lee el renderer (js/validation-suite/templates/vp.js) con las secciones del skill vp-generator.md. El modelo solo
aporto el proposito, el alcance y la justificacion de la estrategia; los documentos del proyecto, las fases de calificacion, las
definiciones, la referencia al HLRA, las severidades, los criterios y las referencias los pone el codigo. Los nombres y las fechas los
escribe la persona: lo que falta sale como «Pendiente de definir», nunca inventado.
"""
import copy
import re

from . import codigo_documento, nombres_documentos, redactor_afirmaciones as af, redactor_vp_modelo as mod

PENDIENTE = "Pendiente de definir"
_MESES = ("Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre")
_COLOR_PRIORIDAD = {"Crítica": "#C0392B", "Alta": "#E67E22", "Media": "#717D8A"}
_CRITICIDAD = {"CRITICO": "Crítica", "ALTO": "Alta", "MEDIO": "Media"}
TITULO_DOCUMENTOS = "DOCUMENTOS DEL PROYECTO DE VALIDACIÓN"
TITULO_REFERENCIA = "REFERENCIA AL HLRA — ESTRATEGIA BASADA EN RIESGO"


class ErrorDocumento(ValueError):
    """`razon` es un codigo cerrado; el mensaje nunca repite texto de los items ni de las fuentes."""

    def __init__(self, razon: str):
        super().__init__(razon)
        self.razon = razon


def estado_de(paquete: dict, sigla: str) -> str:
    return next((d["estado"] for d in paquete["documentos_hlra"] if d["sigla"] == sigla), "")


def aplican(paquete: dict) -> list:
    """Los documentos del proyecto: todos los que el HLRA guardado no marca «No aplica»."""
    return [d for d in paquete["documentos_hlra"] if af.norm(d["estado"]) != "no aplica"]


def hay_pq(paquete: dict) -> bool:
    return af.norm(estado_de(paquete, "PPQ")) == "obligatorio"


def codigo_paquete(paquete: dict, meta: dict = None) -> str:
    """El sufijo de los codigos del plan y de sus documentos; «» si no hay uno imprimible (codigo_documento)."""
    return codigo_documento.sufijo((meta or {}).get("codigo_sistema"), paquete["sistema"]["codigo"][len("VP-"):])


def campos_de(item: dict) -> dict:
    """Los campos vigentes: lo que corrigio la persona pisa lo propuesto."""
    editados = (item.get("confirmado") or {}).get("campos")
    return {**(item.get("campos") or {}), **(editados if isinstance(editados, dict) else {})}


def _nota(parrafos: list, titulo: str = "") -> dict:
    return {"tipo": "caja-nota", "numero": None, **({"titulo": titulo} if titulo else {}), "parrafos": parrafos}


def _tabla(titulo, columnas, widths, filas, **extra) -> dict:
    return {"tipo": "tabla", **({"titulo": titulo} if titulo else {}), "columnas": columnas, "widths": widths, "filas": filas, **extra}


def _centrada(texto, color=None) -> dict:
    return {"text": texto, "alignment": "center", "bold": True, **({"color": color} if color else {})}


def _sec_proposito(paquete, textos: list) -> dict:
    s, h = paquete["sistema"], paquete["hlra"]
    nombre = s["nombre"] or "el sistema"
    iro = f" y un IRO de {h['iro']['indice']} (nivel {h['iro']['nivel']})" if h["iro"]["indice"] else ""
    bloques = [{"texto": (f"El presente Plan de Validación establece la estrategia, el alcance, las responsabilidades, los documentos, el "
                          f"cronograma y los criterios de aceptación para la validación del sistema {nombre}, conforme a GAMP 5.")}]
    bloques += [{"texto": t} for t in textos]
    bloques.append({"texto": (f"El plan toma como base el análisis de criticidad {h['codigo']} v{h['version']}, que determinó la categoría "
                              f"GAMP {paquete['gamp']}{iro}.")})
    return {"tipo": "texto", "titulo": "PROPÓSITO", "bloques": bloques}


def _sec_alcance(paquete, incluidos: list, excluidos: list, tipo_validacion: str) -> dict:
    s = paquete["sistema"]
    sistema = f"Sistema: {s['nombre'] or 'el sistema'}" + (f" versión {s['version']}" if s["version"] else "")
    fases = "IQ, OQ" + (" y PQ" if hay_pq(paquete) else "")
    fijos = [sistema, f"Calificación: {fases}", f"Tipo de validación: {tipo_validacion}"]
    return {"tipo": "lista-incluido-excluido", "titulo": "ALCANCE", "subIncluido": "2.1 Incluido en este Plan",
            "incluido": fijos + incluidos, "subExcluido": "2.2 Excluido de este Plan",
            "excluido": excluidos or ["Sin exclusiones declaradas en las fuentes del plan."]}


def _sec_responsabilidades(filas: list) -> dict:
    cuerpo = [[campos_de(f)["rol"], campos_de(f)["nombre"] or PENDIENTE, f["texto"]] for f in filas]
    return _tabla("RESPONSABILIDADES", ["Rol", "Nombre", "Responsabilidad principal"], [120, 130, 205],
                  cuerpo or [["—", PENDIENTE, "Responsabilidades a definir."]])


def _sec_referencia(paquete, tipo_validacion: str) -> dict:
    h = paquete["hlra"]
    iro = h["iro"]
    por_severidad = {}
    for g in h["gaps"]:
        por_severidad[g["severidad"]] = por_severidad.get(g["severidad"], 0) + 1
    brechas = str(len(h["gaps"])) + (" (" + ", ".join(f"{n} {s}" for s, n in sorted(por_severidad.items())) + ")" if por_severidad else "")
    criticas = sum(1 for f in h["funciones"] if f.get("criticidad") in ("CRITICO", "ALTO"))
    filas = [{"campo": "Documento base", "valor": f"{h['codigo']} v{h['version']}"},
             {"campo": "Categoría GAMP", "valor": h["categoria"], "boldValor": True, "colorValor": "primary"},
             {"campo": "IRO Calculado", "valor": f"{iro['indice']} — Nivel {iro['nivel']}" if iro["indice"] else "—",
              "boldValor": True, "colorValor": "accent"},
             {"campo": "Fórmula aplicada", "valor": iro["calculo"] or "—"},
             {"campo": "Tipo de validación", "valor": tipo_validacion},
             {"campo": "Brechas identificadas", "valor": brechas},
             {"campo": "Funciones críticas o altas", "valor": str(criticas)},
             {"campo": "PPQ", "valor": estado_de(paquete, "PPQ") or "—"}]
    return {"tipo": "tabla-info", "titulo": TITULO_REFERENCIA, "labelWidth": 170,
            "intro": f"Datos del análisis de criticidad {h['codigo']} que guían las decisiones de este plan.", "filas": filas}


def _sec_documentos(paquete, cat: dict, suf: str) -> list:
    filas = []
    for n, d in enumerate(aplican(paquete), 1):
        titulo = d["titulo"] + (" (opcional)" if af.norm(d["estado"]) == "opcional" else "")
        filas.append([str(n), codigo_documento.codigo(d["sigla"], suf), titulo,
                      cat["responsable_de_documento"].get(d["sigla"], cat["responsable_por_defecto"])])
    fuera = [d["sigla"] for d in paquete["documentos_hlra"] if af.norm(d["estado"]) == "no aplica"]
    notas = ["Al aprobarse este Plan, los demás documentos del paquete están pendientes; su aprobación se verifica al cierre en el VSR.",
             (f"Documentos que no aplican según {paquete['hlra']['codigo']}: {', '.join(fuera)}." if fuera
              else "No hay documentos excluidos por el análisis de criticidad.")]
    return [_tabla(TITULO_DOCUMENTOS, ["#", "Código", "Documento", "Responsable"], [25, 130, 175, 125], filas),
            _nota(notas, "Notas sobre el paquete documental")]


def _sec_cronograma(filas: list, suf: str) -> list:
    cuerpo = []
    for f in filas:
        c = campos_de(f)
        documentos = [codigo_documento.codigo(x.strip(), suf) for x in c["documentos"].split(",") if x.strip()]
        cuerpo.append([c["etapa"], _centrada(c["fecha"] or PENDIENTE), f["texto"], {"bullets": documentos}])
    return [_tabla("CRONOGRAMA DEL PROYECTO", ["Etapa", "Fecha", "Actividades", "Documentos"], [90, 80, 170, 115],
                   cuerpo or [["—", PENDIENTE, "Cronograma a definir.", "—"]]),
            _nota(["El cronograma puede ajustarse si una desviación o NC requiere investigación y CAPA antes del cierre."])]


def _sec_calificacion(paquete, estrategia: list) -> dict:
    pq = hay_pq(paquete)
    intro = ("Esta sección define el alcance de las calificaciones IQ, OQ" + (" y PQ." if pq else
             ". La calificación de desempeño (PQ) no forma parte de los criterios de este plan."))
    return {"tipo": "texto", "titulo": "ALCANCE DE CALIFICACIÓN IQ / OQ" + (" / PQ" if pq else ""),
            "bloques": [{"texto": intro}] + [{"texto": t} for t in estrategia]}


def _sub_calificacion(paquete, cat: dict, n: int) -> list:
    gamp = paquete["gamp"]
    secs = [{"tipo": "subseccion", "titulo": f"{n}.1 Installation Qualification (IQ)"},
            _tabla("", ["Área de verificación IQ", "Qué se verifica", "Criterio de aceptación"], [140, 195, 120],
                   [list(f) for f in cat["iq"][gamp]]),
            _nota([cat["criterio_iq"]], "Criterio de aceptación IQ"),
            {"tipo": "subseccion", "titulo": f"{n}.2 Operational Qualification (OQ)"},
            _tabla("", ["Área funcional OQ", "Qué se verifica", "Prioridad"], [150, 230, 75],
                   [[a, q, _centrada(p, _COLOR_PRIORIDAD.get(p))] for a, q, p in cat["oq"][gamp]])]
    funciones = paquete["hlra"]["funciones"]
    if funciones:
        secs.append(_tabla("", ["Función crítica del HLRA a verificar", "Criticidad"], [355, 100],
                           [[f["funcion"], _CRITICIDAD.get(f.get("criticidad"), "—")] for f in funciones]))
    secs.append(_nota([cat["criterio_oq"]], "Criterio de aceptación OQ"))
    if hay_pq(paquete):
        secs += [{"tipo": "subseccion", "titulo": f"{n}.3 Performance Qualification (PQ)"},
                 _tabla("", ["Área de verificación PQ", "Qué se verifica", "Criterio de aceptación"], [140, 195, 120],
                        [list(f) for f in cat["pq"][gamp]]),
                 _nota([cat["criterio_pq"]], "Criterio de aceptación PQ")]
    else:
        estado = estado_de(paquete, "PPQ") or "No aplica"
        secs += [{"tipo": "subseccion", "titulo": f"{n}.3 Performance Qualification (PQ) — {estado}"},
                 {"tipo": "caja-justificacion", "numero": None, "titulo": "Justificación",
                  "parrafos": [f"El análisis de criticidad {paquete['hlra']['codigo']} marca el PPQ como «{estado}» para la categoría GAMP "
                               f"{gamp}, por lo que la calificación de desempeño no forma parte de los criterios de aceptación."]}]
    return secs


def _sec_nc(cat: dict, n: int) -> list:
    return [{"tipo": "texto", "titulo": "GESTIÓN DE DESVIACIONES Y NO CONFORMIDADES",
             "bloques": [{"texto": "Todo incumplimiento de un criterio de aceptación se registra como no conformidad y se clasifica."},
                         {"texto": cat["nota_severidades"]}]},
            {"tipo": "subseccion", "titulo": f"{n}.1 Clasificación de severidad"},
            _tabla("", ["Severidad", "Definición", "Acción requerida"], [80, 215, 160],
                   [[_centrada(s, color), d, a] for s, color, d, a in cat["severidades_nc"]]),
            {"tipo": "subseccion", "titulo": f"{n}.2 Documentación de cada no conformidad"},
            {"tipo": "tabla-info", "filas": [{"campo": c, "valor": v} for c, v in cat["campos_nc"]]}]


def _sec_cambios(cat: dict, n: int) -> list:
    return [{"tipo": "texto", "titulo": "GESTIÓN DE CAMBIOS",
             "bloques": [{"texto": "Los cambios al sistema se gestionan durante la validación y después de ella."}]},
            {"tipo": "subseccion", "titulo": f"{n}.1 Durante la validación"},
            {"tipo": "texto", "bloques": [{"bullets": list(cat["cambios_durante"])}]},
            {"tipo": "subseccion", "titulo": f"{n}.2 Después de la validación"},
            _tabla("", ["Tipo de cambio", "Tratamiento"], [190, 265], [list(f) for f in cat["cambios_despues"]])]


def _sec_criterios(paquete, cat: dict, suf: str) -> list:
    filas = []
    for criterio, verificacion, condicion in cat["criterios_aceptacion"]:
        if (condicion == "pq" and not hay_pq(paquete)) or (condicion == "brechas" and not paquete["hlra"]["gaps"]):
            continue
        # «{pq:…}» es el tramo de la lista de documentos que solo va si el proyecto tiene PQ
        verificacion = re.sub(r"\{pq:([^}]*)\}", r"\1" if hay_pq(paquete) else "", verificacion)
        filas.append([str(len(filas) + 1), criterio, verificacion.replace("-{c}", f"-{suf}" if suf else "")])
    # el titulo va en una seccion propia delante del cartel: si lo llevara la tabla, el cartel saldria arriba, dentro de la seccion anterior
    return [{"tipo": "texto", "titulo": "CRITERIOS DE ACEPTACIÓN GENERALES", "bloques": []},
            {"tipo": "caja-criterio", "numero": None,
             "titulo": "El sistema se considera VALIDADO cuando se cumplen TODOS los siguientes criterios"},
            _tabla("", ["#", "Criterio", "Verificación"], [25, 270, 160], filas)]


def _sec_referencias(paquete, cat: dict) -> dict:
    h = paquete["hlra"]
    filas = [[f"{h['codigo']} v{h['version']}", nombres_documentos.es("HLRA")]] + [list(f) for f in cat["referencias"]]
    return _tabla("REFERENCIAS", ["Código / Referencia", "Título"], [180, 275], filas)


def armar(items: list, paquete: dict, *, inventario: dict = None, base=None, meta: dict = None, confirmaciones: dict = None) -> dict:
    """{"documento", "ids": {}}. `items`: los que entran (aceptados o editados) con su `confirmado`. El VP no crea identificadores. No muta
    ninguna entrada."""
    if base is not None:
        raise ErrorDocumento("modo_no_soportado")
    items, paquete = copy.deepcopy(items), copy.deepcopy(paquete)
    conf, meta = confirmaciones or {}, meta or {}
    cat = mod.catalogo()
    tipo_validacion = conf.get("tipo_validacion")
    if tipo_validacion not in cat["tipos_validacion"]:
        raise ErrorDocumento("confirmacion_faltante")
    if paquete["gamp"] not in cat["iq"]:
        raise ErrorDocumento("categoria_sin_matriz")
    por_clase = {}
    for it in items:
        por_clase.setdefault(it["clase"], []).append(it)
    textos = {c: [x["texto"] for x in por_clase.get(c, [])] for c in mod.CLASES_MODELO}
    if not any(textos.values()):
        raise ErrorDocumento("sin_afirmaciones")
    sis, h = paquete["sistema"], paquete["hlra"]
    secciones = [_sec_proposito(paquete, textos["proposito"]),
                 _sec_alcance(paquete, textos["alcance_incluido"], textos["alcance_excluido"], tipo_validacion),
                 _sec_responsabilidades(por_clase.get("responsable", [])),
                 _tabla("DEFINICIONES", ["Término", "Definición"], [110, 345], [list(f) for f in cat["definiciones"]]),
                 _sec_referencia(paquete, tipo_validacion)]
    suf = codigo_paquete(paquete, meta)
    secciones += _sec_documentos(paquete, cat, suf)
    secciones += _sec_cronograma(por_clase.get("cronograma", []), suf)
    # los subtitulos «N.M» cuentan las secciones con titulo anteriores: calificacion es la 8, desviaciones la 10 y cambios la 11
    secciones.append(_sec_calificacion(paquete, textos["estrategia"]))
    secciones += _sub_calificacion(paquete, cat, 8)
    secciones.append({"tipo": "tabla-decisiones-tc", "titulo": "DECISIONES DE EJECUCIÓN — CRITERIOS DE RESULTADO",
                      "intro": "Cada caso de prueba ejecutado produce uno de los siguientes resultados, con la acción que corresponde."})
    secciones += _sec_nc(cat, 10) + _sec_cambios(cat, 11) + _sec_criterios(paquete, cat, suf)
    secciones.append(_sec_referencias(paquete, cat))

    fecha, autor, anio = meta.get("fecha", ""), meta.get("autor", ""), meta.get("anio")
    pkg = {**{k: v for k, v in h["package"].items() if v}, "code": suf, "systemName": sis["nombre"], "systemVersion": sis["version"],
           "systemSubtitle": "", "client": sis["cliente"], "vendor": sis["proveedor"]}
    if isinstance(anio, int) and not isinstance(anio, bool):
        pkg["year"] = anio
    dueno = next((campos_de(f)["nombre"] for f in por_clase.get("responsable", []) if campos_de(f)["rol"] == "Process Owner"), "")
    aplicables = {d["sigla"] for d in aplican(paquete)}
    documento = {
        "schemaVersion": "1.0", "type": "VP", "package": pkg,
        "document": {"code": codigo_documento.codigo("VP", suf), **nombres_documentos.portada("VP"), "version": "1.0", "issueDate": fecha, "status": "Borrador",
                     "processOwner": dueno, "gampCategory": h["categoria"], "normativeFramework": h["marco"],
                     "extras": {"Documento base (HLRA)": f"{h['codigo']} v{h['version']}", "Tipo de Validación": tipo_validacion}},
        "controlCambios": [{"version": "1.0", "fecha": fecha, "autor": autor, "descripcion": "Versión inicial"}],
        "matrizAprobaciones": [{"rol": r, "nombre": "", "iniciales": "", "fecha": ""} for r in (
            "Redactor (Validador)", "Revisor (Process Owner)", "Aprobador (Jefe de Validaciones)", "Aprobador (Gerente QA)")],
        "trazabilidad": {"recibeDe": ["HLRA"],
                         "alimentaA": [s for s in ("URS", "RA", "IRA", "RRM", "MTR", "PIQ", "POQ") if s in aplicables]},
        "validationScope": {"iq": True, "oq": True, "pq": hay_pq(paquete)},
        "secciones": secciones}
    return {"documento": documento, "ids": {}}


def meta_de(documentos, pid, usuario, datos_proyecto, ahora) -> dict:
    meta = {"fecha": f"{_MESES[ahora.month - 1]} {ahora.year}", "autor": usuario, "anio": ahora.year, "version": "1.0"}
    if (datos_proyecto or {}).get("codigo_sistema"):
        meta["codigo_sistema"] = datos_proyecto["codigo_sistema"]
    return meta
