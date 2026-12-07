"""Tests del bridge servicio-a-servicio con la Suite Documental (router bridge.py).

Nunca usa sesión de usuario -- confirma explícitamente que ni una cookie de sesión válida
(DRP incluido) sirve acá, solo el header X-Bridge-Key."""
import pytest

SAMPLE_JSON = {"type": "HLRA", "metadata": {"title": "Análisis de Calificación"}, "secciones": []}


def test_push_document_without_header_rejected(client):
    r = client.put("/bridge/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    assert r.status_code == 401


def test_push_document_with_wrong_key_rejected(client):
    r = client.put(
        "/bridge/projects/proj-1/documents/HLRA",
        json={"json_data": SAMPLE_JSON},
        headers={"X-Bridge-Key": "no-es-la-key"},
    )
    assert r.status_code == 401


def test_drp_session_cookie_alone_does_not_authorize_bridge(drp_client):
    """Una sesión DRP válida (cookie) no alcanza -- el bridge ni siquiera mira la cookie."""
    r = drp_client.put("/bridge/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    assert r.status_code == 401


def test_push_document_with_correct_key_creates_document(client):
    r = client.put(
        "/bridge/projects/proj-1/documents/HLRA",
        json={"json_data": SAMPLE_JSON},
        headers={"X-Bridge-Key": "test-bridge-key"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True


def test_push_document_replaces_existing_source(client, drp_client):
    from tests.conftest import grant_self, make_work_drp
    # El proyecto del puente nace privado: lo lee un DRP con asignación (el superadmin no).
    work = make_work_drp(drp_client)
    client.put(
        "/bridge/projects/proj-1/documents/HLRA",
        json={"json_data": SAMPLE_JSON},
        headers={"X-Bridge-Key": "test-bridge-key"},
    )
    updated = {**SAMPLE_JSON, "metadata": {"title": "Versión corregida vía bridge"}}
    r = client.put(
        "/bridge/projects/proj-1/documents/HLRA",
        json={"json_data": updated},
        headers={"X-Bridge-Key": "test-bridge-key"},
    )
    assert r.status_code == 200

    grant_self(work, "proj-1", "HLRA")
    got = work.get("/projects/proj-1/documents/HLRA")
    assert got.json()["document"]["json_data"]["metadata"]["title"] == "Versión corregida vía bridge"


def test_push_document_rejects_when_locked(client, drp_client):
    """Misma protección que ya tiene la carga manual -- el bridge no la saltea."""
    client.put(
        "/bridge/projects/proj-1/documents/HLRA",
        json={"json_data": SAMPLE_JSON},
        headers={"X-Bridge-Key": "test-bridge-key"},
    )
    from app.db import get_db
    db = get_db()
    db.execute("UPDATE rf_documents SET locked=1 WHERE project_id='proj-1' AND doc_type='HLRA'")
    db.commit()

    r = client.put(
        "/bridge/projects/proj-1/documents/HLRA",
        json={"json_data": SAMPLE_JSON},
        headers={"X-Bridge-Key": "test-bridge-key"},
    )
    assert r.status_code == 409


def test_pull_comments_without_header_rejected(client):
    r = client.get("/bridge/projects/proj-1/documents/HLRA/comments")
    assert r.status_code == 401


def test_pull_comments_matches_what_the_user_endpoint_sees(client, drp_client):
    drp_client.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_client.post(
        "/projects/proj-1/documents/HLRA/sections/proposito/comments",
        json={"content": "aclarar el alcance"},
    )

    bridge_view = client.get(
        "/bridge/projects/proj-1/documents/HLRA/comments", headers={"X-Bridge-Key": "test-bridge-key"},
    )
    user_view = drp_client.get("/projects/proj-1/documents/HLRA/comments")

    assert bridge_view.status_code == 200
    assert bridge_view.json()["comments"] == user_view.json()["comments"]


def test_pull_comments_missing_document_404(client):
    r = client.get(
        "/bridge/projects/proj-x/documents/NOEXISTE/comments", headers={"X-Bridge-Key": "test-bridge-key"},
    )
    assert r.status_code == 404

# ─── Identidad del proyecto para la carátula del Libro de Firmas ───────────────

KEY = {"X-Bridge-Key": "test-bridge-key"}
IDENT = {"code": "ABC-SIS-001", "name": "Proyecto Demo", "system_name": "Sistema Demo"}


def _push(client, project=None, extra=None, project_id="proj-1"):
    body = {"json_data": SAMPLE_JSON}
    if project is not None:
        body["project"] = project
    if extra:
        body.update(extra)
    return client.put(f"/bridge/projects/{project_id}/documents/HLRA", json=body, headers=KEY)


def _row(project_id="proj-1"):
    from app.db import get_db
    return get_db().execute(
        "SELECT project_code, system_name, display_name, partner_name FROM rf_projects WHERE id=?",
        (project_id,)).fetchone()


def test_push_without_project_block_still_works(client):
    assert _push(client).status_code == 200
    row = _row()
    assert row["project_code"] is None and row["system_name"] is None


def test_push_stores_project_identity_and_updates_on_resend(client):
    assert _push(client, IDENT).status_code == 200
    row = _row()
    assert (row["project_code"], row["system_name"], row["display_name"]) == ("ABC-SIS-001", "Sistema Demo", "Proyecto Demo")
    # reenvio: code/system_name se actualizan, el nombre ya puesto no se pisa
    assert _push(client, {"code": "ABC-SIS-002", "name": "Otro nombre", "system_name": "Sistema 2"}).status_code == 200
    row = _row()
    assert (row["project_code"], row["system_name"], row["display_name"]) == ("ABC-SIS-002", "Sistema 2", "Proyecto Demo")
    # string vacio = el gestor ya no tiene el dato -> se borra; clave ausente no toca
    assert _push(client, {"code": ""}).status_code == 200
    row = _row()
    assert row["project_code"] is None and row["system_name"] == "Sistema 2"


def test_push_fills_identity_of_existing_project_without_it(client):
    """Proyecto que ya existia en Firmas (sin las columnas nuevas pobladas) se completa con el proximo envio."""
    _push(client)
    assert _row()["project_code"] is None
    _push(client, IDENT)
    assert _row()["project_code"] == "ABC-SIS-001"


@pytest.mark.parametrize("bad", [
    {"code": "x" * 65},
    {"system_name": "y" * 201},
    {"name": "z" * 201},
    {"code": "AB\u202eC-1"},   # caracter bidi de formato
    {"code": "AB\x07C"},        # control
    {"code": 123},              # tipo incorrecto
])
def test_push_rejects_invalid_identity(client, bad):
    assert _push(client, bad).status_code == 422
    from app.db import get_db
    assert get_db().execute("SELECT 1 FROM rf_projects WHERE id='proj-1'").fetchone() is None


def test_identity_is_not_interpreted_as_sql(client):
    evil = "x'; DROP TABLE rf_projects;--"
    assert _push(client, {"code": evil}).status_code == 200
    assert _row()["project_code"] == evil


def test_signature_book_exposes_project_meta_and_wrapper_uses_it(client, drp_client):
    _push(client, IDENT, extra={"branding": {"name": "Empresa Demo", "logo": None}})
    r = drp_client.get("/projects/proj-1/signature-book")
    assert r.status_code == 200, r.text
    meta = r.json()["proyecto"]
    assert meta == {"projectId": "proj-1", "code": "ABC-SIS-001", "systemName": "Sistema Demo", "client": "Empresa Demo"}
    from app.routers.book import wrap_signature_book_as_document
    w = wrap_signature_book_as_document({"firmantes": [], "documentos": []}, "proj-1", project_meta=meta)
    assert w["package"] == {"code": "ABC-SIS-001", "systemName": "Sistema Demo", "client": "Empresa Demo"}
    assert w["document"]["code"] == "LIBRO-FIRMAS-ABC-SIS-001"
    assert w["document"]["extras"] == {"ID interno del proyecto": "proj-1"}


def test_signature_book_meta_falls_back_to_display_name_without_system_name(client, drp_client):
    _push(client, {"name": "Proyecto Demo"})
    meta = drp_client.get("/projects/proj-1/signature-book").json()["proyecto"]
    assert meta["systemName"] == "Proyecto Demo" and meta["code"] == ""
    from app.routers.book import wrap_signature_book_as_document
    w = wrap_signature_book_as_document({"firmantes": [], "documentos": []}, "proj-1", project_meta=meta)
    assert w["document"]["code"] == "LIBRO-FIRMAS-proj-1" and "extras" not in w["document"]
