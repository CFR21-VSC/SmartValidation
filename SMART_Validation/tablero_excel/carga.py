"""Base de datos -> entrada del modelo. SOLO LECTURA: ninguna instruccion de este modulo escribe.

`A` es el conjunto de ayudas del servidor (lectura de json_data, motor de coherencia, firmas, enmascarado del
superadministrador); se pasa desde server.py para que este paquete no importe el servidor.

No se leen los datos de las imagenes (`evidence_images.data`): solo huella, tamano, tipo y fechas.
"""
import hashlib
import json
import time

from .emision import EmisionError

MAX_DOCS = 400
MAX_EJECUCIONES = 50_000
MAX_EVIDENCIAS = 100_000
MAX_SNAPSHOT_BYTES = 80 * 1024 * 1024


def _snapshot(texto, sanear):
    """Pruebas guardadas del proyecto. Falla cerrada: un snapshot demasiado grande o ilegible NO se descarta en
    silencio (el libro diria que las pruebas «ya no estan en el proyecto», y no es verdad): no se arma el libro."""
    if texto is None or texto == "":
        return {}
    if not isinstance(texto, str):
        raise EmisionError("snapshot_ilegible", "El proyecto guardado en Alfa no se pudo leer: no se arma el tablero.")
    if len(texto) > MAX_SNAPSHOT_BYTES:
        raise EmisionError("snapshot_demasiado_grande", "El proyecto guardado en Alfa es demasiado grande para armar el tablero.")
    try:
        snap = json.loads(texto)
    except Exception:
        raise EmisionError("snapshot_ilegible", "El proyecto guardado en Alfa no se pudo leer: no se arma el tablero.")
    return snap if isinstance(snap, dict) else {}


def hash_sellado(raw):
    """SHA-256 del json_data tal como queda al sellar en Omega (suite-revision-firmas: sealed_json_string, que solo
    cambia document.status a «Aprobado» y vuelve a serializar sin escapar). None si no se puede calcular."""
    try:
        if not isinstance(raw, str) or not raw:
            return None
        parsed = json.loads(raw)
        parsed.setdefault("document", {})["status"] = "Aprobado"
        return hashlib.sha256(json.dumps(parsed, ensure_ascii=False).encode()).hexdigest()
    except Exception:
        return None


def _vencido(plazo):
    if plazo is not None and time.monotonic() > plazo:
        raise EmisionError("tiempo_agotado", "El armado del tablero superó el tiempo máximo.")


def cargar_entrada(db, proj_id, user, A, ahora=None, plazo=None):
    """`plazo`: instante limite (time.monotonic) para todo el trabajo; se vigila entre etapas."""
    ahora = ahora if ahora is not None else time.time()
    _vencido(plazo)
    code_sel = A["code_sel"]
    p = db.execute(
        "SELECT id, name, system_name, system_type, gamp_category, cliente, status, marca_blanca, marca_blanca_nombre, "
        + code_sel + "snapshot_json FROM projects WHERE id=?", (proj_id,)).fetchone()
    if not p:
        return None
    nombres_sa = A["nombres_sa"](db)
    mask = lambda v: A["enmascarar"](v, user, nombres_sa)
    code = p["code"] if code_sel else None
    proyecto = {"id": p["id"], "codigo": code if isinstance(code, str) else "", "nombre": p["name"] or "", "sistema": p["system_name"] or "",
                "tipo": p["system_type"] or "", "gamp": p["gamp_category"] or "", "cliente": p["cliente"] or "",
                "estado": p["status"] or "", "marca_blanca": p["marca_blanca"] == 1,
                "marca_blanca_nombre": p["marca_blanca_nombre"] or ""}

    # documentos (contrato crudo, como los lee el motor). No se completan codigos faltantes: row_code los deriva del contenido
    documentos = []
    vsr_filas = []
    for r in db.execute("SELECT * FROM documents WHERE project_id=? ORDER BY created_at, id", (proj_id,)).fetchall()[:MAX_DOCS]:
        if str(r["doc_type"] or "").upper() == "VSR":
            vsr_filas.append(r["json_data"])
        contenido = A["doc_content"](r)
        documentos.append({"tipo": str(r["doc_type"] or "").upper(), "codigo": A["row_code"](r), "titulo": r["title"] or "",
                           "version": r["version"], "rev": r["rev"], "estado": r["status"] or "",
                           "contenido": contenido if isinstance(contenido, dict) else {},
                           "actualizado": r["updated_at"], "actualizado_por": mask(r["updated_by"])})
    tipos = sorted({d["tipo"] for d in documentos if d["tipo"]})
    _vencido(plazo)

    # estado de firmas en Omega, consultado en el momento (sin cache: el VSR pudo sellarse o reabrirse hace segundos).
    # Falla cerrada: sin dato, nunca inventado.
    fresca, h_omega = False, None
    try:
        remoto = A["firma_remoto"](proj_id, True)
        if isinstance(remoto, dict):
            fresca = True
            v = remoto.get("VSR")
            h_omega = v.get("json_hash") if isinstance(v, dict) else None
        firmas = A["firma_estados"](proj_id, tipos)
    except Exception:
        firmas, fresca, h_omega = {"disponible": False, "documentos": {}}, False, None
    firmas = {**firmas, "fresca": bool(fresca and firmas.get("disponible"))}
    h_alfa = hash_sellado(vsr_filas[0]) if len(vsr_filas) == 1 else None
    _vencido(plazo)

    # paquete de coherencia: el mismo calculo que el endpoint coherence-pack
    pack = None
    try:
        docs_motor = A["docs_for_engine"](db, proj_id)
        if docs_motor:
            estado, res = A["motor"]("POST", "/coherence-pack", {"projectId": proj_id, "documents": docs_motor, "generatingFor": ""})
            pack = res if estado == 200 and isinstance(res, dict) else None
    except Exception:
        pack = None

    # pruebas guardadas del gestor (sin imagenes embebidas)
    snap = _snapshot(p["snapshot_json"], A["sanear"])
    _vencido(plazo)
    tests = snap.get("tests") if isinstance(snap.get("tests"), list) else []
    pruebas = [A["sanear"](t) for t in tests[:50_000] if isinstance(t, dict)]

    # ejecuciones
    ejecs, nombres = [], set()
    for e in db.execute(
            "SELECT test_id, status, finalized, observations, evidence_ids, executed_by, executed_at, updated_at "
            "FROM test_executions WHERE project_id=? ORDER BY updated_at ASC, test_id ASC", (proj_id,)).fetchall()[:MAX_EJECUCIONES]:
        try:
            ids = json.loads(e["evidence_ids"]) if e["evidence_ids"] else []
        except Exception:
            ids = []
        _t, pasos = A["leer_observaciones"](e["observations"])
        who = mask(e["executed_by"])
        if who:
            nombres.add(who)
        ejecs.append({"test_id": e["test_id"], "status": e["status"], "finalized": bool(e["finalized"]), "executed_by": who,
                      "executed_at": e["executed_at"], "actualizada": e["updated_at"], "pasos": len(pasos),
                      "evidence_ids": [i for i in ids if isinstance(i, str)] if isinstance(ids, list) else []})
    visibles = A["nombres_visibles"](db, nombres) if nombres else {}
    for e in ejecs:
        e["executed_by_name"] = visibles.get(e["executed_by"]) if e["executed_by"] else None

    # evidencias del almacen: SIN el contenido de la imagen
    evidencias = []
    for r in db.execute(
            "SELECT compound_id, sha256, size_bytes, mime, created_at, created_by, updated_at "
            "FROM evidence_images WHERE project_id=? ORDER BY compound_id", (proj_id,)).fetchall()[:MAX_EVIDENCIAS]:
        evidencias.append({"id": r["compound_id"], "sha256": r["sha256"] or "", "size": r["size_bytes"], "mime": r["mime"] or "",
                           "creada": r["created_at"] or r["updated_at"], "actualizada": r["updated_at"], "creada_por": mask(r["created_by"]) or ""})

    emisor = user.get("d") or user.get("u") or "" if isinstance(user, dict) else ""
    return {"proyecto": proyecto, "documentos": documentos, "firmas": firmas, "pack": pack, "pruebas": pruebas,
            "ejecuciones": ejecs, "evidencias": evidencias, "emisor": emisor, "ahora": ahora,
            "vsr_hash_alfa": h_alfa, "vsr_hash_omega": h_omega if isinstance(h_omega, str) else None}
