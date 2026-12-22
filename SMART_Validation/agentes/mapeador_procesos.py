"""Procesos de un proyecto de Mapi: lista (mapeador_procesos), areas (mapeador_areas) y version/contadores de la lista
(mapeador_procesos_lista). Cada proceso tiene su propio mapa en mapeador_revisiones (columna `proceso`).

Recibe la conexion de server._get_db() (sqlite3 o adaptador de Postgres, filas dict): marcadores "?", columnas por nombre.
Los codigos (PR1, PR2...) nunca se reutilizan: se archiva, no se borra. Un nombre de proceso o de area es texto libre de la
persona: nunca va a logs, auditoria ni URLs (se usa el codigo).
"""
import re

from agentes import config

from . import mapeador_almacen as alm
from . import mapeador_modelo as mm

PRIMERO = "PR1"
RE_CODIGO = re.compile(r"PR[1-9][0-9]{0,2}", re.ASCII)
ESTADOS = ("propuesto", "activo", "fuera_alcance", "archivado")
ORIGENES = ("migrado", "persona", "mapi")
NOMBRE_PROVISORIO = "Proceso 1"

_DDL = """CREATE TABLE IF NOT EXISTS mapeador_procesos (
    id                TEXT PRIMARY KEY,
    project_id        TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    codigo            TEXT NOT NULL,
    nombre            TEXT NOT NULL,
    nombre_norm       TEXT NOT NULL,
    nombre_provisorio INTEGER NOT NULL DEFAULT 0,
    orden             INTEGER NOT NULL,
    area              TEXT,
    estado            TEXT NOT NULL,
    origen            TEXT NOT NULL,
    creado_por        TEXT NOT NULL,
    creado_en         REAL NOT NULL,
    confirmado_por    TEXT,
    confirmado_en     REAL,
    archivado_en      REAL,
    UNIQUE(project_id, codigo)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_mapeador_proceso_nombre ON mapeador_procesos(project_id, nombre_norm) WHERE estado <> 'archivado';
CREATE TABLE IF NOT EXISTS mapeador_areas (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    codigo      TEXT NOT NULL,
    nombre      TEXT NOT NULL,
    nombre_norm TEXT NOT NULL,
    orden       INTEGER NOT NULL,
    estado      TEXT NOT NULL,
    creado_por  TEXT NOT NULL,
    creado_en   REAL NOT NULL,
    UNIQUE(project_id, codigo)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_mapeador_area_nombre ON mapeador_areas(project_id, nombre_norm) WHERE estado <> 'archivada';
CREATE TABLE IF NOT EXISTS mapeador_procesos_lista (
    project_id    TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    version       INTEGER NOT NULL,
    sig_codigo    INTEGER NOT NULL,
    sig_area      INTEGER NOT NULL DEFAULT 1,
    actualizado_en REAL NOT NULL
)"""

# Proyectos que ya tenian mapa quedan con PR1 (nombre provisorio). Valores constantes en el SQL (no parametros en la lista del
# SELECT: Postgres no siempre infiere su tipo). La fecha de PR1 es la de su primera revision: la migracion es determinista.
_MIGRAR_PROCESOS = (
    "INSERT INTO mapeador_procesos (id, project_id, codigo, nombre, nombre_norm, nombre_provisorio, orden, area, estado, origen, "
    "creado_por, creado_en) "
    "SELECT r.project_id || ':PR1', r.project_id, 'PR1', 'Proceso 1', 'proceso 1', 1, 1, NULL, 'activo', 'migrado', 'sistema', "
    "MIN(r.creado_en) FROM mapeador_revisiones r WHERE r.proceso = 'PR1' AND NOT EXISTS "
    "(SELECT 1 FROM mapeador_procesos p WHERE p.project_id = r.project_id AND p.codigo = 'PR1') "
    "GROUP BY r.project_id ON CONFLICT DO NOTHING")
_MIGRAR_LISTA = (
    "INSERT INTO mapeador_procesos_lista (project_id, version, sig_codigo, sig_area, actualizado_en) "
    "SELECT p.project_id, 1, COUNT(*) + 1, 1, MIN(p.creado_en) FROM mapeador_procesos p WHERE NOT EXISTS "
    "(SELECT 1 FROM mapeador_procesos_lista l WHERE l.project_id = p.project_id) "
    "GROUP BY p.project_id ON CONFLICT DO NOTHING")

_TABLA_OK = True


class ErrorProcesos(Exception):
    """Falla de una operacion sobre los procesos: `razon` es un codigo cerrado, `estado` el HTTP (404/409/422).
    Nunca lleva texto de la persona."""

    def __init__(self, razon: str, estado: int = 422):
        super().__init__(razon)
        self.razon, self.estado = razon, estado


def tabla_disponible() -> bool:
    return _TABLA_OK


def crear_tabla(db) -> None:
    """Idempotente y aditiva: crea las tablas de procesos y migra los mapas existentes a PR1 (sin tocar una revision)."""
    global _TABLA_OK
    alm.crear_base(db)       # la columna `proceso` de revisiones y turnos tiene que existir antes de migrar
    db.executescript(_DDL)
    try:
        db.execute("SELECT id FROM mapeador_procesos LIMIT 0")
        db.execute("SELECT id FROM mapeador_areas LIMIT 0")
        db.execute("SELECT project_id FROM mapeador_procesos_lista LIMIT 0")
        db.execute(_MIGRAR_PROCESOS)
        db.execute(_MIGRAR_LISTA)
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[MAPEADOR] las tablas de procesos no quedaron creadas ({type(e).__name__})")
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass


def _codigo_n(codigo: str) -> int:
    return int(codigo[2:]) if RE_CODIGO.fullmatch(codigo or "") else 0


def _fila(f) -> dict:
    return {"codigo": f["codigo"], "nombre": f["nombre"], "nombre_provisorio": bool(f["nombre_provisorio"]), "orden": int(f["orden"]),
            "area": f["area"], "estado": f["estado"], "origen": f["origen"], "creado_por": f["creado_por"],
            "creado_en": float(f["creado_en"]), "archivado_en": None if f["archivado_en"] is None else float(f["archivado_en"]),
            "virtual": False}


def leer_lista(db, project_id) -> dict:
    """{version, sig_codigo, procesos}. Un proyecto con revisiones de PR1 pero sin fila (lo escribio una instancia anterior a
    la migracion) lista a PR1 como virtual; asegurar_primero lo persiste. Sin mapa ni lista: version 0 y procesos vacios."""
    lista = db.execute("SELECT version, sig_codigo FROM mapeador_procesos_lista WHERE project_id = ?", (project_id,)).fetchone()
    filas = db.execute("SELECT codigo, nombre, nombre_provisorio, orden, area, estado, origen, creado_por, creado_en, archivado_en "
                       "FROM mapeador_procesos WHERE project_id = ?", (project_id,)).fetchall()
    procesos = [_fila(f) for f in filas]
    if not any(p["codigo"] == PRIMERO for p in procesos):
        v = db.execute("SELECT MIN(creado_en) AS desde FROM mapeador_revisiones WHERE project_id = ? AND proceso = ?",
                       (project_id, PRIMERO)).fetchone()
        if v is not None and v["desde"] is not None:
            procesos.append({"codigo": PRIMERO, "nombre": NOMBRE_PROVISORIO, "nombre_provisorio": True, "orden": 0, "area": None,
                             "estado": "activo", "origen": "migrado", "creado_por": "sistema", "creado_en": float(v["desde"]),
                             "archivado_en": None, "virtual": True})
    procesos.sort(key=lambda p: (p["orden"], _codigo_n(p["codigo"])))
    return {"version": int(lista["version"]) if lista else 0, "sig_codigo": int(lista["sig_codigo"]) if lista else 1,
            "procesos": procesos}


def asegurar_primero(db, project_id, usuario, ahora=None) -> str:
    """Idempotente: si el proyecto no tiene la fila de PR1, la crea (y la lista, si tampoco existe). Devuelve «PR1». No toca
    nada si ya existe. Corre dentro de la transaccion del llamador (o en autocommit): cada INSERT es atomico por si solo."""
    from .mapeador_almacen import _ahora
    ahora = _ahora() if ahora is None else float(ahora)
    n = db.execute("INSERT INTO mapeador_procesos (id, project_id, codigo, nombre, nombre_norm, nombre_provisorio, orden, area, "
                   "estado, origen, creado_por, creado_en) SELECT ?, ?, 'PR1', 'Proceso 1', 'proceso 1', 1, 1, NULL, 'activo', "
                   "'migrado', ?, ? WHERE NOT EXISTS (SELECT 1 FROM mapeador_procesos WHERE project_id = ? AND codigo = 'PR1') "
                   "ON CONFLICT DO NOTHING", (f"{project_id}:PR1", project_id, str(usuario), ahora, project_id)).rowcount
    if n:
        db.execute("INSERT INTO mapeador_procesos_lista (project_id, version, sig_codigo, sig_area, actualizado_en) "
                   "VALUES (?, 1, 2, 1, ?) ON CONFLICT DO NOTHING", (project_id, ahora))
    return PRIMERO


# ── operaciones sobre la lista ────────────────────────────────────────────────────────────────────────────────
OPERACIONES = ("agregar", "renombrar", "archivar", "restaurar", "reordenar", "fuera_alcance", "activar",
               "area_agregar", "area_renombrar", "area_archivar", "proceso_area",
               "asignar_funcion", "quitar_funcion", "confirmar_funciones")
MAX_FUNCIONES = 200           # funciones activas por proceso
OPERACIONES_MAX = 60          # alcanza para una seleccion multiple sobre toda la lista
NOMBRE_MAX = 80
RE_AREA = re.compile(r"AR[1-9][0-9]{0,2}", re.ASCII)
_CAMPOS = {"agregar": {"nombre"}, "renombrar": {"codigo", "nombre"}, "archivar": {"codigo"}, "restaurar": {"codigo"},
           "reordenar": {"codigos"}, "fuera_alcance": {"codigo"}, "activar": {"codigo"}, "area_agregar": {"nombre"},
           "area_renombrar": {"area", "nombre"}, "area_archivar": {"area"}, "proceso_area": {"codigo", "area"},
           "asignar_funcion": {"codigo", "funcion_id"}, "quitar_funcion": {"codigo", "funcion_id"}, "confirmar_funciones": {"codigo"}}
# Un proceso con estas razones: cerradas. 404 = no existe; 422 = la operacion esta mal formada; el resto, 409 (choca con el estado).
_ESTADO = {"proceso_inexistente": 404, "area_inexistente": 422, "nombre_invalido": 422, "orden_invalido": 422, "operacion_invalida": 422,
           "funcion_inexistente": 422, "limite_funciones": 422, "funcion_en_uso_en_paso": 422}


# Texto fijo por razon (nunca texto de la persona): lo que ve quien recibe el error.
MENSAJES = {
    "proceso_inexistente": "Ese proceso no existe.",
    "proceso_archivado": "Ese proceso está archivado. Restauralo para trabajar en él.",
    "proceso_fuera_alcance": "Ese proceso está fuera del alcance de la validación. Volvé a activarlo para trabajar en él.",
    "proceso_no_activo": "Ese proceso todavía no está activo.",
    "proceso_requerido": "Este proyecto tiene varios procesos: elegí uno.",
    "conflicto_lista": "La lista de procesos cambió desde que la abriste. Se muestra la versión actual.",
    "nombre_invalido": "El nombre debe tener entre 1 y 80 caracteres y no puede llevar caracteres de control.",
    "nombre_repetido": "Ya hay otro proceso con ese nombre.",
    "limite_procesos": "Se alcanzó el máximo de procesos activos del proyecto.",
    "limite_areas": "Se alcanzó el máximo de áreas del proyecto.",
    "area_inexistente": "Esa área no existe.",
    "area_repetida": "Ya hay otra área con ese nombre.",
    "ya_activo": "Ese proceso ya está activo.",
    "turno_en_curso": "Mapi está procesando una respuesta de ese proceso. Esperá a que termine.",
    "orden_invalido": "El orden no incluye exactamente los procesos vigentes.",
    "operacion_invalida": "El pedido no tiene el formato esperado.",
    "funcion_inexistente": "Esa función ya no figura entre las que se usan en el manual.",
    "limite_funciones": "Se alcanzó el máximo de funciones de un proceso.",
    "funcion_en_uso_en_paso": "Un paso de este proceso todavía usa esa función. Desvinculala primero en el mapa.",
}


def _error(razon: str) -> ErrorProcesos:
    return ErrorProcesos(razon, _ESTADO.get(razon, 409))


def _nombre(valor) -> tuple:
    """(nombre limpio, norm). El nombre es texto corto de la persona: sin control ni formato, 1 a 80 caracteres."""
    limpio = mm.limpiar(valor, NOMBRE_MAX)
    if limpio is None:
        raise _error("nombre_invalido")
    limpio = mm.neutralizar(limpio)
    return limpio, mm.norm(limpio)


def exigir_activo(db, project_id, codigo) -> None:
    """ErrorProcesos si el proceso no existe (404 proceso_inexistente) o no se puede escribir (409). Para llamar DENTRO de la
    transaccion que reserva el turno o guarda, asi un archivado concurrente no deja un turno huerfano."""
    if not isinstance(codigo, str) or RE_CODIGO.fullmatch(codigo) is None:
        raise _error("proceso_inexistente")
    f = db.execute("SELECT estado FROM mapeador_procesos WHERE project_id = ? AND codigo = ?", (project_id, codigo)).fetchone()
    if f is None:
        raise _error("proceso_inexistente")
    if f["estado"] != "activo":
        raise _error({"archivado": "proceso_archivado", "fuera_alcance": "proceso_fuera_alcance"}.get(f["estado"], "proceso_no_activo"))


def estado_mapa(mapa, huecos) -> str:
    """sin_mapa | en_conversacion | listo_para_cerrar | cerrado, calculado por codigo (nunca por el modelo)."""
    if mapa is None:
        return "sin_mapa"
    if mapa.get("estado") == "cerrado":
        return "cerrado"
    if not mapa.get("pasos") or any(h.get("bloqueante") for h in huecos or ()):
        return "en_conversacion"
    return "listo_para_cerrar"


def _cargar(db, project_id):
    lista = db.execute("SELECT version, sig_codigo, sig_area FROM mapeador_procesos_lista WHERE project_id = ?", (project_id,)).fetchone()
    procesos = {f["codigo"]: dict(f) for f in db.execute(
        "SELECT codigo, nombre, nombre_norm, nombre_provisorio, orden, area, estado, origen, archivado_en FROM mapeador_procesos "
        "WHERE project_id = ?", (project_id,)).fetchall()}
    areas = {f["codigo"]: dict(f) for f in db.execute(
        "SELECT codigo, nombre, nombre_norm, orden, estado FROM mapeador_areas WHERE project_id = ?", (project_id,)).fetchall()}
    return lista, procesos, areas


def aplicar(db, project_id, version_esperada, operaciones, *, usuario, max_activos, funciones=None, ahora=None) -> dict:
    """Aplica todas las operaciones o ninguna. Valida contra el estado en memoria (la primera falla corta con su razon), luego
    reclama la version de la lista con un UPDATE condicional (0 filas = otro cambio ganó: conflicto_lista) y recien entonces
    escribe. Corre dentro de la transaccion del llamador, que la deshace ante un ErrorProcesos. Devuelve la version nueva y
    [{op, codigo}] (codigo del proceso o area; nunca nombres)."""
    from .mapeador_almacen import _ahora
    ahora = _ahora() if ahora is None else float(ahora)
    if not isinstance(version_esperada, int) or isinstance(version_esperada, bool) or version_esperada < 0:
        raise _error("operacion_invalida")
    if not isinstance(operaciones, list) or not 1 <= len(operaciones) <= OPERACIONES_MAX:
        raise _error("operacion_invalida")
    if any(not isinstance(o, dict) or o.get("op") not in OPERACIONES or set(o) - {"op"} != _CAMPOS[o["op"]] for o in operaciones):
        raise _error("operacion_invalida")
    visto = leer_lista(db, project_id)
    if visto["version"] != version_esperada:
        raise _error("conflicto_lista")
    if any(p["virtual"] for p in visto["procesos"]):
        asegurar_primero(db, project_id, usuario, ahora)         # el PR1 de un proyecto anterior a la lista pasa a ser una fila
    lista, procesos, areas = _cargar(db, project_id)
    version = int(lista["version"]) if lista else 0               # tras persistir PR1 la version de la base pasa de 0 a 1
    if visto["version"] == 0 and any(p["virtual"] for p in visto["procesos"]):
        version_esperada = version
    sig_codigo = int(lista["sig_codigo"]) if lista else 1
    sig_area = int(lista["sig_area"]) if lista else 1
    nuevos_p, tocados_p, nuevas_a, tocadas_a, aplicadas = [], set(), [], set(), []
    en_uso = {(f["id"] if isinstance(f, dict) else f) for f in (funciones or ())}
    activas, efectos = {}, []         # funciones activas por proceso (en memoria, con las operaciones ya hechas) y lo que hay que escribir

    def activas_de(codigo):
        if codigo not in activas:
            from . import mapeador_asignaciones as asig
            activas[codigo] = set(asig.activas_de(db, project_id, codigo))
        return activas[codigo]

    def en_pasos(codigo):
        try:
            a = alm.leer_actual(db, project_id, proceso=codigo)
        except ValueError:
            return set()
        return {f["id"] for p in a["mapa"]["pasos"] for f in p["funciones"]} if a else set()

    def escribible(codigo):
        p = proceso(codigo)
        if p["estado"] != "activo":
            raise _error({"fuera_alcance": "proceso_fuera_alcance"}.get(p["estado"], "proceso_no_activo"))
        return p

    def vivos():
        return [p for p in procesos.values() if p["estado"] != "archivado"]

    def activos():
        return sum(1 for p in procesos.values() if p["estado"] == "activo")

    def proceso(codigo, *, escribible=True):
        if not isinstance(codigo, str) or RE_CODIGO.fullmatch(codigo) is None or codigo not in procesos:
            raise _error("proceso_inexistente")
        if escribible and procesos[codigo]["estado"] == "archivado":
            raise _error("proceso_archivado")
        return procesos[codigo]

    def sin_repetir(norm, excepto=None):
        if any(p["nombre_norm"] == norm and p["codigo"] != excepto for p in vivos()):
            raise _error("nombre_repetido")

    def sin_turno(codigo):
        from . import mapeador_almacen
        if mapeador_almacen.en_curso(db, project_id, ahora, proceso=codigo):
            raise _error("turno_en_curso")

    def area(codigo):
        if not isinstance(codigo, str) or RE_AREA.fullmatch(codigo) is None or codigo not in areas or areas[codigo]["estado"] != "activa":
            raise _error("area_inexistente")
        return areas[codigo]

    for o in operaciones:
        op = o["op"]
        codigo = None
        if op == "agregar":
            nombre, norm = _nombre(o["nombre"])
            sin_repetir(norm)
            if activos() >= max_activos or RE_CODIGO.fullmatch(f"PR{sig_codigo}") is None:
                raise _error("limite_procesos")
            codigo = f"PR{sig_codigo}"
            sig_codigo += 1
            p = {"codigo": codigo, "nombre": nombre, "nombre_norm": norm, "nombre_provisorio": 0,
                 "orden": 1 + max([x["orden"] for x in procesos.values()] or [0]), "area": None, "estado": "activo",
                 "origen": "persona", "archivado_en": None}
            procesos[codigo] = p
            nuevos_p.append(codigo)
        elif op == "renombrar":
            p = proceso(o["codigo"])
            nombre, norm = _nombre(o["nombre"])
            sin_repetir(norm, p["codigo"])
            p.update(nombre=nombre, nombre_norm=norm, nombre_provisorio=0)
            codigo = p["codigo"]
            tocados_p.add(codigo)
        elif op == "archivar":
            p = proceso(o["codigo"])
            sin_turno(p["codigo"])
            p.update(estado="archivado", archivado_en=ahora)
            codigo = p["codigo"]
            tocados_p.add(codigo)
        elif op == "restaurar":
            p = proceso(o["codigo"], escribible=False)
            if p["estado"] != "archivado":
                raise _error("ya_activo" if p["estado"] == "activo" else "operacion_invalida")
            sin_repetir(p["nombre_norm"], p["codigo"])
            if activos() >= max_activos:
                raise _error("limite_procesos")
            p.update(estado="activo", archivado_en=None)
            codigo = p["codigo"]
            tocados_p.add(codigo)
        elif op == "reordenar":
            codigos = o["codigos"]
            esperado = {p["codigo"] for p in vivos()}
            if not isinstance(codigos, list) or any(not isinstance(c, str) for c in codigos) or len(set(codigos)) != len(codigos) \
                    or set(codigos) != esperado:
                raise _error("orden_invalido")
            for n, c in enumerate(codigos, 1):
                if procesos[c]["orden"] != n:
                    procesos[c]["orden"] = n
                    tocados_p.add(c)
        elif op == "fuera_alcance":
            p = proceso(o["codigo"])
            if p["estado"] != "activo":
                raise _error("operacion_invalida")
            sin_turno(p["codigo"])
            p["estado"] = "fuera_alcance"
            codigo = p["codigo"]
            tocados_p.add(codigo)
        elif op == "activar":
            p = proceso(o["codigo"])
            if p["estado"] == "activo":
                raise _error("ya_activo")
            if p["estado"] != "fuera_alcance":
                raise _error("operacion_invalida")
            if activos() >= max_activos:
                raise _error("limite_procesos")
            p["estado"] = "activo"
            codigo = p["codigo"]
            tocados_p.add(codigo)
        elif op == "area_agregar":
            nombre, norm = _nombre(o["nombre"])
            if any(a["nombre_norm"] == norm and a["estado"] == "activa" for a in areas.values()):
                raise _error("area_repetida")
            if sum(1 for a in areas.values() if a["estado"] == "activa") >= config.AREAS_MAX or RE_AREA.fullmatch(f"AR{sig_area}") is None:
                raise _error("limite_areas")
            codigo = f"AR{sig_area}"
            sig_area += 1
            areas[codigo] = {"codigo": codigo, "nombre": nombre, "nombre_norm": norm, "estado": "activa",
                             "orden": 1 + max([a["orden"] for a in areas.values()] or [0])}
            nuevas_a.append(codigo)
        elif op == "area_renombrar":
            a = area(o["area"])
            nombre, norm = _nombre(o["nombre"])
            if any(x["nombre_norm"] == norm and x["estado"] == "activa" and x["codigo"] != a["codigo"] for x in areas.values()):
                raise _error("area_repetida")
            a.update(nombre=nombre, nombre_norm=norm)
            codigo = a["codigo"]
            tocadas_a.add(codigo)
        elif op == "area_archivar":
            a = area(o["area"])
            a["estado"] = "archivada"
            for p in procesos.values():
                if p["area"] == a["codigo"]:
                    p["area"] = None
                    tocados_p.add(p["codigo"])
            codigo = a["codigo"]
            tocadas_a.add(codigo)
        elif op in ("asignar_funcion", "quitar_funcion", "confirmar_funciones"):
            codigo = escribible(o["codigo"])["codigo"]
            act = activas_de(codigo)
            if op == "confirmar_funciones":
                efectos.append(("confirmar", codigo, None))
            else:
                fid = o["funcion_id"]
                if not isinstance(fid, str) or mm._RE_FUNCION.fullmatch(fid) is None:
                    raise _error("funcion_inexistente")
                if op == "asignar_funcion":
                    if fid not in en_uso:
                        raise _error("funcion_inexistente")
                    if fid not in act:
                        if len(act) >= MAX_FUNCIONES:
                            raise _error("limite_funciones")
                        act.add(fid)
                        efectos.append(("asignar", codigo, fid))
                elif fid in act:
                    if fid in en_pasos(codigo):
                        raise _error("funcion_en_uso_en_paso")      # un paso retirado ya no esta en el mapa: no cuenta
                    act.discard(fid)
                    efectos.append(("quitar", codigo, fid))
        else:  # proceso_area
            p = proceso(o["codigo"])
            destino = o["area"]
            if destino is not None:
                area(destino)
            p["area"] = destino
            codigo = p["codigo"]
            tocados_p.add(codigo)
        aplicadas.append({"op": op, "codigo": codigo})

    # Todo validado. Se reclama la version (si otro cambio gano, 0 filas) y recien despues se escribe.
    if lista is None:
        db.execute("INSERT INTO mapeador_procesos_lista (project_id, version, sig_codigo, sig_area, actualizado_en) "
                   "VALUES (?, 0, 1, 1, ?) ON CONFLICT DO NOTHING", (project_id, ahora))
    n = db.execute("UPDATE mapeador_procesos_lista SET version = version + 1, sig_codigo = ?, sig_area = ?, actualizado_en = ? "
                   "WHERE project_id = ? AND version = ?", (sig_codigo, sig_area, ahora, project_id, version_esperada)).rowcount
    if n != 1:
        raise _error("conflicto_lista")
    for c in nuevas_a:
        a = areas[c]
        db.execute("INSERT INTO mapeador_areas (id, project_id, codigo, nombre, nombre_norm, orden, estado, creado_por, creado_en) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (f"{project_id}:{c}", project_id, c, a["nombre"], a["nombre_norm"],
                                                              a["orden"], a["estado"], str(usuario), ahora))
    for c in sorted(tocadas_a - set(nuevas_a)):
        a = areas[c]
        db.execute("UPDATE mapeador_areas SET nombre = ?, nombre_norm = ?, estado = ? WHERE project_id = ? AND codigo = ?",
                   (a["nombre"], a["nombre_norm"], a["estado"], project_id, c))
    for c in nuevos_p:
        p = procesos[c]
        db.execute("INSERT INTO mapeador_procesos (id, project_id, codigo, nombre, nombre_norm, nombre_provisorio, orden, area, estado, "
                   "origen, creado_por, creado_en, archivado_en) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, 'persona', ?, ?, ?)",
                   (f"{project_id}:{c}", project_id, c, p["nombre"], p["nombre_norm"], p["orden"], p["area"], p["estado"],
                    str(usuario), ahora, p["archivado_en"]))
    for c in sorted(tocados_p - set(nuevos_p)):
        p = procesos[c]
        db.execute("UPDATE mapeador_procesos SET nombre = ?, nombre_norm = ?, nombre_provisorio = ?, orden = ?, area = ?, estado = ?, "
                   "archivado_en = ? WHERE project_id = ? AND codigo = ?",
                   (p["nombre"], p["nombre_norm"], int(p["nombre_provisorio"]), p["orden"], p["area"], p["estado"], p["archivado_en"],
                    project_id, c))
    if efectos:
        from . import mapeador_asignaciones as asig
        for que, c, fid in efectos:
            if que == "asignar":
                if not asig.asignar(db, project_id, c, fid, origen="persona", usuario=usuario, ahora=ahora):
                    raise _error("conflicto_lista")       # alguien la dejo activa o archivo el proceso entre la lectura y la escritura
            elif que == "quitar":
                asig.quitar(db, project_id, c, fid, ahora)
            else:
                asig.confirmar_proceso(db, project_id, c, usuario, ahora)
    return {"version": version_esperada + 1, "aplicadas": aplicadas}


def resolver_alias(db, project_id) -> str:
    """Proceso al que apuntan las rutas viejas (sin codigo): el unico activo; sin lista, PR1. Con 2 o mas activos, o ninguno
    activo en una lista no vacia: ErrorProcesos('proceso_requerido', 409)."""
    procesos = leer_lista(db, project_id)["procesos"]
    if not procesos:
        return PRIMERO
    activos = [p["codigo"] for p in procesos if p["estado"] == "activo"]
    if len(activos) != 1:
        raise ErrorProcesos("proceso_requerido", 409)
    return activos[0]


# ── vista de la lista ─────────────────────────────────────────────────────────────────────────────────────────
AVISOS = ("proceso_sin_mapa_confirmado", "nombre_provisorio", "redactores_usan_solo_pr1")


def vista_lista(db, project_id, *, max_activos: int, funciones=None) -> dict:
    """Todo lo que muestra el nivel 1 de la pantalla, calculado por codigo y con un numero FIJO de consultas (no una por proceso):
    la lista y sus areas, la revision vigente de cada proceso y los turnos en curso. Nunca lleva texto de las fuentes: solo
    nombres de procesos y areas (texto de la persona) y codigos. Los avisos son codigos cerrados. `funciones`: las que Reedi marco
    «se usa» ([{id, nombre, pagina}]); None = no se pudieron leer (no se calculan avisos de funciones)."""
    from . import mapeador_asignaciones as asig
    lista = leer_lista(db, project_id)
    ilegibles: list = []
    actuales = alm.leer_actuales(db, project_id, ilegibles)
    en_curso = alm.procesos_en_curso(db, project_id)
    areas_f = db.execute("SELECT codigo, nombre, orden, estado FROM mapeador_areas WHERE project_id = ? AND estado = 'activa'",
                         (project_id,)).fetchall()
    filas = []
    for p in lista["procesos"]:
        a = actuales.get(p["codigo"])
        huecos = mm.huecos(a["mapa"]) if a else []
        filas.append({"codigo": p["codigo"], "nombre": p["nombre"], "nombre_provisorio": p["nombre_provisorio"], "orden": p["orden"],
                      "estado": p["estado"], "origen": p["origen"], "area": p["area"],
                      "estado_mapa": estado_mapa(a["mapa"] if a else None, huecos), "rev": a["rev"] if a else 0,
                      "pasos": len(a["mapa"]["pasos"]) if a else 0,
                      "huecos_bloqueantes": sum(1 for h in huecos if h["bloqueante"]),
                      "turno_en_curso": p["codigo"] in en_curso, "mapa_ilegible": p["codigo"] in ilegibles})
    activos = [f for f in filas if f["estado"] in ("activo", "propuesto")]
    areas = [{"codigo": a["codigo"], "nombre": a["nombre"], "orden": int(a["orden"]), "estado": a["estado"],
              "activos": sum(1 for f in activos if f["area"] == a["codigo"]),
              "cerrados": sum(1 for f in activos if f["area"] == a["codigo"] and f["estado_mapa"] == "cerrado")}
             for a in sorted(areas_f, key=lambda x: (x["orden"], int(x["codigo"][2:])))]
    asignaciones = asig.listar(db, project_id) if asig.tabla_disponible() else []
    confirmada = asig.confirmadas(asignaciones, {c: a["mapa"] for c, a in actuales.items()})
    vivas = {}
    for a in asignaciones:
        if a["quitada_en"] is None:
            vivas.setdefault(a["proceso"], []).append(a["funcion_id"])
    for f in filas:
        ids = sorted(vivas.get(f["codigo"], ()))
        f["funciones"] = ids
        f["funciones_confirmadas"] = bool(ids) and all(confirmada.get((f["codigo"], i)) for i in ids)
    en_uso = None if funciones is None else sorted(funciones, key=lambda x: x["id"])
    activos_cod = [f["codigo"] for f in filas if f["estado"] == "activo"]
    lista_funciones = [{"id": x["id"], "nombre": x.get("nombre"), "pagina": x.get("pagina"),
                        "procesos": sorted(c for c in activos_cod if x["id"] in vivas.get(c, ())),
                        "confirmada_en": {c: bool(confirmada.get((c, x["id"]))) for c in activos_cod if x["id"] in vivas.get(c, ())}}
                       for x in en_uso or ()]
    avisos = []
    sin_mapa = [f["codigo"] for f in activos if f["estado"] == "activo" and f["estado_mapa"] != "cerrado"]
    if sin_mapa:
        avisos.append({"codigo": "proceso_sin_mapa_confirmado", "procesos": sin_mapa})
    provisorios = [f["codigo"] for f in filas if f["nombre_provisorio"] and f["estado"] != "archivado"]
    if provisorios:
        avisos.append({"codigo": "nombre_provisorio", "procesos": provisorios})
    if sum(1 for f in activos if f["estado"] == "activo") >= 2:
        avisos.append({"codigo": "redactores_usan_solo_pr1", "procesos": [f["codigo"] for f in activos if f["estado"] == "activo" and f["codigo"] != PRIMERO]})
    avisos += asig.avisos(asignaciones, None if en_uso is None else [x["id"] for x in en_uso], activos_cod)
    return {"version": lista["version"], "funciones": lista_funciones, "funciones_sin_lectura": en_uso is None,
            "procesos": [f for f in filas if f["estado"] in ("activo", "propuesto")],
            "fuera_de_alcance": [f for f in filas if f["estado"] == "fuera_alcance"],
            "archivados": [f for f in filas if f["estado"] == "archivado"],
            "areas": areas,
            "resumen": {"activos": sum(1 for f in activos if f["estado"] == "activo"),
                        "cerrados": sum(1 for f in activos if f["estado_mapa"] == "cerrado"),
                        "fuera_de_alcance": sum(1 for f in filas if f["estado"] == "fuera_alcance")},
            "avisos": avisos,
            "limites": {"procesos_max": max_activos, "areas_max": config.AREAS_MAX, "nombre_max": NOMBRE_MAX}}
