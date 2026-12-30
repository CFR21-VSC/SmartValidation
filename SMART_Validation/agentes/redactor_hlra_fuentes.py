"""Redactor de HLRA: lectura de las fuentes y precondiciones. Funcion pura sobre datos ya leidos.

No llama al modelo ni escribe. Junta la descripcion del sistema, la categoria GAMP decidida (3, 4 o 5) con el arbol de la corrida de
Gampi que la respalda, los levantamientos `listos` (manuales y procedimientos, con la decision efectiva de la persona) y la ficha en un
`paquete`. No exige mapa del proceso, URS ni VP. Los codigos de faltantes y avisos son cerrados: ningun mensaje repite texto de las
fuentes. Del arbol solo viajan el texto de cada pregunta y de la opcion elegida: nunca la cita ni el fundamento de la corrida.
"""
import re

from . import arbol_gamp, bitacora, clasificador_gamp, config, proyecto
from . import redactor_fuentes_procesos as fprocesos, redactor_urs_fuentes as fu

FALTANTES = ("descripcion_faltante", "categoria_sin_decidir", "categoria_fuera_de_matriz", "sin_levantamiento_listo",
             "gampi_sin_corrida_aceptada", "gampi_sin_decidir", "gampi_categoria_cambio", "hlra_existente")      # bloquean
AVISOS = ("items_sin_decidir", "ficha_vacia", "item_clave_repetida", "proceso_sin_mapa", "proceso_mapa_sin_cerrar",
          "proceso_mapa_ilegible", "funcion_del_mapa_sin_item")      # solo informan
GAMP_CON_MATRIZ = ("3", "4", "5")
DECISIONES_EN_USO = ("usa", "sin_decidir")
CORRIDAS_A_MIRAR = 50
DECISIONES_DE_PERSONA = ("aceptada", "modificada")     # una decision de la persona vale igual sea cual sea: la categoria es suya
RESULTADOS_CON_SALIDA = ("propuesta", "requiere_humano")       # corridas con respuestas (las de error no traen nada)
_RE_PREGUNTA = re.compile(r"\bQ\d+(?:_\d+)?\b")
_RE_SANEAR = re.compile(r"[^A-Za-z0-9._\-]")
_FICHA_IDENT = {"version": "version_sistema"}
_FICHA_AREAS = {"identificacion": ("funcion_gxp", "criticidad_gxp", "codigo_sistema", "version_sistema"),
                "proveedor": ("razon_social", "evaluacion", "soporte"),
                "instalacion": ("planta", "area", "alojamiento", "alojamiento_detalle"),
                "ia": fu._FICHA_IA, "mantenimiento": ("estado_validado",)}
_COLS_PROCESOS = ("nombre", "gxp", "criticidad", "decision", "justificacion")


def _lista_a_respuestas(crudo):
    """{pregunta_id: opcion} desde lo que guarda la corrida (lista de {pregunta_id, opcion}) o, si ya es un dict, tal cual."""
    if isinstance(crudo, dict):
        return {k: v for k, v in crudo.items() if isinstance(k, str) and isinstance(v, str)}
    if isinstance(crudo, list):
        return {f["pregunta_id"]: f["opcion"] for f in crudo
                if isinstance(f, dict) and isinstance(f.get("pregunta_id"), str) and isinstance(f.get("opcion"), str)}
    return {}


def corrida_aceptada_de_gampi(db, project_id: str, categoria: str):
    """La corrida de Gampi mas reciente que una PERSONA decidio (aceptada o modificada) y cuya categoria final es `categoria`:
    {"id", "decision", "respuestas": {Q: opcion}}. Si no hay: {"falta": codigo} con el codigo cerrado de lo que falta:
      gampi_sin_corrida_aceptada  no hay ninguna corrida con resultado;
      gampi_sin_decidir           hay corridas pero ninguna decidida (o solo rechazadas);
      gampi_categoria_cambio      hay una decision de la persona, pero con otra categoria final que la de hoy (se cambio despues).
    El motivo que escribio la persona no se lee nunca."""
    try:
        corridas = [c for c in bitacora.listar(db, project_id, CORRIDAS_A_MIRAR, agente=clasificador_gamp.AGENTE)
                    if c.get("resultado") in RESULTADOS_CON_SALIDA]
        for c in corridas:
            if c.get("decision") in DECISIONES_DE_PERSONA and str(c.get("categoria_final")) == categoria:
                completa = bitacora.obtener(db, c["id"]) or {}
                salida = completa.get("salida_json") if isinstance(completa.get("salida_json"), dict) else {}
                return {"id": c["id"], "decision": c["decision"], "respuestas": _lista_a_respuestas(salida.get("respuestas"))}
        if any(c.get("decision") in DECISIONES_DE_PERSONA for c in corridas):
            return {"falta": "gampi_categoria_cambio"}
        return {"falta": "gampi_sin_decidir" if corridas else "gampi_sin_corrida_aceptada"}
    except Exception as e:
        print(f"[REDACTOR-HLRA] no se pudo leer la corrida de Gampi ({type(e).__name__})")
    return {"falta": "gampi_sin_corrida_aceptada"}


def _texto_opcion(pregunta: dict, valor: str) -> str:
    if pregunta["tipo"] == "opcion":
        texto = next((o["texto"] for o in pregunta["opciones"] if o["valor"] == valor), valor)
        corto = texto.split(":", 1)[0].strip()
        return corto if 0 < len(corto) <= 80 else texto
    return {"si": "Sí", "no": "No"}.get(valor, valor)


def arbol_de_corrida(respuestas: dict, guia: dict, categoria: str) -> dict:
    """{"preguntas": [{"pregunta", "respuesta"}], "conclusion", "decidida_por_persona"[, "motivo_arbol"]}. Si el calculo de hoy con
    las respuestas de la corrida da `categoria`: las preguntas que recorrio (las del recorrido y las del conjunto de la categoria),
    con el texto de la guia y de la opcion elegida, y la conclusion «GAMP N». Si no la da (el arbol se abstuvo o llega a otra categoria,
    o la corrida no trae respuestas) la categoria es de la persona: van las preguntas respondidas como contexto, `conclusion` es None y
    `decidida_por_persona` es True. Nunca la cita, el fundamento ni el motivo de la decision."""
    por_id = {p["id"]: p for p in guia["preguntas"]}
    try:
        calculo = arbol_gamp.calcular(respuestas, guia) if respuestas else None
    except ValueError:
        calculo = None
    if calculo is not None and str(calculo.get("categoria")) == categoria:
        ids = {"Q1", "Q3"}
        if respuestas.get("Q1") in ("software", "equipo"):
            ids.add("Q2")
        for linea in calculo["recorrido"]:
            ids.update(_RE_PREGUNTA.findall(linea))
        ids.update(guia["conjuntos"].get(categoria, []))
        preguntas = []
        for p in guia["preguntas"]:
            valor = respuestas.get(p["id"], arbol_gamp.SIN_DATO)
            if p["id"] in ids and p["id"] in por_id and valor != arbol_gamp.SIN_DATO:
                preguntas.append({"pregunta": p["texto"], "respuesta": _texto_opcion(p, valor)})
        if preguntas:
            return {"preguntas": preguntas, "conclusion": f"GAMP {categoria}", "decidida_por_persona": False}
    preguntas = []
    for p in guia["preguntas"]:
        valor = (respuestas or {}).get(p["id"], arbol_gamp.SIN_DATO)
        try:
            ok = valor != arbol_gamp.SIN_DATO
            if ok:
                preguntas.append({"pregunta": p["texto"], "respuesta": _texto_opcion(p, valor)})
        except Exception:
            continue
    otra = calculo is not None and calculo.get("categoria") is not None
    return {"preguntas": preguntas, "conclusion": None, "decidida_por_persona": True,
            "motivo_arbol": "otra_categoria" if otra else "sin_conclusion"}


def _ficha_valor(datos, area: str, campo: str) -> str:
    areas = datos.get("areas") if isinstance(datos, dict) and isinstance(datos.get("areas"), dict) else {}
    a = areas.get(area) if isinstance(areas.get(area), dict) else {}
    d = a.get(campo)
    v = d.get("valor") if isinstance(d, dict) else None
    return " ".join(v.split())[:200] if isinstance(v, str) and v.strip() else ""


def nombre_sistema(datos_proyecto: dict, datos_ficha) -> str:
    """El nombre del sistema: el del proyecto si lo trae y, si no, el de la ficha (identificacion.nombre_sistema); «» si ninguno."""
    return datos_proyecto.get("system_name") or _ficha_valor(datos_ficha, "identificacion", "nombre_sistema")


def ficha_para_hlra(datos) -> dict:
    """Extracto de la ficha propio del HLRA (el del URS no se toca): identificacion, proveedor, instalacion, IA, estado de validacion, roles,
    interfaces y los procesos. Sin nombres de personas ni campos vacios. {} si no hay nada."""
    base = fu.ficha_para_redactor(datos)
    areas = datos.get("areas") if isinstance(datos, dict) and isinstance(datos.get("areas"), dict) else {}
    listas = datos.get("listas") if isinstance(datos, dict) and isinstance(datos.get("listas"), dict) else {}
    out = {}
    for area, claves in _FICHA_AREAS.items():
        a = areas.get(area) if isinstance(areas.get(area), dict) else {}
        vals = {}
        for k in claves:
            d = a.get(k)
            v = d.get("valor") if isinstance(d, dict) else None
            if isinstance(v, str) and v.strip():
                vals[k] = fu._texto(v, 500)
        if area == "ia":
            vals = fu.ia_declarada(vals)
        if vals:
            out[area] = vals
    out.update({k: v for k, v in base.items() if k in ("roles_usuarios", "interfaces")})
    procesos = []
    for f in listas.get("procesos") if isinstance(listas.get("procesos"), list) else []:
        d = f.get("datos") if isinstance(f, dict) and isinstance(f.get("datos"), dict) else {}
        fila = {c: fu._texto(d[c]) for c in _COLS_PROCESOS if isinstance(d.get(c), str) and d[c].strip()}
        if fila.get("nombre"):
            procesos.append(fila)
    if procesos:
        out["procesos"] = procesos[:30]
    return out


def _datos_proyecto(db, project_id: str) -> dict:
    try:
        f = db.execute("SELECT system_name, cliente FROM projects WHERE id = ?", (project_id,)).fetchone()
    except Exception:
        return {}
    if not f:
        return {}
    return {k: " ".join(str(f[k]).split())[:200] for k in ("system_name", "cliente") if f[k] is not None and str(f[k]).strip()}


def codigo_de(project_id: str) -> str:
    """«HLRA-» + el id del proyecto saneado (el mismo respaldo que usa el URS)."""
    return "HLRA-" + _RE_SANEAR.sub("-", project_id)[:70]


def reunir(db, project_id: str, documentos_motor: dict, alcance=None) -> dict:
    """{"ok", "faltantes", "avisos", "paquete"}. `documentos_motor` es {TIPO: contrato} (lo arma el llamador)."""
    faltantes, avisos = [], []
    docs_motor = documentos_motor if isinstance(documentos_motor, dict) else {}
    descripcion = proyecto.leer_descripcion(db, project_id)
    descripcion = descripcion.strip() if isinstance(descripcion, str) else ""
    if not config.DESCRIPCION_MIN <= len(descripcion) <= config.DESCRIPCION_MAX:
        faltantes.append("descripcion_faltante")
    gamp = fu._gamp(proyecto.categoria_vigente(db, project_id))
    if gamp is None:
        faltantes.append("categoria_sin_decidir")
    elif gamp not in GAMP_CON_MATRIZ:
        faltantes.append("categoria_fuera_de_matriz")
    crudos = fu.items_por_documento(db, project_id)
    documentos = []
    for d in crudos:
        items = [i for i in d["items"] if i["decision"] in DECISIONES_EN_USO]
        if items:
            documentos.append({k: v for k, v in d.items() if k not in ("items", "declaraciones")} | {"items": items})
    if not any(i["decision"] == "usa" for d in documentos for i in d["items"]):
        faltantes.append("sin_levantamiento_listo")
    arbol = None
    if gamp in GAMP_CON_MATRIZ:
        corrida = corrida_aceptada_de_gampi(db, project_id, gamp)
        if "falta" in corrida:
            faltantes.append(corrida["falta"])
        else:
            try:
                arbol = arbol_de_corrida(corrida["respuestas"], arbol_gamp.cargar_guia(), gamp)
            except (ValueError, KeyError, OSError):
                faltantes.append("gampi_sin_corrida_aceptada")
    if any(d.get("claves_repetidas") for d in crudos):
        avisos.append("item_clave_repetida")
    sin_decidir = sum(1 for d in documentos for i in d["items"] if i["decision"] == "sin_decidir")
    if sin_decidir:
        avisos.append("items_sin_decidir")
    from ficha import almacen as ficha_almacen   # import local: ficha importa de agentes (evita ciclo al cargar)
    actual_ficha = ficha_almacen.leer_actual(db, project_id)
    datos_ficha = actual_ficha["datos"] if actual_ficha else None
    ficha = ficha_para_hlra(datos_ficha)
    if not ficha:
        avisos.append("ficha_vacia")
    if isinstance(docs_motor.get("HLRA"), dict):
        faltantes.append("hlra_existente")        # en esta version un proyecto con HLRA no lo vuelve a redactar
    if faltantes:
        return {"ok": False, "faltantes": faltantes, "avisos": avisos, "paquete": None}
    datos = _datos_proyecto(db, project_id)
    sistema = {"nombre": nombre_sistema(datos, datos_ficha), "version": _ficha_valor(datos_ficha, "identificacion", "version_sistema"),
               "cliente": datos.get("cliente", ""), "proveedor": _ficha_valor(datos_ficha, "proveedor", "razon_social"),
               "codigo": codigo_de(project_id), "dueno_proceso": _ficha_valor(datos_ficha, "responsables", "dueno_proceso")}
    paquete = {"sistema": sistema, "descripcion": " ".join(descripcion.split()), "gamp": gamp, "arbol": arbol, "ficha": ficha,
               "documentos": documentos, "sin_decidir": sin_decidir}
    multi = fprocesos.reunir_procesos(db, project_id, alcance, fu._por_clave(documentos))
    if multi["calificado"]:         # con 2 o mas procesos activos; el HLRA no exige que tengan mapa
        paquete.update({"calificado": True, "procesos": multi["procesos"], "procesos_no_incluidos": multi["no_incluidos"]})
        avisos += [a for a in multi["avisos"] if a not in avisos]
    return {"ok": True, "faltantes": [], "avisos": avisos, "paquete": paquete}


def huella_paquete(paquete: dict) -> str:
    """sha256 hex del JSON canonico del paquete (la misma cuenta que el URS)."""
    return fu.huella_paquete(paquete)
