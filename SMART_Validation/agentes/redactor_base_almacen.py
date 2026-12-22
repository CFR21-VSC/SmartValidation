"""Almacen comun de los redactores: trabajos (cola y avance), items propuestos, decisiones de la persona y libro de reservas.

Recibe la conexion que devuelve server._get_db() (sqlite3 o el adaptador de Postgres, con filas dict): marcadores "?", columnas
leidas por nombre. Tres tablas aditivas, para cualquier tipo de documento (columna `tipo`):
  redactor_trabajos   un trabajo por (proyecto, tipo, fuentes, versiones, modelo, modo); estado, avance por tanda, costo y lo que la
                      persona confirmo a nivel documento. Un solo trabajo ACTIVO (en_cola o en_curso) por (proyecto, tipo): lo
                      garantiza un indice unico parcial.
  redactor_items      los items verificados de cada tanda y lo que la persona decide de cada uno (campos propios del tipo en JSON,
                      validados por el perfil).
  redactor_reservas   libro de reservas del tope de gasto compartido (se suma en gasto_proyecto.gasto_total). Una sola reserva en
                      curso por proyecto, sea del tipo que sea: serializa el gasto.
Las tablas `redactor_urs_*` de la primera version quedan sin uso y sin borrar; `migrar_desde_urs` copia lo que hubiera.
Nada de este modulo imprime ni audita texto libre; los errores llevan un codigo cerrado.
"""
import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone

from . import gasto_proyecto
from .lector_lecturas import ErrorLectura, _es_violacion_unica, tope_usd  # noqa: F401  (tope_usd: mismo tope del proyecto)
from .redactor_base_perfil import TIPOS

AGENTE_URS = "redactor_urs"
ESTADOS = ("en_cola", "en_curso", "listo", "parcial", "tope", "error", "cancelado")
ACTIVOS = ("en_cola", "en_curso")
CONTINUABLES = ("parcial", "tope", "error")
ESTADOS_ITEM = ("propuesto", "aceptado", "editado", "descartado", "fuera_alcance")
MODOS = ("nuevo", "agregar")
VENCE_EN_CURSO_S = 3600            # un trabajo en_curso sin latido en una hora se da por colgado
VENCE_RESERVA_S = 900              # una reserva abierta sin renovarse en 15 minutos se cierra cobrando la reserva
TEXTO_MIN, TEXTO_MAX = 20, 300
LIMITE_MAX, LIMITE_DEFECTO = 200, 100
MAX_LISTA = 20
_EPS = 1e-9
RE_ID = re.compile(r"[0-9a-f]{32}", re.ASCII)
_RE_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f  ]")

_DDL = """CREATE TABLE IF NOT EXISTS redactor_trabajos (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    clave          TEXT NOT NULL,
    huella_fuentes TEXT NOT NULL,
    modo           TEXT NOT NULL,
    base_rev       INTEGER,
    modelo         TEXT NOT NULL,
    versiones_json TEXT NOT NULL,
    estado         TEXT NOT NULL,
    plan_json      TEXT NOT NULL,
    tandas_total   INTEGER NOT NULL,
    tandas_hechas  INTEGER NOT NULL,
    estimado_usd   REAL NOT NULL,
    techo_usd      REAL NOT NULL,
    gastado_usd    REAL NOT NULL,
    cancelar       INTEGER NOT NULL,
    error_codigo   TEXT,
    progreso_json  TEXT NOT NULL,
    descartados_json TEXT NOT NULL,
    creado_por     TEXT NOT NULL,
    creado_en      REAL NOT NULL,
    actualizado_en REAL NOT NULL,
    terminado_en   REAL,
    duenio         TEXT,
    reanudado_por  TEXT,
    guardado_en    REAL,
    guardado_rev   INTEGER,
    tipo           TEXT NOT NULL DEFAULT 'URS',
    revisiones_json TEXT NOT NULL DEFAULT '{}',
    confirmaciones_json TEXT NOT NULL DEFAULT '{}',
    propuesta_doc_json TEXT NOT NULL DEFAULT '{}',
    alcance_json   TEXT NOT NULL DEFAULT '{}'
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_redactor_activo ON redactor_trabajos(project_id, tipo) WHERE estado IN ('en_cola', 'en_curso');
CREATE INDEX IF NOT EXISTS idx_redactor_clave ON redactor_trabajos(project_id, tipo, clave, creado_en);
CREATE TABLE IF NOT EXISTS redactor_items (
    id             TEXT PRIMARY KEY,
    trabajo_id     TEXT NOT NULL REFERENCES redactor_trabajos(id) ON DELETE CASCADE,
    project_id     TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    tipo           TEXT NOT NULL,
    tanda          TEXT NOT NULL,
    orden          INTEGER NOT NULL,
    clase          TEXT NOT NULL,
    grupo          TEXT NOT NULL,
    texto          TEXT NOT NULL,
    origenes_json  TEXT NOT NULL,
    campos_json    TEXT NOT NULL,
    estado         TEXT NOT NULL,
    texto_editado  TEXT,
    confirmado_json TEXT NOT NULL DEFAULT '{}',
    decidido_por   TEXT,
    decidido_en    REAL,
    doc_id         TEXT
);
CREATE INDEX IF NOT EXISTS idx_redactor_items ON redactor_items(trabajo_id, grupo, orden);
CREATE TABLE IF NOT EXISTS redactor_reservas (
    id           TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    trabajo_id   TEXT NOT NULL,
    clave        TEXT NOT NULL,
    estado       TEXT NOT NULL,
    reserva_usd  REAL NOT NULL,
    costo_usd    REAL,
    corrida_id   TEXT,
    creado_por   TEXT NOT NULL,
    creado_en    REAL NOT NULL,
    terminado_en REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_redactor_reserva_clave ON redactor_reservas(project_id, clave);
CREATE UNIQUE INDEX IF NOT EXISTS uq_redactor_reserva_en_curso ON redactor_reservas(project_id) WHERE estado = 'en_curso'"""

# El DDL de la primera version (solo URS): lo usan las pruebas de la migracion; ya no se crea al arrancar.
DDL_LEGADO_URS = """CREATE TABLE IF NOT EXISTS redactor_urs_trabajos (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    clave          TEXT NOT NULL,
    huella_fuentes TEXT NOT NULL,
    modo           TEXT NOT NULL,
    base_rev       INTEGER,
    modelo         TEXT NOT NULL,
    versiones_json TEXT NOT NULL,
    estado         TEXT NOT NULL,
    plan_json      TEXT NOT NULL,
    tandas_total   INTEGER NOT NULL,
    tandas_hechas  INTEGER NOT NULL,
    estimado_usd   REAL NOT NULL,
    techo_usd      REAL NOT NULL,
    gastado_usd    REAL NOT NULL,
    cancelar       INTEGER NOT NULL,
    error_codigo   TEXT,
    progreso_json  TEXT NOT NULL,
    descartados_json TEXT NOT NULL,
    creado_por     TEXT NOT NULL,
    creado_en      REAL NOT NULL,
    actualizado_en REAL NOT NULL,
    terminado_en   REAL,
    duenio         TEXT,
    reanudado_por  TEXT,
    guardado_en    REAL,
    guardado_rev   INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_redactor_urs_activo ON redactor_urs_trabajos(project_id) WHERE estado IN ('en_cola', 'en_curso');
CREATE INDEX IF NOT EXISTS idx_redactor_urs_clave ON redactor_urs_trabajos(project_id, clave, creado_en);
CREATE TABLE IF NOT EXISTS redactor_urs_propuestas (
    id                    TEXT PRIMARY KEY,
    trabajo_id            TEXT NOT NULL REFERENCES redactor_urs_trabajos(id) ON DELETE CASCADE,
    project_id            TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    tanda                 TEXT NOT NULL,
    orden                 INTEGER NOT NULL,
    clase                 TEXT NOT NULL,
    grupo                 TEXT NOT NULL,
    texto                 TEXT NOT NULL,
    origenes_json         TEXT NOT NULL,
    tipo_propuesto        TEXT NOT NULL,
    criticidad_propuesta  TEXT NOT NULL,
    criticidad_hlra       TEXT,
    tema                  TEXT NOT NULL,
    nota_ref              TEXT NOT NULL,
    estado                TEXT NOT NULL,
    texto_editado         TEXT,
    tipo_confirmado       TEXT,
    criticidad_confirmada TEXT,
    decidido_por          TEXT,
    decidido_en           REAL,
    urs_id                TEXT
);
CREATE INDEX IF NOT EXISTS idx_redactor_urs_prop ON redactor_urs_propuestas(trabajo_id, grupo, orden);
CREATE TABLE IF NOT EXISTS redactor_urs_reservas (
    id           TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    trabajo_id   TEXT NOT NULL,
    clave        TEXT NOT NULL,
    estado       TEXT NOT NULL,
    reserva_usd  REAL NOT NULL,
    costo_usd    REAL,
    corrida_id   TEXT,
    creado_por   TEXT NOT NULL,
    creado_en    REAL NOT NULL,
    terminado_en REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_redactor_urs_reserva_clave ON redactor_urs_reservas(project_id, clave);
CREATE UNIQUE INDEX IF NOT EXISTS uq_redactor_urs_reserva_en_curso ON redactor_urs_reservas(project_id) WHERE estado = 'en_curso'"""

_COLS_TRABAJO = ("id, project_id, clave, huella_fuentes, modo, base_rev, modelo, versiones_json, estado, plan_json, tandas_total, "
                 "tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, error_codigo, progreso_json, descartados_json, "
                 "creado_por, creado_en, actualizado_en, terminado_en, duenio, reanudado_por, guardado_en, guardado_rev, tipo, "
                 "revisiones_json, confirmaciones_json, propuesta_doc_json, alcance_json")
_COLS_ITEM = ("id, trabajo_id, tipo, tanda, orden, clase, grupo, texto, origenes_json, campos_json, estado, texto_editado, "
              "confirmado_json, decidido_por, decidido_en, doc_id")
_TABLAS = ("redactor_trabajos", "redactor_items", "redactor_reservas")
_TABLAS_LEGADO = ("redactor_urs_trabajos", "redactor_urs_propuestas", "redactor_urs_reservas")


class ErrorRedactor(Exception):
    """El mensaje nunca repite texto recibido. `razon` es un codigo cerrado; `estado` el HTTP que le corresponde."""

    def __init__(self, razon: str, mensaje: str, *, estado: int = 409, **extra):
        super().__init__(mensaje)
        self.razon, self.mensaje, self.estado, self.extra = razon, mensaje, estado, extra


_TABLA_OK = True
_LEGADO_OK = False     # lo fija migrar_desde_urs: si las tablas redactor_urs_* existen (el borrado de proyecto las limpia solo entonces)


def tabla_disponible() -> bool:
    return _TABLA_OK


def legado_disponible() -> bool:
    return _LEGADO_OK


def _rollback(db) -> None:
    try:
        db.execute("ROLLBACK")
    except Exception:
        pass


def _tiene_alcance(db) -> bool:
    """True si redactor_trabajos tiene la columna `alcance_json` (sondeo que anda igual en SQLite y Postgres)."""
    try:
        db.execute("SELECT alcance_json FROM redactor_trabajos LIMIT 0")
        return True
    except Exception:
        _rollback(db)
        return False


def crear_tablas(db) -> None:
    global _TABLA_OK
    db.executescript(_DDL)   # idempotente; el adaptador de Postgres traduce REAL a DOUBLE PRECISION
    if not _tiene_alcance(db):       # aditiva: las filas viejas quedan con alcance vacio (todos los procesos incluibles)
        try:
            db.execute("ALTER TABLE redactor_trabajos ADD COLUMN alcance_json TEXT NOT NULL DEFAULT '{}'")
        except Exception:
            _rollback(db)
    try:
        for t in _TABLAS:
            db.execute(f"SELECT 1 FROM {t} LIMIT 0")   # nombres constantes de arriba
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[REDACTOR] las tablas no quedaron creadas ({type(e).__name__})")
        _rollback(db)


def _ahora() -> float:
    return datetime.now(timezone.utc).timestamp()


def _json(valor) -> str:
    return json.dumps(valor, ensure_ascii=False, sort_keys=True)


# ── Migracion desde las tablas de la primera version ────────────────────────

def migrar_desde_urs(db) -> dict:
    """Copia lo que hubiera en redactor_urs_* a las tablas genericas (tipo URS). Idempotente: copia solo lo que no esta por `id`.
    Si las tablas viejas no existen no hace nada. Devuelve {"trabajos", "items", "reservas"} copiados."""
    global _LEGADO_OK
    vacio = {"trabajos": 0, "items": 0, "reservas": 0}
    try:
        for t in _TABLAS_LEGADO:
            db.execute(f"SELECT 1 FROM {t} LIMIT 0")   # nombres constantes de arriba
    except Exception:
        _LEGADO_OK = False
        _rollback(db)
        return vacio
    _LEGADO_OK = True
    n = dict(vacio)
    t = _ahora()
    # Lo que la version vieja dejo vivo (en_cola o en_curso) entra ya detenido, como lo deja la recuperacion de un reinicio: asi no choca
    # con un trabajo activo o una reserva en curso que la tabla nueva ya tenga para el mismo proyecto (indices unicos).
    activo_viejo = "o.estado IN ('en_curso', 'en_cola')"
    n["trabajos"] = db.execute(
        "INSERT INTO redactor_trabajos (id, project_id, clave, huella_fuentes, modo, base_rev, modelo, versiones_json, estado, plan_json, "
        "tandas_total, tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, error_codigo, progreso_json, descartados_json, "
        "creado_por, creado_en, actualizado_en, terminado_en, duenio, reanudado_por, guardado_en, guardado_rev, tipo) "
        "SELECT o.id, o.project_id, o.clave, o.huella_fuentes, o.modo, o.base_rev, o.modelo, o.versiones_json, "
        f"CASE WHEN {activo_viejo} THEN (CASE WHEN o.cancelar = 1 THEN 'cancelado' ELSE 'parcial' END) ELSE o.estado END, o.plan_json, "
        "o.tandas_total, o.tandas_hechas, o.estimado_usd, o.techo_usd, o.gastado_usd, "
        f"CASE WHEN {activo_viejo} THEN 0 ELSE o.cancelar END, "
        f"CASE WHEN {activo_viejo} THEN (CASE WHEN o.cancelar = 1 THEN NULL ELSE 'reinicio' END) ELSE o.error_codigo END, o.progreso_json, "
        f"o.descartados_json, o.creado_por, o.creado_en, o.actualizado_en, CASE WHEN {activo_viejo} THEN ? ELSE o.terminado_en END, "
        f"CASE WHEN {activo_viejo} THEN NULL ELSE o.duenio END, o.reanudado_por, o.guardado_en, "
        "o.guardado_rev, 'URS' FROM redactor_urs_trabajos o "
        "WHERE NOT EXISTS (SELECT 1 FROM redactor_trabajos n WHERE n.id = o.id)", (t,)).rowcount
    pendientes = db.execute(
        "SELECT p.id, p.trabajo_id, p.project_id, p.tanda, p.orden, p.clase, p.grupo, p.texto, p.origenes_json, p.tipo_propuesto, "
        "p.criticidad_propuesta, p.criticidad_hlra, p.tema, p.nota_ref, p.estado, p.texto_editado, p.tipo_confirmado, "
        "p.criticidad_confirmada, p.decidido_por, p.decidido_en, p.urs_id FROM redactor_urs_propuestas p "
        "WHERE NOT EXISTS (SELECT 1 FROM redactor_items n WHERE n.id = p.id)").fetchall()
    for p in pendientes:
        campos = {"tipo_propuesto": p["tipo_propuesto"], "criticidad_propuesta": p["criticidad_propuesta"],
                  "criticidad_hlra": p["criticidad_hlra"], "tema": p["tema"], "nota_ref": p["nota_ref"]}
        confirmado = {k: v for k, v in (("tipo", p["tipo_confirmado"]), ("criticidad", p["criticidad_confirmada"])) if v is not None}
        n["items"] += db.execute(
            "INSERT INTO redactor_items (id, trabajo_id, project_id, tipo, tanda, orden, clase, grupo, texto, origenes_json, campos_json, "
            "estado, texto_editado, confirmado_json, decidido_por, decidido_en, doc_id) "
            "VALUES (?, ?, ?, 'URS', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (p["id"], p["trabajo_id"], p["project_id"], p["tanda"], p["orden"], p["clase"], p["grupo"], p["texto"], p["origenes_json"],
             _json(campos), p["estado"], p["texto_editado"], _json(confirmado), p["decidido_por"], p["decidido_en"], p["urs_id"])).rowcount
    n["reservas"] = db.execute(
        "INSERT INTO redactor_reservas (id, project_id, trabajo_id, clave, estado, reserva_usd, costo_usd, corrida_id, creado_por, "
        "creado_en, terminado_en) SELECT o.id, o.project_id, o.trabajo_id, o.clave, "
        "CASE WHEN o.estado = 'en_curso' THEN 'fallida' ELSE o.estado END, o.reserva_usd, "
        "CASE WHEN o.estado = 'en_curso' THEN o.reserva_usd ELSE o.costo_usd END, o.corrida_id, "
        "o.creado_por, o.creado_en, CASE WHEN o.estado = 'en_curso' THEN ? ELSE o.terminado_en END FROM redactor_urs_reservas o "
        "WHERE NOT EXISTS (SELECT 1 FROM redactor_reservas n WHERE n.id = o.id OR (n.project_id = o.project_id AND n.clave = o.clave))",
        (t,)).rowcount
    return n


# ── Trabajos ────────────────────────────────────────────────────────────────

def _fila(f) -> dict:
    return {"id": f["id"], "project_id": f["project_id"], "tipo": f["tipo"], "clave": f["clave"], "huella_fuentes": f["huella_fuentes"],
            "modo": f["modo"], "base_rev": None if f["base_rev"] is None else int(f["base_rev"]), "modelo": f["modelo"],
            "versiones": json.loads(f["versiones_json"]), "estado": f["estado"], "plan": json.loads(f["plan_json"]),
            "tandas_total": int(f["tandas_total"]), "tandas_hechas": int(f["tandas_hechas"]),
            "estimado_usd": float(f["estimado_usd"]), "techo_usd": float(f["techo_usd"]), "gastado_usd": float(f["gastado_usd"]),
            "cancelar": bool(int(f["cancelar"])), "error_codigo": f["error_codigo"], "progreso": json.loads(f["progreso_json"]),
            "descartados": json.loads(f["descartados_json"]), "creado_por": f["creado_por"], "creado_en": float(f["creado_en"]),
            "actualizado_en": float(f["actualizado_en"]),
            "terminado_en": None if f["terminado_en"] is None else float(f["terminado_en"]),
            "duenio": f["duenio"], "reanudado_por": f["reanudado_por"],
            "guardado_en": None if f["guardado_en"] is None else float(f["guardado_en"]),
            "guardado_rev": None if f["guardado_rev"] is None else int(f["guardado_rev"]),
            "revisiones": json.loads(f["revisiones_json"] or "{}"), "confirmaciones": json.loads(f["confirmaciones_json"] or "{}"),
            "propuesta_doc": json.loads(f["propuesta_doc_json"] or "{}"), "alcance": json.loads(f["alcance_json"] or "{}")}


def usuario_de(trabajo: dict) -> str:
    """Quien responde por lo que gasta el trabajador ahora: quien reanudo (si hubo) o quien lo creo."""
    return trabajo.get("reanudado_por") or trabajo["creado_por"]


def crear(db, project_id, *, tipo: str, clave: str, huella_fuentes: str, modo: str, base_rev, modelo: str, versiones: dict, plan: list,
          estimado_usd: float, techo_usd: float, usuario: str, revisiones=None, alcance=None) -> str:
    """Alta en_cola. Violacion de unicidad (ya hay uno activo de ese tipo en el proyecto) -> ErrorRedactor('trabajo_en_curso'); en
    Postgres quien llama debe hacer rollback."""
    if modo not in MODOS or tipo not in TIPOS:
        raise ValueError("modo o tipo")
    trabajo_id = uuid.uuid4().hex
    t = _ahora()
    try:
        db.execute(
            "INSERT INTO redactor_trabajos (id, project_id, tipo, clave, huella_fuentes, modo, base_rev, modelo, versiones_json, "
            "estado, plan_json, tandas_total, tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, "
            "descartados_json, creado_por, creado_en, actualizado_en, revisiones_json, alcance_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'en_cola', ?, ?, 0, ?, ?, 0, 0, '[]', '{}', ?, ?, ?, ?, ?)",
            (trabajo_id, project_id, tipo, clave, huella_fuentes, modo, base_rev, modelo,
             json.dumps(versiones, sort_keys=True, ensure_ascii=True), json.dumps(plan, ensure_ascii=False, sort_keys=True),
             len(plan), float(estimado_usd), float(techo_usd), usuario, t, t, _json(revisiones or {}), _json(alcance or {})))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorRedactor("trabajo_en_curso", "Ya hay un trabajo de redacción en marcha para este proyecto.") from None
    return trabajo_id


def obtener(db, project_id, trabajo_id):
    if not isinstance(trabajo_id, str) or RE_ID.fullmatch(trabajo_id) is None:
        return None
    f = db.execute(f"SELECT {_COLS_TRABAJO} FROM redactor_trabajos WHERE id = ? AND project_id = ?", (trabajo_id, project_id)).fetchone()
    return None if f is None else _fila(f)


def _obtener_por_id(db, trabajo_id):
    f = db.execute(f"SELECT {_COLS_TRABAJO} FROM redactor_trabajos WHERE id = ?", (trabajo_id,)).fetchone()
    return None if f is None else _fila(f)


def listar(db, project_id, limite=MAX_LISTA, tipo=None) -> list:
    limite = max(1, min(int(limite), 100))
    if tipo is None:
        filas = db.execute(f"SELECT {_COLS_TRABAJO} FROM redactor_trabajos WHERE project_id = ? ORDER BY creado_en DESC, id DESC LIMIT ?",
                           (project_id, limite)).fetchall()
    else:
        filas = db.execute(f"SELECT {_COLS_TRABAJO} FROM redactor_trabajos WHERE project_id = ? AND tipo = ? "
                           "ORDER BY creado_en DESC, id DESC LIMIT ?", (project_id, tipo, limite)).fetchall()
    return [_fila(f) for f in filas]


def buscar_por_clave(db, project_id, tipo: str, clave: str, estados: tuple):
    marcas = ", ".join("?" for _ in estados)
    f = db.execute(f"SELECT {_COLS_TRABAJO} FROM redactor_trabajos WHERE project_id = ? AND tipo = ? AND clave = ? "
                   f"AND estado IN ({marcas}) ORDER BY creado_en DESC, id DESC LIMIT 1",
                   (project_id, tipo, clave) + tuple(estados)).fetchone()
    return None if f is None else _fila(f)


def reencolar(db, project_id, trabajo_id, usuario=None, techo_usd=None) -> bool:
    """parcial/tope/error -> en_cola (reanudar). False si ya no estaba en ese estado; violacion de unicidad si hay otro activo."""
    try:
        cur = db.execute(
            "UPDATE redactor_trabajos SET estado = 'en_cola', cancelar = 0, error_codigo = NULL, terminado_en = NULL, "
            "duenio = NULL, reanudado_por = COALESCE(?, reanudado_por), techo_usd = COALESCE(?, techo_usd), actualizado_en = ? "
            "WHERE id = ? AND project_id = ? AND estado IN ('parcial', 'tope', 'error') AND guardado_en IS NULL",
            (usuario, None if techo_usd is None else float(techo_usd), _ahora(), trabajo_id, project_id))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorRedactor("trabajo_en_curso", "Ya hay un trabajo de redacción en marcha para este proyecto.") from None
    return cur.rowcount == 1


def desencolar(db, project_id, trabajo_id) -> bool:
    """en_cola -> parcial (se deshace un reanudar que no consiguio cupo)."""
    t = _ahora()
    return db.execute("UPDATE redactor_trabajos SET estado = 'parcial', terminado_en = ?, actualizado_en = ? "
                      "WHERE id = ? AND project_id = ? AND estado = 'en_cola'", (t, t, trabajo_id, project_id)).rowcount == 1


def pedir_cancelacion(db, project_id, trabajo_id):
    """en_cola -> cancelado de una vez; en_curso -> marca para que el trabajador pare al terminar la tanda. Devuelve
    'cancelado', 'cancelando' o None si no estaba activo."""
    t = _ahora()
    if db.execute("UPDATE redactor_trabajos SET estado = 'cancelado', terminado_en = ?, actualizado_en = ? "
                  "WHERE id = ? AND project_id = ? AND estado = 'en_cola'", (t, t, trabajo_id, project_id)).rowcount == 1:
        return "cancelado"
    if db.execute("UPDATE redactor_trabajos SET cancelar = 1, actualizado_en = ? "
                  "WHERE id = ? AND project_id = ? AND estado = 'en_curso'", (t, trabajo_id, project_id)).rowcount == 1:
        return "cancelando"
    return None


def vencer_colgados(db, ahora_t=None) -> list:
    """Un en_curso cuyo ultimo latido es de hace mas de VENCE_EN_CURSO_S se da por colgado: pasa a parcial ('colgado') y la
    cola sigue. Devuelve [(id, project_id)]."""
    t = _ahora() if ahora_t is None else ahora_t
    filas = db.execute("UPDATE redactor_trabajos SET estado = 'parcial', error_codigo = 'colgado', cancelar = 0, duenio = NULL, "
                       "terminado_en = ?, actualizado_en = ? WHERE estado = 'en_curso' AND actualizado_en < ? "
                       "RETURNING id, project_id", (t, t, t - VENCE_EN_CURSO_S)).fetchall()
    return [(f["id"], f["project_id"]) for f in filas]


def tomar_siguiente(db, duenio=None):
    """Pasa el mas viejo en_cola (de cualquier tipo) a en_curso (marcandolo con el token `duenio`) si no hay otro en_curso en todo
    el servidor. Una sola sentencia atomica. Antes libera a los colgados. Devuelve el trabajo o None."""
    t = _ahora()
    vencer_colgados(db, t)
    f = db.execute(
        "UPDATE redactor_trabajos SET estado = 'en_curso', duenio = ?, actualizado_en = ? WHERE id = ("
        "SELECT id FROM redactor_trabajos WHERE estado = 'en_cola' ORDER BY creado_en, id LIMIT 1) "
        "AND estado = 'en_cola' AND NOT EXISTS (SELECT 1 FROM redactor_trabajos WHERE estado = 'en_curso') "
        "RETURNING id", (duenio, t)).fetchone()
    return None if f is None else _obtener_por_id(db, f["id"])


def en_curso_de(db, duenio: str) -> list:
    """Los en_curso que marco este trabajador (si esta ocioso, son restos de un cierre que fallo)."""
    return [_obtener_por_id(db, f["id"]) for f in db.execute(
        "SELECT id FROM redactor_trabajos WHERE estado = 'en_curso' AND duenio = ?", (duenio,)).fetchall()]


def latido(db, trabajo_id, duenio=None) -> bool:
    return db.execute("UPDATE redactor_trabajos SET actualizado_en = ? WHERE id = ? AND estado = 'en_curso' "
                      "AND (? IS NULL OR duenio = ?)", (_ahora(), trabajo_id, duenio, duenio)).rowcount == 1


def situacion(db, trabajo_id, duenio=None) -> str:
    """'sigo', 'cancelar' (la persona lo pidio) o 'perdido' (la fila ya no esta en_curso o ya no es de este trabajador: hay que
    dejar de gastar y de escribir)."""
    f = db.execute("SELECT cancelar, estado, duenio FROM redactor_trabajos WHERE id = ?", (trabajo_id,)).fetchone()
    if f is None or f["estado"] != "en_curso" or (duenio is not None and f["duenio"] != duenio):
        return "perdido"
    return "cancelar" if bool(int(f["cancelar"])) else "sigo"


def guardar_avance(db, trabajo_id, *, tandas_hechas: int, gastado_usd: float, progreso: list, descartados: dict, duenio=None) -> bool:
    """Guarda el avance solo si la fila sigue en_curso (y es de este trabajador). False = hay que dejar de trabajar."""
    return db.execute(
        "UPDATE redactor_trabajos SET tandas_hechas = ?, gastado_usd = ?, progreso_json = ?, descartados_json = ?, "
        "actualizado_en = ? WHERE id = ? AND estado = 'en_curso' AND (? IS NULL OR duenio = ?)",
        (int(tandas_hechas), float(gastado_usd), json.dumps(progreso, ensure_ascii=False), json.dumps(descartados, sort_keys=True),
         _ahora(), trabajo_id, duenio, duenio)).rowcount == 1


def agregar_tandas(db, trabajo_id, tandas: list, duenio=None) -> bool:
    """Suma tandas al final del plan del trabajo en curso (la repesca de lo que quedo sin cubrir). False = ya no es mio."""
    f = db.execute("SELECT plan_json FROM redactor_trabajos WHERE id = ? AND estado = 'en_curso' AND (? IS NULL OR duenio = ?)",
                   (trabajo_id, duenio, duenio)).fetchone()
    if f is None:
        return False
    plan = json.loads(f["plan_json"]) + list(tandas)
    return db.execute(
        "UPDATE redactor_trabajos SET plan_json = ?, tandas_total = ?, actualizado_en = ? WHERE id = ? AND estado = 'en_curso' "
        "AND (? IS NULL OR duenio = ?)",
        (json.dumps(plan, ensure_ascii=False, sort_keys=True), len(plan), _ahora(), trabajo_id, duenio, duenio)).rowcount == 1


def finalizar(db, trabajo_id, *, estado: str, error_codigo, gastado_usd: float, duenio=None) -> bool:
    """en_curso -> estado final. False si ya no estaba en_curso (o no era de este trabajador)."""
    if estado not in ("listo", "parcial", "tope", "error", "cancelado"):
        raise ValueError("estado")
    t = _ahora()
    return db.execute(
        "UPDATE redactor_trabajos SET estado = ?, error_codigo = ?, gastado_usd = ?, terminado_en = ?, actualizado_en = ?, "
        "cancelar = 0, duenio = NULL WHERE id = ? AND estado = 'en_curso' AND (? IS NULL OR duenio = ?)",
        (estado, error_codigo, float(gastado_usd), t, t, trabajo_id, duenio, duenio)).rowcount == 1


def recuperar_al_arrancar(db) -> list:
    """Tras un reinicio, lo que quedo en_curso o en_cola pasa a parcial (se puede continuar; no se relanza solo), salvo lo que ya
    tenia pedida la cancelacion. Las reservas abiertas se cierran cobrando la reserva entera (el llamado pudo haberse cursado).
    Devuelve [(id, project_id)] de lo tocado."""
    t = _ahora()
    tocados = db.execute(
        "UPDATE redactor_trabajos SET estado = CASE WHEN cancelar = 1 THEN 'cancelado' ELSE 'parcial' END, "
        "error_codigo = CASE WHEN cancelar = 1 THEN NULL ELSE 'reinicio' END, cancelar = 0, duenio = NULL, terminado_en = ?, "
        "actualizado_en = ? WHERE estado IN ('en_curso', 'en_cola') RETURNING id, project_id", (t, t)).fetchall()
    db.execute("UPDATE redactor_reservas SET estado = 'fallida', costo_usd = reserva_usd, terminado_en = ? WHERE estado = 'en_curso'", (t,))
    return [(f["id"], f["project_id"]) for f in tocados]


def guardar_propuesta_documento(db, trabajo_id, datos: dict, duenio=None) -> bool:
    """Guarda lo que el modelo propuso a nivel documento, solo si el trabajo sigue en_curso (y es de este trabajador)."""
    return db.execute("UPDATE redactor_trabajos SET propuesta_doc_json = ? WHERE id = ? AND estado = 'en_curso' "
                      "AND (? IS NULL OR duenio = ?)", (_json(datos), trabajo_id, duenio, duenio)).rowcount == 1


# ── Items ───────────────────────────────────────────────────────────────────

def agregar_items(db, trabajo_id, project_id, tanda_id: str, items: list, duenio=None) -> bool:
    """Guarda los items verificados de una tanda, solo si el trabajo sigue en_curso, es de este trabajador y es de este
    proyecto. Reemplaza lo que esa tanda hubiera dejado a medias antes (nunca hay decisiones sobre un trabajo en curso)."""
    f = db.execute("SELECT estado, duenio, project_id, tipo FROM redactor_trabajos WHERE id = ?", (trabajo_id,)).fetchone()
    if f is None or f["estado"] != "en_curso" or f["project_id"] != project_id or (duenio is not None and f["duenio"] != duenio):
        return False
    db.execute("DELETE FROM redactor_items WHERE trabajo_id = ? AND tanda = ? AND estado = 'propuesto'", (trabajo_id, tanda_id))
    for orden, it in enumerate(items):
        db.execute(
            "INSERT INTO redactor_items (id, trabajo_id, project_id, tipo, tanda, orden, clase, grupo, texto, origenes_json, "
            "campos_json, estado, confirmado_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'propuesto', '{}')",
            (uuid.uuid4().hex, trabajo_id, project_id, f["tipo"], tanda_id, orden, it["clase"], it["grupo"], it["texto"],
             _json(it["origenes"]), _json(it.get("campos") or {})))
    return True


def actualizar_campos(db, trabajo_id, item_id, campos: dict, duenio=None) -> bool:
    """Cambia los campos de un item todavia propuesto de un trabajo en curso (el vinculo de un URS a un item de otra tanda). False si el
    trabajo ya no es de este trabajador, no esta en curso o el item ya no esta propuesto."""
    f = db.execute("SELECT estado, duenio FROM redactor_trabajos WHERE id = ?", (trabajo_id,)).fetchone()
    if f is None or f["estado"] != "en_curso" or (duenio is not None and f["duenio"] != duenio):
        return False
    return db.execute("UPDATE redactor_items SET campos_json = ? WHERE id = ? AND trabajo_id = ? AND estado = 'propuesto'",
                      (_json(campos), item_id, trabajo_id)).rowcount == 1


def _item(f) -> dict:
    editado = f["texto_editado"]
    return {"id": f["id"], "tanda": f["tanda"], "orden": int(f["orden"]), "clase": f["clase"], "grupo": f["grupo"],
            "texto": editado if editado else f["texto"], "texto_original": f["texto"], "editado": bool(editado),
            "origenes": json.loads(f["origenes_json"]), "campos": json.loads(f["campos_json"]), "estado": f["estado"],
            "confirmado": json.loads(f["confirmado_json"] or "{}"), "decidido_por": f["decidido_por"],
            "decidido_en": None if f["decidido_en"] is None else float(f["decidido_en"]), "doc_id": f["doc_id"], "tipo": f["tipo"]}


def filas_de(db, trabajo_id) -> list:
    """Todos los items del trabajo (en orden de tanda y orden), sin paginar: la usan el guardado y la cobertura."""
    return [_item(f) for f in db.execute(
        f"SELECT {_COLS_ITEM} FROM redactor_items WHERE trabajo_id = ? ORDER BY tanda, orden", (trabajo_id,)).fetchall()]


def _campos_exigidos(perfil, item) -> list:
    return [c for c in perfil.campos_item if c.se_exige_a(item["clase"])]


def _faltan_de_item(perfil, item) -> list:
    return [c.nombre for c in _campos_exigidos(perfil, item) if c.nombre not in item["confirmado"]]


def _campos_doc(perfil, paquete) -> tuple:
    try:
        return tuple(perfil.campos_documento(paquete if paquete is not None else {}))
    except Exception:
        return ()


def _pendientes(perfil, filas: list, confirmaciones: dict, paquete=None) -> dict:
    vivos = [f for f in filas if f["estado"] != "descartado"]
    out = {"sin_decidir": sum(1 for f in vivos if f["estado"] == "propuesto")}
    for c in perfil.campos_item:
        out[f"sin_{c.nombre}"] = sum(1 for f in vivos if c.se_exige_a(f["clase"]) and c.nombre not in f["confirmado"])
    for c in _campos_doc(perfil, paquete):
        out[f"sin_doc_{c.nombre}"] = 0 if c.nombre in confirmaciones and c.valido(confirmaciones[c.nombre], paquete) else 1
    return out


def pendientes_de_confirmar(db, perfil, trabajo_id, *, paquete=None) -> dict:
    """Sobre los items no descartados: cuantos no tienen decision (`sin_decidir`), cuantos no tienen cada campo de item exigido
    (`sin_<campo>`) y, por cada campo del documento, 1 si todavia no se confirmo (`sin_doc_<campo>`). El guardado exige todo en 0."""
    t = _obtener_por_id(db, trabajo_id)
    return _pendientes(perfil, filas_de(db, trabajo_id), t["confirmaciones"] if t else {}, paquete)


def propuesta(db, perfil, project_id, trabajo_id, *, grupo=None, tanda=None, desde=0, limite=LIMITE_DEFECTO, paquete=None) -> dict:
    """Pagina de items (en orden de tanda) y conteos por grupo y por estado, mas lo pendiente de confirmar. Filtra por grupo o
    por tanda (la ruta usa la tanda: el nombre de un grupo es texto del manual y no viaja en la URL)."""
    desde, limite = max(0, int(desde)), max(1, min(int(limite), LIMITE_MAX))
    t = obtener(db, project_id, trabajo_id)
    if t is None:
        return {"filas": [], "total": 0, "total_filtrado": 0, "desde": desde, "limite": limite, "grupos": [], "estados": {},
                "pendientes": _pendientes(perfil, [], {}, paquete), "confirmaciones": {}, "propuesta_doc": {}}
    todas = filas_de(db, trabajo_id)
    grupos, orden_grupos, estados = {}, [], {e: 0 for e in ESTADOS_ITEM}
    for r in todas:
        g = grupos.get(r["grupo"])
        if g is None:
            g = grupos[r["grupo"]] = {"grupo": r["grupo"], "clase": r["clase"], "tandas": [], "total": 0,
                                      "por_estado": {e: 0 for e in ESTADOS_ITEM}, "pendientes": 0}
            orden_grupos.append(r["grupo"])
        if r["tanda"] not in g["tandas"]:
            g["tandas"].append(r["tanda"])
        g["total"] += 1
        g["por_estado"][r["estado"]] += 1
        estados[r["estado"]] += 1
        if r["estado"] != "descartado" and (r["estado"] == "propuesto" or _faltan_de_item(perfil, r)):
            g["pendientes"] += 1
    elegidas = [r for r in todas if (grupo is None or r["grupo"] == grupo) and (tanda is None or r["tanda"] == tanda)]
    return {"filas": elegidas[desde:desde + limite], "total": len(todas), "total_filtrado": len(elegidas), "desde": desde,
            "limite": limite, "grupos": [grupos[g] for g in orden_grupos], "estados": estados,
            "pendientes": _pendientes(perfil, todas, t["confirmaciones"], paquete), "confirmaciones": t["confirmaciones"],
            "propuesta_doc": t["propuesta_doc"]}


def huella_revision(db, perfil, trabajo_id, *, paquete=None) -> str:
    """Huella de lo que decide el guardado: estado, texto final y confirmado de cada item, lo confirmado a nivel documento y lo
    pendiente."""
    t = _obtener_por_id(db, trabajo_id)
    filas = filas_de(db, trabajo_id)
    conf = t["confirmaciones"] if t else {}
    cuerpo = _json([[[f["id"], f["estado"], f["texto"], f["confirmado"]] for f in filas], conf, _pendientes(perfil, filas, conf, paquete)])
    return hashlib.sha256(cuerpo.encode("utf-8")).hexdigest()


_ESTADO_POR_DECISION = {"aceptar": "aceptado", "editar": "editado", "fuera_alcance": "fuera_alcance"}
_APLICABLES = tuple(_ESTADO_POR_DECISION) + ("descartar", "pendiente")      # las unicas que sabe aplicar esta funcion


def _texto_editado(t, maximo=TEXTO_MAX):
    if not isinstance(t, str) or _RE_CONTROL.search(t):
        raise ErrorRedactor("texto", "El texto no es válido.", estado=400, campo="texto")
    t = " ".join(t.split())
    if not TEXTO_MIN <= len(t) <= maximo:
        raise ErrorRedactor("texto", f"El texto tiene que tener entre {TEXTO_MIN} y {maximo} caracteres.", estado=400, campo="texto")
    return t


def _verificar_confirmar(perfil, confirmar, paquete=None):
    if confirmar is None:
        return {}
    por_nombre = {c.nombre: c for c in perfil.campos_item}
    if not isinstance(confirmar, dict) or any(not isinstance(k, str) or k not in por_nombre or not por_nombre[k].valido(v, paquete)
                                              for k, v in confirmar.items()):
        raise ErrorRedactor("confirmacion", "La confirmación no es válida.", estado=400, campo="confirmacion")
    return dict(confirmar)


def _verificar_campos_editados(perfil, campos):
    """Los campos de texto que la persona corrige al editar: dict no vacio, nombres de la lista cerrada del perfil y valores str cortos
    y sin caracteres de control. Su verificacion de fondo la hace el servidor con las fuentes (perfil.verificar_campos_editados)."""
    if (not isinstance(campos, dict) or not campos or not set(campos) <= set(perfil.campos_editables)
            or any(not isinstance(v, str) or len(v) > TEXTO_MAX or _RE_CONTROL.search(v) for v in campos.values())):
        raise ErrorRedactor("campos", "Los datos corregidos no son válidos.", estado=400, campo="campos")
    return {k: " ".join(v.split()) for k, v in campos.items()}


def decidir(db, perfil, project_id, trabajo_id, ids: list, datos: dict, usuario: str, *, paquete=None) -> int:
    """Aplica una decision a los items `ids` del trabajo. Devuelve cuantos toco (0 si no son del trabajo y proyecto).
    Toda decision que no sea descartar ni volver a pendiente exige los campos de item confirmados (del cuerpo o ya guardados):
    todo o nada. datos: {"decision", "texto"?, "confirmar"?: {campo: valor}}. `paquete` resuelve las opciones vivas de los campos
    (sin el, un campo de lista viva no acepta ningun valor). Una decision que el perfil no declara es 400 `decision`."""
    decision = datos.get("decision") if isinstance(datos, dict) else None
    if (not isinstance(datos, dict) or not set(datos) <= {"decision", "texto", "confirmar", "campos"}
            or not isinstance(decision, str) or decision not in perfil.decisiones or decision not in _APLICABLES):
        raise ErrorRedactor("decision", "La decisión no es válida.", estado=400, campo="decision")
    if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or RE_ID.fullmatch(i) is None for i in ids) \
            or len(set(ids)) != len(ids):
        raise ErrorRedactor("ids", "Los requisitos elegidos no son válidos.", estado=400, campo="ids")
    confirmar = _verificar_confirmar(perfil, datos.get("confirmar"), paquete)
    t = db.execute("SELECT estado, guardado_en, tipo FROM redactor_trabajos WHERE id = ? AND project_id = ?", (trabajo_id, project_id)).fetchone()
    if t is None:
        return 0
    if t["guardado_en"] is not None:
        raise ErrorRedactor("ya_guardado", f"El {t['tipo']} de este trabajo ya se guardó.")
    if t["estado"] in ACTIVOS:
        raise ErrorRedactor("en_marcha", "El trabajo todavía está en marcha.")
    marcas = ", ".join("?" for _ in ids)
    filas = [_item(f) for f in db.execute(
        f"SELECT {_COLS_ITEM} FROM redactor_items WHERE trabajo_id = ? AND project_id = ? AND id IN ({marcas})",
        (trabajo_id, project_id) + tuple(ids)).fetchall()]
    if not filas:
        return 0
    texto = None
    if decision == "editar":
        if len(ids) != 1:
            raise ErrorRedactor("ids", "Solo se edita un requisito por vez.", estado=400, campo="ids")
        texto = _texto_editado(datos.get("texto"), perfil.texto_max)
    elif datos.get("texto") is not None:
        raise ErrorRedactor("texto", "Solo la edición lleva texto.", estado=400, campo="texto")
    campos = None
    if datos.get("campos") is not None:
        if decision != "editar":
            raise ErrorRedactor("campos", "Solo la edición lleva datos corregidos.", estado=400, campo="campos")
        campos = _verificar_campos_editados(perfil, datos["campos"])
    if decision not in ("descartar", "pendiente"):
        for f in filas:
            hay = {**f["confirmado"], **confirmar}
            if any(c.nombre not in hay for c in _campos_exigidos(perfil, f)):
                raise ErrorRedactor("falta_confirmar", "Falta confirmar los datos pedidos.", estado=400, campo="confirmacion")
    t_ahora, n = _ahora(), 0
    for f in filas:
        if decision == "pendiente":
            cur = db.execute("UPDATE redactor_items SET estado = 'propuesto', texto_editado = NULL, confirmado_json = '{}', "
                             "decidido_por = NULL, decidido_en = NULL WHERE id = ? AND trabajo_id = ?", (f["id"], trabajo_id))
        elif decision == "descartar":
            cur = db.execute("UPDATE redactor_items SET estado = 'descartado', decidido_por = ?, decidido_en = ? "
                             "WHERE id = ? AND trabajo_id = ?", (usuario, t_ahora, f["id"], trabajo_id))
        else:
            nuevo = _ESTADO_POR_DECISION[decision]
            confirmado = {**f["confirmado"], **confirmar}
            if campos:          # lo corregido va en `confirmado` (se borra al volver a pendiente) y el armado lo pone sobre lo propuesto
                confirmado["campos"] = {**(confirmado.get("campos") if isinstance(confirmado.get("campos"), dict) else {}), **campos}
            cur = db.execute(
                "UPDATE redactor_items SET estado = ?, texto_editado = COALESCE(?, texto_editado), confirmado_json = ?, "
                "decidido_por = ?, decidido_en = ? WHERE id = ? AND trabajo_id = ?",
                (nuevo, texto, _json(confirmado), usuario, t_ahora, f["id"], trabajo_id))
        n += cur.rowcount
    return n


def confirmar_documento(db, perfil, project_id, trabajo_id, valores: dict, usuario: str, *, paquete=None):
    """Fija lo que la persona confirma a nivel documento. Solo nombres de la lista cerrada del perfil y valores validos: si no,
    ErrorRedactor 400 `campo`. Devuelve las confirmaciones vigentes, o None si el trabajo no es de este proyecto."""
    por_nombre = {c.nombre: c for c in _campos_doc(perfil, paquete)}
    if (not isinstance(valores, dict) or not valores or any(not isinstance(k, str) or k not in por_nombre for k in valores)
            or any(not por_nombre[k].valido(v, paquete) for k, v in valores.items())):
        raise ErrorRedactor("campo", "Alguna confirmación no es válida.", estado=400)
    t = obtener(db, project_id, trabajo_id)
    if t is None:
        return None
    if t["guardado_en"] is not None:
        raise ErrorRedactor("ya_guardado", f"El {t['tipo']} de este trabajo ya se guardó.")
    if t["estado"] in ACTIVOS:
        raise ErrorRedactor("en_marcha", "El trabajo todavía está en marcha.")
    nuevas = {**t["confirmaciones"], **valores}
    db.execute("UPDATE redactor_trabajos SET confirmaciones_json = ? WHERE id = ? AND project_id = ?", (_json(nuevas), trabajo_id, project_id))
    return nuevas


def marcar_guardado(db, trabajo_id, *, rev: int, ids: dict) -> bool:
    """Marca el trabajo como guardado (una sola vez) y anota el id del documento de cada item. False si ya estaba guardado."""
    if db.execute("UPDATE redactor_trabajos SET guardado_en = ?, guardado_rev = ? WHERE id = ? AND guardado_en IS NULL",
                  (_ahora(), int(rev), trabajo_id)).rowcount != 1:
        return False
    for fila_id, doc_id in ids.items():
        db.execute("UPDATE redactor_items SET doc_id = ? WHERE id = ? AND trabajo_id = ?", (doc_id, fila_id, trabajo_id))
    return True


# ── Libro de reservas del tope compartido ───────────────────────────────────

def gasto(db, project_id) -> dict:
    """Gasto de este libro: lo cerrado sin corrida registrada (las que tienen corrida ya estan en agent_runs) y lo reservado."""
    c = db.execute("SELECT COALESCE(SUM(COALESCE(costo_usd, 0)), 0) AS s FROM redactor_reservas WHERE project_id = ? "
                   "AND estado <> 'en_curso' AND corrida_id IS NULL", (project_id,)).fetchone()
    r = db.execute("SELECT COALESCE(SUM(reserva_usd), 0) AS s FROM redactor_reservas WHERE project_id = ? AND estado = 'en_curso'",
                   (project_id,)).fetchone()
    return {"gastado_usd": float(c["s"]), "reservado_usd": float(r["s"])}


def gasto_proyecto_total(db, project_id) -> dict:
    """Gasto del proyecto de todos los agentes (el tope es uno solo)."""
    return gasto_proyecto.gasto_total(db, project_id)


def reservar(db, project_id, trabajo_id, *, clave: str, reserva_usd: float, tope: float, usuario: str, ahora=None, barridas=None) -> str:
    """Toma una reserva contra el tope del proyecto. Debe llamarse DENTRO de la transaccion serializada del proyecto. Cierra como
    fallidas (cobrando la reserva) las vencidas. Razones: tope_proyecto (ErrorLectura), reserva_repetida, reserva_en_curso (una
    sola por proyecto, de cualquier tipo)."""
    if isinstance(reserva_usd, bool) or not isinstance(reserva_usd, (int, float)) or not math.isfinite(reserva_usd) or reserva_usd <= 0:
        raise ValueError("reserva invalida")
    t = _ahora() if ahora is None else float(ahora)
    cerradas = db.execute("UPDATE redactor_reservas SET estado = 'fallida', costo_usd = reserva_usd, terminado_en = ? "
                          "WHERE project_id = ? AND estado = 'en_curso' AND creado_en < ? RETURNING id, reserva_usd",
                          (t, project_id, t - VENCE_RESERVA_S)).fetchall()
    if barridas is not None:
        barridas += [(f["id"], float(f["reserva_usd"])) for f in cerradas]
    if db.execute("SELECT 1 AS x FROM redactor_reservas WHERE project_id = ? AND clave = ?", (project_id, clave)).fetchone():
        raise ErrorRedactor("reserva_repetida", "Esa reserva ya se tomó.")
    g = gasto_proyecto.gasto_total(db, project_id)
    if g["gastado_usd"] + g["reservado_usd"] + reserva_usd > tope + _EPS:
        raise ErrorLectura("tope_proyecto", f"Este proyecto llegó al tope de gasto de los agentes (USD {tope}). "
                                            "Avisale a quien administra el servidor.")
    reserva_id = uuid.uuid4().hex
    try:
        db.execute("INSERT INTO redactor_reservas (id, project_id, trabajo_id, clave, estado, reserva_usd, creado_por, creado_en) "
                   "VALUES (?, ?, ?, ?, 'en_curso', ?, ?, ?)", (reserva_id, project_id, trabajo_id, clave, float(reserva_usd), usuario, t))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorRedactor("reserva_en_curso", "Ya hay una reserva en curso en este proyecto.") from None
    return reserva_id


def reservas_de_tanda(db, project_id, trabajo_id, tanda_id) -> int:
    """Cuantas reservas se tomaron para una tanda (cada intento toma una): da el numero de la clave siguiente."""
    f = db.execute("SELECT COUNT(*) AS n FROM redactor_reservas WHERE project_id = ? AND trabajo_id = ? AND clave LIKE ?",
                   (project_id, trabajo_id, f"{trabajo_id}:{tanda_id}:%")).fetchone()
    return int(f["n"])


def reservas_abiertas(db, project_id, trabajo_id) -> list:
    return [(f["id"], float(f["reserva_usd"])) for f in db.execute(
        "SELECT id, reserva_usd FROM redactor_reservas WHERE project_id = ? AND trabajo_id = ? AND estado = 'en_curso'",
        (project_id, trabajo_id)).fetchall()]


def cerrar_reserva(db, reserva_id, *, estado: str, costo_usd: float, corrida_id=None) -> bool:
    if estado not in ("lista", "fallida") or isinstance(costo_usd, bool) or not isinstance(costo_usd, (int, float)) \
            or not math.isfinite(costo_usd) or costo_usd < 0:
        raise ValueError("cierre invalido")
    return db.execute("UPDATE redactor_reservas SET estado = ?, costo_usd = ?, corrida_id = ?, terminado_en = ? "
                      "WHERE id = ? AND estado = 'en_curso'", (estado, float(costo_usd), corrida_id, _ahora(), reserva_id)).rowcount == 1


def refrescar_reserva(db, reserva_id) -> None:
    """Una reserva de un trabajo vivo no vence: se renueva su fecha en cada intento al modelo."""
    db.execute("UPDATE redactor_reservas SET creado_en = ? WHERE id = ? AND estado = 'en_curso'", (_ahora(), reserva_id))
