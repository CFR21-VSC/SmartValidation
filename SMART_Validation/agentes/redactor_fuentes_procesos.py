"""Fuentes de los redactores con varios procesos (HLRA, URS y FRS comparten este helper).

`calificado` = la bandera de procesos encendida y 2 o mas procesos ACTIVOS en el proyecto (no los incluidos: asi un documento sin
prefijo no cambia de significado segun que mapas esten cerrados). En modo calificado los pasos se nombran `PRn.Pm`; en cualquier otro
caso (bandera apagada, un solo proceso, tablas ausentes) el helper devuelve `calificado=False` y quien lo llama sigue por su camino de
siempre, sin ids con prefijo. No escribe nada; los avisos y motivos son codigos cerrados, nunca texto de las fuentes."""
import re

from . import config, mapeador_almacen as alm, mapeador_asignaciones as asig, mapeador_contrato as mct, mapeador_procesos as mp

MOTIVOS = ("proceso_sin_mapa", "proceso_mapa_sin_cerrar", "proceso_mapa_ilegible", "proceso_no_elegido")
_es_produccion = lambda: False   # noqa: E731  (el servidor lo reemplaza con vincular)


def vincular(es_produccion) -> None:
    """El servidor da un callable que dice si corre en produccion (la bandera por defecto depende de eso)."""
    global _es_produccion
    _es_produccion = es_produccion


def habilitado() -> bool:
    return bool(config.mapeador_procesos_habilitado(bool(_es_produccion())))


def _vacio() -> dict:
    return {"calificado": False, "procesos": [], "no_incluidos": [], "pasos": [], "rev": None, "avisos": []}


def _areas(db, project_id) -> dict:
    try:
        return {f["codigo"]: f["nombre"] for f in db.execute("SELECT codigo, nombre FROM mapeador_areas WHERE project_id = ?", (project_id,)).fetchall()}
    except Exception:
        return {}


def procesos_activos(db, project_id) -> list:
    """Procesos activos del proyecto, en el orden de la lista; [] si la bandera esta apagada o no hay tablas de procesos."""
    if not habilitado():
        return []
    try:
        return [p for p in mp.leer_lista(db, project_id)["procesos"] if p["estado"] == "activo"]
    except Exception:
        return []


def proceso_unico(db, project_id):
    """Codigo del proceso cuyo mapa leen los redactores (y las citas sin prefijo) cuando no hay varios procesos incluidos. Se resuelve
    por el estado guardado de la lista, con la bandera encendida o apagada: sin ningun proceso registrado (camino viejo de un solo
    mapa) o sin tablas, «PR1»; un solo activo, ese; ninguno activo en una lista no vacia, None (el llamador falla cerrado: nunca cae
    en un mapa archivado); 2 o mas, «PR1» si esta activo y si no el primero de la lista."""
    try:
        procesos = mp.leer_lista(db, project_id)["procesos"]
    except Exception:
        return mp.PRIMERO
    if not procesos:
        return mp.PRIMERO
    activos = [p["codigo"] for p in procesos if p["estado"] == "activo"]
    if not activos:
        return None
    return mp.PRIMERO if len(activos) > 1 and mp.PRIMERO in activos else activos[0]


_RE_CODIGO = re.compile(r"PR[1-9][0-9]{0,2}", re.ASCII)


def validar_alcance(db, project_id, procesos) -> tuple:
    """(alcance, error). `procesos` es lo que pidio la persona: ausente o vacio = todos los incluibles (alcance {}); si no, una lista sin
    repetidos de codigos PRn de procesos activos con mapa cerrado, hasta el tope tecnico. Con un solo proceso activo (o la bandera
    apagada) el alcance no cuenta: se valida que no pida procesos ajenos y se devuelve {}. Un pedido que cubre todos los incluibles
    tambien da {} (asi la clave del trabajo no depende de como se pidio). Error: el codigo cerrado `procesos_invalidos`."""
    if procesos is None or procesos == []:
        return {}, None
    if (not isinstance(procesos, list) or len(procesos) > config.mapeador_procesos_max()
            or not all(isinstance(c, str) and _RE_CODIGO.fullmatch(c) for c in procesos) or len(set(procesos)) != len(procesos)):
        return None, "procesos_invalidos"
    activos = procesos_activos(db, project_id)
    if len(activos) < 2:
        return ({}, None) if (set(procesos) <= {p["codigo"] for p in activos} or not activos and procesos == ["PR1"]) else (None, "procesos_invalidos")
    incluibles = [p["codigo"] for p in reunir_procesos(db, project_id)["procesos"]]
    if not set(procesos) <= set(incluibles):
        return None, "procesos_invalidos"
    elegidos = [c for c in incluibles if c in procesos]
    return ({}, None) if elegidos == incluibles else ({"procesos": elegidos}, None)


def reunir_procesos(db, project_id, alcance=None, por_clave=None) -> dict:
    """{"calificado", "procesos": [{codigo,nombre,area,orden,rev,funciones:[ref]}], "no_incluidos": [{codigo,nombre,motivo}],
    "pasos": [paso con id calificado y `proceso_codigo`], "rev": max de las revisiones incluidas, "avisos": [codigos]}.
    `alcance` = {"procesos": [codigos]} o None (todos los incluibles). `por_clave` = {"F:<clave>": ref de documento} para nombrar las funciones;
    una funcion asignada sin item de documento no entra y deja el aviso `funcion_del_mapa_sin_item`."""
    salida = _vacio()
    activos = procesos_activos(db, project_id)
    if len(activos) < 2:
        return salida
    elegidos = None if not alcance or "procesos" not in alcance else set(alcance["procesos"])
    ilegibles = []
    actuales = alm.leer_actuales(db, project_id, ilegibles)
    areas = _areas(db, project_id)
    por_clave = por_clave or {}
    conocidas = [{"id": k, "nombre": None, "pagina": None} for k in por_clave]
    salida["calificado"] = True
    sin_item = False
    for p in activos:
        cod, a = p["codigo"], actuales.get(p["codigo"])
        motivo = None
        if cod in ilegibles:
            motivo = "proceso_mapa_ilegible"
        elif a is None:
            motivo = "proceso_sin_mapa"
        elif a["mapa"].get("estado") != "cerrado":
            motivo = "proceso_mapa_sin_cerrar"
        elif elegidos is not None and cod not in elegidos:
            motivo = "proceso_no_elegido"
        if motivo:
            salida["no_incluidos"].append({"codigo": cod, "nombre": p["nombre"], "motivo": motivo})
            if motivo != "proceso_no_elegido" and motivo not in salida["avisos"]:
                salida["avisos"].append(motivo)
            continue
        funciones = []
        for f in asig.activas_de(db, project_id, cod):
            if f in por_clave:
                funciones.append(por_clave[f])
            else:
                sin_item = True
        contrato = mct.para_agentes(a["mapa"], a["rev"], conocidas)
        for s in contrato["pasos"]:
            refs = [por_clave[f] for f in s["funciones"] if f in por_clave]
            sin_item = sin_item or len(refs) != len(s["funciones"])
            salida["pasos"].append({"id": f"{cod}.{s['id']}", "proceso_codigo": cod, "orden": s["orden"], "proceso": s["proceso"],
                                    "quien": s["quien"], "donde": s["donde"], "fuera_sistema": s["fuera_sistema"], "dato": s["dato"],
                                    "dato_accion": s["dato_accion"], "decision": s["decision"],
                                    "siguientes": [f"{cod}.{x}" for x in s["siguientes"]], "es_inicio": s["es_inicio"],
                                    "es_fin": s["es_fin"], "funciones": refs})
        salida["procesos"].append({"codigo": cod, "nombre": p["nombre"], "area": areas.get(p["area"]) if p["area"] else None,
                                   "orden": p["orden"], "rev": a["rev"], "funciones": funciones})
        salida["rev"] = a["rev"] if salida["rev"] is None else max(salida["rev"], a["rev"])
    if sin_item:
        salida["avisos"].append("funcion_del_mapa_sin_item")
    return salida
