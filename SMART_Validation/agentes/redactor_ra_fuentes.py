"""Redactor del RA: lectura de las fuentes y precondiciones. Funcion pura sobre datos ya leidos.

El RA parte del URS guardado (su contenido, no el resumen del motor). En GAMP 4 y 5 se redacta despues del FRS: sin FRS guardado no se
redacta; en GAMP 3 el FRS no aplica y el RA se redacta sin el. El HLRA, el levantamiento de los manuales, el mapa cerrado y la ficha solo
enriquecen: su ausencia informa pero no bloquea. Los codigos de faltantes y avisos son cerrados: ningun mensaje repite texto de las
fuentes. De la ficha solo viajan roles e interfaces, sin nombres de personas. Reutiliza (sin editarlas) las lecturas del FRS y del URS.
"""
from . import mapeador_almacen, proyecto, redactor_base_autoverificar as base_av, redactor_fuentes_procesos as fprocesos
from . import redactor_frs_documento as fdoc, redactor_frs_fuentes as ff, redactor_frs_modelo as fm, redactor_frs_urs as fu_urs
from . import redactor_hlra_fuentes as fh, redactor_urs_fuentes as fu
from . import redactor_ra_citas as citas

FALTANTES = ("urs_faltante", "urs_ambiguo", "urs_sin_requisitos", "urs_sin_dato", "categoria_sin_decidir", "categoria_fuera_de_matriz",
             "gamp_distinto_del_urs", "frs_faltante_gamp", "frs_sin_requisitos", "frs_ambiguo", "ra_existente")                      # bloquean
AVISOS = ("hlra_faltante", "levantamiento_faltante", "mapa_faltante", "ficha_vacia", "items_sin_decidir", "urs_repetidos",
          "frs_cita_urs_inexistente", "proceso_citado_no_incluible", "hlra_nivel_ilegible",
          citas.CODIGO)                                                                                                        # solo informan
MAX_IDS_DETALLE = ff.MAX_IDS_DETALLE
GAMP_CON_FRS = ff.GAMP_CON_FRS
MENSAJE_FRS_FALTANTE_GAMP = "En GAMP 4 y 5 el RA se redacta después del FRS: guardá el FRS del proyecto primero."
MENSAJE_FRS_SIN_REQUISITOS = "El FRS guardado no tiene requisitos legibles: revisá el FRS del proyecto antes de redactar el RA."


def _ambiguo(docs_motor: dict, tipo: str) -> bool:
    """Una clave distinta de `tipo` que parece otro documento del mismo tipo (p. ej. «urs-2»)."""
    pre = tipo.lower()
    return any(isinstance(k, str) and k != tipo and (k.lower() == pre or k.lower().startswith(pre + "-")) for k in docs_motor)


def _avisar_citas(docs_motor: dict):
    """{"ids", "otros"} de las citas al FRS del RA guardado que quedaron viejas y sin decision registrada, o None."""
    ra = docs_motor.get("RA")
    if not isinstance(ra, dict):
        return None
    viejas = [i for i, _huella in citas.pendientes(ra, citas.requisitos_de(docs_motor.get("FRS")))]
    return {"ids": viejas, "otros": 0} if viejas else None      # la lista entera: es la que la persona acepta


def _frs_del_paquete(doc) -> dict:
    lectura = fdoc.frs_de_documento(doc)
    salida = {"existe": True, "requisitos": [{"id": r["id"], "urs": list(r["urs"]), "texto": r["texto"], "clase": r["clase"]}
                                             for r in lectura["requisitos"]]}
    # solo si las hay: un FRS sin esas tablas deja el paquete (y su huella) como estaba
    if lectura["reglas"]:
        salida["reglas"] = lectura["reglas"]
    if lectura["urs_logica_a_confirmar"]:
        salida["logica_a_confirmar"] = lectura["urs_logica_a_confirmar"]
    return salida


def destinos_del_frs(doc) -> dict:
    """{URS: «procedimiento» | «infraestructura» | «proveedor»} de la tabla de destinos del FRS guardado. Solo lee; no lanza."""
    salida = {}
    try:
        clave_de = {fdoc._norm(v): k for k, v in fm.DESTINOS.items()}
        for sec in doc.get("secciones") or []:
            if not isinstance(sec, dict) or fdoc._norm(sec.get("titulo")) != fdoc._norm(fdoc.TITULO_SIN_FUNCION):
                continue
            for f in sec.get("filas") or []:
                if isinstance(f, list) and len(f) >= 4:
                    destino = clave_de.get(fdoc._norm(fdoc._txt(f[3])))
                    for u in fu_urs.RE_ID_URS.findall(fdoc._txt(f[0]).upper()):
                        if destino:
                            salida.setdefault(u, destino)
    except Exception:      # noqa: BLE001
        return {}
    return salida


def _solo_destino(frs_doc, frs: dict, urs: dict, destino: str) -> list:
    """Los URS en alcance que el FRS mando a `destino` y que ningun requisito del FRS traza (con requisito, la funcion existe y se evalua)."""
    destinos = destinos_del_frs(frs_doc)
    con_requisito = {u for r in frs.get("requisitos") or [] for u in r["urs"]}
    return [r["id"] for r in urs.get("requisitos") or [] if destinos.get(r["id"]) == destino and r["id"] not in con_requisito]


def _hlra_del_paquete(hlra) -> tuple:
    """(paquete del HLRA, nivel_ilegible). Un fallo al leer el nivel no se traga: sale como aviso de codigo cerrado."""
    if hlra is None:
        return {"existe": False, "funciones": [], "gaps": [], "nivel": None}, False
    leido = fu.hlra_de_documento(hlra)
    ilegible = False
    try:
        nivel = base_av.riesgo().leer_hlra(hlra).get("nivel")
    except Exception:      # noqa: BLE001
        nivel, ilegible = None, True
    return {"existe": True, "funciones": leido["funciones"], "gaps": leido["gaps"], "nivel": nivel if isinstance(nivel, str) else None}, ilegible


def reunir(db, project_id: str, documentos_motor: dict, alcance=None) -> dict:
    """{"ok", "faltantes", "avisos", "detalle", "paquete"}. `detalle` da, por faltante que lo necesita, solo ids de URS y conteos (nunca
    texto). `documentos_motor` es {TIPO: contrato} (lo arma el llamador)."""
    faltantes, avisos, detalle = [], [], {}
    docs_motor = documentos_motor if isinstance(documentos_motor, dict) else {}
    urs = fu_urs.urs_de_documento(docs_motor.get("URS")) if isinstance(docs_motor.get("URS"), dict) else None
    if urs is None:
        faltantes.append("urs_faltante")
    else:
        if _ambiguo(docs_motor, "URS"):
            faltantes.append("urs_ambiguo")
        if not urs["requisitos"]:
            faltantes.append("urs_sin_requisitos")
        if urs["sin_dato"]:
            faltantes.append("urs_sin_dato")        # un URS en alcance sin tipo o criticidad legible frena: no se deja fuera en silencio
            validos = [i for i in urs["sin_dato"] if fu_urs.RE_ID_URS.fullmatch(i)]
            detalle["urs_sin_dato"] = {"ids": validos[:MAX_IDS_DETALLE], "otros": len(urs["sin_dato"]) - len(validos[:MAX_IDS_DETALLE])}
        if urs["repetidos"]:
            avisos.append("urs_repetidos")
    gamp = fu._gamp(proyecto.categoria_vigente(db, project_id))
    if gamp is None:
        faltantes.append("categoria_sin_decidir")
    elif gamp not in fh.GAMP_CON_MATRIZ:
        faltantes.append("categoria_fuera_de_matriz")
    elif urs is not None and urs["gamp"] and urs["gamp"] != gamp:
        faltantes.append("gamp_distinto_del_urs")
    frs_doc = docs_motor.get("FRS") if isinstance(docs_motor.get("FRS"), dict) else None
    if _ambiguo(docs_motor, "FRS"):
        faltantes.append("frs_ambiguo")
    elif gamp in GAMP_CON_FRS and frs_doc is None:
        faltantes.append("frs_faltante_gamp")
    if isinstance(docs_motor.get("RA"), dict):
        faltantes.append("ra_existente")        # en esta version un proyecto con RA no lo vuelve a redactar
    viejas = _avisar_citas(docs_motor)
    if viejas:
        avisos.append(citas.CODIGO)
        detalle[citas.CODIGO] = viejas
    frs = _frs_del_paquete(frs_doc) if frs_doc is not None else {"existe": False, "requisitos": []}
    if gamp in GAMP_CON_FRS and frs["existe"] and not frs["requisitos"] and "frs_ambiguo" not in faltantes:
        faltantes.append("frs_sin_requisitos")      # un FRS guardado que no se puede leer no habilita el RA: no se sigue sin requisitos
    if urs is not None and frs["existe"]:
        conocidos = set(urs["fuera_de_alcance"]) | set(urs["sin_dato"]) | set(fu_urs.ids_en_alcance(urs))
        if any(u not in conocidos for r in frs["requisitos"] for u in r["urs"]):
            avisos.append("frs_cita_urs_inexistente")
    hlra = docs_motor.get("HLRA") if isinstance(docs_motor.get("HLRA"), dict) else None
    hlra_paquete, nivel_ilegible = _hlra_del_paquete(hlra)
    if hlra is None:
        avisos.append("hlra_faltante")
    elif nivel_ilegible:
        avisos.append("hlra_nivel_ilegible")
    crudos = fu.items_por_documento(db, project_id)
    documentos = []
    for d in crudos:
        items = [i for i in d["items"] if i["decision"] == "usa"]
        if items:
            documentos.append({k: v for k, v in d.items() if k not in ("items", "declaraciones", "claves_repetidas")} | {"items": items})
    if not documentos:
        avisos.append("levantamiento_faltante")
    sin_decidir = sum(1 for d in crudos for i in d["items"] if i["decision"] == "sin_decidir")
    if sin_decidir:
        avisos.append("items_sin_decidir")
    avisos_proceso = []
    multi = ff._procesos_citados(db, project_id, urs, documentos, alcance, avisos_proceso)
    avisos += [a for a in avisos_proceso if a in AVISOS and a not in avisos]
    if multi is not None:
        mapa = ({"pasos": [{**{k: p.get(k) for k in ff._COLS_PASO}, "id": p["id"], "proceso_codigo": p["proceso_codigo"]} for p in multi["pasos"]]}
                if multi["pasos"] else None)
    else:
        mapa = ff._mapa(db, project_id)
    if mapa is None:
        avisos.append("mapa_faltante")
    from ficha import almacen as ficha_almacen   # import local: ficha importa de agentes (evita ciclo al cargar)
    actual_ficha = ficha_almacen.leer_actual(db, project_id)
    datos_ficha = actual_ficha["datos"] if actual_ficha else None
    ficha = ff._ficha(datos_ficha)
    if not ficha:
        avisos.append("ficha_vacia")
    if faltantes:
        return {"ok": False, "faltantes": faltantes, "avisos": avisos, "detalle": detalle, "paquete": None}
    datos = fh._datos_proyecto(db, project_id)
    sistema = {"nombre": fh.nombre_sistema(datos, datos_ficha), "cliente": datos.get("cliente", ""),
               "version": fh._ficha_valor(datos_ficha, "identificacion", "version_sistema"),
               "proveedor": fh._ficha_valor(datos_ficha, "proveedor", "razon_social"),
               "codigo": "RA-" + ff.codigo_de(urs["codigo"], project_id)[len("FRS-"):]}
    paquete = {"sistema": sistema, "gamp": gamp, "urs": urs, "frs": frs, "hlra": hlra_paquete, "documentos": documentos,
               "mapa": mapa or {"pasos": []}, "ficha": ficha, "sin_decidir": sin_decidir}
    al_ira = _solo_destino(frs_doc, frs, urs, "infraestructura") if frs_doc is not None else []
    if al_ira:          # van al IRA: el codigo los excluye y no se mandan al modelo
        paquete["urs_al_ira"] = al_ira
    a_procedimiento = _solo_destino(frs_doc, frs, urs, "procedimiento") if frs_doc is not None else []
    if a_procedimiento:     # van al modelo con la marca: el riesgo es de la persona que sigue el procedimiento
        paquete["urs_procedimiento"] = a_procedimiento
    if multi is not None:
        paquete.update({"calificado": True, "procesos": multi["procesos"], "procesos_no_incluidos": multi["no_incluidos"]})
        paquete["mapa"]["rev"] = multi["rev"]
    else:
        unico = fprocesos.proceso_unico(db, project_id)
        if mapa is not None and unico not in (None, "PR1"):
            paquete["proceso_unico"] = {"codigo": unico, "rev": mapeador_almacen.leer_actual(db, project_id, proceso=unico)["rev"]}
    return {"ok": True, "faltantes": [], "avisos": avisos, "detalle": detalle, "paquete": paquete}


def huella_paquete(paquete: dict) -> str:
    """sha256 hex del JSON canonico del paquete (la misma cuenta que el URS)."""
    return fu.huella_paquete(paquete)
