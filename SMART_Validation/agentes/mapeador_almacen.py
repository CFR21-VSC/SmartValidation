"""Almacen del mapa de proceso de Mapi: revisiones solo-agregar (mapeador_revisiones) y libro de turnos (mapeador_turnos).

Recibe la conexion de server._get_db() (sqlite3 o adaptador de Postgres, filas dict): marcadores "?", columnas por nombre.
Nunca borra ni modifica una revision. El libro de turnos es a la vez cerrojo (un turno en curso por proyecto, indice
unico parcial), idempotencia (clave por proyecto) y reserva del tope de gasto compartido con los demas agentes.
"""
import json
import math
import re
import uuid
from datetime import datetime, timezone

from agentes import config

from . import gasto_proyecto
from . import mapeador_modelo as mm
from .lector_lecturas import ErrorLectura, _es_violacion_unica, tope_usd  # noqa: F401  (tope_usd: mismo tope del proyecto)

AGENTE = "mapeador"
TIPOS_REV = ("inicio", "turno", "edicion", "confirmacion", "cierre", "reapertura", "deshacer", "restauracion", "cambio", "sugerencia", "tramo")
VENCE_EN_CURSO_S, INTENTOS_MAX = 900, 2
_EPS = 1e-9
RE_CLAVE = re.compile(r"[0-9a-f]{32}", re.ASCII)

_DDL = """CREATE TABLE IF NOT EXISTS mapeador_revisiones (
    id         TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    rev        INTEGER NOT NULL,
    mapa_json  TEXT NOT NULL,
    tipo       TEXT NOT NULL,
    turno      INTEGER,
    autor      TEXT NOT NULL,
    creado_en  REAL NOT NULL,
    UNIQUE(project_id, rev)
);
CREATE TABLE IF NOT EXISTS mapeador_turnos (
    id           TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    clave        TEXT NOT NULL,
    estado       TEXT NOT NULL,
    reserva_usd  REAL NOT NULL,
    costo_usd    REAL,
    corrida_id   TEXT,
    creado_por   TEXT NOT NULL,
    creado_en    REAL NOT NULL,
    terminado_en REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_mapeador_turno_clave ON mapeador_turnos(project_id, clave);
CREATE UNIQUE INDEX IF NOT EXISTS uq_mapeador_turno_en_curso ON mapeador_turnos(project_id) WHERE estado = 'en_curso'"""

_TABLA_OK = True


def tabla_disponible() -> bool:
    """Las tablas de revisiones y turnos y las de procesos (el guardado las consulta) quedaron creadas."""
    from . import mapeador_procesos   # import tardio: mapeador_procesos importa este modulo
    return _TABLA_OK and mapeador_procesos.tabla_disponible()


def _sondear(db, tabla: str) -> bool:
    """True si la tabla tiene la columna `proceso` (sondeo que anda igual en SQLite y Postgres). Nombres constantes."""
    try:
        if tabla == "mapeador_revisiones":
            db.execute("SELECT proceso FROM mapeador_revisiones LIMIT 0")
        else:
            db.execute("SELECT proceso FROM mapeador_turnos LIMIT 0")
        return True
    except Exception:
        return False


def crear_base(db) -> None:
    """Revisiones y turnos (con la columna `proceso`, default PR1: las filas viejas quedan en PR1 sin reescribirse). Aditivo e
    idempotente. SQL literal: la guardia de SQL de las pruebas no admite armarlo con texto variable."""
    global _TABLA_OK
    db.executescript(_DDL)  # idempotente; el adaptador de Postgres traduce REAL a DOUBLE PRECISION
    if not _sondear(db, "mapeador_revisiones"):
        try:
            db.execute("ALTER TABLE mapeador_revisiones ADD COLUMN proceso TEXT NOT NULL DEFAULT 'PR1'")
        except Exception:
            pass
    if not _sondear(db, "mapeador_turnos"):
        try:
            db.execute("ALTER TABLE mapeador_turnos ADD COLUMN proceso TEXT NOT NULL DEFAULT 'PR1'")
        except Exception:
            pass
    try:
        db.execute("CREATE INDEX IF NOT EXISTS idx_mapeador_rev_proceso ON mapeador_revisiones(project_id, proceso, rev)")
        db.execute("SELECT id, proceso FROM mapeador_revisiones LIMIT 0")
        db.execute("SELECT id, proceso FROM mapeador_turnos LIMIT 0")
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[MAPEADOR] las tablas no quedaron creadas ({type(e).__name__})")
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass


def crear_tabla(db) -> None:
    """Revisiones, turnos y, a continuacion, las tablas de procesos (el guardado las consulta: van siempre juntas)."""
    crear_base(db)
    from . import mapeador_procesos   # import tardio: mapeador_procesos importa este modulo
    mapeador_procesos.crear_tabla(db)


def _ahora() -> float:
    return datetime.now(timezone.utc).timestamp()


# ── revisiones ──────────────────────────────────────────────────────────────────────────────────────────────────
# `rev` es un contador del PROYECTO (UNIQUE(project_id, rev)): la vigente de un proceso es la de mayor `rev` con ese `proceso`
# y sus numeros pueden tener saltos. Todas las funciones reciben `proceso` por nombre, con PR1 por defecto: los redactores
# (que llaman sin `proceso`) siguen leyendo solo PR1.
PRIMERO = "PR1"
_RE_PROCESO = re.compile(r"PR[1-9][0-9]{0,2}", re.ASCII)


def _proceso(proceso) -> str:
    if not isinstance(proceso, str) or _RE_PROCESO.fullmatch(proceso) is None:
        raise ValueError("proceso invalido")
    return proceso


def rev_actual(db, project_id, *, proceso=PRIMERO) -> int:
    f = db.execute("SELECT COALESCE(MAX(rev), 0) AS rev FROM mapeador_revisiones WHERE project_id = ? AND proceso = ?",
                   (project_id, _proceso(proceso))).fetchone()
    return int(f["rev"]) if f is not None else 0


def _revision(f) -> dict:
    """Fila -> {rev, mapa, tipo, turno, autor, creado_en}. Un mapa guardado que no tiene la forma esperada es ilegible
    (ValueError): nunca se muestra ni se usa."""
    mapa = json.loads(f["mapa_json"])
    if not mm.valido(mapa):
        raise ValueError("mapa ilegible")
    mapa["sig_id"] = mm.sig_id_seguro(mapa)      # mapas viejos: el siguiente id nunca coincide con uno usado (no se escribe)
    return {"rev": int(f["rev"]), "mapa": mapa, "tipo": f["tipo"], "turno": f["turno"], "autor": f["autor"],
            "creado_en": float(f["creado_en"])}


def leer_actual(db, project_id, *, proceso=PRIMERO):
    """{rev, mapa, tipo, autor, creado_en} de la ultima revision del proceso, o None si todavia no hay mapa."""
    f = db.execute("SELECT rev, mapa_json, tipo, turno, autor, creado_en FROM mapeador_revisiones WHERE project_id = ? AND proceso = ? "
                   "ORDER BY rev DESC LIMIT 1", (project_id, _proceso(proceso))).fetchone()
    return None if f is None else _revision(f)


def leer_rev(db, project_id, rev, *, proceso=PRIMERO):
    """La revision `rev` solo si es de ese proceso: no se lee ni se restaura la de otro."""
    f = db.execute("SELECT rev, mapa_json, tipo, turno, autor, creado_en FROM mapeador_revisiones "
                   "WHERE project_id = ? AND proceso = ? AND rev = ?", (project_id, _proceso(proceso), int(rev))).fetchone()
    return None if f is None else _revision(f)


def leer_anterior(db, project_id, rev, *, proceso=PRIMERO):
    """La mayor revision del proceso menor que `rev` (para «deshacer»), o None."""
    f = db.execute("SELECT rev, mapa_json, tipo, turno, autor, creado_en FROM mapeador_revisiones "
                   "WHERE project_id = ? AND proceso = ? AND rev < ? ORDER BY rev DESC LIMIT 1",
                   (project_id, _proceso(proceso), int(rev))).fetchone()
    return None if f is None else _revision(f)


def leer_actuales(db, project_id, ilegibles=None) -> dict:
    """{codigo: {rev, mapa, tipo, turno, autor, creado_en}} con la vigente de cada proceso, en una sola consulta (la lista de
    decenas de procesos no hace una consulta por proceso). Un mapa ilegible deja la clave ausente y, si se pasa una lista,
    se anota ahi su codigo."""
    filas = db.execute("SELECT r.proceso, r.rev, r.mapa_json, r.tipo, r.turno, r.autor, r.creado_en FROM mapeador_revisiones r "
                       "JOIN (SELECT proceso, MAX(rev) AS rev FROM mapeador_revisiones WHERE project_id = ? GROUP BY proceso) v "
                       "ON v.proceso = r.proceso AND v.rev = r.rev WHERE r.project_id = ?", (project_id, project_id)).fetchall()
    salida = {}
    for f in filas:
        try:
            salida[f["proceso"]] = _revision(f)
        except (ValueError, TypeError):
            if ilegibles is not None:
                ilegibles.append(f["proceso"])
    return salida


def listar(db, project_id, limite=100, *, proceso=PRIMERO) -> list:
    limite = max(1, min(int(limite), 500))
    filas = db.execute("SELECT rev, tipo, turno, autor, creado_en FROM mapeador_revisiones WHERE project_id = ? AND proceso = ? "
                       "ORDER BY rev DESC LIMIT ?", (project_id, _proceso(proceso), limite)).fetchall()
    return [{"rev": int(f["rev"]), "tipo": f["tipo"], "turno": f["turno"], "autor": f["autor"],
             "creado_en": float(f["creado_en"])} for f in filas]


# Un solo INSERT condicional: (a) la vigente del proceso es rev_esperada, (b) el proceso se puede escribir (esta activo; PR1 sin
# fila es el de un proyecto anterior a la lista y tambien se escribe) y (c) toma el siguiente numero libre del proyecto.
_GUARDAR = ("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en, proceso) "
            "SELECT ?, ?, (SELECT COALESCE(MAX(rev), 0) + 1 FROM mapeador_revisiones WHERE project_id = ?), ?, ?, ?, ?, ?, ? "
            "WHERE (SELECT COALESCE(MAX(rev), 0) FROM mapeador_revisiones WHERE project_id = ? AND proceso = ?) = ? "
            "AND (EXISTS (SELECT 1 FROM mapeador_procesos WHERE project_id = ? AND codigo = ? AND estado = 'activo') "
            "OR (? = 'PR1' AND NOT EXISTS (SELECT 1 FROM mapeador_procesos WHERE project_id = ? AND codigo = 'PR1'))) "
            "RETURNING rev")


def _rollback(db) -> None:
    try:
        db.execute("ROLLBACK")
    except Exception:
        pass


def guardar(db, project_id, rev_esperada: int, mapa: dict, *, tipo: str, turno, autor: str, proceso=PRIMERO) -> int | None:
    """Agrega una revision del proceso solo si su vigente es rev_esperada y el proceso esta activo. Devuelve el numero nuevo
    (el siguiente del proyecto: puede tener saltos) o None si otro guardado gano o el proceso no se puede escribir.
    Si dos procesos toman el mismo numero a la vez gana uno por la unicidad; el otro hace rollback (en Postgres la violacion
    aborta la transaccion) y reintenta UNA vez; si vuelve a perder devuelve None."""
    if tipo not in TIPOS_REV or not isinstance(rev_esperada, int) or isinstance(rev_esperada, bool) or rev_esperada < 0:
        raise ValueError("revision invalida")
    proceso = _proceso(proceso)
    mapa_json = json.dumps(mapa, ensure_ascii=False, sort_keys=True)
    for intento in (1, 2):
        try:
            cur = db.execute(_GUARDAR, (uuid.uuid4().hex, project_id, project_id, mapa_json, tipo, turno, autor, _ahora(), proceso,
                                        project_id, proceso, rev_esperada, project_id, proceso, proceso, project_id))
        except Exception as exc:
            if not _es_violacion_unica(exc):
                raise
            _rollback(db)
            continue
        f = cur.fetchone()
        return int(f["rev"]) if f is not None else None
    return None


# ── costos y tope compartido ────────────────────────────────────────────────────────────────────────────────────
def costos(modelo: str, largo_mensaje: int) -> dict:
    """UNICA cuenta del estimado (para mostrar) y del techo (lo que se reserva) de un turno."""
    ent_est = int(largo_mensaje / config.CAR_POR_TOKEN_ESTIMADO) + config.TOKENS_SISTEMA_ESTIMADO
    ent_techo = int(largo_mensaje / config.CAR_POR_TOKEN_TECHO) + config.TOKENS_SISTEMA_TECHO
    return {"estimado_usd": config.costo_usd(modelo, ent_est, config.TOKENS_SALIDA_TIPICOS[AGENTE]),
            "techo_usd": INTENTOS_MAX * config.costo_usd(modelo, ent_techo, config.MAX_TOKENS_SALIDA[AGENTE])}


def gasto(db, project_id) -> dict:
    """Gasto del proyecto de todos los agentes (ver gasto_proyecto)."""
    return gasto_proyecto.gasto_total(db, project_id)


def reservar(db, project_id, *, clave: str, reserva_usd: float, tope: float, usuario: str, ahora=None, barridas=None,
             proceso=PRIMERO) -> str:
    """Toma el turno (cerrojo + reserva). Debe llamarse DENTRO de la transaccion serializada del proyecto. Cierra como
    fallidas (cobrando la reserva) las vencidas. Razones: turno_repetido, turno_en_curso, tope_proyecto. El cerrojo es del
    PROYECTO (un turno en curso aunque sea de otro proceso); `proceso` queda en el registro. Que el proceso este activo lo
    verifica quien llama (mapeador_procesos.exigir_activo) dentro de la misma transaccion."""
    proceso = _proceso(proceso)
    if isinstance(reserva_usd, bool) or not isinstance(reserva_usd, (int, float)) or not math.isfinite(reserva_usd) or reserva_usd <= 0:
        raise ValueError("reserva invalida")
    ahora = _ahora() if ahora is None else float(ahora)
    cerradas = db.execute("UPDATE mapeador_turnos SET estado = 'fallida', costo_usd = reserva_usd, terminado_en = ? "
                          "WHERE project_id = ? AND estado = 'en_curso' AND creado_en < ? RETURNING id, reserva_usd",
                          (ahora, project_id, ahora - VENCE_EN_CURSO_S)).fetchall()
    if barridas is not None:
        barridas += [(f["id"], float(f["reserva_usd"])) for f in cerradas]
    if db.execute("SELECT 1 AS x FROM mapeador_turnos WHERE project_id = ? AND clave = ?", (project_id, clave)).fetchone():
        raise ErrorLectura("turno_repetido", "Ese turno ya se envió.")
    g = gasto(db, project_id)
    if g["gastado_usd"] + g["reservado_usd"] + reserva_usd > tope + _EPS:
        raise ErrorLectura("tope_proyecto", f"Este proyecto llegó al tope de gasto de los agentes (USD {tope}). "
                                            "Avisale a quien administra el servidor.")
    turno_id = uuid.uuid4().hex
    try:
        db.execute("INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, creado_por, creado_en, proceso) "
                   "VALUES (?, ?, ?, 'en_curso', ?, ?, ?, ?)", (turno_id, project_id, clave, float(reserva_usd), usuario, ahora, proceso))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorLectura("turno_en_curso", "Ya hay un turno de Mapi en curso en este proyecto. Esperá a que termine.") from None
    return turno_id


def en_curso(db, project_id, ahora=None, *, proceso=None) -> bool:
    """Hay un turno en curso (no vencido) en el proyecto; con `proceso`, solo si es de ese proceso."""
    ahora = _ahora() if ahora is None else float(ahora)
    if proceso is None:
        return db.execute("SELECT 1 AS x FROM mapeador_turnos WHERE project_id = ? AND estado = 'en_curso' AND creado_en >= ?",
                          (project_id, ahora - VENCE_EN_CURSO_S)).fetchone() is not None
    return db.execute("SELECT 1 AS x FROM mapeador_turnos WHERE project_id = ? AND proceso = ? AND estado = 'en_curso' "
                      "AND creado_en >= ?", (project_id, _proceso(proceso), ahora - VENCE_EN_CURSO_S)).fetchone() is not None


def procesos_en_curso(db, project_id, ahora=None) -> set:
    """Codigos de los procesos con un turno en curso (no vencido), en una sola consulta."""
    ahora = _ahora() if ahora is None else float(ahora)
    return {f["proceso"] for f in db.execute("SELECT proceso FROM mapeador_turnos WHERE project_id = ? AND estado = 'en_curso' "
                                             "AND creado_en >= ?", (project_id, ahora - VENCE_EN_CURSO_S)).fetchall()}


def cerrar_turno(db, turno_id, *, estado: str, costo_usd: float, corrida_id=None) -> bool:
    if estado not in ("lista", "fallida") or isinstance(costo_usd, bool) or not math.isfinite(costo_usd) or costo_usd < 0:
        raise ValueError("cierre invalido")
    cur = db.execute("UPDATE mapeador_turnos SET estado = ?, costo_usd = ?, corrida_id = ?, terminado_en = ? "
                     "WHERE id = ? AND estado = 'en_curso'", (estado, float(costo_usd), corrida_id, _ahora(), turno_id))
    return cur.rowcount == 1
