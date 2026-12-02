"""
Task 7 (guardado de documentos): el guardado completo (POST /snapshot) y el snapshot (GET /snapshot) ya no
tienen documentos propios. Los documentos viven en la tabla `documents` (se escriben con _doc_write) y la lista
de packageDocs sale siempre de la tabla. Servidor propio con base descartable (nunca el real).
"""
import json
import shutil
import sqlite3
import tempfile
import time
import uuid

import pytest
import requests

from test_hallazgos_servidor import Srv


def contrato(code, typ="PIQ", extra="base"):
    return {"type": typ, "document": {"code": code, "titleEs": "Titulo " + code, "version": "1.0"},
            "secciones": [{"id": "s1", "texto": extra}]}


def entrada(code, typ="PIQ", extra="base", **kw):
    """Entrada de packageDocs como la manda un cliente viejo (envoltura con data)."""
    e = {"type": typ, "code": code, "version": "1.0", "title": "Titulo " + code,
         "data": contrato(code, typ, extra), "fileName": code + ".json"}
    e.update(kw)
    return e


@pytest.fixture(scope="module")
def srv():
    d = tempfile.mkdtemp(prefix="smart_validation_snapdocs_")
    s = Srv(d, ALLOW_NO_AUTH="true")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def _con(s):
    c = sqlite3.connect(s.db_path, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _filas(s, pid):
    c = _con(s)
    try:
        return [dict(r) for r in c.execute(
            "SELECT * FROM documents WHERE project_id=? ORDER BY created_at, id", (pid,))]
    finally:
        c.close()


def _snapshot_json(s, pid):
    c = _con(s)
    try:
        return c.execute("SELECT snapshot_json FROM projects WHERE id=?", (pid,)).fetchone()["snapshot_json"]
    finally:
        c.close()


def _audit(s, pid, like="doc_%"):
    c = _con(s)
    try:
        return [dict(r) for r in c.execute(
            "SELECT * FROM audit_events WHERE project_id=? AND action LIKE ? ORDER BY id", (pid, like))]
    finally:
        c.close()


def guardar(s, pid, docs=None, base_rev=None, extra=None):
    snap = {"systemInfo": {"systemName": "S"}, "tests": [], "groups": [], "protocols": []}
    if docs is not None:
        snap["packageDocs"] = docs
    snap.update(extra or {})
    body = {"snapshot": snap, "projectName": "Proy " + pid[:4]}
    if base_rev is None:      # un guardado completo de un proyecto que ya existe necesita la revision vigente
        g = requests.get(f"{s.base}/api/projects/{pid}/rev", timeout=10)
        if g.status_code == 200 and g.json().get("rev"):
            base_rev = g.json()["rev"]
    if base_rev is not None:
        body["baseRev"] = base_rev
    r = requests.post(f"{s.base}/api/projects/{pid}/snapshot", json=body, timeout=20)
    return r


def pid_nuevo():
    return str(uuid.uuid4())


def test_full_snapshot_creates_docs_by_code(srv):
    pid = pid_nuevo()
    r = guardar(srv, pid, [entrada("PIQ-MOD01", extra="uno"), entrada("PIQ-MOD02", extra="dos")])
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True and j["docs_skipped"] == [] and j["docs_synced"] == 2
    f = _filas(srv, pid)
    assert sorted(x["code"] for x in f) == ["PIQ-MOD01", "PIQ-MOD02"]
    por_codigo = {x["code"]: json.loads(x["json_data"]) for x in f}
    assert por_codigo["PIQ-MOD01"] == contrato("PIQ-MOD01", extra="uno")      # forma cruda, no la envoltura
    assert por_codigo["PIQ-MOD02"] == contrato("PIQ-MOD02", extra="dos")
    assert all(x["doc_type"] == "PIQ" and x["rev"] == 1 for x in f)
    # segundo guardado completo: cada una va a su fila, no pisa a la otra
    r = guardar(srv, pid, [entrada("PIQ-MOD01", extra="uno v2"), entrada("PIQ-MOD02", extra="dos")],
                base_rev=j["rev"])
    assert r.json()["docs_skipped"] == []
    f = {x["code"]: x for x in _filas(srv, pid)}
    assert len(f) == 2 and f["PIQ-MOD01"]["rev"] == 2 and f["PIQ-MOD02"]["rev"] == 1
    assert json.loads(f["PIQ-MOD01"]["json_data"]) == contrato("PIQ-MOD01", extra="uno v2")


def test_snapshot_json_has_no_packagedocs(srv):
    pid = pid_nuevo()
    guardar(srv, pid, [entrada("URS-001", "URS")])
    assert "packageDocs" not in json.loads(_snapshot_json(srv, pid))


def test_get_snapshot_lists_documents_from_table(srv):
    pid = pid_nuevo()
    j = guardar(srv, pid, [entrada("PIQ-MOD01")]).json()
    # un documento creado por PUT aparece aunque nunca vino por snapshot
    r = requests.put(f"{srv.base}/api/projects/{pid}/documents/URS", json=contrato("URS-001", "URS"), timeout=15)
    assert r.status_code == 200, r.text
    g = requests.get(f"{srv.base}/api/projects/{pid}/snapshot", timeout=15)
    assert g.status_code == 200, g.text
    lista = g.json()["snapshot"]["packageDocs"]
    assert [(d["type"], d["code"]) for d in lista] == [("PIQ", "PIQ-MOD01"), ("URS", "URS-001")]
    for d in lista:
        assert "data" not in d
        assert set(d) == {"type", "code", "version", "title", "fileName", "loadedAt", "serverRev"}
        assert d["version"] == "1.0" and d["serverRev"] == 1 and d["loadedAt"].endswith("Z")
    assert lista[0]["fileName"] == "PIQ-MOD01.json" and lista[0]["title"] == "Titulo PIQ-MOD01"
    # lo que un cliente haya metido en snapshot_json no se sirve: la lista sale de la tabla
    c = _con(srv)
    sj = json.loads(_snapshot_json(srv, pid))
    sj["packageDocs"] = [{"type": "XXX", "code": "FALSO", "data": {}}]
    c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(sj), pid))
    c.commit()
    c.close()
    lista = requests.get(f"{srv.base}/api/projects/{pid}/snapshot", timeout=15).json()["snapshot"]["packageDocs"]
    assert [d["code"] for d in lista] == ["PIQ-MOD01", "URS-001"]
    assert j["ok"] is True


def test_snapshot_skips_legacy_approved_doc(srv):
    pid = pid_nuevo()
    rev = guardar(srv, pid, [entrada("URS-001", "URS", extra="orig")]).json()["rev"]
    c = _con(srv)
    c.execute("UPDATE documents SET status='approved' WHERE project_id=?", (pid,))
    c.commit()
    c.close()
    antes = _filas(srv, pid)
    j = guardar(srv, pid, [entrada("URS-001", "URS", extra="CAMBIADO")], base_rev=rev).json()
    assert j["ok"] is True and j["docs_synced"] == 0
    assert len(j["docs_skipped"]) == 1 and j["docs_skipped"][0]["reason"] == "aprobado"
    assert j["docs_skipped"][0]["code"] == "URS-001" and j["docs_skipped"][0]["error"]
    assert _filas(srv, pid) == antes          # contenido, estado y rev intactos


def test_snapshot_without_status_keeps_needs_revision(srv):
    pid = pid_nuevo()
    rev = guardar(srv, pid, [entrada("URS-001", "URS", status="needs_revision")]).json()["rev"]
    assert _filas(srv, pid)[0]["status"] == "needs_revision"
    guardar(srv, pid, [entrada("URS-001", "URS", extra="v2")], base_rev=rev)
    f = _filas(srv, pid)[0]
    assert f["status"] == "needs_revision" and f["rev"] == 2
    assert json.loads(f["json_data"])["secciones"][0]["texto"] == "v2"


@pytest.mark.parametrize("valor", ["approved", "for_review", "cualquiera", 7, {"x": 1}])
def test_snapshot_status_approved_is_normalized(srv, valor):
    pid = pid_nuevo()
    guardar(srv, pid, [entrada("URS-001", "URS", status=valor)])
    assert _filas(srv, pid)[0]["status"] == "draft"


def test_snapshot_entry_with_stale_serverRev_skipped_conflict(srv):
    pid = pid_nuevo()
    guardar(srv, pid, [entrada("PIQ-MOD01", extra="a"), entrada("PIQ-MOD02", extra="b")])
    r = requests.put(f"{srv.base}/api/projects/{pid}/documents/PIQ?code=PIQ-MOD01",
                     json={"content": contrato("PIQ-MOD01", extra="de otra persona"), "expectedRev": 1}, timeout=15)
    assert r.status_code == 200 and r.json()["rev"] == 2
    j = guardar(srv, pid, [entrada("PIQ-MOD01", extra="viejo", serverRev=1),
                           entrada("PIQ-MOD02", extra="b2", serverRev=1)]).json()
    assert j["ok"] is True and j["docs_synced"] == 1          # un error de un documento no aborta el resto
    assert [(s["code"], s["reason"]) for s in j["docs_skipped"]] == [("PIQ-MOD01", "conflict")]
    f = {x["code"]: x for x in _filas(srv, pid)}
    assert json.loads(f["PIQ-MOD01"]["json_data"])["secciones"][0]["texto"] == "de otra persona"
    assert json.loads(f["PIQ-MOD02"]["json_data"])["secciones"][0]["texto"] == "b2"


def test_snapshot_entries_without_data_are_ignored(srv):
    pid = pid_nuevo()
    j = guardar(srv, pid, [{"type": "URS", "code": "URS-001", "serverRev": 1, "title": "x"},
                           {"type": "PIQ", "code": "PIQ-MOD01", "data": None}, "basura", 5]).json()
    assert j["ok"] is True and j["docs_synced"] == 0 and j["docs_skipped"] == []
    assert _filas(srv, pid) == []
    # y no borran ni tocan lo que ya hay
    guardar(srv, pid, [entrada("URS-001", "URS")])
    antes = _filas(srv, pid)
    guardar(srv, pid, [{"type": "URS", "code": "URS-001", "serverRev": 1}])
    assert _filas(srv, pid) == antes


def test_snapshot_identical_content_no_rev_bump(srv):
    pid = pid_nuevo()
    rev = guardar(srv, pid, [entrada("URS-001", "URS")]).json()["rev"]
    antes = _filas(srv, pid)
    audit_antes = _audit(srv, pid)
    time.sleep(0.01)
    j = guardar(srv, pid, [entrada("URS-001", "URS")], base_rev=rev).json()
    assert j["docs_synced"] == 1 and j["docs_skipped"] == []
    assert _filas(srv, pid) == antes and _filas(srv, pid)[0]["rev"] == 1
    assert _audit(srv, pid) == audit_antes                      # sin doc_update: no cambio nada


def test_delta_ignores_packagedocs_key(srv):
    pid = pid_nuevo()
    j = guardar(srv, pid, [entrada("URS-001", "URS")]).json()
    antes = _filas(srv, pid)
    r = requests.post(f"{srv.base}/api/projects/{pid}/snapshot/delta", timeout=15, json={
        "baseRev": j["rev"], "changes": {"packageDocs": {"upsert": [entrada("URS-009", "URS")], "remove": ["URS-001"]},
                                          "meta": {"packageDocs": [entrada("URS-008", "URS")]}}})
    assert r.status_code == 200, r.text
    assert _filas(srv, pid) == antes
    assert "packageDocs" not in json.loads(_snapshot_json(srv, pid))


def test_each_changed_doc_leaves_audit_via_full_save(srv):
    """Review Focus 4: el guardado completo de una pestana vieja queda en el audit trail y es detectable."""
    pid = pid_nuevo()
    guardar(srv, pid, [entrada("URS-001", "URS"), entrada("PIQ-MOD01")])
    guardar(srv, pid, [entrada("URS-001", "URS", extra="v2")])
    a = _audit(srv, pid)
    assert [x["action"] for x in a] == ["doc_create", "doc_create", "doc_update"]
    assert all("vía guardado completo" in x["detail"] and "origen: snapshot" in x["detail"] for x in a)
    resumen = _audit(srv, pid, "snapshot_sync")
    assert len(resumen) == 2 and "vía guardado completo" in resumen[0]["detail"]


def test_shared_project_code_across_types_gets_suffix(srv):
    """Proyectos donde todos los documentos traen el mismo document.code: no se pisan ni dan error."""
    pid = pid_nuevo()
    docs = [entrada("PROY-1", "HLRA"), entrada("PROY-1", "URS"), entrada("PROY-1", "FRS")]
    for _ in range(2):
        j = guardar(srv, pid, docs).json()
        assert j["docs_skipped"] == [], j
    f = _filas(srv, pid)
    assert sorted(x["doc_type"] for x in f) == ["FRS", "HLRA", "URS"] and len({x["code"] for x in f}) == 3
    assert all(x["rev"] == 1 for x in f)


def test_lowercase_doc_type_row_is_updated_not_duplicated(srv):
    pid = pid_nuevo()
    guardar(srv, pid, [])
    c = _con(srv)
    now = time.time()
    c.execute("INSERT INTO documents (id, project_id, doc_type, code, version, rev, status, json_data, created_by, "
              "created_at, updated_at) VALUES (?,?,?,?,1,1,'draft',?, 'seed', ?, ?)",
              (pid + "_urs", pid, "urs", "URS-001", json.dumps(contrato("URS-001", "URS")), now, now))
    c.commit()
    c.close()
    j = guardar(srv, pid, [entrada("URS-001", "URS", extra="nuevo")]).json()
    assert j["docs_skipped"] == []
    f = _filas(srv, pid)
    assert len(f) == 1 and f[0]["rev"] == 2
