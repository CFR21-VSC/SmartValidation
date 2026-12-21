"""Lecturas del lector (tabla lector_lecturas) y reserva del tope de gasto por proyecto.

Recibe la conexion que devuelve server._get_db() (sqlite3 o el adaptador de Postgres, con filas dict): marcadores "?",
columnas leidas siempre por nombre. `reservar` debe llamarse DENTRO de la transaccion serializada del proyecto
(BEGIN IMMEDIATE + UPDATE projects SET updated_at = updated_at, que abre quien llama): primero cierra como fallida las
reservas vencidas y despues hace un solo INSERT ... SELECT que solo entra si lo gastado + lo reservado + la reserva nueva
no pasa el tope. En Postgres una violacion de unicidad aborta la transaccion: quien llama debe hacer rollback.
Guarda solo la propuesta verificada (salida_json); nunca texto del manual. Este modulo no borra lecturas.
"""
import hashlib
import json
import math
import os
import re
import uuid
from datetime import datetime, timezone

from agentes import config

TIPOS = ("descripcion", "levantamiento", "depuracion")   # los dos ultimos: bloques del levantamiento (REEDI-PANTALLA)
ESTADOS = ("en_curso", "lista", "fallida")
TOPE_USD_DEFECTO, TOPE_USD_MAX, VENCE_EN_CURSO_S, INTENTOS_MAX = 5.0, 1000.0, 900, 2
_EPS = 1e-9                              # tolerancia de coma flotante al comparar contra el tope
_RE_ID = re.compile(r"[0-9a-f]{32}", re.ASCII)
_RE_NUMERO = re.compile(r"[0-9]+(\.[0-9]+)?", re.ASCII)

_DDL = """CREATE TABLE IF NOT EXISTS lector_lecturas (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    documento_id   TEXT NOT NULL REFERENCES lector_documentos(id) ON DELETE CASCADE,
    tipo           TEXT NOT NULL,
    clave          TEXT NOT NULL,
    huella_texto   TEXT NOT NULL,
    paginas_json   TEXT NOT NULL,
    caracteres     INTEGER NOT NULL,
    modelo         TEXT NOT NULL,
    versiones_json TEXT NOT NULL,
    estado         TEXT NOT NULL,
    reserva_usd    REAL NOT NULL,
    costo_usd      REAL,
    corrida_id     TEXT,
    salida_json    TEXT,
    creado_por     TEXT NOT NULL,
    creado_en      REAL NOT NULL,
    terminado_en   REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_lector_lectura_clave ON lector_lecturas(project_id, clave) WHERE estado IN ('en_curso', 'lista');
CREATE INDEX IF NOT EXISTS idx_lector_lecturas_doc ON lector_lecturas(project_id, documento_id, creado_en)"""

_COLUMNAS = ("id, documento_id, tipo, estado, paginas_json, caracteres, modelo, versiones_json, reserva_usd, costo_usd, "
             "corrida_id, salida_json, creado_por, creado_en, terminado_en")


class ErrorLectura(Exception):
    """razon: "lectura_en_curso" | "tope_proyecto". El mensaje nunca repite texto recibido."""

    def __init__(self, razon: str, mensaje: str, *, estado: int = 409):
        super().__init__(mensaje)
        self.razon = razon
        self.mensaje = mensaje
        self.estado = estado


def tope_usd() -> float | None:
    """Tope por proyecto: LECTOR_TOPE_USD_PROYECTO (vacio = 5). Numero decimal con punto, finito, > 0 y <= 1000;
    cualquier otra cosa devuelve None (quien llama no lee: 503 tope_mal_configurado)."""
    valor = os.environ.get("LECTOR_TOPE_USD_PROYECTO", "").strip()
    if not valor:
        return TOPE_USD_DEFECTO
    if _RE_NUMERO.fullmatch(valor) is None:
        return None
    try:
        numero = float(valor)
    except ValueError:
        return None
    if not math.isfinite(numero) or numero <= 0 or numero > TOPE_USD_MAX:
        return None
    return numero


MAX_SIMULTANEAS_DEFECTO = 4
MAX_SIMULTANEAS_TOPE = 64


def max_simultaneas() -> int | None:
    """Llamadas a Reedi al mismo tiempo en todo el servidor: LECTOR_MAX_SIMULTANEAS (vacio = 4). Entero con solo digitos,
    de 1 a 64; cualquier otra cosa devuelve None (quien llama no lee: 503 simultaneas_mal_configuradas)."""
    valor = os.environ.get("LECTOR_MAX_SIMULTANEAS", "").strip()
    if not valor:
        return MAX_SIMULTANEAS_DEFECTO
    if re.fullmatch(r"[0-9]{1,3}", valor, re.ASCII) is None:
        return None
    n = int(valor)
    return n if 1 <= n <= MAX_SIMULTANEAS_TOPE else None


def clave(tipo: str, huella_texto: str, versiones: dict, modelo: str, esfuerzo: str) -> str:
    base = json.dumps({"tipo": tipo, "huella_texto": huella_texto, "versiones": versiones, "modelo": modelo,
                       "esfuerzo": esfuerzo}, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def estimado_usd(agente: str, modelo: str, caracteres: int) -> float:
    """Costo esperado de una llamada, para mostrar."""
    entrada = (int(caracteres / config.CAR_POR_TOKEN_ESTIMADO_POR_AGENTE.get(agente, config.CAR_POR_TOKEN_ESTIMADO))
               + config.TOKENS_SISTEMA_ESTIMADO_POR_AGENTE.get(agente, config.TOKENS_SISTEMA_ESTIMADO))
    return config.costo_usd(modelo, entrada, config.TOKENS_SALIDA_TIPICOS[agente])


def techo_usd(agente: str, modelo: str, caracteres: int) -> float:
    """Lo que se reserva: INTENTOS_MAX llamadas, texto contado con el techo de caracteres por token y salida al maximo."""
    entrada = int(caracteres / config.CAR_POR_TOKEN_TECHO) + config.TOKENS_SISTEMA_TECHO
    return INTENTOS_MAX * config.costo_usd(modelo, entrada, config.MAX_TOKENS_SALIDA[agente])


def costos(agente: str, modelo: str, largo_mensaje: int) -> dict:
    """UNICA cuenta del estimado (para mostrar) y del techo (lo que se reserva) a partir del largo del mensaje que se le manda
    al modelo. La usan la seleccion, el listado y la propuesta."""
    return {"estimado_usd": estimado_usd(agente, modelo, largo_mensaje), "techo_usd": techo_usd(agente, modelo, largo_mensaje)}


def _es_violacion_unica(exc: Exception) -> bool:
    """Solo la violacion de UNIQUE cuenta (misma regla que lector_documentos)."""
    pgcode = getattr(exc, "pgcode", None)
    if pgcode is not None:
        return pgcode == "23505"
    nombre = getattr(exc, "sqlite_errorname", None)
    if nombre is not None:
        return nombre in ("SQLITE_CONSTRAINT_UNIQUE", "SQLITE_CONSTRAINT_PRIMARYKEY")
    return type(exc).__name__ in ("IntegrityError", "UniqueViolation") and "UNIQUE" in str(exc).upper()


_TABLA_OK = True


def tabla_disponible() -> bool:
    return _TABLA_OK


def crear_tabla(db) -> None:
    global _TABLA_OK
    db.executescript(_DDL)  # idempotente; el adaptador de Postgres traduce REAL a DOUBLE PRECISION
    try:
        db.execute("SELECT id FROM lector_lecturas LIMIT 0")
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[LECTOR] la tabla lector_lecturas no quedo creada ({type(e).__name__})")
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass


_GASTO = (
    "SELECT COALESCE(SUM(CASE WHEN estado = 'en_curso' THEN 0 ELSE COALESCE(costo_usd, 0) END), 0) AS gastado, "
    "COALESCE(SUM(CASE WHEN estado = 'en_curso' THEN reserva_usd ELSE 0 END), 0) AS reservado "
    "FROM lector_lecturas WHERE project_id = ?")

_RESERVAR = (
    "INSERT INTO lector_lecturas (id, project_id, documento_id, tipo, clave, huella_texto, paginas_json, caracteres, "
    "modelo, versiones_json, estado, reserva_usd, creado_por, creado_en) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'en_curso', ?, ?, ?)")


def gasto(db, project_id: str) -> dict:
    """Gasto del proyecto en TODOS los agentes (Gampi, Reedi, Mapi): el tope es uno solo por proyecto."""
    from . import gasto_proyecto     # import tardio: gasto_proyecto importa este modulo
    return gasto_proyecto.gasto_total(db, project_id)


def gasto_lector(db, project_id: str) -> dict:
    """Solo el libro del lector (para mostrar cuanto de lo gastado es de Reedi)."""
    fila = db.execute(_GASTO, (project_id,)).fetchone()
    return {"gastado_usd": float(fila["gastado"]), "reservado_usd": float(fila["reservado"])}


def _lectura(fila) -> dict:
    return {"id": fila["id"], "documento_id": fila["documento_id"], "tipo": fila["tipo"], "estado": fila["estado"],
            "paginas": json.loads(fila["paginas_json"]), "caracteres": int(fila["caracteres"]), "modelo": fila["modelo"],
            "versiones": json.loads(fila["versiones_json"]), "reserva_usd": float(fila["reserva_usd"]),
            "costo_usd": None if fila["costo_usd"] is None else float(fila["costo_usd"]),
            "corrida_id": fila["corrida_id"],
            "salida": None if fila["salida_json"] is None else json.loads(fila["salida_json"]),
            "creado_por": fila["creado_por"], "creado_en": float(fila["creado_en"]),
            "terminado_en": None if fila["terminado_en"] is None else float(fila["terminado_en"])}


def buscar_lista(db, project_id: str, clave: str) -> dict | None:
    fila = db.execute(f"SELECT {_COLUMNAS} FROM lector_lecturas WHERE project_id = ? AND clave = ? AND estado = 'lista'",
                      (project_id, clave)).fetchone()
    return None if fila is None else _lectura(fila)


def _ahora(ahora) -> float:
    return datetime.now(timezone.utc).timestamp() if ahora is None else float(ahora)


def reservar(db, project_id, documento_id, *, tipo, clave, huella_texto, paginas: list, caracteres: int, modelo,
             versiones: dict, reserva_usd: float, tope: float, usuario: str, ahora: float | None = None,
             barridas: list | None = None) -> str:
    """Toma la reserva y devuelve el id de la lectura (en_curso). Ver el encabezado del modulo. Si se pasa `barridas`, se le
    agregan (id, monto cobrado) de las reservas vencidas que esta llamada cerro, para que quien llama las deje auditadas."""
    if tipo not in TIPOS:
        raise ValueError("tipo de lectura invalido")
    if isinstance(reserva_usd, bool) or not isinstance(reserva_usd, (int, float)) \
            or not math.isfinite(reserva_usd) or reserva_usd <= 0:
        raise ValueError("reserva invalida")
    ahora = _ahora(ahora)
    # Una reserva en_curso vieja (el servidor se reinicio o el llamado murio) se cierra cobrando la reserva entera. El UPDATE
    # devuelve lo que cerro de verdad: otro proceso pudo cerrar una entre medio y esa no se nombra.
    cerradas = db.execute("UPDATE lector_lecturas SET estado = 'fallida', costo_usd = reserva_usd, terminado_en = ? "
                          "WHERE project_id = ? AND estado = 'en_curso' AND creado_en < ? RETURNING id, reserva_usd",
                          (ahora, project_id, ahora - VENCE_EN_CURSO_S)).fetchall()
    if barridas is not None:
        for f in cerradas:
            barridas.append((f["id"], float(f["reserva_usd"])))
    # El tope es del proyecto entero (todos los agentes). Quien llama ya tiene la transaccion serializada (BEGIN IMMEDIATE
    # en SQLite, cerrojo del proyecto en PostgreSQL), igual que el libro de turnos del mapeador.
    g = gasto(db, project_id)
    if g["gastado_usd"] + g["reservado_usd"] + float(reserva_usd) > float(tope) + _EPS:
        raise ErrorLectura("tope_proyecto", f"Este proyecto llegó al tope de gasto de los agentes (USD {tope}). "
                                            "Avisale a quien administra el servidor.")
    lectura_id = uuid.uuid4().hex
    try:
        db.execute(_RESERVAR, (
            lectura_id, project_id, documento_id, tipo, clave, huella_texto, json.dumps(list(paginas)), int(caracteres),
            modelo, json.dumps(versiones, sort_keys=True, ensure_ascii=True), float(reserva_usd), usuario, ahora))
    except Exception as exc:
        if not _es_violacion_unica(exc):
            raise
        raise ErrorLectura("lectura_en_curso",
                           "Ya hay una lectura igual en curso. Esperá y volvé a abrir la propuesta.") from None
    return lectura_id


def cerrar(db, lectura_id: str, *, estado: str, costo_usd: float, corrida_id: str | None, salida: dict | None,
           ahora: float | None = None) -> bool:
    """Cierra una lectura en_curso como lista o fallida con su costo real. False si ya estaba cerrada."""
    if estado not in ("lista", "fallida"):
        raise ValueError("estado de cierre invalido")
    if isinstance(costo_usd, bool) or not isinstance(costo_usd, (int, float)) \
            or not math.isfinite(costo_usd) or costo_usd < 0:
        raise ValueError("costo invalido")
    cur = db.execute(
        "UPDATE lector_lecturas SET estado = ?, costo_usd = ?, corrida_id = ?, salida_json = ?, terminado_en = ? "
        "WHERE id = ? AND estado = 'en_curso'",
        (estado, float(costo_usd), corrida_id, None if salida is None else json.dumps(salida, ensure_ascii=False),
         _ahora(ahora), lectura_id))
    return cur.rowcount == 1


def obtener(db, project_id: str, lectura_id: str) -> dict | None:
    if not isinstance(lectura_id, str) or _RE_ID.fullmatch(lectura_id) is None:
        return None
    fila = db.execute(f"SELECT {_COLUMNAS} FROM lector_lecturas WHERE id = ? AND project_id = ?",
                      (lectura_id, project_id)).fetchone()
    return None if fila is None else _lectura(fila)


def ultima_de_documento(db, project_id: str, documento_id: str, tipo: str) -> dict | None:
    fila = db.execute(
        f"SELECT {_COLUMNAS} FROM lector_lecturas WHERE project_id = ? AND documento_id = ? AND tipo = ? "
        "ORDER BY creado_en DESC, id DESC LIMIT 1", (project_id, documento_id, tipo)).fetchone()
    return None if fila is None else _lectura(fila)


def ultima_lista_de_documento(db, project_id: str, documento_id: str, tipo: str) -> dict | None:
    """La propuesta lista mas reciente del documento, aunque haya una lectura posterior fallida o en curso."""
    fila = db.execute(
        f"SELECT {_COLUMNAS} FROM lector_lecturas WHERE project_id = ? AND documento_id = ? AND tipo = ? AND estado = 'lista' "
        "ORDER BY creado_en DESC, id DESC LIMIT 1", (project_id, documento_id, tipo)).fetchone()
    return None if fila is None else _lectura(fila)


def anular(db, lectura_id: str) -> bool:
    """Cierra como fallida, sin costo, una reserva que no llego a usarse (el pedido se rechazo antes de llamar al modelo).
    No se borra: el modulo nunca borra lecturas, el libro del gasto queda completo. False si ya estaba cerrada o no existe."""
    return cerrar(db, lectura_id, estado="fallida", costo_usd=0.0, corrida_id=None, salida=None)
