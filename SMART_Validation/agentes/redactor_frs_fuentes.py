"""Redactor de FRS: lectura de las fuentes y precondiciones. Funcion pura sobre datos ya leidos.

El FRS parte del URS guardado (su contenido, no el resumen del motor): sin URS no se redacta, y en GAMP 3 tampoco (el FRS no aplica; se
frena aca, en el servidor, aunque la pantalla ya lo oculte). El levantamiento de los manuales, el mapa cerrado, el HLRA y la ficha solo
enriquecen: su ausencia informa pero no bloquea. Los codigos de faltantes y avisos son cerrados: ningun mensaje repite texto de las
fuentes. De la ficha solo viajan roles e interfaces, sin nombres de personas.
"""
import re

from . import lector_levantamientos as lv, mapeador_almacen, mapeador_contrato, mapeador_refs as refs, proyecto, redactor_fuentes_procesos as fprocesos
from . import redactor_frs_urs as fu_urs, redactor_hlra_fuentes as fh, redactor_urs_fuentes as fu

FALTANTES = ("urs_faltante", "urs_ambiguo", "urs_sin_requisitos", "categoria_sin_decidir", "categoria_fuera_de_matriz",
             "frs_no_aplica_gamp", "hlra_no_aplica", "frs_existente", "urs_sin_dato", "gamp_distinto_del_urs")      # bloquean
AVISOS = ("hlra_faltante", "levantamiento_faltante", "mapa_faltante", "ficha_vacia", "items_sin_decidir",
          "urs_repetidos", "item_clave_repetida", "proceso_sin_mapa", "proceso_mapa_sin_cerrar", "proceso_mapa_ilegible",
          "proceso_citado_no_incluible", "funcion_del_mapa_sin_item", "manual_sin_texto")                     # solo informan
MAX_IDS_DETALLE = 20
GAMP_CON_FRS = ("4", "5")
_RE_SANEAR = re.compile(r"[^A-Za-z0-9._\-]")
_COLS_PASO = ("id", "proceso", "quien", "donde", "dato", "dato_accion", "decision", "fuera_sistema")


def _urs_ambiguo(docs_motor: dict) -> bool:
    return any(isinstance(k, str) and k != "URS" and (k.lower() == "urs" or k.lower().startswith("urs-")) for k in docs_motor)


def codigo_de(codigo_urs: str, project_id: str) -> str:
    """«FRS-» + el sufijo del codigo del URS (URS-P1 -> FRS-P1); sin un codigo de URS utilizable, el id del proyecto saneado."""
    m = re.fullmatch(r"URS-([A-Za-z0-9._\-]{1,70})", codigo_urs or "")
    return "FRS-" + (m.group(1) if m else _RE_SANEAR.sub("-", project_id)[:70])


def _ficha(datos) -> dict:
    """Roles e interfaces de la ficha (la interfaz lleva su ref `interfaces.N` por posicion); nada mas."""
    base = fu.ficha_para_redactor(datos)
    interfaces = []
    for fila in base.get("interfaces") or []:
        if isinstance(fila.get("nombre"), str) and fila["nombre"].strip():
            interfaces.append({"ref": f"interfaces.{len(interfaces) + 1}", **{k: fila.get(k, "") for k in ("nombre", "sentido", "datos", "situacion")}})
    return {k: v for k, v in (("interfaces", interfaces), ("roles_usuarios", list(base.get("roles_usuarios") or []))) if v}


def _paginas(db, levantamiento_id: str) -> list:
    """[{"n","texto"}] de las paginas con texto guardado de un levantamiento (el id sale de la lista ya filtrada por proyecto). Sin texto
    guardado, o ilegible, [] y nada falla: el FRS se redacta igual con los items."""
    try:
        return [{"n": p["n"], "texto": p["texto"]} for p in lv.cargar_texto(db, levantamiento_id) or []
                if isinstance(p.get("n"), int) and isinstance(p.get("texto"), str) and p["texto"].strip()]
    except Exception:      # noqa: BLE001 - nunca el mensaje: podria traer texto del manual
        return []


def _mapa(db, project_id: str, unico=None):
    codigo = unico if unico is not None else fprocesos.proceso_unico(db, project_id)
    if codigo is None:
        return None            # ninguno activo: no se toma el mapa de un proceso archivado
    try:
        actual = mapeador_almacen.leer_actual(db, project_id, proceso=codigo)
    except ValueError:
        return None
    if actual is None or actual["mapa"].get("estado") != "cerrado":
        return None
    contrato = mapeador_contrato.para_agentes(actual["mapa"], actual["rev"], None)
    return {"pasos": [{k: p.get(k) for k in _COLS_PASO} for p in contrato["pasos"]]}


def _procesos_citados(db, project_id, urs, documentos, alcance, avisos):
    """Con 2 o mas procesos activos: los procesos que el FRS considera son los que citan sus URS (y estan con mapa cerrado), cruzados con
    el alcance pedido; no «todos». Un proceso citado que ya no se puede incluir deja el aviso `proceso_citado_no_incluible` y no bloquea.
    None con un solo proceso (el paquete de siempre)."""
    if urs is None or len(fprocesos.procesos_activos(db, project_id)) < 2:
        return None
    por_clave = fu._por_clave(documentos)
    citados = {refs.partes(c)[0] for r in urs["requisitos"] for c in (refs.canonica(x) for x in r.get("mapa") or []) if c}
    todos = fprocesos.reunir_procesos(db, project_id, None, por_clave)
    incluibles = [p["codigo"] for p in todos["procesos"]]
    if any(c not in incluibles for c in citados):
        avisos.append("proceso_citado_no_incluible")
    pedidos = alcance.get("procesos") if isinstance(alcance, dict) and "procesos" in alcance else None
    efectivos = [c for c in incluibles if c in citados and (pedidos is None or c in pedidos)]
    multi = fprocesos.reunir_procesos(db, project_id, {"procesos": efectivos}, por_clave)
    avisos += [a for a in multi["avisos"] if a not in avisos]
    return multi


def reunir(db, project_id: str, documentos_motor: dict, alcance=None) -> dict:
    """{"ok", "faltantes", "avisos", "detalle", "paquete"}. `detalle` da, por faltante que lo necesita, solo ids de URS y conteos (nunca
    texto). `documentos_motor` es {TIPO: contrato} (lo arma el llamador)."""
    faltantes, avisos, detalle = [], [], {}
    docs_motor = documentos_motor if isinstance(documentos_motor, dict) else {}
    urs = fu_urs.urs_de_documento(docs_motor.get("URS")) if isinstance(docs_motor.get("URS"), dict) else None
    if urs is None:
        faltantes.append("urs_faltante")
    else:
        if _urs_ambiguo(docs_motor):
            faltantes.append("urs_ambiguo")
        if not urs["requisitos"]:
            faltantes.append("urs_sin_requisitos")
        if urs["sin_dato"]:
            # un URS en alcance sin tipo o criticidad legible frena: dejarlo fuera en silencio dejaria un hueco de trazabilidad
            faltantes.append("urs_sin_dato")
            validos = [i for i in urs["sin_dato"] if fu_urs.RE_ID_URS.fullmatch(i)]
            detalle["urs_sin_dato"] = {"ids": validos[:MAX_IDS_DETALLE], "otros": len(urs["sin_dato"]) - len(validos[:MAX_IDS_DETALLE])}
        if urs["repetidos"]:
            avisos.append("urs_repetidos")
    gamp = fu._gamp(proyecto.categoria_vigente(db, project_id))
    if gamp is None:
        faltantes.append("categoria_sin_decidir")
    elif gamp not in fh.GAMP_CON_MATRIZ:
        faltantes.append("categoria_fuera_de_matriz")
    elif gamp not in GAMP_CON_FRS:
        faltantes.append("frs_no_aplica_gamp")
    elif urs is not None and urs["gamp"] and urs["gamp"] != gamp:
        faltantes.append("gamp_distinto_del_urs")        # el URS guardado declara otra categoria que la vigente del proyecto
    if isinstance(docs_motor.get("FRS"), dict):
        faltantes.append("frs_existente")        # en esta version un proyecto con FRS no lo vuelve a redactar
    hlra = docs_motor.get("HLRA") if isinstance(docs_motor.get("HLRA"), dict) else None
    if hlra is None:
        avisos.append("hlra_faltante")
    else:
        aplica = (fu.docs_aplicables_de_hlra(hlra) or {}).get("FRS")
        if aplica is not None and fu._norm(aplica.get("estado")) == "no aplica":
            faltantes.append("hlra_no_aplica")
    crudos = fu.items_por_documento(db, project_id)
    documentos, sin_texto = [], 0
    for d in crudos:
        paginas = _paginas(db, d["levantamiento_id"])
        sin_texto += not paginas
        items = [i for i in d["items"] if i["decision"] == "usa"]
        if items:
            doc = {k: v for k, v in d.items() if k not in ("items", "declaraciones", "claves_repetidas")} | {"items": items}
            if paginas:          # sin texto no hay clave: el paquete (y su huella) queda como siempre
                doc["paginas"] = paginas
            documentos.append(doc)
    if not documentos:
        avisos.append("levantamiento_faltante")
    if sin_texto:        # manual leido antes de que el texto se conservara: solo el conteo, nada de su contenido
        avisos.append("manual_sin_texto")
        detalle["manual_sin_texto"] = {"n": sin_texto}
    if any(d.get("claves_repetidas") for d in crudos):
        avisos.append("item_clave_repetida")
    sin_decidir = sum(1 for d in crudos for i in d["items"] if i["decision"] == "sin_decidir")
    if sin_decidir:
        avisos.append("items_sin_decidir")
    multi = _procesos_citados(db, project_id, urs, documentos, alcance, avisos)
    if multi is not None:
        mapa = ({"pasos": [{**{k: p.get(k) for k in _COLS_PASO}, "id": p["id"], "proceso_codigo": p["proceso_codigo"]} for p in multi["pasos"]]}
                if multi["pasos"] else None)
    else:
        mapa = _mapa(db, project_id)
    if mapa is None:
        avisos.append("mapa_faltante")
    from ficha import almacen as ficha_almacen   # import local: ficha importa de agentes (evita ciclo al cargar)
    actual_ficha = ficha_almacen.leer_actual(db, project_id)
    datos_ficha = actual_ficha["datos"] if actual_ficha else None
    ficha = _ficha(datos_ficha)
    if not ficha:
        avisos.append("ficha_vacia")
    if faltantes:
        return {"ok": False, "faltantes": faltantes, "avisos": avisos, "detalle": detalle, "paquete": None}
    datos = fh._datos_proyecto(db, project_id)
    sistema = {"nombre": fh.nombre_sistema(datos, datos_ficha), "cliente": datos.get("cliente", ""),
               "version": fh._ficha_valor(datos_ficha, "identificacion", "version_sistema"),
               "proveedor": fh._ficha_valor(datos_ficha, "proveedor", "razon_social"), "codigo": codigo_de(urs["codigo"], project_id)}
    paquete = {"sistema": sistema, "gamp": gamp, "urs": urs, "documentos": documentos, "mapa": mapa or {"pasos": []}, "ficha": ficha,
               "hlra": {"existe": hlra is not None, "funciones": fu.hlra_de_documento(hlra)["funciones"] if hlra else []}, "sin_decidir": sin_decidir}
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
