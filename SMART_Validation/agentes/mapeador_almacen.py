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

from . import mapeador_modelo as mm
from .lector_lecturas import ErrorLectura, _es_violacion_unica, tope_usd  # noqa: F401  (tope_usd: mismo tope del proyecto)

AGENTE = "mapeador"
TIPOS_REV = ("inicio", "turno", "edicion", "confirmacion", "cierre", "reapertura", "deshacer")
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
    return _TABLA_OK


def crear_tabla(db) -> None:
    global _TABLA_OK
    db.executescript(_DDL)  # idempotente; el adaptador de Postgres traduce REAL a DOUBLE PRECISION
    try:
        db.execute("SELECT id FROM mapeador_revisiones LIMIT 0")
        db.execute("SELECT id FROM mapeador_turnos LIMIT 0")
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[MAPEADOR] las tablas no quedaron creadas ({type(e).__name__})")
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass


def _ahora() -> float:
    return datetime.now(timezone.utc).timestamp()


# ── revisiones ──────────────────────────────────────────────────────────────────────────────────────────────────
def rev_actual(db, project_id) -> int:
    f = db.execute("SELECT COALESCE(MAX(rev), 0) AS rev FROM mapeador_revisiones WHERE project_id = ?", (project_id,)).fetchone()
    return int(f["rev"]) if f is not None else 0


def leer_actual(db, project_id):
    """{rev, mapa, tipo, autor, creado_en} de la ultima revision, o None si todavia no hay mapa. Un mapa guardado que no
    tiene la forma esperada se trata como ilegible (ValueError): nunca se muestra ni se usa."""
    f = db.execute("SELECT rev, mapa_json, tipo, turno, autor, creado_en FROM mapeador_revisiones WHERE project_id = ? "
                   "ORDER BY rev DESC LIMIT 1", (project_id,)).fetchone()
    if f is None:
        return None
    mapa = json.loads(f["mapa_json"])
    if not mm.valido(mapa):
        raise ValueError("mapa ilegible")
    return {"rev": int(f["rev"]), "mapa": mapa, "tipo": f["tipo"], "turno": f["turno"], "autor": f["autor"],
            "creado_en": float(f["creado_en"])}


def leer_rev(db, project_id, rev):
    f = db.execute("SELECT rev, mapa_json, tipo, turno, autor, creado_en FROM mapeador_revisiones "
                   "WHERE project_id = ? AND rev = ?", (project_id, int(rev))).fetchone()
    if f is None:
        return None
    mapa = json.loads(f["mapa_json"])
    if not mm.valido(mapa):
        raise ValueError("mapa ilegible")
    return {"rev": int(f["rev"]), "mapa": mapa, "tipo": f["tipo"], "turno": f["turno"], "autor": f["autor"],
            "creado_en": float(f["creado_en"])}


def listar(db, project_id, limite=100) -> list:
    limite = max(1, min(int(limite), 500))
    filas = db.execute("SELECT rev, tipo, turno, autor, creado_en FROM mapeador_revisiones WHERE project_id = ? "
                       "ORDER BY rev DESC LIMIT ?", (project_id, limite)).fetchall()
    return [{"rev": int(f["rev"]), "tipo": f["tipo"], "turno": f["turno"], "autor": f["autor"],
             "creado_en": float(f["creado_en"])} for f in filas]


_GUARDAR = ("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en) "
            "SELECT ?, ?, ?, ?, ?, ?, ?, ? "
            "WHERE (SELECT COALESCE(MAX(rev), 0) FROM mapeador_revisiones WHERE project_id = ?) = ?")


def guardar(db, project_id, rev_esperada: int, mapa: dict, *, tipo: str, turno, autor: str) -> int | None:
    """Agrega la revision rev_esperada+1 solo si la vigente es rev_esperada (un unico INSERT condicional). Devuelve la
    revision nueva o None si otro guardado gano. En Postgres una violacion de unicidad aborta la transaccion: quien llama
    hace rollback (por eso se devuelve None tambien en ese caso)."""
    if tipo not in TIPOS_REV or not isinstance(rev_esperada, int) or isinstance(rev_esperada, bool) or rev_esperada < 0:
        raise ValueError("revision invalida")
    nueva = rev_esperada + 1
    try:
        cur = db.execute(_GUARDAR, (uuid.uuid4().hex, project_id, nueva, json.dumps(mapa, ensure_ascii=False, sort_keys=True),
                                    tipo, turno, autor, _ahora(), project_id, rev_esperada))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        return None
    return nueva if cur.rowcount == 1 else None


# ── costos y tope compartido ────────────────────────────────────────────────────────────────────────────────────
def costos(modelo: str, largo_mensaje: int) -> dict:
    """UNICA cuenta del estimado (para mostrar) y del techo (lo que se reserva) de un turno."""
    ent_est = int(largo_mensaje / config.CAR_POR_TOKEN_ESTIMADO) + config.TOKENS_SISTEMA_ESTIMADO
    ent_techo = int(largo_mensaje / config.CAR_POR_TOKEN_TECHO) + config.TOKENS_SISTEMA_TECHO
    return {"estimado_usd": config.costo_usd(modelo, ent_est, config.TOKENS_SALIDA_TIPICOS[AGENTE]),
            "techo_usd": INTENTOS_MAX * config.costo_usd(modelo, ent_techo, config.MAX_TOKENS_SALIDA[AGENTE])}


def _tabla_existe(db, nombre_sonda) -> bool:
    try:
        db.execute(nombre_sonda)
        return True
    except Exception:
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass
        return False


def gasto(db, project_id) -> dict:
    """Gasto del proyecto de TODOS los agentes: corridas registradas (agent_runs) + lo reservado en curso del lector y de
    Mapi + lo gastado por Mapi que no llego a registrarse como corrida. SQL literal (sin armarlo con texto variable)."""
    g = float(db.execute("SELECT COALESCE(SUM(costo_usd), 0) AS s FROM agent_runs WHERE project_id = ?", (project_id,)).fetchone()["s"])
    g += float(db.execute("SELECT COALESCE(SUM(COALESCE(costo_usd, 0)), 0) AS s FROM mapeador_turnos WHERE project_id = ? "
                          "AND estado <> 'en_curso' AND corrida_id IS NULL", (project_id,)).fetchone()["s"])
    r = float(db.execute("SELECT COALESCE(SUM(reserva_usd), 0) AS s FROM mapeador_turnos WHERE project_id = ? AND estado = 'en_curso'",
                         (project_id,)).fetchone()["s"])
    try:
        r += float(db.execute("SELECT COALESCE(SUM(reserva_usd), 0) AS s FROM lector_lecturas WHERE project_id = ? "
                              "AND estado = 'en_curso'", (project_id,)).fetchone()["s"])
    except Exception:
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass
    return {"gastado_usd": g, "reservado_usd": r}


def reservar(db, project_id, *, clave: str, reserva_usd: float, tope: float, usuario: str, ahora=None, barridas=None) -> str:
    """Toma el turno (cerrojo + reserva). Debe llamarse DENTRO de la transaccion serializada del proyecto. Cierra como
    fallidas (cobrando la reserva) las vencidas. Razones: turno_repetido, turno_en_curso, tope_proyecto."""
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
        db.execute("INSERT INTO mapeador_turnos (id, project_id, clave, estado, reserva_usd, creado_por, creado_en) "
                   "VALUES (?, ?, ?, 'en_curso', ?, ?, ?)", (turno_id, project_id, clave, float(reserva_usd), usuario, ahora))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorLectura("turno_en_curso", "Ya hay un turno de Mapi en curso en este proyecto. Esperá a que termine.") from None
    return turno_id


def en_curso(db, project_id, ahora=None) -> bool:
    ahora = _ahora() if ahora is None else float(ahora)
    return db.execute("SELECT 1 AS x FROM mapeador_turnos WHERE project_id = ? AND estado = 'en_curso' AND creado_en >= ?",
                      (project_id, ahora - VENCE_EN_CURSO_S)).fetchone() is not None


def cerrar_turno(db, turno_id, *, estado: str, costo_usd: float, corrida_id=None) -> bool:
    if estado not in ("lista", "fallida") or isinstance(costo_usd, bool) or not math.isfinite(costo_usd) or costo_usd < 0:
        raise ValueError("cierre invalido")
    cur = db.execute("UPDATE mapeador_turnos SET estado = ?, costo_usd = ?, corrida_id = ?, terminado_en = ? "
                     "WHERE id = ? AND estado = 'en_curso'", (estado, float(costo_usd), corrida_id, _ahora(), turno_id))
    return cur.rowcount == 1
