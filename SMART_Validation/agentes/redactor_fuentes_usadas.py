"""Registro de las fuentes que uso cada documento redactado: por proceso, la revision de su mapa, la huella de cada paso y las funciones.

Solo se escribe al guardar un documento (una fila por proceso y por revision del documento) y nunca se actualiza ni se borra
(solo desaparece con el proyecto). Un documento guardado antes de este registro no tiene filas: `leer` devuelve None y nunca se
reconstruye lo que no se registro. Guarda ids, revisiones y huellas; nunca el texto de un paso ni de una fuente."""
import json
from datetime import datetime, timezone

from . import mapeador_almacen as alm, mapeador_huella

_DDL = """CREATE TABLE IF NOT EXISTS redactor_fuentes_usadas (
    project_id     TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    doc_type       TEXT NOT NULL,
    doc_rev        INTEGER NOT NULL,
    proceso        TEXT NOT NULL,
    proceso_rev    INTEGER NOT NULL,
    huellas_json   TEXT NOT NULL,
    funciones_json TEXT NOT NULL,
    creado_en      REAL NOT NULL,
    UNIQUE(project_id, doc_type, doc_rev, proceso)
)"""
_TABLA_OK = False


def tabla_disponible() -> bool:
    return _TABLA_OK


def crear_tabla(db) -> None:
    """Idempotente y aditiva (la misma en SQLite y en Postgres)."""
    global _TABLA_OK
    db.executescript(_DDL)
    try:
        db.execute("SELECT project_id, doc_type, doc_rev, proceso, proceso_rev, huellas_json, funciones_json, creado_en "
                   "FROM redactor_fuentes_usadas LIMIT 0")
        _TABLA_OK = True
    except Exception as e:
        _TABLA_OK = False
        print(f"[REDACTOR] la tabla de fuentes usadas no quedo creada ({type(e).__name__})")
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass


def _procesos_del_paquete(db, project_id, paquete) -> list:
    """[(codigo, revision del mapa, [refs de funciones])]. Con varios procesos son los incluidos; con uno solo, PR1 si el redactor leyo su
    mapa; el HLRA de un proceso no lee el mapa y no deja filas."""
    if paquete.get("calificado"):
        return [(p["codigo"], int(p["rev"]), list(p.get("funciones") or [])) for p in paquete.get("procesos") or []]
    unico = paquete.get("proceso_unico")
    if isinstance(unico, dict) and isinstance(unico.get("codigo"), str) and isinstance(unico.get("rev"), int):
        mapa = paquete.get("mapa") or {}
        funciones = sorted({r for s in mapa.get("pasos") or [] for r in s.get("funciones") or []})
        return [(unico["codigo"], int(unico["rev"]), funciones)]          # el proceso y la revision que el redactor realmente leyo
    mapa = paquete.get("mapa")
    if not isinstance(mapa, dict):
        return []
    rev = mapa.get("rev")
    if rev is None:
        if not mapa.get("pasos"):
            return []
        rev = alm.rev_actual(db, project_id)
    funciones = sorted({r for s in mapa.get("pasos") or [] for r in s.get("funciones") or []})
    return [("PR1", int(rev), funciones)]


def _huellas(db, project_id, proceso, rev) -> dict:
    """{id de paso: huella} de la revision usada; {} si ya no se puede leer (nunca falla el guardado por esto)."""
    try:
        r = alm.leer_rev(db, project_id, rev, proceso=proceso)
        return {} if r is None else {p["id"]: mapeador_huella.huella_paso(p) for p in r["mapa"]["pasos"]}
    except Exception:
        return {}


def registrar(db, project_id, doc_type, doc_rev, paquete, ahora=None) -> int:
    """Una fila por proceso usado. Repetir el mismo guardado no duplica (devuelve 0). Devuelve las filas nuevas."""
    t = datetime.now(timezone.utc).timestamp() if ahora is None else float(ahora)
    nuevas = 0
    for codigo, rev, funciones in _procesos_del_paquete(db, project_id, paquete):
        nuevas += db.execute(
            "INSERT INTO redactor_fuentes_usadas (project_id, doc_type, doc_rev, proceso, proceso_rev, huellas_json, funciones_json, creado_en) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (project_id, doc_type, doc_rev, proceso) DO NOTHING",
            (project_id, doc_type, int(doc_rev), codigo, rev, json.dumps(_huellas(db, project_id, codigo, rev), sort_keys=True),
             json.dumps(funciones, ensure_ascii=False), t)).rowcount
    return nuevas


def leer(db, project_id, doc_type, doc_rev):
    """[{proceso, proceso_rev, huellas, funciones}] de ese documento, o None si no hay registro (documento anterior al registro, o la
    tabla no existe). Nunca inventa filas."""
    try:
        filas = db.execute("SELECT proceso, proceso_rev, huellas_json, funciones_json FROM redactor_fuentes_usadas "
                           "WHERE project_id = ? AND doc_type = ? AND doc_rev = ? ORDER BY proceso", (project_id, doc_type, int(doc_rev))).fetchall()
    except Exception:
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass
        return None
    if not filas:
        return None
    return [{"proceso": f["proceso"], "proceso_rev": int(f["proceso_rev"]), "huellas": json.loads(f["huellas_json"]),
             "funciones": json.loads(f["funciones_json"])} for f in filas]
