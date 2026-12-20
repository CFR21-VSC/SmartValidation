"""Almacen del redactor de URS: trabajos (cola y avance), propuesta de requisitos, decisiones de la persona y libro de reservas.

Recibe la conexion que devuelve server._get_db() (sqlite3 o el adaptador de Postgres, con filas dict): marcadores "?", columnas
leidas por nombre. Tres tablas aditivas:
  redactor_urs_trabajos    un trabajo por (proyecto, fuentes, versiones, modelo, modo); estado, avance por tanda y costo. Un solo
                           trabajo ACTIVO (en_cola o en_curso) por proyecto: lo garantiza un indice unico parcial.
  redactor_urs_propuestas  los requisitos verificados de cada tanda y lo que la persona decide de cada uno.
  redactor_urs_reservas    libro de reservas del tope de gasto compartido (se suma en gasto_proyecto.gasto_total).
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

AGENTE = "redactor_urs"
ESTADOS = ("en_cola", "en_curso", "listo", "parcial", "tope", "error", "cancelado")
ACTIVOS = ("en_cola", "en_curso")
CONTINUABLES = ("parcial", "tope", "error")
DECISIONES = ("aceptar", "editar", "descartar", "fuera_alcance", "pendiente")
ESTADOS_PROPUESTA = ("propuesto", "aceptado", "editado", "descartado", "fuera_alcance")
MODOS = ("nuevo", "agregar")
TIPOS = ("M", "D")
CRITICIDADES = ("CRITICO", "ALTO", "MEDIO")
VENCE_EN_CURSO_S = 3600            # un trabajo en_curso sin latido en una hora se da por colgado
VENCE_RESERVA_S = 900              # una reserva abierta sin renovarse en 15 minutos se cierra cobrando la reserva
TEXTO_MIN, TEXTO_MAX = 20, 300
LIMITE_MAX, LIMITE_DEFECTO = 200, 100
MAX_LISTA = 20
_EPS = 1e-9
RE_ID = re.compile(r"[0-9a-f]{32}", re.ASCII)
_RE_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")

_DDL = """CREATE TABLE IF NOT EXISTS redactor_urs_trabajos (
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

_COLUMNAS = ("id, project_id, clave, huella_fuentes, modo, base_rev, modelo, versiones_json, estado, plan_json, tandas_total, "
             "tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, error_codigo, progreso_json, descartados_json, "
             "creado_por, creado_en, actualizado_en, terminado_en, duenio, reanudado_por, guardado_en, guardado_rev")
_COLUMNAS_PROP = ("id, trabajo_id, tanda, orden, clase, grupo, texto, origenes_json, tipo_propuesto, criticidad_propuesta, "
                  "criticidad_hlra, tema, nota_ref, estado, texto_editado, tipo_confirmado, criticidad_confirmada, decidido_por, "
                  "decidido_en, urs_id")


class ErrorRedactor(Exception):
    """El mensaje nunca repite texto recibido. `razon` es un codigo cerrado; `estado` el HTTP que le corresponde."""

    def __init__(self, razon: str, mensaje: str, *, estado: int = 409, **extra):
        super().__init__(mensaje)
        self.razon, self.mensaje, self.estado, self.extra = razon, mensaje, estado, extra


_TABLA_OK = True


def tabla_disponible() -> bool:
    return _TABLA_OK


def crear_tablas(db) -> None:
    global _TABLA_OK
    db.executescript(_DDL)   # idempotente; el adaptador de Postgres traduce REAL a DOUBLE PRECISION
    try:
        for t in ("redactor_urs_trabajos", "redactor_urs_propuestas", "redactor_urs_reservas"):
            db.execute(f"SELECT 1 FROM {t} LIMIT 0")   # nombres constantes de arriba
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[REDACTOR-URS] las tablas no quedaron creadas ({type(e).__name__})")
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass


def _ahora() -> float:
    return datetime.now(timezone.utc).timestamp()


# ── Trabajos ────────────────────────────────────────────────────────────────

def _fila(f) -> dict:
    return {"id": f["id"], "project_id": f["project_id"], "clave": f["clave"], "huella_fuentes": f["huella_fuentes"],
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
            "guardado_rev": None if f["guardado_rev"] is None else int(f["guardado_rev"])}


def usuario_de(trabajo: dict) -> str:
    """Quien responde por lo que gasta el trabajador ahora: quien reanudo (si hubo) o quien lo creo."""
    return trabajo.get("reanudado_por") or trabajo["creado_por"]


def crear(db, project_id, *, clave: str, huella_fuentes: str, modo: str, base_rev, modelo: str, versiones: dict, plan: list,
          estimado_usd: float, techo_usd: float, usuario: str) -> str:
    """Alta en_cola. Violacion de unicidad (ya hay uno activo del proyecto) -> ErrorRedactor('trabajo_en_curso'); en Postgres
    quien llama debe hacer rollback."""
    if modo not in MODOS:
        raise ValueError("modo")
    trabajo_id = uuid.uuid4().hex
    t = _ahora()
    try:
        db.execute(
            "INSERT INTO redactor_urs_trabajos (id, project_id, clave, huella_fuentes, modo, base_rev, modelo, versiones_json, "
            "estado, plan_json, tandas_total, tandas_hechas, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, "
            "descartados_json, creado_por, creado_en, actualizado_en) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'en_cola', ?, ?, 0, ?, ?, 0, 0, '[]', '{}', ?, ?, ?)",
            (trabajo_id, project_id, clave, huella_fuentes, modo, base_rev, modelo,
             json.dumps(versiones, sort_keys=True, ensure_ascii=True), json.dumps(plan, ensure_ascii=False, sort_keys=True),
             len(plan), float(estimado_usd), float(techo_usd), usuario, t, t))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorRedactor("trabajo_en_curso", "Ya hay un trabajo de redacción en marcha para este proyecto.") from None
    return trabajo_id


def obtener(db, project_id, trabajo_id):
    if not isinstance(trabajo_id, str) or RE_ID.fullmatch(trabajo_id) is None:
        return None
    f = db.execute(f"SELECT {_COLUMNAS} FROM redactor_urs_trabajos WHERE id = ? AND project_id = ?", (trabajo_id, project_id)).fetchone()
    return None if f is None else _fila(f)


def _obtener_por_id(db, trabajo_id):
    f = db.execute(f"SELECT {_COLUMNAS} FROM redactor_urs_trabajos WHERE id = ?", (trabajo_id,)).fetchone()
    return None if f is None else _fila(f)


def listar(db, project_id, limite=MAX_LISTA) -> list:
    limite = max(1, min(int(limite), 100))
    return [_fila(f) for f in db.execute(
        f"SELECT {_COLUMNAS} FROM redactor_urs_trabajos WHERE project_id = ? ORDER BY creado_en DESC, id DESC LIMIT ?",
        (project_id, limite)).fetchall()]


def buscar_por_clave(db, project_id, clave: str, estados: tuple):
    marcas = ", ".join("?" for _ in estados)
    f = db.execute(f"SELECT {_COLUMNAS} FROM redactor_urs_trabajos WHERE project_id = ? AND clave = ? AND estado IN ({marcas}) "
                   "ORDER BY creado_en DESC, id DESC LIMIT 1", (project_id, clave) + tuple(estados)).fetchone()
    return None if f is None else _fila(f)


def reencolar(db, project_id, trabajo_id, usuario=None, techo_usd=None) -> bool:
    """parcial/tope/error -> en_cola (reanudar). False si ya no estaba en ese estado; violacion de unicidad si hay otro activo."""
    try:
        cur = db.execute(
            "UPDATE redactor_urs_trabajos SET estado = 'en_cola', cancelar = 0, error_codigo = NULL, terminado_en = NULL, "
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
    return db.execute("UPDATE redactor_urs_trabajos SET estado = 'parcial', terminado_en = ?, actualizado_en = ? "
                      "WHERE id = ? AND project_id = ? AND estado = 'en_cola'", (t, t, trabajo_id, project_id)).rowcount == 1


def pedir_cancelacion(db, project_id, trabajo_id):
    """en_cola -> cancelado de una vez; en_curso -> marca para que el trabajador pare al terminar la tanda. Devuelve
    'cancelado', 'cancelando' o None si no estaba activo."""
    t = _ahora()
    if db.execute("UPDATE redactor_urs_trabajos SET estado = 'cancelado', terminado_en = ?, actualizado_en = ? "
                  "WHERE id = ? AND project_id = ? AND estado = 'en_cola'", (t, t, trabajo_id, project_id)).rowcount == 1:
        return "cancelado"
    if db.execute("UPDATE redactor_urs_trabajos SET cancelar = 1, actualizado_en = ? "
                  "WHERE id = ? AND project_id = ? AND estado = 'en_curso'", (t, trabajo_id, project_id)).rowcount == 1:
        return "cancelando"
    return None


def vencer_colgados(db, ahora_t=None) -> list:
    """Un en_curso cuyo ultimo latido es de hace mas de VENCE_EN_CURSO_S se da por colgado: pasa a parcial ('colgado') y la
    cola sigue. Devuelve [(id, project_id)]."""
    t = _ahora() if ahora_t is None else ahora_t
    filas = db.execute("UPDATE redactor_urs_trabajos SET estado = 'parcial', error_codigo = 'colgado', cancelar = 0, duenio = NULL, "
                       "terminado_en = ?, actualizado_en = ? WHERE estado = 'en_curso' AND actualizado_en < ? "
                       "RETURNING id, project_id", (t, t, t - VENCE_EN_CURSO_S)).fetchall()
    return [(f["id"], f["project_id"]) for f in filas]


def tomar_siguiente(db, duenio=None):
    """Pasa el mas viejo en_cola a en_curso (marcandolo con el token `duenio`) si no hay otro en_curso en todo el servidor. Una
    sola sentencia atomica. Antes libera a los colgados. Devuelve el trabajo o None."""
    t = _ahora()
    vencer_colgados(db, t)
    f = db.execute(
        "UPDATE redactor_urs_trabajos SET estado = 'en_curso', duenio = ?, actualizado_en = ? WHERE id = ("
        "SELECT id FROM redactor_urs_trabajos WHERE estado = 'en_cola' ORDER BY creado_en, id LIMIT 1) "
        "AND estado = 'en_cola' AND NOT EXISTS (SELECT 1 FROM redactor_urs_trabajos WHERE estado = 'en_curso') "
        "RETURNING id", (duenio, t)).fetchone()
    return None if f is None else _obtener_por_id(db, f["id"])


def en_curso_de(db, duenio: str) -> list:
    """Los en_curso que marco este trabajador (si esta ocioso, son restos de un cierre que fallo)."""
    return [_obtener_por_id(db, f["id"]) for f in db.execute(
        "SELECT id FROM redactor_urs_trabajos WHERE estado = 'en_curso' AND duenio = ?", (duenio,)).fetchall()]


def latido(db, trabajo_id, duenio=None) -> bool:
    return db.execute("UPDATE redactor_urs_trabajos SET actualizado_en = ? WHERE id = ? AND estado = 'en_curso' "
                      "AND (? IS NULL OR duenio = ?)", (_ahora(), trabajo_id, duenio, duenio)).rowcount == 1


def situacion(db, trabajo_id, duenio=None) -> str:
    """'sigo', 'cancelar' (la persona lo pidio) o 'perdido' (la fila ya no esta en_curso o ya no es de este trabajador: hay que
    dejar de gastar y de escribir)."""
    f = db.execute("SELECT cancelar, estado, duenio FROM redactor_urs_trabajos WHERE id = ?", (trabajo_id,)).fetchone()
    if f is None or f["estado"] != "en_curso" or (duenio is not None and f["duenio"] != duenio):
        return "perdido"
    return "cancelar" if bool(int(f["cancelar"])) else "sigo"


def guardar_avance(db, trabajo_id, *, tandas_hechas: int, gastado_usd: float, progreso: list, descartados: dict, duenio=None) -> bool:
    """Guarda el avance solo si la fila sigue en_curso (y es de este trabajador). False = hay que dejar de trabajar."""
    return db.execute(
        "UPDATE redactor_urs_trabajos SET tandas_hechas = ?, gastado_usd = ?, progreso_json = ?, descartados_json = ?, "
        "actualizado_en = ? WHERE id = ? AND estado = 'en_curso' AND (? IS NULL OR duenio = ?)",
        (int(tandas_hechas), float(gastado_usd), json.dumps(progreso, ensure_ascii=False), json.dumps(descartados, sort_keys=True),
         _ahora(), trabajo_id, duenio, duenio)).rowcount == 1


def finalizar(db, trabajo_id, *, estado: str, error_codigo, gastado_usd: float, duenio=None) -> bool:
    """en_curso -> estado final. False si ya no estaba en_curso (o no era de este trabajador)."""
    if estado not in ("listo", "parcial", "tope", "error", "cancelado"):
        raise ValueError("estado")
    t = _ahora()
    return db.execute(
        "UPDATE redactor_urs_trabajos SET estado = ?, error_codigo = ?, gastado_usd = ?, terminado_en = ?, actualizado_en = ?, "
        "cancelar = 0, duenio = NULL WHERE id = ? AND estado = 'en_curso' AND (? IS NULL OR duenio = ?)",
        (estado, error_codigo, float(gastado_usd), t, t, trabajo_id, duenio, duenio)).rowcount == 1


def recuperar_al_arrancar(db) -> list:
    """Tras un reinicio, lo que quedo en_curso o en_cola pasa a parcial (se puede continuar; no se relanza solo), salvo lo que ya
    tenia pedida la cancelacion. Las reservas abiertas se cierran cobrando la reserva entera (el llamado pudo haberse cursado).
    Devuelve [(id, project_id)] de lo tocado."""
    t = _ahora()
    tocados = db.execute(
        "UPDATE redactor_urs_trabajos SET estado = CASE WHEN cancelar = 1 THEN 'cancelado' ELSE 'parcial' END, "
        "error_codigo = CASE WHEN cancelar = 1 THEN NULL ELSE 'reinicio' END, cancelar = 0, duenio = NULL, terminado_en = ?, "
        "actualizado_en = ? WHERE estado IN ('en_curso', 'en_cola') RETURNING id, project_id", (t, t)).fetchall()
    db.execute("UPDATE redactor_urs_reservas SET estado = 'fallida', costo_usd = reserva_usd, terminado_en = ? WHERE estado = 'en_curso'", (t,))
    return [(f["id"], f["project_id"]) for f in tocados]


# ── Propuesta ───────────────────────────────────────────────────────────────

def agregar_propuestas(db, trabajo_id, project_id, tanda_id: str, requisitos: list, duenio=None) -> bool:
    """Guarda los requisitos verificados de una tanda, solo si el trabajo sigue en_curso, es de este trabajador y es de este
    proyecto. Reemplaza lo que esa tanda hubiera dejado a medias antes (nunca hay decisiones sobre un trabajo en curso)."""
    f = db.execute("SELECT estado, duenio, project_id FROM redactor_urs_trabajos WHERE id = ?", (trabajo_id,)).fetchone()
    if f is None or f["estado"] != "en_curso" or f["project_id"] != project_id or (duenio is not None and f["duenio"] != duenio):
        return False
    db.execute("DELETE FROM redactor_urs_propuestas WHERE trabajo_id = ? AND tanda = ? AND estado = 'propuesto'", (trabajo_id, tanda_id))
    for orden, r in enumerate(requisitos):
        crit = r["criticidad_propuesta"]
        db.execute(
            "INSERT INTO redactor_urs_propuestas (id, trabajo_id, project_id, tanda, orden, clase, grupo, texto, origenes_json, "
            "tipo_propuesto, criticidad_propuesta, criticidad_hlra, tema, nota_ref, estado) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'propuesto')",
            (uuid.uuid4().hex, trabajo_id, project_id, tanda_id, orden, r["clase"], r["grupo"], r["texto"],
             json.dumps(r["origenes"], ensure_ascii=False, sort_keys=True), r["tipo_propuesto"], crit, r.get("criticidad_hlra"),
             r.get("tema") or "ninguno", r.get("nota_ref") or ""))
    return True


def _propuesta_fila(f) -> dict:
    editado = f["texto_editado"]
    return {"id": f["id"], "tanda": f["tanda"], "orden": int(f["orden"]), "clase": f["clase"], "grupo": f["grupo"],
            "texto": editado if editado else f["texto"], "texto_original": f["texto"], "editado": bool(editado),
            "origenes": json.loads(f["origenes_json"]), "tipo_propuesto": f["tipo_propuesto"],
            "criticidad_propuesta": f["criticidad_propuesta"], "criticidad_hlra": f["criticidad_hlra"],
            "criticidad_origen": "hlra" if f["criticidad_hlra"] else "agente", "tema": f["tema"], "nota_ref": f["nota_ref"],
            "estado": f["estado"], "tipo_confirmado": f["tipo_confirmado"], "criticidad_confirmada": f["criticidad_confirmada"],
            "decidido_por": f["decidido_por"], "decidido_en": None if f["decidido_en"] is None else float(f["decidido_en"]),
            "urs_id": f["urs_id"]}


def filas_de(db, trabajo_id) -> list:
    """Todas las filas de la propuesta (en orden de tanda y orden), sin paginar: la usan el guardado y la cobertura."""
    return [_propuesta_fila(f) for f in db.execute(
        f"SELECT {_COLUMNAS_PROP} FROM redactor_urs_propuestas WHERE trabajo_id = ? ORDER BY tanda, orden", (trabajo_id,)).fetchall()]


def propuesta(db, project_id, trabajo_id, *, grupo=None, tanda=None, desde=0, limite=LIMITE_DEFECTO) -> dict:
    """Pagina de filas (en orden de tanda) y conteos por grupo y por estado, mas lo pendiente de confirmar. Filtra por grupo o
    por tanda (la ruta usa la tanda: el nombre de un grupo es texto del manual y no viaja en la URL)."""
    desde, limite = max(0, int(desde)), max(1, min(int(limite), LIMITE_MAX))
    if db.execute("SELECT 1 AS x FROM redactor_urs_trabajos WHERE id = ? AND project_id = ?", (trabajo_id, project_id)).fetchone() is None:
        return {"filas": [], "total": 0, "total_filtrado": 0, "desde": desde, "limite": limite, "grupos": [], "estados": {},
                "pendientes": {"sin_tipo": 0, "sin_criticidad": 0, "sin_decidir": 0}}
    todas = filas_de(db, trabajo_id)
    grupos, orden_grupos, estados = {}, [], {e: 0 for e in ESTADOS_PROPUESTA}
    for r in todas:
        g = grupos.get(r["grupo"])
        if g is None:
            g = grupos[r["grupo"]] = {"grupo": r["grupo"], "clase": r["clase"], "tandas": [], "total": 0,
                                      "por_estado": {e: 0 for e in ESTADOS_PROPUESTA}, "pendientes": 0}
            orden_grupos.append(r["grupo"])
        if r["tanda"] not in g["tandas"]:
            g["tandas"].append(r["tanda"])
        g["total"] += 1
        g["por_estado"][r["estado"]] += 1
        estados[r["estado"]] += 1
        if r["estado"] != "descartado" and (r["estado"] == "propuesto" or not r["tipo_confirmado"] or not r["criticidad_confirmada"]):
            g["pendientes"] += 1
    elegidas = [r for r in todas if (grupo is None or r["grupo"] == grupo) and (tanda is None or r["tanda"] == tanda)]
    return {"filas": elegidas[desde:desde + limite], "total": len(todas), "total_filtrado": len(elegidas), "desde": desde,
            "limite": limite, "grupos": [grupos[g] for g in orden_grupos], "estados": estados,
            "pendientes": pendientes_de_confirmar(db, trabajo_id)}


def pendientes_de_confirmar(db, trabajo_id) -> dict:
    """Sobre las filas no descartadas: cuantas no tienen tipo, criticidad o decision. El guardado exige tres ceros."""
    f = db.execute(
        "SELECT COALESCE(SUM(CASE WHEN tipo_confirmado IS NULL THEN 1 ELSE 0 END), 0) AS sin_tipo, "
        "COALESCE(SUM(CASE WHEN criticidad_confirmada IS NULL THEN 1 ELSE 0 END), 0) AS sin_criticidad, "
        "COALESCE(SUM(CASE WHEN estado = 'propuesto' THEN 1 ELSE 0 END), 0) AS sin_decidir "
        "FROM redactor_urs_propuestas WHERE trabajo_id = ? AND estado <> 'descartado'", (trabajo_id,)).fetchone()
    return {"sin_tipo": int(f["sin_tipo"]), "sin_criticidad": int(f["sin_criticidad"]), "sin_decidir": int(f["sin_decidir"])}


def huella_revision(db, trabajo_id) -> str:
    """Huella de lo que decide el guardado: estado, texto final, tipo y criticidad confirmados de cada fila y los pendientes."""
    filas = [[f["id"], f["estado"], f["texto"], f["tipo_confirmado"], f["criticidad_confirmada"]] for f in filas_de(db, trabajo_id)]
    cuerpo = json.dumps([filas, pendientes_de_confirmar(db, trabajo_id)], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(cuerpo.encode("utf-8")).hexdigest()


def _texto_editado(t):
    if not isinstance(t, str) or _RE_CONTROL.search(t):
        raise ErrorRedactor("texto", "El texto no es válido.", estado=400, campo="texto")
    t = " ".join(t.split())
    if not TEXTO_MIN <= len(t) <= TEXTO_MAX:
        raise ErrorRedactor("texto", f"El texto tiene que tener entre {TEXTO_MIN} y {TEXTO_MAX} caracteres.", estado=400, campo="texto")
    return t


def decidir(db, project_id, trabajo_id, ids: list, datos: dict, usuario: str) -> int:
    """Aplica una decision a las filas `ids` del trabajo. Devuelve cuantas filas tocó (0 si no son del trabajo y proyecto).
    aceptar, editar y fuera_alcance exigen tipo y criticidad confirmados (del cuerpo o ya guardados): todo o nada."""
    if (not isinstance(datos, dict) or not set(datos) <= {"decision", "texto", "tipo", "criticidad"}
            or datos.get("decision") not in DECISIONES):
        raise ErrorRedactor("decision", "La decisión no es válida.", estado=400, campo="decision")
    if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or RE_ID.fullmatch(i) is None for i in ids) \
            or len(set(ids)) != len(ids):
        raise ErrorRedactor("ids", "Los requisitos elegidos no son válidos.", estado=400, campo="ids")
    decision, tipo, crit = datos["decision"], datos.get("tipo"), datos.get("criticidad")
    if tipo is not None and tipo not in TIPOS:
        raise ErrorRedactor("tipo", "El tipo no es válido.", estado=400, campo="tipo")
    if crit is not None and crit not in CRITICIDADES:
        raise ErrorRedactor("criticidad", "La criticidad no es válida.", estado=400, campo="criticidad")
    t = db.execute("SELECT estado, guardado_en FROM redactor_urs_trabajos WHERE id = ? AND project_id = ?", (trabajo_id, project_id)).fetchone()
    if t is None:
        return 0
    if t["guardado_en"] is not None:
        raise ErrorRedactor("ya_guardado", "El URS de este trabajo ya se guardó.")
    if t["estado"] in ACTIVOS:
        raise ErrorRedactor("en_marcha", "El trabajo todavía está en marcha.")
    marcas = ", ".join("?" for _ in ids)
    filas = db.execute(f"SELECT id, tipo_confirmado, criticidad_confirmada FROM redactor_urs_propuestas "
                       f"WHERE trabajo_id = ? AND project_id = ? AND id IN ({marcas})", (trabajo_id, project_id) + tuple(ids)).fetchall()
    if not filas:
        return 0
    texto = None
    if decision == "editar":
        if len(ids) != 1:
            raise ErrorRedactor("ids", "Solo se edita un requisito por vez.", estado=400, campo="ids")
        texto = _texto_editado(datos.get("texto"))
    elif datos.get("texto") is not None:
        raise ErrorRedactor("texto", "Solo la edición lleva texto.", estado=400, campo="texto")
    if decision in ("aceptar", "editar", "fuera_alcance"):
        if any((tipo or f["tipo_confirmado"]) is None or (crit or f["criticidad_confirmada"]) is None for f in filas):
            raise ErrorRedactor("falta_confirmar", "Falta confirmar el tipo y la criticidad.", estado=400, campo="confirmacion")
    t_ahora, n = _ahora(), 0
    for f in filas:
        if decision == "pendiente":
            cur = db.execute("UPDATE redactor_urs_propuestas SET estado = 'propuesto', texto_editado = NULL, tipo_confirmado = NULL, "
                             "criticidad_confirmada = NULL, decidido_por = NULL, decidido_en = NULL WHERE id = ? AND trabajo_id = ?",
                             (f["id"], trabajo_id))
        elif decision == "descartar":
            cur = db.execute("UPDATE redactor_urs_propuestas SET estado = 'descartado', decidido_por = ?, decidido_en = ? "
                             "WHERE id = ? AND trabajo_id = ?", (usuario, t_ahora, f["id"], trabajo_id))
        else:
            nuevo = {"aceptar": "aceptado", "editar": "editado", "fuera_alcance": "fuera_alcance"}[decision]
            cur = db.execute(
                "UPDATE redactor_urs_propuestas SET estado = ?, texto_editado = COALESCE(?, texto_editado), tipo_confirmado = ?, criticidad_confirmada = ?, "
                "decidido_por = ?, decidido_en = ? WHERE id = ? AND trabajo_id = ?",
                (nuevo, texto, tipo or f["tipo_confirmado"], crit or f["criticidad_confirmada"], usuario, t_ahora, f["id"], trabajo_id))
        n += cur.rowcount
    return n


def marcar_guardado(db, trabajo_id, *, rev: int, ids: dict) -> bool:
    """Marca el trabajo como guardado (una sola vez) y anota el id URS de cada fila. False si ya estaba guardado."""
    if db.execute("UPDATE redactor_urs_trabajos SET guardado_en = ?, guardado_rev = ? WHERE id = ? AND guardado_en IS NULL",
                  (_ahora(), int(rev), trabajo_id)).rowcount != 1:
        return False
    for fila_id, urs_id in ids.items():
        db.execute("UPDATE redactor_urs_propuestas SET urs_id = ? WHERE id = ? AND trabajo_id = ?", (urs_id, fila_id, trabajo_id))
    return True


# ── Libro de reservas del tope compartido ───────────────────────────────────

def gasto(db, project_id) -> dict:
    """Gasto de este libro: lo cerrado sin corrida registrada (las que tienen corrida ya estan en agent_runs) y lo reservado."""
    c = db.execute("SELECT COALESCE(SUM(COALESCE(costo_usd, 0)), 0) AS s FROM redactor_urs_reservas WHERE project_id = ? "
                   "AND estado <> 'en_curso' AND corrida_id IS NULL", (project_id,)).fetchone()
    r = db.execute("SELECT COALESCE(SUM(reserva_usd), 0) AS s FROM redactor_urs_reservas WHERE project_id = ? AND estado = 'en_curso'",
                   (project_id,)).fetchone()
    return {"gastado_usd": float(c["s"]), "reservado_usd": float(r["s"])}


def gasto_proyecto_total(db, project_id) -> dict:
    """Gasto del proyecto de todos los agentes (el tope es uno solo)."""
    return gasto_proyecto.gasto_total(db, project_id)


def reservar(db, project_id, trabajo_id, *, clave: str, reserva_usd: float, tope: float, usuario: str, ahora=None, barridas=None) -> str:
    """Toma una reserva contra el tope del proyecto. Debe llamarse DENTRO de la transaccion serializada del proyecto. Cierra como
    fallidas (cobrando la reserva) las vencidas. Razones: tope_proyecto (ErrorLectura), reserva_repetida, reserva_en_curso."""
    if isinstance(reserva_usd, bool) or not isinstance(reserva_usd, (int, float)) or not math.isfinite(reserva_usd) or reserva_usd <= 0:
        raise ValueError("reserva invalida")
    t = _ahora() if ahora is None else float(ahora)
    cerradas = db.execute("UPDATE redactor_urs_reservas SET estado = 'fallida', costo_usd = reserva_usd, terminado_en = ? "
                          "WHERE project_id = ? AND estado = 'en_curso' AND creado_en < ? RETURNING id, reserva_usd",
                          (t, project_id, t - VENCE_RESERVA_S)).fetchall()
    if barridas is not None:
        barridas += [(f["id"], float(f["reserva_usd"])) for f in cerradas]
    if db.execute("SELECT 1 AS x FROM redactor_urs_reservas WHERE project_id = ? AND clave = ?", (project_id, clave)).fetchone():
        raise ErrorRedactor("reserva_repetida", "Esa reserva ya se tomó.")
    g = gasto_proyecto.gasto_total(db, project_id)
    if g["gastado_usd"] + g["reservado_usd"] + reserva_usd > tope + _EPS:
        raise ErrorLectura("tope_proyecto", f"Este proyecto llegó al tope de gasto de los agentes (USD {tope}). "
                                            "Avisale a quien administra el servidor.")
    reserva_id = uuid.uuid4().hex
    try:
        db.execute("INSERT INTO redactor_urs_reservas (id, project_id, trabajo_id, clave, estado, reserva_usd, creado_por, creado_en) "
                   "VALUES (?, ?, ?, ?, 'en_curso', ?, ?, ?)", (reserva_id, project_id, trabajo_id, clave, float(reserva_usd), usuario, t))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorRedactor("reserva_en_curso", "Ya hay una reserva en curso en este proyecto.") from None
    return reserva_id


def reservas_de_tanda(db, project_id, trabajo_id, tanda_id) -> int:
    """Cuantas reservas se tomaron para una tanda (cada intento toma una): da el numero de la clave siguiente."""
    f = db.execute("SELECT COUNT(*) AS n FROM redactor_urs_reservas WHERE project_id = ? AND trabajo_id = ? AND clave LIKE ?",
                   (project_id, trabajo_id, f"{trabajo_id}:{tanda_id}:%")).fetchone()
    return int(f["n"])


def reservas_abiertas(db, project_id, trabajo_id) -> list:
    return [(f["id"], float(f["reserva_usd"])) for f in db.execute(
        "SELECT id, reserva_usd FROM redactor_urs_reservas WHERE project_id = ? AND trabajo_id = ? AND estado = 'en_curso'",
        (project_id, trabajo_id)).fetchall()]


def cerrar_reserva(db, reserva_id, *, estado: str, costo_usd: float, corrida_id=None) -> bool:
    if estado not in ("lista", "fallida") or isinstance(costo_usd, bool) or not isinstance(costo_usd, (int, float)) \
            or not math.isfinite(costo_usd) or costo_usd < 0:
        raise ValueError("cierre invalido")
    return db.execute("UPDATE redactor_urs_reservas SET estado = ?, costo_usd = ?, corrida_id = ?, terminado_en = ? "
                      "WHERE id = ? AND estado = 'en_curso'", (estado, float(costo_usd), corrida_id, _ahora(), reserva_id)).rowcount == 1


def refrescar_reserva(db, reserva_id) -> None:
    """Una reserva de un trabajo vivo no vence: se renueva su fecha en cada intento al modelo."""
    db.execute("UPDATE redactor_urs_reservas SET creado_en = ? WHERE id = ? AND estado = 'en_curso'", (_ahora(), reserva_id))
