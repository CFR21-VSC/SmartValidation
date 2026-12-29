"""Levantamientos del manual (lector): estado, progreso, resultado y decisiones de la persona.

Recibe la conexion que devuelve server._get_db() (sqlite3 o el adaptador de Postgres, con filas dict): marcadores "?",
columnas leidas siempre por nombre. Tres tablas aditivas:
  lector_levantamientos            un levantamiento por (proyecto, documento, texto, versiones, modelo); estado, progreso por
                                   bloque, costo, resultado y depuracion. Un solo levantamiento ACTIVO (en_cola o en_curso)
                                   por documento: lo garantiza un indice unico parcial, no la memoria del proceso.
  lector_levantamiento_textos      el texto de las paginas (comprimido). Se conserva mientras el levantamiento se puede
                                   continuar y, cuando termina bien (listo), mientras sea el vigente de su documento: lo leen
                                   los redactores para citar el manual. Se borra al cancelar, al reemplazarlo otro
                                   levantamiento del mismo documento, si el documento se retira y con el proyecto. Es el unico
                                   lugar donde el servidor guarda texto de un manual; el resto del lector solo guarda ids,
                                   paginas y huellas. Ningun endpoint lo devuelve.
  lector_levantamiento_decisiones  lo que decide la persona por item, con quien y cuando.
El dinero se reserva por bloque en el libro del lector (lector_lecturas, tipos levantamiento y depuracion), asi cuenta
contra el mismo tope por proyecto que la propuesta de descripcion. Nada de este modulo imprime ni audita texto libre.
"""
import base64
import hashlib
import json
import re
import uuid
import zlib
from datetime import datetime, timezone

from . import config, lector_descripcion as ld, lector_depuracion as ldep, lector_levantamiento as ll, lector_lecturas

ESTADOS = ("en_cola", "en_curso", "listo", "parcial", "tope", "error", "cancelado")
ACTIVOS = ("en_cola", "en_curso")
CONTINUABLES = ("parcial", "tope", "error")
DECISIONES = ("usa", "no_usa", "incorrecto", "sin_decidir")
MOTIVO_MIN, MOTIVO_MAX, NOTA_MAX = 5, 200, 300
LIMITE_MAX, LIMITE_DEFECTO = 200, 100
MAX_LISTA = 20
VENCE_EN_CURSO_S = 3600          # un en_curso sin latido (ni un intento al modelo) en una hora se da por colgado
VENCE_TEXTO_S = 7 * 24 * 3600    # el texto guardado de un levantamiento a medias se borra a los 7 dias
_RE_ID = re.compile(r"[0-9a-f]{32}", re.ASCII)
_RE_CLAVE = re.compile(r"[0-9a-f]{16}", re.ASCII)
_RE_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f  ]")

_DDL = """CREATE TABLE IF NOT EXISTS lector_levantamientos (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    documento_id   TEXT NOT NULL REFERENCES lector_documentos(id) ON DELETE CASCADE,
    clave          TEXT NOT NULL,
    huella_texto   TEXT NOT NULL,
    paginas        INTEGER NOT NULL,
    caracteres     INTEGER NOT NULL,
    modelo         TEXT NOT NULL,
    versiones_json TEXT NOT NULL,
    estado         TEXT NOT NULL,
    bloques_total  INTEGER NOT NULL,
    bloques_hechos INTEGER NOT NULL,
    estimado_usd   REAL NOT NULL,
    techo_usd      REAL NOT NULL,
    gastado_usd    REAL NOT NULL,
    cancelar       INTEGER NOT NULL,
    error_codigo   TEXT,
    progreso_json  TEXT NOT NULL,
    resultado_json TEXT,
    depuracion_json TEXT,
    creado_por     TEXT NOT NULL,
    creado_en      REAL NOT NULL,
    actualizado_en REAL NOT NULL,
    terminado_en   REAL,
    duenio         TEXT,
    reanudado_por  TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_lector_lev_activo ON lector_levantamientos(project_id, documento_id) WHERE estado IN ('en_cola', 'en_curso');
CREATE INDEX IF NOT EXISTS idx_lector_lev_doc ON lector_levantamientos(project_id, documento_id, creado_en);
CREATE TABLE IF NOT EXISTS lector_levantamiento_textos (
    levantamiento_id TEXT PRIMARY KEY REFERENCES lector_levantamientos(id) ON DELETE CASCADE,
    project_id       TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    paginas_z        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lector_levantamiento_decisiones (
    levantamiento_id TEXT NOT NULL REFERENCES lector_levantamientos(id) ON DELETE CASCADE,
    project_id       TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    clave            TEXT NOT NULL,
    decision         TEXT NOT NULL,
    motivo           TEXT,
    nota             TEXT,
    decidido_por     TEXT NOT NULL,
    decidido_en      REAL NOT NULL,
    PRIMARY KEY (levantamiento_id, clave)
)"""

_COLUMNAS = ("id, project_id, documento_id, clave, huella_texto, paginas, caracteres, modelo, versiones_json, estado, "
             "bloques_total, bloques_hechos, estimado_usd, techo_usd, gastado_usd, cancelar, error_codigo, progreso_json, "
             "creado_por, creado_en, actualizado_en, terminado_en, duenio, reanudado_por, "
             "(SELECT COUNT(*) FROM lector_levantamiento_textos t WHERE t.levantamiento_id = lector_levantamientos.id) AS con_texto")


class ErrorLevantamiento(Exception):
    """El mensaje nunca repite texto recibido. `razon` es un codigo cerrado."""

    def __init__(self, razon: str, mensaje: str, *, estado: int = 409, **extra):
        super().__init__(mensaje)
        self.razon, self.mensaje, self.estado, self.extra = razon, mensaje, estado, extra


_TABLA_OK = True


def tabla_disponible() -> bool:
    return _TABLA_OK


def crear_tablas(db) -> None:
    global _TABLA_OK
    db.executescript(_DDL)   # idempotente; el adaptador de Postgres traduce REAL a DOUBLE PRECISION
    _asegurar_columnas(db)
    try:
        for t in ("lector_levantamientos", "lector_levantamiento_textos", "lector_levantamiento_decisiones"):
            db.execute(f"SELECT 1 FROM {t} LIMIT 0")   # nombres constantes de arriba
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[LECTOR] las tablas del levantamiento no quedaron creadas ({type(e).__name__})")
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass


def _asegurar_columnas(db) -> None:
    """Una base creada antes de que existieran `duenio` y `reanudado_por` las recibe aca (aditivo, idempotente)."""
    for col in ("duenio", "reanudado_por"):
        try:
            db.execute(f"SELECT {col} FROM lector_levantamientos LIMIT 0")   # nombres constantes de arriba
        except Exception:
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            try:
                db.execute(f"ALTER TABLE lector_levantamientos ADD COLUMN {col} TEXT")
            except Exception as e:
                print(f"[LECTOR] no se pudo agregar la columna {col} ({type(e).__name__})")
                try:
                    db.execute("ROLLBACK")
                except Exception:
                    pass


def ahora() -> float:
    return datetime.now(timezone.utc).timestamp()


def _es_violacion_unica(exc: Exception) -> bool:
    return lector_lecturas._es_violacion_unica(exc)


# ── Texto ─────────────────────────────────────────────────────────────────

def paginas_de_entrada(entrada: dict) -> list[dict]:
    """[{"n","texto"}] de TODAS las paginas de una entrada ya validada (lector_entrada.validar), en orden."""
    return [{"n": p["n"], "texto": "\n".join(l["t"] for l in p["lineas"] if l["t"].strip())} for p in entrada["paginas"]]


def huella_paginas(paginas: list[dict]) -> str:
    canon = json.dumps([[p["n"], p["texto"]] for p in paginas], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _comprimir(paginas: list[dict]) -> str:
    crudo = json.dumps(paginas, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(zlib.compress(crudo, 6)).decode("ascii")


def _descomprimir(z: str) -> list[dict]:
    return json.loads(zlib.decompress(base64.b64decode(z.encode("ascii"))).decode("utf-8"))


def cargar_texto(db, levantamiento_id: str):
    f = db.execute("SELECT paginas_z FROM lector_levantamiento_textos WHERE levantamiento_id = ?", (levantamiento_id,)).fetchone()
    return None if f is None else _descomprimir(f["paginas_z"])


def borrar_texto(db, levantamiento_id: str) -> None:
    db.execute("DELETE FROM lector_levantamiento_textos WHERE levantamiento_id = ?", (levantamiento_id,))


def vigente_de(db, project_id: str, documento_id: str):
    """Id del levantamiento vigente de un documento (el `listo` mas reciente, el que leen los redactores) o None."""
    f = db.execute("SELECT id FROM lector_levantamientos WHERE project_id = ? AND documento_id = ? AND estado = 'listo' "
                   "ORDER BY creado_en DESC, id DESC LIMIT 1", (project_id, documento_id)).fetchone()
    return None if f is None else f["id"]


def _borrar_reemplazados(db, project_id: str, documento_id: str) -> None:
    """Borra el texto de los levantamientos detenidos del documento que no son el vigente."""
    db.execute("DELETE FROM lector_levantamiento_textos WHERE levantamiento_id IN (SELECT id FROM lector_levantamientos "
               "WHERE project_id = ? AND documento_id = ? AND id <> ? AND estado NOT IN ('en_cola', 'en_curso'))",
               (project_id, documento_id, vigente_de(db, project_id, documento_id) or ""))


def purgar_textos(db) -> None:
    """Red de seguridad (idempotente): no queda texto de un levantamiento cancelado, superado por un `listo` mas reciente del
    mismo documento, ni de un documento retirado."""
    db.execute(
        "DELETE FROM lector_levantamiento_textos WHERE levantamiento_id IN (SELECT l.id FROM lector_levantamientos l "
        "WHERE l.estado NOT IN ('en_cola', 'en_curso') AND (l.estado = 'cancelado' "
        "OR EXISTS (SELECT 1 FROM lector_documentos d WHERE d.id = l.documento_id AND d.retirado_en IS NOT NULL) "
        "OR EXISTS (SELECT 1 FROM lector_levantamientos n WHERE n.project_id = l.project_id AND n.documento_id = l.documento_id "
        "AND n.estado = 'listo' AND (n.creado_en > l.creado_en OR (n.creado_en = l.creado_en AND n.id > l.id)))))")


def guardar_texto_vigente(db, project_id: str, levantamiento_id: str, paginas: list[dict]) -> bool:
    """Guarda el texto de un levantamiento `listo` vigente que no lo tiene (leido antes de que se conservara), si es el mismo
    texto que se leyo (misma huella). No llama al modelo. True si lo guardo."""
    lev = obtener(db, project_id, levantamiento_id)
    if (lev is None or lev["estado"] != "listo" or lev["con_texto"] or lev["huella_texto"] != huella_paginas(paginas)
            or vigente_de(db, project_id, lev["documento_id"]) != levantamiento_id):
        return False
    return db.execute("INSERT INTO lector_levantamiento_textos (levantamiento_id, project_id, paginas_z) VALUES (?, ?, ?) "
                      "ON CONFLICT (levantamiento_id) DO NOTHING",
                      (levantamiento_id, project_id, _comprimir(paginas))).rowcount == 1


# ── Estimado ──────────────────────────────────────────────────────────────

def estimar_total(codigo: str, paginas: list[dict], modelo: str, saldo_usd) -> dict:
    """Estimado y maximo del manual completo (levantamiento por bloques + depuracion). `maximo_usd` es lo mas que puede
    costar de verdad: el techo teorico (dos intentos por bloque) acotado por lo que le queda al proyecto."""
    lev = ll.estimar(codigo, paginas, modelo) if paginas else {"bloques": 0, "estimado_usd": 0.0, "techo_usd": 0.0}
    bloques = lev["bloques"]
    largo_dep = min(config.DEPURACION_MAX_CAR, 1100 + 14 * bloques * 260)
    dep = lector_lecturas.costos(ldep.AGENTE, modelo, largo_dep)
    dep_techo = lector_lecturas.costos(ldep.AGENTE, modelo, config.DEPURACION_MAX_CAR)["techo_usd"]
    estimado = round(lev["estimado_usd"] + dep["estimado_usd"], 4)
    techo = round(lev["techo_usd"] + dep_techo, 4)
    maximo = techo if saldo_usd is None else round(min(techo, saldo_usd), 4)
    return {"bloques": bloques, "estimado_usd": estimado, "techo_teorico_usd": techo, "maximo_usd": maximo,
            "estimado_depuracion_usd": round(dep["estimado_usd"], 4)}


def clave_levantamiento(huella_texto: str, versiones: dict, modelo: str) -> str:
    return lector_lecturas.clave("levantamiento", huella_texto, versiones, modelo,
                                 config.ESFUERZO_POR_AGENTE[ll.AGENTE] + "/" + config.ESFUERZO_POR_AGENTE[ldep.AGENTE])


def versiones_vigentes() -> dict:
    return {"levantamiento": ll.versiones_vigentes(), "depuracion": ldep.versiones_vigentes()}


def clave_item(it: dict) -> str:
    return hashlib.sha256(f"{it['tipo']}|{ld._norm(it['nombre'])}".encode("utf-8")).hexdigest()[:16]


# ── Altas y transiciones ──────────────────────────────────────────────────

def _fila(f) -> dict:
    return {"id": f["id"], "project_id": f["project_id"], "documento_id": f["documento_id"], "clave": f["clave"],
            "huella_texto": f["huella_texto"], "paginas": int(f["paginas"]), "caracteres": int(f["caracteres"]),
            "modelo": f["modelo"], "versiones": json.loads(f["versiones_json"]), "estado": f["estado"],
            "bloques_total": int(f["bloques_total"]), "bloques_hechos": int(f["bloques_hechos"]),
            "estimado_usd": float(f["estimado_usd"]), "techo_usd": float(f["techo_usd"]), "gastado_usd": float(f["gastado_usd"]),
            "cancelar": bool(int(f["cancelar"])), "error_codigo": f["error_codigo"], "progreso": json.loads(f["progreso_json"]),
            "creado_por": f["creado_por"], "creado_en": float(f["creado_en"]), "actualizado_en": float(f["actualizado_en"]),
            "terminado_en": None if f["terminado_en"] is None else float(f["terminado_en"]),
            "duenio": f["duenio"], "reanudado_por": f["reanudado_por"], "con_texto": int(f["con_texto"] or 0) > 0}


def usuario_de(lev: dict) -> str:
    """Quien responde por lo que gasta el trabajador ahora: quien reanudo (si hubo) o quien lo inicio."""
    return lev.get("reanudado_por") or lev["creado_por"]


def gasto_proyecto(db, project_id: str) -> dict:
    """UNICO punto donde este modulo (y sus rutas) preguntan cuanto lleva gastado el proyecto: {"gastado_usd","reservado_usd"}.
    Es el total de TODOS los agentes (el tope es uno por proyecto)."""
    return lector_lecturas.gasto(db, project_id)


def funciones_en_uso(db, project_id: str, limite: int = 400) -> list:
    """Funciones del sistema que una persona marco «se usa» en el ultimo levantamiento terminado del proyecto, en orden de
    pagina: [{id, nombre, pagina}]. El id es «F:<clave del item>» (estable entre exportaciones). Solo lectura. La usa el
    mapeador de procesos para vincular cada paso con una funcion del manual."""
    if not tabla_disponible():
        return []
    for lev in listar(db, project_id):
        if lev.get("estado") != "listo":
            continue
        res = cargar_resultado(db, project_id, lev["id"])
        if not res:
            continue
        decs, _ = decisiones_efectivas(res, decisiones(db, lev["id"]))
        out = []
        for it in items_de(res):
            d = decs.get(it.get("clave"))
            if it.get("tipo") == "funciones" and d and d.get("decision") == "usa":
                out.append({"id": "F:" + it["clave"], "nombre": it["nombre"], "pagina": it.get("pagina")})
                if len(out) >= limite:
                    break
        return out          # solo el mas reciente terminado: no se mezclan manuales
    return []


def obtener(db, project_id: str, levantamiento_id: str):
    if not isinstance(levantamiento_id, str) or _RE_ID.fullmatch(levantamiento_id) is None:
        return None
    f = db.execute(f"SELECT {_COLUMNAS} FROM lector_levantamientos WHERE id = ? AND project_id = ?",
                   (levantamiento_id, project_id)).fetchone()
    return None if f is None else _fila(f)


def obtener_por_id(db, levantamiento_id: str):
    f = db.execute(f"SELECT {_COLUMNAS} FROM lector_levantamientos WHERE id = ?", (levantamiento_id,)).fetchone()
    return None if f is None else _fila(f)


def listar(db, project_id: str, documento_id: str | None = None, limite: int = MAX_LISTA) -> list:
    if documento_id is None:
        filas = db.execute(f"SELECT {_COLUMNAS} FROM lector_levantamientos WHERE project_id = ? "
                           "ORDER BY creado_en DESC, id DESC LIMIT ?", (project_id, limite)).fetchall()
    else:
        filas = db.execute(f"SELECT {_COLUMNAS} FROM lector_levantamientos WHERE project_id = ? AND documento_id = ? "
                           "ORDER BY creado_en DESC, id DESC LIMIT ?", (project_id, documento_id, limite)).fetchall()
    return [_fila(f) for f in filas]


def buscar_por_clave(db, project_id: str, documento_id: str, clave: str, estados: tuple):
    marcas = ", ".join("?" for _ in estados)
    f = db.execute(f"SELECT {_COLUMNAS} FROM lector_levantamientos WHERE project_id = ? AND documento_id = ? AND clave = ? "
                   f"AND estado IN ({marcas}) ORDER BY creado_en DESC, id DESC LIMIT 1",
                   (project_id, documento_id, clave) + tuple(estados)).fetchone()
    return None if f is None else _fila(f)


def crear(db, project_id, documento_id, *, paginas: list[dict], clave: str, huella_texto: str, modelo: str, versiones: dict,
          bloques: int, estimado_usd: float, techo_usd: float, usuario: str, n_paginas: int) -> str:
    """Alta en_cola + texto, en una transaccion del llamador. Violacion de unicidad (ya hay uno activo del documento) ->
    ErrorLevantamiento('levantamiento_en_curso'); en Postgres quien llama debe hacer rollback."""
    lev_id = uuid.uuid4().hex
    t = ahora()
    try:
        db.execute(
            "INSERT INTO lector_levantamientos (id, project_id, documento_id, clave, huella_texto, paginas, caracteres, modelo, "
            "versiones_json, estado, bloques_total, bloques_hechos, estimado_usd, techo_usd, gastado_usd, cancelar, "
            "progreso_json, creado_por, creado_en, actualizado_en) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'en_cola', ?, 0, ?, ?, 0, 0, '[]', ?, ?, ?)",
            (lev_id, project_id, documento_id, clave, huella_texto, int(n_paginas), sum(len(p["texto"]) for p in paginas),
             modelo, json.dumps(versiones, sort_keys=True, ensure_ascii=True), int(bloques), float(estimado_usd),
             float(techo_usd), usuario, t, t))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorLevantamiento("levantamiento_en_curso", "Ya hay un levantamiento en marcha para este manual.") from None
    db.execute("INSERT INTO lector_levantamiento_textos (levantamiento_id, project_id, paginas_z) VALUES (?, ?, ?)",
               (lev_id, project_id, _comprimir(paginas)))
    # El texto de los anteriores ya no hace falta, salvo el del vigente: sigue siendolo hasta que el nuevo termine bien.
    _borrar_reemplazados(db, project_id, documento_id)
    return lev_id


def reencolar(db, project_id: str, levantamiento_id: str, usuario: str | None = None, techo_usd: float | None = None) -> bool:
    """parcial/tope/error -> en_cola (reanudar). False si ya no estaba en ese estado; violacion de unicidad si otro activo."""
    try:
        cur = db.execute(
            "UPDATE lector_levantamientos SET estado = 'en_cola', cancelar = 0, error_codigo = NULL, terminado_en = NULL, "
            "duenio = NULL, reanudado_por = COALESCE(?, reanudado_por), techo_usd = COALESCE(?, techo_usd), actualizado_en = ? "
            "WHERE id = ? AND project_id = ? AND estado IN ('parcial', 'tope', 'error') "
            "AND EXISTS (SELECT 1 FROM lector_levantamiento_textos x WHERE x.levantamiento_id = lector_levantamientos.id)",
            (usuario, None if techo_usd is None else float(techo_usd), ahora(), levantamiento_id, project_id))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorLevantamiento("levantamiento_en_curso", "Ya hay un levantamiento en marcha para este manual.") from None
    return cur.rowcount == 1


def desencolar(db, project_id: str, levantamiento_id: str) -> bool:
    """en_cola -> parcial (se deshace un reanudar que no consiguio cupo)."""
    return db.execute("UPDATE lector_levantamientos SET estado = 'parcial', terminado_en = ?, actualizado_en = ? "
                      "WHERE id = ? AND project_id = ? AND estado = 'en_cola'",
                      (ahora(), ahora(), levantamiento_id, project_id)).rowcount == 1


def pedir_cancelacion(db, project_id: str, levantamiento_id: str) -> str | None:
    """en_cola -> cancelado de una vez; en_curso -> marca para que el trabajador pare al terminar el bloque. Devuelve
    'cancelado', 'cancelando' o None si no estaba activo."""
    t = ahora()
    if db.execute("UPDATE lector_levantamientos SET estado = 'cancelado', terminado_en = ?, actualizado_en = ? "
                  "WHERE id = ? AND project_id = ? AND estado = 'en_cola'", (t, t, levantamiento_id, project_id)).rowcount == 1:
        borrar_texto(db, levantamiento_id)
        return "cancelado"
    if db.execute("UPDATE lector_levantamientos SET cancelar = 1, actualizado_en = ? "
                  "WHERE id = ? AND project_id = ? AND estado = 'en_curso'", (t, levantamiento_id, project_id)).rowcount == 1:
        return "cancelando"
    return None


def vencer_colgados(db, ahora_t: float | None = None) -> list:
    """Un en_curso cuyo ultimo latido (actualizado_en: cada bloque y cada intento al modelo) es de hace mas de
    VENCE_EN_CURSO_S se da por colgado: pasa a parcial (codigo 'colgado') y la cola sigue. Devuelve [(id, project_id)]."""
    t = ahora() if ahora_t is None else ahora_t
    filas = db.execute("UPDATE lector_levantamientos SET estado = 'parcial', error_codigo = 'colgado', cancelar = 0, duenio = NULL, "
                       "terminado_en = ?, actualizado_en = ? WHERE estado = 'en_curso' AND actualizado_en < ? "
                       "RETURNING id, project_id", (t, t, t - VENCE_EN_CURSO_S)).fetchall()
    return [(f["id"], f["project_id"]) for f in filas]


def tomar_siguiente(db, duenio: str | None = None):
    """Pasa el mas viejo en_cola a en_curso (marcandolo con el token `duenio` del trabajador) si no hay otro en_curso en todo
    el servidor. Una sola sentencia atomica. Antes libera a los colgados. Devuelve el levantamiento o None."""
    t = ahora()
    vencer_colgados(db, t)
    f = db.execute(
        "UPDATE lector_levantamientos SET estado = 'en_curso', duenio = ?, actualizado_en = ? WHERE id = ("
        "SELECT id FROM lector_levantamientos WHERE estado = 'en_cola' ORDER BY creado_en, id LIMIT 1) "
        "AND estado = 'en_cola' AND NOT EXISTS (SELECT 1 FROM lector_levantamientos WHERE estado = 'en_curso') "
        "RETURNING id", (duenio, t)).fetchone()
    return None if f is None else obtener_por_id(db, f["id"])


def en_curso_de(db, duenio: str) -> list:
    """Los en_curso que marco este trabajador (si esta ocioso, son restos de un cierre que fallo)."""
    return [obtener_por_id(db, f["id"]) for f in db.execute(
        "SELECT id FROM lector_levantamientos WHERE estado = 'en_curso' AND duenio = ?", (duenio,)).fetchall()]


def latido(db, levantamiento_id: str, duenio: str | None = None) -> bool:
    """Marca que el trabajo sigue vivo (actualizado_en = ahora). False si la fila ya no es del trabajador."""
    return db.execute("UPDATE lector_levantamientos SET actualizado_en = ? WHERE id = ? AND estado = 'en_curso' "
                      "AND (? IS NULL OR duenio = ?)", (ahora(), levantamiento_id, duenio, duenio)).rowcount == 1


def situacion(db, levantamiento_id: str, duenio: str | None = None) -> str:
    """'sigo' (hay que seguir), 'cancelar' (la persona lo pidio) o 'perdido' (la fila ya no esta en_curso o ya no es de este
    trabajador: hay que dejar de gastar y de escribir)."""
    f = db.execute("SELECT cancelar, estado, duenio FROM lector_levantamientos WHERE id = ?", (levantamiento_id,)).fetchone()
    if f is None or f["estado"] != "en_curso" or (duenio is not None and f["duenio"] != duenio):
        return "perdido"
    return "cancelar" if bool(int(f["cancelar"])) else "sigo"


def hay_cancelacion(db, levantamiento_id: str, duenio: str | None = None) -> bool:
    """True si hay que parar: se pidio cancelar, o la fila ya no esta en_curso (o ya no es de este trabajador)."""
    return situacion(db, levantamiento_id, duenio) != "sigo"


def refrescar_reserva(db, lectura_id: str) -> None:
    """Una reserva del libro de un trabajo vivo no vence: se renueva su fecha en cada intento al modelo."""
    db.execute("UPDATE lector_lecturas SET creado_en = ? WHERE id = ? AND estado = 'en_curso'", (ahora(), lectura_id))


def guardar_avance(db, levantamiento_id: str, *, bloques_total: int, bloques_hechos: int, gastado_usd: float, progreso: list,
                   resultado: dict, duenio: str | None = None) -> bool:
    """Guarda el avance solo si la fila sigue en_curso (y es de este trabajador). False = hay que dejar de trabajar."""
    return db.execute(
        "UPDATE lector_levantamientos SET bloques_total = ?, bloques_hechos = ?, gastado_usd = ?, progreso_json = ?, "
        "resultado_json = ?, actualizado_en = ? WHERE id = ? AND estado = 'en_curso' AND (? IS NULL OR duenio = ?)",
        (int(bloques_total), int(bloques_hechos), float(gastado_usd), json.dumps(progreso, ensure_ascii=False),
         json.dumps(resultado, ensure_ascii=False), ahora(), levantamiento_id, duenio, duenio)).rowcount == 1


def finalizar(db, levantamiento_id: str, *, estado: str, error_codigo: str | None, gastado_usd: float,
              depuracion: dict | None = None, duenio: str | None = None) -> bool:
    """en_curso -> estado final. cancelado borra el texto; listo lo conserva y borra el de los levantamientos que reemplaza.
    False si ya no estaba en_curso (o no era de este trabajador)."""
    if estado not in ("listo", "parcial", "tope", "error", "cancelado"):
        raise ValueError("estado")
    t = ahora()
    cur = db.execute(
        "UPDATE lector_levantamientos SET estado = ?, error_codigo = ?, gastado_usd = ?, depuracion_json = COALESCE(?, depuracion_json), "
        "terminado_en = ?, actualizado_en = ?, cancelar = 0, duenio = NULL WHERE id = ? AND estado = 'en_curso' "
        "AND (? IS NULL OR duenio = ?)",
        (estado, error_codigo, float(gastado_usd), None if depuracion is None else json.dumps(depuracion, ensure_ascii=False),
         t, t, levantamiento_id, duenio, duenio))
    if cur.rowcount == 1 and estado == "cancelado":
        borrar_texto(db, levantamiento_id)
    elif cur.rowcount == 1 and estado == "listo":
        lev = obtener_por_id(db, levantamiento_id)
        _borrar_reemplazados(db, lev["project_id"], lev["documento_id"])
    return cur.rowcount == 1


def recuperar_al_arrancar(db) -> list:
    """Tras un reinicio, lo que quedo en_curso o en_cola pasa a parcial (se puede continuar; no se relanza solo), salvo lo que
    ya tenia pedida la cancelacion: eso queda cancelado y se borra su texto. Las reservas abiertas del libro de ese trabajo se
    cierran cobrando la reserva entera (el llamado pudo haberse cursado). Devuelve [(id, project_id)] de lo tocado."""
    t = ahora()
    tocados = db.execute(
        "UPDATE lector_levantamientos SET estado = CASE WHEN cancelar = 1 THEN 'cancelado' ELSE 'parcial' END, "
        "error_codigo = CASE WHEN cancelar = 1 THEN NULL ELSE 'reinicio' END, cancelar = 0, duenio = NULL, terminado_en = ?, "
        "actualizado_en = ? WHERE estado IN ('en_curso', 'en_cola') RETURNING id, project_id, estado", (t, t)).fetchall()
    for f in tocados:
        if f["estado"] == "cancelado":
            borrar_texto(db, f["id"])
    db.execute("UPDATE lector_lecturas SET estado = 'fallida', costo_usd = reserva_usd, terminado_en = ? "
               "WHERE estado = 'en_curso' AND tipo IN ('levantamiento', 'depuracion')", (t,))
    return [(f["id"], f["project_id"]) for f in tocados]


def vencer_textos(db, ahora_t: float | None = None) -> list:
    """Borra el texto guardado de los levantamientos a medias (parcial, tope, error) sin movimiento hace VENCE_TEXTO_S: ya no
    se pueden continuar (hay que empezar de nuevo con el PDF). Los marca con el codigo 'sin_texto'. Devuelve [(id, project_id)]."""
    t = ahora() if ahora_t is None else ahora_t
    filas = db.execute(
        "UPDATE lector_levantamientos SET error_codigo = 'sin_texto' WHERE estado IN ('parcial', 'tope', 'error') "
        "AND actualizado_en < ? AND EXISTS (SELECT 1 FROM lector_levantamiento_textos x WHERE x.levantamiento_id = "
        "lector_levantamientos.id) RETURNING id, project_id", (t - VENCE_TEXTO_S,)).fetchall()
    for f in filas:
        borrar_texto(db, f["id"])
    return [(f["id"], f["project_id"]) for f in filas]


# ── Resultado ─────────────────────────────────────────────────────────────

def cargar_resultado(db, project_id: str, levantamiento_id: str):
    f = db.execute("SELECT resultado_json, depuracion_json FROM lector_levantamientos WHERE id = ? AND project_id = ?",
                   (levantamiento_id, project_id)).fetchone()
    if f is None:
        return None
    return {"resultado": json.loads(f["resultado_json"]) if f["resultado_json"] else None,
            "depuracion": json.loads(f["depuracion_json"]) if f["depuracion_json"] else None}


def items_de(res: dict) -> list:
    """Items del levantamiento tal como se muestran, EN ORDEN DE PAGINA: los depurados si la depuracion salio bien; si no,
    los del levantamiento unidos. Todos llevan `clave` (estable), `modulo` y `apariciones`."""
    dep = res.get("depuracion")
    if dep and dep.get("resultado") == "depurado":
        items = [dict(i) for i in dep["items"]]
    else:
        items = []
        for it in ll.unir([dict(i) for i in ((res.get("resultado") or {}).get("items") or [])]):
            items.append({**it, "clave": clave_item(it), "modulo": ldep.SIN_MODULO, "apariciones": []})
    items.sort(key=lambda i: (i.get("pagina", 0),))   # estable: conserva el orden dentro de la pagina
    return items


def decisiones(db, levantamiento_id: str) -> dict:
    filas = db.execute("SELECT clave, decision, motivo, nota, decidido_por, decidido_en FROM lector_levantamiento_decisiones "
                       "WHERE levantamiento_id = ?", (levantamiento_id,)).fetchall()
    return {f["clave"]: {"decision": f["decision"], "motivo": f["motivo"], "nota": f["nota"],
                         "decidido_por": f["decidido_por"], "decidido_en": float(f["decidido_en"])} for f in filas}


def _texto_corto(t, minimo: int, maximo: int, campo: str):
    if t is None or t == "":
        if minimo:
            raise ErrorLevantamiento(campo, "Falta completar este dato.", estado=400, campo=campo)
        return None
    if not isinstance(t, str) or _RE_CONTROL.search(t):
        raise ErrorLevantamiento(campo, "El texto no es válido.", estado=400, campo=campo)
    t = " ".join(t.split())
    if len(t) > maximo or len(t) < minimo:
        raise ErrorLevantamiento(campo, f"Tiene que tener entre {minimo} y {maximo} caracteres.", estado=400, campo=campo)
    return t or None


def validar_decision(cuerpo) -> dict:
    if not isinstance(cuerpo, dict) or not {"clave", "decision"} <= set(cuerpo) or not set(cuerpo) <= {"clave", "decision", "motivo", "nota"}:
        raise ErrorLevantamiento("cuerpo", "El pedido no tiene los campos esperados.", estado=400, campo="cuerpo")
    clave, decision = cuerpo["clave"], cuerpo["decision"]
    if not isinstance(clave, str) or _RE_CLAVE.fullmatch(clave) is None:
        raise ErrorLevantamiento("clave", "El ítem no es válido.", estado=400, campo="clave")
    if not isinstance(decision, str) or decision not in DECISIONES:
        raise ErrorLevantamiento("decision", "La decisión no es válida.", estado=400, campo="decision")
    motivo = _texto_corto(cuerpo.get("motivo"), MOTIVO_MIN if decision == "no_usa" else 0, MOTIVO_MAX, "motivo")
    nota = _texto_corto(cuerpo.get("nota"), 0, NOTA_MAX, "nota")
    if decision == "sin_decidir":
        motivo = nota = None
    elif decision != "no_usa":
        motivo = None    # el motivo solo es de «No se usa»
    return {"clave": clave, "decision": decision, "motivo": motivo, "nota": nota}


def guardar_decision(db, project_id: str, levantamiento_id: str, datos: dict, usuario: str) -> None:
    if datos["decision"] == "sin_decidir":
        db.execute("DELETE FROM lector_levantamiento_decisiones WHERE levantamiento_id = ? AND clave = ?",
                   (levantamiento_id, datos["clave"]))
        return
    db.execute(
        "INSERT INTO lector_levantamiento_decisiones (levantamiento_id, project_id, clave, decision, motivo, nota, "
        "decidido_por, decidido_en) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (levantamiento_id, clave) DO UPDATE SET decision = excluded.decision, motivo = excluded.motivo, "
        "nota = excluded.nota, decidido_por = excluded.decidido_por, decidido_en = excluded.decidido_en",
        (levantamiento_id, project_id, datos["clave"], datos["decision"], datos["motivo"], datos["nota"], usuario, ahora()))


def decisiones_efectivas(res: dict, decs: dict):
    """Las decisiones tal como valen sobre los items que se muestran. Si la depuracion absorbio items repetidos en otro, la
    decision del absorbido pasa al que lo absorbe cuando este no tiene una. Si el que absorbe ya tenia una distinta, vale la
    suya y se avisa. Devuelve (decisiones, avisos[{clave, nombre}]); no escribe nada."""
    dep = res.get("depuracion") or {}
    absorbidos = dep.get("absorbidos") if dep.get("resultado") == "depurado" else None
    if not absorbidos:
        return decs, []
    ef, avisos = dict(decs), []
    nombres = {i["clave"]: i["nombre"] for i in dep.get("items") or [] if "clave" in i}
    for clave_abs, clave_sobrev in absorbidos.items():
        d = decs.get(clave_abs)
        if d is None or clave_sobrev not in nombres:
            continue
        propia = decs.get(clave_sobrev)
        if propia is None and clave_sobrev not in ef:
            ef[clave_sobrev] = {**d, "heredada": True}
        elif (propia or ef[clave_sobrev])["decision"] != d["decision"]:
            if not any(a["clave"] == clave_sobrev for a in avisos):
                avisos.append({"clave": clave_sobrev, "nombre": nombres[clave_sobrev]})
    return ef, avisos


def vista_resultado(res: dict, decs: dict, *, tipo=None, modulo=None, decision=None, desde=0, limite=LIMITE_DEFECTO) -> dict:
    """Pagina de items (en orden de pagina) segun los filtros, con la decision de cada uno, y lo que la pantalla necesita
    aparte: conteos, modulos, declaraciones con sus items, cobertura y alertas. Los filtros no alteran el orden."""
    items = items_de(res)
    decs, avisos = decisiones_efectivas(res, decs)
    por_clave = {i["id"]: i for i in items}
    conteos = {"tipo": {}, "modulo": {}, "decision": {"usa": 0, "no_usa": 0, "incorrecto": 0, "sin_decidir": 0}}
    for i in items:
        d = decs.get(i["clave"], {}).get("decision", "sin_decidir")
        conteos["tipo"][i["tipo"]] = conteos["tipo"].get(i["tipo"], 0) + 1
        conteos["modulo"][i["modulo"]] = conteos["modulo"].get(i["modulo"], 0) + 1
        conteos["decision"][d] += 1
    elegidos = [i for i in items
                if (not tipo or i["tipo"] == tipo) and (not modulo or i["modulo"] == modulo)
                and (not decision or decs.get(i["clave"], {}).get("decision", "sin_decidir") == decision)]
    pagina = []
    for i in elegidos[desde:desde + limite]:
        d = decs.get(i["clave"])
        pagina.append({**{k: i[k] for k in ("id", "clave", "tipo", "seccion", "nombre", "detalle", "citas", "paginas", "pagina",
                                              "cita_incompleta", "modulo", "apariciones") if k in i},
                       "decision": None if d is None else d})
    dep = res.get("depuracion") or {}
    decl = {}
    for tema, v in ((dep.get("declaraciones") if dep.get("resultado") == "depurado" else None) or {}).items():
        if not isinstance(v, dict):
            continue
        decl[tema] = {"rotulo": v.get("rotulo"), "estado": v.get("estado"), "confirmar": bool(v.get("confirmar")),
                      "items": [{"id": x, "clave": por_clave[x]["clave"], "nombre": por_clave[x]["nombre"],
                                 "pagina": por_clave[x]["pagina"]} for x in (v.get("ids") or []) if x in por_clave]}
    r = res.get("resultado") or {}
    return {"items": pagina, "total": len(items), "total_filtrado": len(elegidos), "desde": desde, "limite": limite,
            "conteos": conteos, "decididos": len(items) - conteos["decision"]["sin_decidir"],
            "modulos": [m["nombre"] for m in (dep.get("modulos") or [])] if dep.get("resultado") == "depurado" else [],
            "declaraciones": decl if dep.get("resultado") == "depurado" else None,
            "depuracion": {"resultado": dep.get("resultado"), "error": dep.get("error"),
                           "agrupados": dep.get("agrupados")} if dep else None,
            "cobertura": r.get("cobertura"), "alertas": r.get("alertas") or [], "descartados": r.get("descartados") or {},
            "citas_incompletas": r.get("citas_incompletas", 0), "avisos_decision": avisos}
