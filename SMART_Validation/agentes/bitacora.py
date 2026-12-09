"""Bitácora de corridas de agentes (tabla agent_runs).

Recibe la conexión que devuelve server._get_db() (sqlite3 o el adaptador de Postgres): marcadores "?" y
tipos que ambos motores entienden. Nunca guarda el texto de la entrada, solo su huella y su largo.
"""
import hashlib
import json
import uuid
from datetime import datetime, timezone

DECISIONES = ("aceptada", "modificada", "rechazada")

_DDL = """CREATE TABLE IF NOT EXISTS agent_runs (
    id                  TEXT PRIMARY KEY,
    agente              TEXT NOT NULL,
    project_id          TEXT NOT NULL,
    usuario             TEXT,
    proveedor           TEXT,
    modelo              TEXT,
    version_prompt      TEXT,
    version_guia        TEXT,
    entrada_sha256      TEXT,
    entrada_chars       INTEGER,
    tokens_entrada      INTEGER,
    tokens_salida       INTEGER,
    costo_usd           REAL,
    latencia_ms         INTEGER,
    intentos            INTEGER,
    resultado           TEXT,
    categoria_propuesta TEXT,
    campos_fallidos     TEXT,
    salida_json         TEXT,
    decision            TEXT,
    categoria_final     TEXT,
    decision_usuario    TEXT,
    decision_motivo     TEXT,
    decision_en         TEXT,
    creado_en           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_proyecto ON agent_runs(project_id, creado_en)"""

_COLUMNAS = ["id", "agente", "project_id", "usuario", "proveedor", "modelo", "version_prompt", "version_guia",
             "entrada_sha256", "entrada_chars", "tokens_entrada", "tokens_salida", "costo_usd", "latencia_ms",
             "intentos", "resultado", "categoria_propuesta", "campos_fallidos", "salida_json", "decision",
             "categoria_final", "decision_usuario", "decision_motivo", "decision_en", "creado_en"]


def _ahora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def crear_tabla(db) -> None:
    db.executescript(_DDL)  # el adaptador de Postgres traduce REAL a DOUBLE PRECISION


def salida_entrada_invalida(campo: str, mensaje: str) -> dict:
    """Salida mínima para registrar una corrida rechazada por la validación de entrada (sin llamar al modelo)."""
    return {"estado": "BORRADOR_PENDIENTE_QA", "resultado": "error_entrada", "categoria_propuesta": None,
            "respuestas": [], "recorrido": [], "faltantes": [], "apoyo": None,
            "error": {"codigo": "entrada", "mensaje": mensaje, "campos_fallidos": [campo]}, "uso": {}}


def registrar(db, *, agente: str, project_id: str, usuario: str, entrada: str, salida: dict) -> str:
    corrida_id = uuid.uuid4().hex
    texto = entrada if isinstance(entrada, str) else ""
    uso = salida.get("uso") or {}
    resultado = salida.get("resultado")
    error = salida.get("error") or {}
    campos = list(error.get("campos_fallidos") or [])
    # En los errores no hay salida útil que conservar.
    salida_json = "" if str(resultado).startswith("error_") else json.dumps(salida, ensure_ascii=False)
    valores = [
        corrida_id, agente, project_id, usuario, uso.get("proveedor"), uso.get("modelo"),
        uso.get("version_prompt"), uso.get("version_guia"),
        hashlib.sha256(texto.encode("utf-8")).hexdigest(), len(texto),
        int(uso.get("tokens_entrada") or 0), int(uso.get("tokens_salida") or 0),
        float(uso.get("costo_usd") or 0.0), int(uso.get("latencia_ms") or 0), int(uso.get("intentos") or 0),
        resultado, salida.get("categoria_propuesta"), json.dumps(campos, ensure_ascii=False), salida_json,
        None, None, None, None, None, _ahora(),
    ]
    marcas = ", ".join("?" for _ in _COLUMNAS)
    db.execute(f"INSERT INTO agent_runs ({', '.join(_COLUMNAS)}) VALUES ({marcas})", tuple(valores))
    return corrida_id


def _a_dict(fila, columnas) -> dict:
    d = {c: fila[c] for c in columnas}
    if "campos_fallidos" in d:
        d["campos_fallidos"] = json.loads(d["campos_fallidos"] or "[]")
    if "salida_json" in d:
        d["salida_json"] = json.loads(d["salida_json"]) if d["salida_json"] else None
    return d


def listar(db, project_id: str, limite: int = 50, agente=None) -> list:
    """Corridas del proyecto, las más recientes primero. Con `agente`, solo las de ese agente (mismo orden que
    `ultima_corrida_id`)."""
    columnas = [c for c in _COLUMNAS if c != "salida_json"]
    limite = max(1, min(int(limite), 500))
    if agente is None:
        filas = db.execute(
            f"SELECT {', '.join(columnas)} FROM agent_runs WHERE project_id = ? ORDER BY creado_en DESC, id DESC LIMIT ?",
            (project_id, limite)).fetchall()
    else:
        filas = db.execute(
            f"SELECT {', '.join(columnas)} FROM agent_runs WHERE project_id = ? AND agente = ? "
            "ORDER BY creado_en DESC, id DESC LIMIT ?", (project_id, agente, limite)).fetchall()
    return [_a_dict(f, columnas) for f in filas]


def ultima_corrida_id(db, project_id: str, agente: str):
    """Id de la corrida más reciente del proyecto para ese agente (o None). Mismo orden que `listar`; el id desempata."""
    fila = db.execute("SELECT id FROM agent_runs WHERE project_id = ? AND agente = ? ORDER BY creado_en DESC, id DESC LIMIT 1",
                      (project_id, agente)).fetchone()
    return fila["id"] if fila is not None else None


def obtener(db, corrida_id: str):
    fila = db.execute(f"SELECT {', '.join(_COLUMNAS)} FROM agent_runs WHERE id = ?", (corrida_id,)).fetchone()
    return _a_dict(fila, _COLUMNAS) if fila is not None else None


def decidir(db, corrida_id: str, *, decision: str, categoria_final, usuario: str, motivo) -> bool:
    """Registra la decisión humana. False si la corrida no existe o ya tenía decisión (UPDATE atómico)."""
    if decision not in DECISIONES:
        raise ValueError("decisión no permitida")
    cur = db.execute(
        "UPDATE agent_runs SET decision = ?, categoria_final = ?, decision_usuario = ?, decision_motivo = ?, "
        "decision_en = ? WHERE id = ? AND decision IS NULL",
        (decision, categoria_final, usuario, motivo, _ahora(), corrida_id))
    return cur.rowcount == 1
