"""Tests de GET /bridge/projects/{id}/documents-status (solo lectura, X-Bridge-Key).

GxP: nunca debe poder concluirse "aprobado" de algo que no está sellado y bloqueado."""
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import VALID_PDF_B64, accept_signature_consent, grant_self, make_work_drp

KEY = {"X-Bridge-Key": "test-bridge-key"}
URL = "/bridge/projects/proj-1/documents-status"
SAMPLE_JSON = {"type": "HLRA", "metadata": {"title": "Análisis ñ"}, "secciones": []}
ALLOWED_DOC_FIELDS = {
    "doc_type", "status", "locked", "review_closed", "approval_round", "sealed_at",
    "json_hash", "signers_total", "signers_signed",
}


@pytest.fixture
def cliente(drp_client):
    created = drp_client.post(
        "/users",
        json={"username": "firmante", "email": "firmante@example.com", "display_name": "Firmante", "role": "cliente"},
    )
    user_id = created.json()["user_id"]
    token = created.json()["invite_link"].split("token=")[-1]
    cli = TestClient(app)
    cli.post("/invite/accept", json={"token": token, "password": "password123", "pin": "1234"})
    accept_signature_consent(cli)
    return cli, user_id


@pytest.fixture
def drp(drp_client):
    """Cuenta de trabajo DRP (no superadmin): el superadministrador no firma documentos."""
    return make_work_drp(drp_client)


def _drp_id(drp):
    return drp.uid


def _push(client, doc_type="HLRA", data=None):
    r = client.put(
        f"/bridge/projects/proj-1/documents/{doc_type}",
        json={"json_data": data or SAMPLE_JSON}, headers=KEY,
    )
    assert r.status_code == 200, r.text


def _fp(drp, doc_type="HLRA"):
    return drp.get(f"/projects/proj-1/documents/{doc_type}").json()["content_fingerprint"]


def _docs(client):
    r = client.get(URL, headers=KEY)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    return {d["doc_type"]: d for d in r.json()["documents"]}


def _open_round(drp, cliente, doc_type="HLRA"):
    cli, uid = cliente
    drp._admin.post(f"/users/{uid}/grants", json={"project_id": "proj-1", "doc_type": doc_type})  # proyecto del puente: privado, asigna el superadmin
    grant_self(drp, "proj-1", doc_type)
    assert drp.post(f"/projects/proj-1/documents/{doc_type}/close-review", json={"pin": "9999"}).status_code == 200
    r = drp.post(
        f"/projects/proj-1/documents/{doc_type}/approval-round",
        json={"signers": [
            {"user_id": uid, "role_label": "Revisor", "sign_order": 1},
            {"user_id": _drp_id(drp), "role_label": "Aprobador", "sign_order": 2},
        ]},
    )
    assert r.status_code == 200, r.text


def _sign_first(drp, cliente, doc_type="HLRA"):
    cli, _ = cliente
    r = cli.post(
        f"/projects/proj-1/documents/{doc_type}/approval-round/sign",
        json={"pin": "1234", "justification_text": "ok", "content_fingerprint": _fp(drp, doc_type)},
    )
    assert r.status_code == 200, r.text


def _seal(drp, cliente, doc_type="HLRA"):
    _sign_first(drp, cliente, doc_type)
    r = drp.post(
        f"/projects/proj-1/documents/{doc_type}/approval-round/sign",
        json={"pin": "9999", "justification_text": "Apruebo", "pdf_base64": VALID_PDF_B64,
              "content_fingerprint": _fp(drp, doc_type)},
    )
    assert r.status_code == 200 and r.json()["sealed"] is True, r.text


# ── auth ──────────────────────────────────────────────────────────────────────

def test_without_token_rejected(client):
    assert client.get(URL).status_code == 401


def test_invalid_token_rejected(client):
    assert client.get(URL, headers={"X-Bridge-Key": "no-es-la-key"}).status_code == 401


def test_session_cookie_alone_rejected(drp_client):
    assert drp_client.get(URL).status_code == 401


def test_invalid_project_id_rejected(client):
    assert client.get("/bridge/projects/a b/documents-status", headers=KEY).status_code == 400
    assert client.get("/bridge/projects/" + "x" * 121 + "/documents-status", headers=KEY).status_code == 400


# ── contenido ─────────────────────────────────────────────────────────────────

def test_unknown_project_returns_empty_list(client):
    r = client.get("/bridge/projects/no-existe/documents-status", headers=KEY)
    assert r.status_code == 200
    assert r.json() == {"ok": True, "documents": []}


def test_document_in_review_without_round(client):
    _push(client)
    d = _docs(client)["HLRA"]
    assert d == {
        "doc_type": "HLRA", "status": "in_review", "locked": False, "review_closed": False,
        "approval_round": None, "sealed_at": None, "json_hash": None,
        "signers_total": 0, "signers_signed": 0,
    }


def test_review_closed_with_open_round_partial_signatures(client, drp, cliente):
    _push(client)
    _open_round(drp, cliente)
    d = _docs(client)["HLRA"]
    assert d["review_closed"] is True
    assert d["approval_round"] == "open"
    assert (d["signers_total"], d["signers_signed"]) == (2, 0)
    _sign_first(drp, cliente)
    d = _docs(client)["HLRA"]
    assert (d["signers_total"], d["signers_signed"]) == (2, 1)
    assert d["locked"] is False and d["status"] == "in_review"
    assert d["sealed_at"] is None and d["json_hash"] is None


def test_sealed_document_all_fields(client, drp, cliente):
    _push(client)
    _open_round(drp, cliente)
    _seal(drp, cliente)
    d = _docs(client)["HLRA"]
    assert d["status"] == "locked" and d["locked"] is True
    assert d["review_closed"] is True
    assert d["approval_round"] == "sealed"
    assert (d["signers_total"], d["signers_signed"]) == (2, 2)
    assert d["sealed_at"] and d["sealed_at"].endswith("+00:00")
    # json_hash reproducible: mismo contenido empujado + document.status="Aprobado",
    # json.dumps(ensure_ascii=False), utf-8, sha256.
    expected = json.loads(json.dumps(SAMPLE_JSON))
    expected.setdefault("document", {})["status"] = "Aprobado"
    assert d["json_hash"] == hashlib.sha256(json.dumps(expected, ensure_ascii=False).encode("utf-8")).hexdigest()
    from app.db import get_db
    stored = get_db().execute("SELECT json_data, json_hash FROM rf_documents").fetchone()
    assert d["json_hash"] == stored["json_hash"] == hashlib.sha256(stored["json_data"].encode("utf-8")).hexdigest()


def test_reopened_after_partial_signing_cannot_conclude_approved(client, drp, cliente):
    _push(client)
    _open_round(drp, cliente)
    _sign_first(drp, cliente)
    r = drp._admin.post("/projects/proj-1/documents/HLRA/reopen", json={"reason": "corregir"})
    assert r.status_code == 200, r.text
    d = _docs(client)["HLRA"]
    assert d["approval_round"] == "cancelled"
    assert d["locked"] is False and d["status"] == "in_review"
    assert d["review_closed"] is False
    assert d["sealed_at"] is None and d["json_hash"] is None
    assert (d["signers_total"], d["signers_signed"]) == (0, 0)


def test_new_round_after_reopen_is_the_one_reported(client, drp, cliente):
    _push(client)
    _open_round(drp, cliente)
    drp._admin.post("/projects/proj-1/documents/HLRA/reopen", json={"reason": "corregir"})
    assert _docs(client)["HLRA"]["approval_round"] == "cancelled"
    _open_round(drp, cliente)
    d = _docs(client)["HLRA"]
    assert d["approval_round"] == "open"
    assert d["signers_total"] == 2


def test_inconsistent_unlock_never_reports_hash_or_sealed_at(client, drp, cliente):
    """Defensa en profundidad: si por cualquier motivo locked=0 pero la ronda figura sealed
    (o locked=1 con ronda cancelada), no se expone sealed_at ni json_hash."""
    from app.db import get_db
    _push(client)
    _open_round(drp, cliente)
    _seal(drp, cliente)
    db = get_db()
    db.execute("UPDATE rf_documents SET locked=0, status='in_review'")
    db.commit()
    d = _docs(client)["HLRA"]
    assert d["locked"] is False and d["sealed_at"] is None and d["json_hash"] is None
    db.execute("UPDATE rf_documents SET locked=1, status='locked'")
    db.execute("UPDATE rf_approval_rounds SET status='cancelled'")
    db.commit()
    d = _docs(client)["HLRA"]
    assert d["approval_round"] == "cancelled" and d["sealed_at"] is None and d["json_hash"] is None


def test_two_documents_in_different_states(client, drp, cliente):
    _push(client, "HLRA")
    _push(client, "URS", {"type": "URS", "secciones": []})
    _open_round(drp, cliente, "HLRA")
    _seal(drp, cliente, "HLRA")
    docs = _docs(client)
    assert set(docs) == {"HLRA", "URS"}
    assert docs["HLRA"]["approval_round"] == "sealed" and docs["HLRA"]["locked"] is True
    assert docs["URS"]["approval_round"] is None and docs["URS"]["locked"] is False
    assert docs["URS"]["json_hash"] is None


def test_only_documents_of_requested_project(client):
    _push(client)
    client.put("/bridge/projects/otro/documents/HLRA", json={"json_data": SAMPLE_JSON}, headers=KEY)
    r = client.get("/bridge/projects/otro/documents-status", headers=KEY)
    assert len(r.json()["documents"]) == 1
    assert len(client.get(URL, headers=KEY).json()["documents"]) == 1


def test_response_has_no_extra_fields(client, drp, cliente):
    _push(client)
    _open_round(drp, cliente)
    _seal(drp, cliente)
    body = client.get(URL, headers=KEY).json()
    assert set(body) == {"ok", "documents"}
    for d in body["documents"]:
        assert set(d) == ALLOWED_DOC_FIELDS
    text = json.dumps(body)
    assert "firmante" not in text and "Análisis" not in text and "Aprobador" not in text


def test_endpoint_is_read_only(client):
    _push(client)
    from app.db import get_db
    db = get_db()
    before = db.execute("SELECT COUNT(*) AS n FROM rf_system_audit_log").fetchone()["n"]
    client.get(URL, headers=KEY)
    assert db.execute("SELECT COUNT(*) AS n FROM rf_system_audit_log").fetchone()["n"] == before
