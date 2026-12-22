"""Pertenencia funcion <-> proceso de Mapi (muchos a muchos), por proyecto.

Una funcion (las que Reedi marco «se usa») puede pertenecer a uno o mas procesos. La tabla guarda solo ids y fechas: nunca
nombres de funciones ni texto de la persona (el nombre se lee de Reedi al momento). Una asignacion quitada no se borra: queda
con `quitada_en` y se puede revivir. Que una funcion este «huerfana» (ya no se usa en Reedi), «sin proceso» o «confirmada» se
calcula al leer; no se guarda.

Recibe la conexion de server._get_db() (sqlite3 o adaptador de Postgres, filas dict): marcadores «?», columnas por nombre.
"""
from . import mapeador_almacen as alm
from . import mapeador_modelo as mm
from . import mapeador_procesos as mp

ORIGENES = ("persona", "mapi", "paso", "migrado")
MAX_POR_PROCESO = 200

_DDL = """CREATE TABLE IF NOT EXISTS mapeador_proceso_funciones (
    project_id     TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    proceso        TEXT NOT NULL,
    funcion_id     TEXT NOT NULL,
    origen         TEXT NOT NULL,
    confirmado_por TEXT,
    confirmado_en  REAL,
    creado_en      REAL NOT NULL,
    quitada_en     REAL,
    PRIMARY KEY (project_id, proceso, funcion_id)
);
CREATE INDEX IF NOT EXISTS idx_mapeador_pf_funcion ON mapeador_proceso_funciones(project_id, funcion_id)"""

_TABLA_OK = True
_COLUMNAS = "proceso, funcion_id, origen, confirmado_por, confirmado_en, creado_en, quitada_en"


def tabla_disponible() -> bool:
    return _TABLA_OK


def _fila(f) -> dict:
    return {"proceso": f["proceso"], "funcion_id": f["funcion_id"], "origen": f["origen"], "confirmado_por": f["confirmado_por"],
            "confirmado_en": None if f["confirmado_en"] is None else float(f["confirmado_en"]), "creado_en": float(f["creado_en"]),
            "quitada_en": None if f["quitada_en"] is None else float(f["quitada_en"])}


def _ahora(ahora) -> float:
    return alm._ahora() if ahora is None else float(ahora)


def _ids_del_mapa(mapa) -> list:
    """Ids de funcion enlazados en algun paso del mapa, sin repetir y en orden de aparicion."""
    vistos, salida = set(), []
    for p in (mapa or {}).get("pasos", ()):
        for f in p.get("funciones", ()):
            i = f.get("id")
            if isinstance(i, str) and mm._RE_FUNCION.fullmatch(i) and i not in vistos:
                vistos.add(i)
                salida.append(i)
    return salida


def listar(db, pid) -> list:
    """Todas las asignaciones del proyecto, incluidas las quitadas."""
    filas = db.execute(f"SELECT {_COLUMNAS} FROM mapeador_proceso_funciones WHERE project_id = ? ORDER BY proceso, funcion_id", (pid,)).fetchall()
    return [_fila(f) for f in filas]


def activas_de(db, pid, proceso) -> list:
    filas = db.execute("SELECT funcion_id FROM mapeador_proceso_funciones WHERE project_id = ? AND proceso = ? AND quitada_en IS NULL "
                       "ORDER BY funcion_id", (pid, proceso)).fetchall()
    return [f["funcion_id"] for f in filas]


# Un solo INSERT: crea la asignacion, o revive una quitada (sin confirmacion). Si ya estaba activa no cambia nada (0 filas).
# El proceso tiene que estar activo en el mismo instante (una carrera con «archivar» no deja una asignacion en un archivado).
_ASIGNAR = ("INSERT INTO mapeador_proceso_funciones (project_id, proceso, funcion_id, origen, confirmado_por, confirmado_en, creado_en, quitada_en) "
            "SELECT ?, ?, ?, ?, ?, ?, ?, NULL WHERE EXISTS "
            "(SELECT 1 FROM mapeador_procesos WHERE project_id = ? AND codigo = ? AND estado = 'activo') "
            "ON CONFLICT (project_id, proceso, funcion_id) DO UPDATE SET quitada_en = NULL, origen = ?, confirmado_por = ?, "
            "confirmado_en = ?, creado_en = ? WHERE mapeador_proceso_funciones.quitada_en IS NOT NULL")


def asignar(db, pid, proceso, funcion_id, *, origen, usuario=None, ahora=None, confirmar=False) -> bool:
    """Asigna la funcion al proceso. True si quedo activa por este llamado (nueva o revivida); False si ya estaba activa o el
    proceso no esta activo. Una revivida vuelve sin confirmar. `confirmar` la deja confirmada por `usuario` (alta a mano)."""
    if origen not in ORIGENES or not mm._RE_FUNCION.fullmatch(funcion_id or "") or not mp.RE_CODIGO.fullmatch(proceso or ""):
        raise ValueError("asignacion invalida")
    t = _ahora(ahora)
    cp, ce = (str(usuario), t) if confirmar and usuario else (None, None)
    return db.execute(_ASIGNAR, (pid, proceso, funcion_id, origen, cp, ce, t, pid, proceso, origen, cp, ce, t)).rowcount == 1


def quitar(db, pid, proceso, funcion_id, ahora=None) -> bool:
    """Marca la asignacion como quitada. False si no estaba activa."""
    return db.execute("UPDATE mapeador_proceso_funciones SET quitada_en = ? WHERE project_id = ? AND proceso = ? AND funcion_id = ? "
                      "AND quitada_en IS NULL", (_ahora(ahora), pid, proceso, funcion_id)).rowcount == 1


def confirmar_proceso(db, pid, proceso, usuario, ahora=None) -> int:
    """Confirma las asignaciones activas que aun no lo estan (quien tiene editar_ficha). Devuelve cuantas."""
    return int(db.execute("UPDATE mapeador_proceso_funciones SET confirmado_por = ?, confirmado_en = ? WHERE project_id = ? AND proceso = ? "
                          "AND quitada_en IS NULL AND confirmado_por IS NULL", (str(usuario), _ahora(ahora), pid, proceso)).rowcount)


def sincronizar_desde_mapa(db, pid, proceso, mapa, usuario, ahora=None, *, origen="paso") -> list:
    """Asigna (origen `paso`) toda funcion enlazada en algun paso del mapa y aun no activa en el proceso. Recorre TODO el mapa,
    no solo lo ultimo guardado: asi tambien se recupera lo que escribio una instancia anterior o un guardado que fallo a medias.
    Devuelve los ids nuevos. Idempotente. `usuario` no confirma nada: la confirmacion es una accion aparte."""
    nuevas = []
    for fid in _ids_del_mapa(mapa):
        if asignar(db, pid, proceso, fid, origen=origen, usuario=usuario, ahora=ahora):
            nuevas.append(fid)
    return nuevas


# ── avisos y confirmacion (se calculan al leer; no se guardan) ────────────────────────────────────────────────
def avisos(asignaciones, funciones_en_uso, procesos_activos) -> list:
    """Avisos de cobertura, con codigos e ids (nunca nombres): `funcion_sin_proceso` (en uso sin asignacion activa en un proceso
    activo), `proceso_sin_funciones` (activo, sin ninguna) y `funcion_huerfana` (asignada y activa, pero ya no se usa en Reedi).
    Sin funciones en uso o sin procesos activos no hay nada que asignar; con `funciones_en_uso` None (no se pudieron leer) no se
    inventa ningun aviso."""
    if funciones_en_uso is None:
        return []
    uso, activos = set(funciones_en_uso), set(procesos_activos)
    vivas = [a for a in asignaciones if a["quitada_en"] is None and a["proceso"] in activos]
    con_proceso = {a["funcion_id"] for a in vivas}
    salida = []
    sin_proceso = sorted(uso - con_proceso) if activos else []
    if sin_proceso:
        salida.append({"codigo": "funcion_sin_proceso", "ids": sin_proceso})
    sin_funciones = sorted(activos - {a["proceso"] for a in vivas}) if uso else []
    if sin_funciones:
        salida.append({"codigo": "proceso_sin_funciones", "procesos": sin_funciones})
    huerfanas = [a for a in vivas if a["funcion_id"] not in uso]
    if huerfanas:
        salida.append({"codigo": "funcion_huerfana", "ids": sorted({a["funcion_id"] for a in huerfanas}),
                       "procesos": sorted({a["proceso"] for a in huerfanas})})
    return salida


def confirmadas(asignaciones, mapas) -> dict:
    """{(proceso, funcion_id): True} de las asignaciones activas confirmadas: o alguien las confirmo, o un paso CONFIRMADO del mapa
    vigente de ese proceso (`mapas`: {proceso: mapa}) la enlaza."""
    en_pasos = {c: {f["id"] for p in m["pasos"] if p.get("estado") == "confirmado" for f in p["funciones"]} for c, m in mapas.items()}
    return {(a["proceso"], a["funcion_id"]): bool(a["confirmado_por"]) or a["funcion_id"] in en_pasos.get(a["proceso"], ())
            for a in asignaciones if a["quitada_en"] is None}


# ── tabla y semilla ───────────────────────────────────────────────────────────────────────────────────────────
def crear_tabla(db) -> None:
    """Idempotente y aditiva. Siembra: cada proyecto con procesos y SIN ninguna asignacion recibe las funciones que ya enlazan
    los pasos de su mapa vigente (origen `migrado`, sin confirmar). No escribe revisiones. Una falla por proyecto (mapa ilegible,
    base) se cuenta y se sigue: el arranque no se cae. Nunca se imprime texto de la persona."""
    global _TABLA_OK
    try:
        db.executescript(_DDL)
        db.execute("SELECT project_id FROM mapeador_proceso_funciones LIMIT 0")
    except Exception as e:
        _TABLA_OK = False
        print(f"[MAPEADOR] la tabla de funciones por proceso no quedo creada ({type(e).__name__})")
        _rollback(db)
        return
    _TABLA_OK = True
    try:
        pendientes = db.execute("SELECT DISTINCT p.project_id AS project_id FROM mapeador_procesos p WHERE p.estado = 'activo' AND NOT EXISTS "
                                "(SELECT 1 FROM mapeador_proceso_funciones a WHERE a.project_id = p.project_id)").fetchall()
    except Exception as e:
        print(f"[MAPEADOR] no se pudo sembrar la pertenencia de funciones ({type(e).__name__})")
        _rollback(db)
        return
    fallas = 0
    for f in pendientes:
        pid = f["project_id"]
        try:
            for codigo, a in alm.leer_actuales(db, pid).items():
                sincronizar_desde_mapa(db, pid, codigo, a["mapa"], None, origen="migrado")
        except Exception:
            fallas += 1
            _rollback(db)
    if fallas:
        print(f"[MAPEADOR] la semilla de funciones por proceso omitio {fallas} proyecto(s)")


def _rollback(db) -> None:
    try:
        db.execute("ROLLBACK")
    except Exception:
        pass
