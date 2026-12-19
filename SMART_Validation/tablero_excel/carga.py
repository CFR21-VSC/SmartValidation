"""Base de datos -> entrada del modelo. SOLO LECTURA: ninguna instruccion de este modulo escribe.

`A` es el conjunto de ayudas del servidor (lectura de json_data, motor de coherencia, firmas, enmascarado del
superadministrador); se pasa desde server.py para que este paquete no importe el servidor.

No se leen los datos de las imagenes (`evidence_images.data`): solo huella, tamano, tipo y fechas.
"""
import json
import time

MAX_DOCS = 400
MAX_EJECUCIONES = 50_000
MAX_EVIDENCIAS = 100_000
MAX_SNAPSHOT_BYTES = 80 * 1024 * 1024


def _snapshot(texto, sanear):
    if not isinstance(texto, str) or not texto or len(texto) > MAX_SNAPSHOT_BYTES:
        return {}
    try:
        snap = json.loads(texto)
    except Exception:
        return {}
    return snap if isinstance(snap, dict) else {}


def cargar_entrada(db, proj_id, user, A, ahora=None):
    ahora = ahora if ahora is not None else time.time()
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

    # documentos (contrato crudo, como los lee el motor)
    A["heal"](db, proj_id)
    documentos = []
    for r in db.execute("SELECT * FROM documents WHERE project_id=? ORDER BY created_at, id", (proj_id,)).fetchall()[:MAX_DOCS]:
        contenido = A["doc_content"](r)
        documentos.append({"tipo": str(r["doc_type"] or "").upper(), "codigo": A["row_code"](r), "titulo": r["title"] or "",
                           "version": r["version"], "rev": r["rev"], "estado": r["status"] or "",
                           "contenido": contenido if isinstance(contenido, dict) else {},
                           "actualizado": r["updated_at"], "actualizado_por": mask(r["updated_by"])})
    tipos = sorted({d["tipo"] for d in documentos if d["tipo"]})

    # estado de firmas en Omega (falla cerrada: sin dato, nunca inventado)
    try:
        firmas = A["firma_estados"](proj_id, tipos)
    except Exception:
        firmas = {"disponible": False, "documentos": {}}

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
    tests = snap.get("tests") if isinstance(snap.get("tests"), list) else []
    pruebas = [A["sanear"](t) for t in tests[:50_000] if isinstance(t, dict)]

    # ejecuciones
    ejecs, nombres = [], set()
    for e in db.execute(
            "SELECT test_id, status, finalized, observations, evidence_ids, executed_by, executed_at "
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
                      "executed_at": e["executed_at"], "pasos": len(pasos),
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
                           "creada": r["created_at"] or r["updated_at"], "creada_por": mask(r["created_by"]) or ""})

    emisor = user.get("d") or user.get("u") or "" if isinstance(user, dict) else ""
    return {"proyecto": proyecto, "documentos": documentos, "firmas": firmas, "pack": pack, "pruebas": pruebas,
            "ejecuciones": ejecs, "evidencias": evidencias, "emisor": emisor, "ahora": ahora}
