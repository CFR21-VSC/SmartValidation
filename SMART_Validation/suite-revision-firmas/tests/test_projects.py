"""Tests de ciclo de vida de proyectos, borrado de documentos, audit trail de
sistema (separado del People Book), y el paquete para el Libro de Validación."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import VALID_PDF_B64, accept_signature_consent, work_drp_for

SAMPLE_JSON = {"type": "HLRA", "metadata": {"title": "Demo"}, "secciones": [
    {"titulo": "Propósito", "contenido": "texto original"}
]}


@pytest.fixture
def cliente(drp_client):
    created = drp_client.post(
        "/users",
        json={
            "username": "cliente-proj", "email": "cliente-proj@example.com",
            "display_name": "Cliente Proj", "role": "cliente",
        },
    )
    user_id = created.json()["user_id"]
    token = created.json()["invite_link"].split("token=")[-1]
    cli = TestClient(app)
    cli.post("/invite/accept", json={"token": token, "password": "password123", "pin": "1234"})
    accept_signature_consent(cli)
    return cli, user_id


def _seal_document(drp_with_pin, cliente_tuple, project_id="proj-1", doc_type="HLRA"):
    """Recorre el circuito completo hasta sellar el documento. Devuelve el drp_id."""
    cli, user_id = cliente_tuple
    drp_with_pin.put(f"/projects/{project_id}/documents/{doc_type}", json={"json_data": SAMPLE_JSON})
    drp_with_pin.post(f"/users/{user_id}/grants", json={"project_id": project_id, "doc_type": doc_type})
    work = work_drp_for(drp_with_pin, project_id, doc_type)
    drp_id = work.uid
    fp = drp_with_pin.get(f"/projects/{project_id}/documents/{doc_type}").json()["content_fingerprint"]

    cli.post(
        f"/projects/{project_id}/documents/{doc_type}/review-signatures",
        json={"pin": "1234", "content_fingerprint": fp},
    )
    work.post(
        f"/projects/{project_id}/documents/{doc_type}/review-signatures",
        json={"pin": "9999", "content_fingerprint": fp},
    )

    work.post(f"/projects/{project_id}/documents/{doc_type}/close-review", json={"pin": "9999"})
    work.post(
        f"/projects/{project_id}/documents/{doc_type}/approval-round",
        json={"signers": [
            {"user_id": user_id, "role_label": "Revisor", "sign_order": 1},
            {"user_id": drp_id, "role_label": "Aprobador", "sign_order": 2},
        ]},
    )
    cli.post(
        f"/projects/{project_id}/documents/{doc_type}/approval-round/sign",
        json={"pin": "1234", "justification_text": "ok", "content_fingerprint": fp},
    )
    work.post(
        f"/projects/{project_id}/documents/{doc_type}/approval-round/sign",
        json={
            "pin": "9999", "justification_text": "ok", "pdf_base64": VALID_PDF_B64,
            "content_fingerprint": fp,
        },
    )
    return drp_id


@pytest.fixture
def drp_with_pin(drp_client):
    drp_client.post("/auth/set-pin", json={"pin": "9999"})
    accept_signature_consent(drp_client)
    return drp_client


# ─── Ciclo de vida de proyectos ────────────────────────────────────────────

def test_close_project_blocks_new_loads(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    r = drp_with_pin.patch("/projects/proj-1/close")
    assert r.status_code == 200

    blocked = drp_with_pin.put("/projects/proj-1/documents/URS", json={"json_data": {"type": "URS"}})
    assert blocked.status_code == 409


def test_close_nonexistent_project_404(drp_with_pin):
    r = drp_with_pin.patch("/projects/no-existe/close")
    assert r.status_code == 404


def test_close_twice_conflict(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.patch("/projects/proj-1/close")
    r = drp_with_pin.patch("/projects/proj-1/close")
    assert r.status_code == 409


def test_archive_hides_from_default_list_but_reappears_with_flag(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.patch("/projects/proj-1/archive")

    default_list = drp_with_pin.get("/projects").json()["projects"]
    assert "proj-1" not in [p["id"] for p in default_list]

    full_list = drp_with_pin.get("/projects?include_archived=true").json()["projects"]
    proj = next(p for p in full_list if p["id"] == "proj-1")
    assert proj["status"] == "archived"


def _estado(pid="proj-1"):
    from app.db import get_db
    r = get_db().execute("SELECT status, closed_at, archived_at FROM rf_projects WHERE id=?", (pid,)).fetchone()
    return dict(r)


def _eventos(tipo):
    from app.db import get_db
    return [dict(r) for r in get_db().execute(
        "SELECT description FROM rf_system_audit_log WHERE event_type=? ORDER BY id", (tipo,)).fetchall()]


def test_un_proyecto_cerrado_no_se_reabre_y_el_intento_queda_auditado_con_codigo_fijo(drp_with_pin):
    """Lo cerrado no se reabre ni se edita: la correccion se documenta por adenda, fuera del proyecto."""
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    assert drp_with_pin.patch("/projects/proj-1/close").status_code == 200
    antes = _estado()
    r = drp_with_pin.patch("/projects/proj-1/reopen")
    assert r.status_code == 409 and "adenda" in r.text and "cerrado" in r.text, r.text
    assert _estado() == antes and antes["status"] == "closed" and antes["closed_at"] is not None
    ev = _eventos("project_reopen_rejected")
    assert len(ev) == 1 and ev[0]["description"] == "intento de reapertura de un proyecto cerrado"
    blocked = drp_with_pin.put("/projects/proj-1/documents/URS", json={"json_data": {"type": "URS"}})
    assert blocked.status_code == 409


def test_desarchivar_un_proyecto_que_nunca_se_cerro_lo_vuelve_a_activo(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    assert drp_with_pin.patch("/projects/proj-1/archive").status_code == 200
    assert drp_with_pin.patch("/projects/proj-1/reopen").status_code == 200
    e = _estado()
    assert e["status"] == "active" and e["closed_at"] is None and e["archived_at"] is None
    r = drp_with_pin.put("/projects/proj-1/documents/URS", json={"json_data": {"type": "URS"}})
    assert r.status_code == 200


def test_archivar_un_cerrado_conserva_la_marca_de_cierre_y_desarchivar_vuelve_a_cerrado(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.patch("/projects/proj-1/close")
    cierre = _estado()["closed_at"]
    assert drp_with_pin.patch("/projects/proj-1/archive").status_code == 200
    e = _estado()
    assert e["status"] == "archived" and e["closed_at"] == cierre and e["archived_at"] is not None
    assert drp_with_pin.patch("/projects/proj-1/reopen").status_code == 200          # desarchivar
    e = _estado()
    assert e["status"] == "closed" and e["closed_at"] == cierre and e["archived_at"] is None, e
    blocked = drp_with_pin.put("/projects/proj-1/documents/URS", json={"json_data": {"type": "URS"}})
    assert blocked.status_code == 409
    assert drp_with_pin.patch("/projects/proj-1/reopen").status_code == 409          # y de cerrado ya no sale


def test_cerrar_un_archivado_ya_cerrado_no_pisa_la_marca_de_cierre(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.patch("/projects/proj-1/close")
    cierre = _estado()["closed_at"]
    drp_with_pin.patch("/projects/proj-1/archive")
    assert drp_with_pin.patch("/projects/proj-1/close").status_code == 200
    assert _estado()["closed_at"] == cierre


def test_reabrir_un_documento_de_un_proyecto_cerrado_o_archivado_se_rechaza(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    for accion in ("close", "archive"):
        drp_with_pin.patch(f"/projects/proj-1/{accion}")
        r = drp_with_pin.post("/projects/proj-1/documents/HLRA/reopen", json={"reason": "corregir"})
        assert r.status_code == 409 and "no admite cambios" in r.text, (accion, r.text)
        if accion == "close":
            drp_with_pin.patch("/projects/proj-1/archive")


# ─── Nombre legible del proyecto (display_name) ────────────────────────────

def test_rename_project_sets_display_name(drp_with_pin):
    drp_with_pin.put("/projects/proj_1787502900396_eo1jan/documents/HLRA", json={"json_data": SAMPLE_JSON})
    r = drp_with_pin.patch(
        "/projects/proj_1787502900396_eo1jan/display-name", json={"display_name": "Testing formal"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["display_name"] == "Testing formal"

    listed = drp_with_pin.get("/projects").json()["projects"]
    proj = next(p for p in listed if p["id"] == "proj_1787502900396_eo1jan")
    assert proj["display_name"] == "Testing formal"


def test_rename_project_does_not_change_the_real_id(drp_with_pin):
    """El id sigue siendo la clave que usaría el bridge para encontrar el proyecto --
    renombrar es puramente cosmético."""
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.patch("/projects/proj-1/display-name", json={"display_name": "Nombre lindo"})

    # El documento se sigue pudiendo pushear/leer con el MISMO id de siempre.
    doc = drp_with_pin.get("/projects/proj-1/documents/HLRA")
    assert doc.status_code == 200
    assert doc.json()["document"]["project_id"] == "proj-1"


def test_rename_project_empty_clears_display_name(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.patch("/projects/proj-1/display-name", json={"display_name": "Nombre lindo"})
    cleared = drp_with_pin.patch("/projects/proj-1/display-name", json={"display_name": "  "})
    assert cleared.json()["display_name"] is None

    proj = next(p for p in drp_with_pin.get("/projects").json()["projects"] if p["id"] == "proj-1")
    assert proj["display_name"] is None


def test_rename_project_requires_drp(cliente):
    cli, _user_id = cliente
    r = cli.patch("/projects/proj-1/display-name", json={"display_name": "no debería poder"})
    assert r.status_code == 403


# ─── Branding editable directo desde Firmas (pedido del usuario, 2026-09-19: "agreguemoslo
# en la suite de firmas así queda todo centralizado" -- antes solo llegaba vía el bridge de
# Validación) ────────────────────────────────────────────────────────────────────────────

def test_set_project_branding(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    r = drp_with_pin.patch(
        "/projects/proj-1/branding",
        json={"partner_name": "EMARA", "partner_logo": "data:image/png;base64,xx"},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "partner_name": "EMARA", "partner_logo": "data:image/png;base64,xx"}

    listed = next(p for p in drp_with_pin.get("/projects").json()["projects"] if p["id"] == "proj-1")
    assert listed["partner_name"] == "EMARA"
    assert listed["partner_logo"] == "data:image/png;base64,xx"


def test_set_project_branding_rejects_non_data_url_logo(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    r = drp_with_pin.patch(
        "/projects/proj-1/branding",
        json={"partner_name": "EMARA", "partner_logo": "https://evil.example/logo.png"},
    )
    assert r.status_code == 400


def test_set_project_branding_name_only_keeps_existing_logo(drp_with_pin):
    """partner_logo omitido (None) = no tocar -- solo se actualiza el nombre."""
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.patch(
        "/projects/proj-1/branding",
        json={"partner_name": "EMARA", "partner_logo": "data:image/png;base64,xx"},
    )
    r = drp_with_pin.patch("/projects/proj-1/branding", json={"partner_name": "EMARA Renombrado"})
    assert r.status_code == 200, r.text
    assert r.json()["partner_logo"] == "data:image/png;base64,xx"


def test_set_project_branding_empty_logo_removes_it(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.patch(
        "/projects/proj-1/branding",
        json={"partner_name": "EMARA", "partner_logo": "data:image/png;base64,xx"},
    )
    r = drp_with_pin.patch("/projects/proj-1/branding", json={"partner_name": "EMARA", "partner_logo": ""})
    assert r.status_code == 200, r.text
    assert r.json()["partner_logo"] is None


def test_set_project_branding_requires_drp(cliente):
    cli, _user_id = cliente
    r = cli.patch("/projects/proj-1/branding", json={"partner_name": "no debería poder"})
    assert r.status_code == 403


def test_set_project_branding_reflected_in_document_read(drp_with_pin, cliente):
    """El branding fijado desde acá tiene que aparecer en partner_branding al leer un
    documento -- mismo campo que ya usa el render/PDF."""
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.patch(
        "/projects/proj-1/branding",
        json={"partner_name": "EMARA", "partner_logo": "data:image/png;base64,xx"},
    )
    doc = drp_with_pin.get("/projects/proj-1/documents/HLRA").json()
    assert doc["partner_branding"] == {"name": "EMARA", "logo": "data:image/png;base64,xx"}


def test_rename_missing_project_404(drp_with_pin):
    r = drp_with_pin.patch("/projects/proj-x/display-name", json={"display_name": "x"})
    assert r.status_code == 404


def test_delete_project_blocked_if_sealed_document(drp_with_pin, cliente):
    _seal_document(drp_with_pin, cliente)
    r = drp_with_pin.delete("/projects/proj-1")
    assert r.status_code == 409
    assert "HLRA" in r.text


def test_delete_project_happy_path_removes_everything(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    r = drp_with_pin.delete("/projects/proj-1")
    assert r.status_code == 200

    projects = drp_with_pin.get("/projects").json()["projects"]
    assert "proj-1" not in [p["id"] for p in projects]

    gone = drp_with_pin.get("/projects/proj-1/documents/HLRA")
    assert gone.status_code == 404


def test_lifecycle_self_heals_legacy_project_without_projects_row(drp_with_pin, cliente):
    """Reproduce el bug real de QA 2026-08-30: un proyecto cargado ANTES de que
    existiera rf_projects (fase 5) no tenía fila propia, y close/delete devolvían
    404 en vez de evaluar el bloqueo por sellado."""
    from app.db import get_db

    _seal_document(drp_with_pin, cliente)  # sella HLRA en proj-1
    get_db().execute("DELETE FROM rf_projects WHERE id='proj-1'")  # simula el estado legacy
    get_db().commit()

    # El bloqueo por sellado debe evaluarse igual (409, no 404) aunque no haya fila.
    r = drp_with_pin.delete("/projects/proj-1")
    assert r.status_code == 409
    assert "HLRA" in r.text

    # Y la fila queda creada (self-healing) para las próximas veces.
    healed = drp_with_pin.get("/projects?include_archived=true").json()["projects"]
    assert any(p["id"] == "proj-1" and p["status"] == "active" for p in healed)


def test_close_self_heals_legacy_project(drp_with_pin):
    from app.db import get_db

    drp_with_pin.put("/projects/proj-legacy/documents/HLRA", json={"json_data": SAMPLE_JSON})
    get_db().execute("DELETE FROM rf_projects WHERE id='proj-legacy'")
    get_db().commit()

    r = drp_with_pin.patch("/projects/proj-legacy/close")
    assert r.status_code == 200


def test_delete_project_requires_drp(cliente):
    cli, _uid = cliente
    r = cli.delete("/projects/proj-1")
    assert r.status_code == 403


def test_project_lifecycle_requires_drp(cliente):
    cli, _uid = cliente
    assert cli.patch("/projects/proj-1/close").status_code == 403
    assert cli.patch("/projects/proj-1/archive").status_code == 403
    assert cli.patch("/projects/proj-1/reopen").status_code == 403


# ─── Borrado de un documento puntual ────────────────────────────────────────

def test_delete_document_blocked_if_sealed(drp_with_pin, cliente):
    _seal_document(drp_with_pin, cliente)
    r = drp_with_pin.delete("/projects/proj-1/documents/HLRA")
    assert r.status_code == 409


def test_delete_document_happy_path(drp_with_pin):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    r = drp_with_pin.delete("/projects/proj-1/documents/HLRA")
    assert r.status_code == 200
    assert drp_with_pin.get("/projects/proj-1/documents/HLRA").status_code == 404


def test_delete_document_requires_drp(cliente):
    cli, _uid = cliente
    r = cli.delete("/projects/proj-1/documents/HLRA")
    assert r.status_code == 403


# ─── Audit trail de sistema (separado del People Book) ─────────────────────

def test_system_audit_log_records_lifecycle_and_admin_actions(drp_with_pin, cliente):
    cli, user_id = cliente
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    grant = drp_with_pin.post(f"/users/{user_id}/grants", json={"project_id": "proj-1", "doc_type": "HLRA"})
    grant_id = drp_with_pin.get(f"/users/{user_id}/grants").json()["grants"][0]["id"]
    drp_with_pin.delete(f"/users/{user_id}/grants/{grant_id}")
    drp_with_pin.delete("/projects/proj-1/documents/HLRA")
    drp_with_pin.put("/projects/proj-1/documents/URS", json={"json_data": {"type": "URS"}})
    drp_with_pin.patch("/projects/proj-1/close")

    events = drp_with_pin.get("/projects/proj-1/audit-log").json()["events"]
    event_types = [e["event_type"] for e in events]
    assert "grant_created" in event_types
    assert "grant_revoked" in event_types
    assert "document_deleted" in event_types
    assert "project_closed" in event_types
    # user_created no lleva project_id (es un evento global), no debería aparecer acá.
    assert "user_created" not in event_types


def test_system_audit_log_requires_drp(cliente):
    cli, _uid = cliente
    r = cli.get("/projects/proj-1/audit-log")
    assert r.status_code == 403


def test_grant_log_messages_are_human_readable_not_raw_uuid(drp_with_pin, cliente):
    """Reportado por el usuario: 'otorgó acceso a usuario <uuid>' es intrazable —
    tiene que mostrar el nombre/email de la persona, no su id interno."""
    cli, user_id = cliente
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.post(f"/users/{user_id}/grants", json={"project_id": "proj-1", "doc_type": "HLRA"})
    grant_id = drp_with_pin.get(f"/users/{user_id}/grants").json()["grants"][0]["id"]
    drp_with_pin.delete(f"/users/{user_id}/grants/{grant_id}")

    events = drp_with_pin.get("/projects/proj-1/audit-log").json()["events"]
    created = next(e for e in events if e["event_type"] == "grant_created")
    revoked = next(e for e in events if e["event_type"] == "grant_revoked")
    assert user_id not in created["description"]
    assert user_id not in revoked["description"]
    assert "Cliente Proj" in created["description"]
    assert "Cliente Proj" in revoked["description"]


def test_global_audit_log_shows_events_across_all_projects(drp_with_pin, cliente):
    cli, user_id = cliente
    drp_with_pin.put("/projects/proj-a/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.put("/projects/proj-b/documents/URS", json={"json_data": {"type": "URS"}})
    drp_with_pin.patch("/projects/proj-a/close")
    drp_with_pin.patch("/projects/proj-b/archive")

    events = drp_with_pin.get("/audit-log").json()["events"]
    project_ids = {e["project_id"] for e in events}
    assert "proj-a" in project_ids
    assert "proj-b" in project_ids
    event_types = [e["event_type"] for e in events]
    assert "project_closed" in event_types
    assert "project_archived" in event_types


def test_global_audit_log_requires_drp(cliente):
    cli, _uid = cliente
    r = cli.get("/audit-log")
    assert r.status_code == 403


def test_document_deletion_does_not_pollute_people_book(drp_with_pin):
    """El borrado de un documento es una acción administrativa — va al audit trail
    de sistema, no al People Book (ese es del ciclo GxP del documento)."""
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.delete("/projects/proj-1/documents/HLRA")
    # El documento ya no existe, pero el people-book histórico de mientras existió
    # sigue consultable (no se destruyen audit trails) — solo tiene el evento de carga.
    people_book = drp_with_pin.get("/projects/proj-1/documents/HLRA/people-book").json()["events"]
    event_types = [e["event_type"] for e in people_book]
    assert "document_loaded" in event_types
    assert "document_deleted" not in event_types


# ─── Paquete del Libro de Validación (Tomo I) ───────────────────────────────

def test_book_package_only_includes_sealed_documents(drp_with_pin, cliente):
    drp_with_pin.put("/projects/proj-1/documents/URS", json={"json_data": {"type": "URS", "secciones": []}})
    _seal_document(drp_with_pin, cliente)  # sella HLRA

    pkg = drp_with_pin.get("/projects/proj-1/book-package").json()
    # Ronda 19: LIBRO_FIRMAS se antepone automáticamente en cuanto hay al menos un documento
    # sellado (acá HLRA) -- no es un documento "sellado" cargado por el usuario, es una
    # proyección sintética del capítulo de firmas, ver wrap_signature_book_as_document.
    assert [d["type"] for d in pkg["documents"]] == ["LIBRO_FIRMAS", "HLRA"]
    assert pkg["skipped_not_sealed"] == ["URS"]


def test_book_package_injects_signature_section(drp_with_pin, cliente):
    """Ronda 20: 'tabla-firmas-final' fue eliminado del sistema de renderizado (siempre vacío
    en los documentos reales, reemplazado por el Libro de Firmas) -- la sección inyectada
    ahora es 'firmas-horizontales', con revisión y aprobación en listas separadas."""
    _seal_document(drp_with_pin, cliente)
    pkg = drp_with_pin.get("/projects/proj-1/book-package").json()
    doc = next(d for d in pkg["documents"] if d["type"] == "HLRA")["data"]
    fh = next(s for s in doc["secciones"] if s.get("tipo") == "firmas-horizontales")
    assert fh["tipoDocumento"] == "HLRA"
    assert fh["sellado"] is True
    todas = fh["firmasRevision"] + fh["firmasAprobacion"]
    assert len(todas) == 4  # 2 firmas de revisión + 2 de aprobación
    roles = {f["rol"] for f in todas}
    assert "Revisor" in roles and "Aprobador" in roles
    for f in todas:
        assert f["nombre"]
        assert f["iniciales"]
        assert f["fecha"]


def test_book_package_preserves_original_sections(drp_with_pin, cliente):
    """La sección inyectada no debe pisar el resto del contenido del documento."""
    _seal_document(drp_with_pin, cliente)
    pkg = drp_with_pin.get("/projects/proj-1/book-package").json()
    doc = next(d for d in pkg["documents"] if d["type"] == "HLRA")["data"]
    titles = [s.get("titulo") for s in doc["secciones"]]
    assert "Propósito" in titles


def test_book_package_expone_la_identidad_del_proyecto(drp_with_pin, cliente):
    """La tapa y el encabezado del libro usan el código legible y el nombre del sistema del proyecto (no «No informado»)."""
    _seal_document(drp_with_pin, cliente)
    from app.db import get_db
    db = get_db()
    db.execute("UPDATE rf_projects SET project_code=?, system_name=?, partner_name=? WHERE id=?",
               ("MUE-SIS-001", "Sistema de Muestra", "Cliente de Muestra S. A.", "proj-1"))
    db.commit()
    pkg = drp_with_pin.get("/projects/proj-1/book-package").json()
    assert pkg["proyecto"]["code"] == "MUE-SIS-001"
    assert pkg["proyecto"]["systemName"] == "Sistema de Muestra"
    assert pkg["proyecto"]["client"] == "Cliente de Muestra S. A."


def test_book_package_requires_drp(cliente):
    cli, _uid = cliente
    r = cli.get("/projects/proj-1/book-package")
    assert r.status_code == 403


# ─── Dossier en vivo (estado + KPIs de ciclo, sección pedida 2026-08-31) ────

def test_dossier_kpis_after_full_seal_cycle(drp_with_pin, cliente):
    _seal_document(drp_with_pin, cliente)
    r = drp_with_pin.get("/projects/proj-1/dossier")
    assert r.status_code == 200
    doc = r.json()["documents"][0]

    assert doc["doc_type"] == "HLRA"
    assert doc["locked"] is True
    assert doc["first_review_signed_at"] is not None
    assert doc["sealed_at"] is not None
    # Los tres KPIs se pueden calcular porque el circuito llegó hasta el sellado.
    assert doc["kpi_load_to_review_s"] is not None and doc["kpi_load_to_review_s"] >= 0
    assert doc["kpi_review_to_seal_s"] is not None and doc["kpi_review_to_seal_s"] >= 0
    assert doc["kpi_total_s"] is not None and doc["kpi_total_s"] >= 0
    # El total tiene que ser consistente con la suma de sus dos partes.
    assert doc["kpi_total_s"] == pytest.approx(doc["kpi_load_to_review_s"] + doc["kpi_review_to_seal_s"], abs=1)


def test_dossier_kpis_null_before_document_progresses(drp_with_pin):
    """Un documento recién cargado, sin firmas ni sellado, no puede tener KPIs de tiempo
    calculados sobre etapas que todavía no pasaron -- deben quedar en null, no en 0 ni error."""
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    doc = drp_with_pin.get("/projects/proj-1/dossier").json()["documents"][0]
    assert doc["locked"] is False
    assert doc["first_review_signed_at"] is None
    assert doc["sealed_at"] is None
    assert doc["kpi_load_to_review_s"] is None
    assert doc["kpi_review_to_seal_s"] is None
    assert doc["kpi_total_s"] is None
    assert doc["pending_comments"] == 0


def test_dossier_scoped_by_role_for_client(drp_with_pin, cliente):
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.put("/projects/proj-1/documents/URS", json={"json_data": {"type": "URS"}})
    cli, user_id = cliente
    drp_with_pin.post(f"/users/{user_id}/grants", json={"project_id": "proj-1", "doc_type": "HLRA"})

    drp_view = drp_with_pin.get("/projects/proj-1/dossier").json()["documents"]
    assert {d["doc_type"] for d in drp_view} == {"HLRA", "URS"}

    cli_view = cli.get("/projects/proj-1/dossier").json()["documents"]
    assert {d["doc_type"] for d in cli_view} == {"HLRA"}


def test_dossier_flags_stale_pending_comments(drp_with_pin):
    from app.db import get_db

    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    created = drp_with_pin.post(
        "/projects/proj-1/documents/HLRA/sections/proposito/comments", json={"content": "viejo"}
    )
    comment_id = created.json()["comment"]["id"]

    fresh = drp_with_pin.get("/projects/proj-1/dossier").json()["documents"][0]
    assert fresh["pending_comments"] == 1
    assert fresh["pending_comments_stale"] is False

    # Simula que el comentario lleva varios días sin resolverse (no se puede esperar días
    # reales en un test) -- se manipula directo en la base la única columna de tiempo.
    import time
    old_ts = time.time() - 10 * 86400
    db = get_db()
    db.execute("UPDATE rf_section_comments SET created_at=? WHERE id=?", (old_ts, comment_id))
    db.commit()

    stale = drp_with_pin.get("/projects/proj-1/dossier").json()["documents"][0]
    assert stale["pending_comments"] == 1
    assert stale["pending_comments_stale"] is True


def test_dossier_pending_comments_does_not_count_replies(drp_with_pin):
    """Regresión: una respuesta (hilo, sección 2026-09-01) queda siempre con resolved=0 --
    si el conteo no filtrara parent_id IS NULL, un solo hilo con respuestas contaría como
    varios comentarios pendientes."""
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    root_id = drp_with_pin.post(
        "/projects/proj-1/documents/HLRA/sections/proposito/comments", json={"content": "pregunta"}
    ).json()["comment"]["id"]
    drp_with_pin.post(
        "/projects/proj-1/documents/HLRA/sections/proposito/comments",
        json={"content": "respuesta 1", "parent_id": root_id},
    )
    drp_with_pin.post(
        "/projects/proj-1/documents/HLRA/sections/proposito/comments",
        json={"content": "respuesta 2", "parent_id": root_id},
    )

    doc = drp_with_pin.get("/projects/proj-1/dossier").json()["documents"][0]
    assert doc["pending_comments"] == 1  # el hilo cuenta una sola vez, no 3


def test_dossier_requires_auth(client):
    r = client.get("/projects/proj-1/dossier")
    assert r.status_code == 401


def test_dossier_flags_open_approval_round_until_sealed(drp_with_pin, cliente):
    cli, user_id = cliente
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.post(f"/users/{user_id}/grants", json={"project_id": "proj-1", "doc_type": "HLRA"})
    work = work_drp_for(drp_with_pin, "proj-1", "HLRA")
    drp_id = work.uid

    before = drp_with_pin.get("/projects/proj-1/dossier").json()["documents"][0]
    assert before["has_open_approval_round"] is False

    work.post("/projects/proj-1/documents/HLRA/close-review", json={"pin": "9999"})
    work.post(
        "/projects/proj-1/documents/HLRA/approval-round",
        json={"signers": [
            {"user_id": user_id, "role_label": "Revisor", "sign_order": 1},
            {"user_id": drp_id, "role_label": "Aprobador", "sign_order": 2},
        ]},
    )
    mid = drp_with_pin.get("/projects/proj-1/dossier").json()["documents"][0]
    assert mid["has_open_approval_round"] is True

    fp = drp_with_pin.get("/projects/proj-1/documents/HLRA").json()["content_fingerprint"]
    cli.post(
        "/projects/proj-1/documents/HLRA/approval-round/sign",
        json={"pin": "1234", "justification_text": "ok", "content_fingerprint": fp},
    )
    work.post(
        "/projects/proj-1/documents/HLRA/approval-round/sign",
        json={
            "pin": "9999", "justification_text": "ok", "pdf_base64": VALID_PDF_B64,
            "content_fingerprint": fp,
        },
    )
    after = drp_with_pin.get("/projects/proj-1/dossier").json()["documents"][0]
    assert after["has_open_approval_round"] is False
    assert after["locked"] is True


def test_book_package_expone_personal_firmantes_e_involucrados(drp_with_pin, cliente, client):
    """El paquete trae `personal`: firmantes agrupados desde las firmas propias (solo documentos sellados) e involucrados
    que mando el gestor, sin repetir a quien ya firma y sin correos."""
    _seal_document(drp_with_pin, cliente)
    r = client.put("/bridge/projects/proj-1/documents/URS", headers={"X-Bridge-Key": "test-bridge-key"}, json={
        "json_data": {"type": "URS", "secciones": []},
        "project": {"involucrados": [{"nombre": "Eva Ejemplo", "rol": "Ejecutora"}, {"nombre": "cliente proj", "rol": "x"}]}})
    assert r.status_code == 200, r.text
    pkg = drp_with_pin.get("/projects/proj-1/book-package").json()
    p = pkg["personal"]
    nombres = {f["nombre"] for f in p["firmantes"]}
    assert "Cliente Proj" in nombres and len(nombres) == 2
    cli = next(f for f in p["firmantes"] if f["nombre"] == "Cliente Proj")
    assert "Revisor" in cli["roles"]
    assert {(d["doc_type"], d["fase"]) for d in cli["documentos"]} == {("HLRA", "review"), ("HLRA", "approval")}
    assert [x["nombre"] for x in p["involucrados"]] == ["Eva Ejemplo"]
    assert p["involucrados"][0]["iniciales"] == "EE" and "@" not in str(p)


def test_book_package_personal_vacio_cuando_no_hay_involucrados(drp_with_pin, cliente):
    _seal_document(drp_with_pin, cliente)
    p = drp_with_pin.get("/projects/proj-1/book-package").json()["personal"]
    assert p["involucrados"] == [] and len(p["firmantes"]) == 2


def test_el_servidor_rechaza_editar_un_documento_firmado_o_sellado_aunque_la_pantalla_deje_reabrir_la_seccion(drp_with_pin, cliente):
    """«Reabrir seccion» del editor es estado de trabajo en el JSON; guardar ese JSON lo decide el servidor."""
    cli, _uid = cliente
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    drp_with_pin.post(f"/users/{_uid}/grants", json={"project_id": "proj-1", "doc_type": "HLRA"})
    fp = drp_with_pin.get("/projects/proj-1/documents/HLRA").json()["content_fingerprint"]
    editado = {**SAMPLE_JSON, "secciones": [{"titulo": "Propósito", "contenido": "otro", "approved": False}]}
    assert drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": editado}).status_code == 200   # sin firmas: se edita
    fp = drp_with_pin.get("/projects/proj-1/documents/HLRA").json()["content_fingerprint"]
    r = cli.post("/projects/proj-1/documents/HLRA/review-signatures", json={"pin": "1234", "content_fingerprint": fp})
    assert r.status_code == 200, r.text
    r = drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    assert r.status_code == 409 and "firmas" in r.text, r.text                       # con firmas: 409 en el servidor
    antes = drp_with_pin.get("/projects/proj-1/documents/HLRA").json()["content_fingerprint"]
    assert antes == fp


def test_la_pantalla_no_ofrece_reabrir_un_cerrado_solo_desarchivar_y_avisa_que_cerrar_no_tiene_vuelta():
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "static" / "dashboard.html").read_text(encoding="utf-8")
    assert ">Reabrir<" not in html and ">Desarchivar<" in html
    assert "pstatus === 'archived'" in html and "NO tiene vuelta atrás" in html
    assert "podés reabrirlo" not in html and "hasta que lo reabras" not in html


def test_una_carrera_no_reabre_un_cerrado_desarchivar_y_cerrar_se_condicionan_a_lo_leido(drp_with_pin, monkeypatch):
    """La lectura del estado y el UPDATE son dos pasos: si entre medio otro pedido cerro el proyecto, el UPDATE no corre (409)."""
    from app.routers import projects as pr
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    assert drp_with_pin.patch("/projects/proj-1/archive").status_code == 200
    real = pr._get_project_or_404

    def vieja(db, pid, user):                       # lo que se leyo (archivado, nunca cerrado) y luego otro pedido lo cerro
        p = dict(real(db, pid, user))
        db.execute("UPDATE rf_projects SET status='closed', closed_at=123.0 WHERE id=?", (pid,))
        db.commit()
        return p
    monkeypatch.setattr(pr, "_get_project_or_404", vieja)
    r = drp_with_pin.patch("/projects/proj-1/reopen")
    assert r.status_code == 409, r.text
    e = _estado()
    assert e["status"] == "closed" and e["closed_at"] == 123.0, e
    # cerrar y archivar tambien: si el estado cambio desde la lectura, no pisan
    def vieja2(db, pid, user):
        p = dict(real(db, pid, user))
        db.execute("UPDATE rf_projects SET status='archived' WHERE id=?", (pid,))
        db.commit()
        return p
    from app.db import get_db
    get_db().execute("UPDATE rf_projects SET status='active', closed_at=NULL, archived_at=NULL WHERE id='proj-1'")
    get_db().commit()
    db_estado = _estado()
    monkeypatch.setattr(pr, "_get_project_or_404", vieja2)
    assert drp_with_pin.patch("/projects/proj-1/close").status_code == 409
    assert _estado()["status"] == "archived" and _estado()["closed_at"] == db_estado["closed_at"]
