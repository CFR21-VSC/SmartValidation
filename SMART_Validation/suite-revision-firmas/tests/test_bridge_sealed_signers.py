"""Tests de GET /bridge/projects/{id}/sealed-signers (solo lectura, X-Bridge-Key)."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.doc_order import DOC_TYPE_ORDER
from tests.conftest import VALID_PDF_B64, accept_signature_consent, grant_self, make_work_drp

KEY = {"X-Bridge-Key": "test-bridge-key"}
URL = "/bridge/projects/proj-1/sealed-signers"
SAMPLE_JSON = {"type": "HLRA", "metadata": {"title": "Análisis"}, "secciones": []}
ENTRY_FIELDS = {
    "doc_type", "round_status", "phase", "signed_at", "role_label", "display_name",
    "signature_name", "username", "sign_order", "audit_hash", "json_hash",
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


def _push(client, doc_type="HLRA"):
    r = client.put(f"/bridge/projects/proj-1/documents/{doc_type}",
                   json={"json_data": {**SAMPLE_JSON, "type": doc_type}}, headers=KEY)
    assert r.status_code == 200, r.text


def _fp(drp, doc_type="HLRA"):
    return drp.get(f"/projects/proj-1/documents/{doc_type}").json()["content_fingerprint"]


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
        json={"pin": "1234", "justification_text": "justificacion-secreta", "content_fingerprint": _fp(drp, doc_type)},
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


def _entries(client, url=URL):
    r = client.get(url, headers=KEY)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    return r.json()["entries"]


# ── auth ──────────────────────────────────────────────────────────────────────

def test_without_token_rejected(client):
    assert client.get(URL).status_code == 401


def test_invalid_token_rejected(client):
    assert client.get(URL, headers={"X-Bridge-Key": "no-es-la-key"}).status_code == 401


def test_session_cookie_alone_rejected(drp_client):
    assert drp_client.get(URL).status_code == 401


# ── contenido ─────────────────────────────────────────────────────────────────

def test_sealed_document_two_approvers(client, drp, cliente):
    _push(client)
    _open_round(drp, cliente)
    _seal(drp, cliente)
    entries = _entries(client)
    assert len(entries) == 2
    for e in entries:
        assert set(e) == ENTRY_FIELDS
        assert e["doc_type"] == "HLRA"
        assert e["round_status"] == "sealed" and e["phase"] == "approval"
        assert isinstance(e["signed_at"], float)
        assert e["audit_hash"] and e["json_hash"]
    assert [e["sign_order"] for e in entries] == [1, 2]
    assert [e["role_label"] for e in entries] == ["Revisor", "Aprobador"]
    assert entries[0]["username"] == "firmante"
    assert entries[0]["display_name"]


def test_never_leaks_justification_or_content(client, drp, cliente):
    _push(client)
    _open_round(drp, cliente)
    _seal(drp, cliente)
    raw = client.get(URL, headers=KEY).text
    assert "justificacion-secreta" not in raw and "justification_text" not in raw
    assert "json_data" not in raw and "secciones" not in raw


def test_open_round_has_no_entries(client, drp, cliente):
    _push(client)
    _open_round(drp, cliente)
    _sign_first(drp, cliente)
    assert _entries(client) == []


def test_reopened_document_has_no_entries(client, drp, cliente):
    _push(client)
    _open_round(drp, cliente)
    _seal(drp, cliente)
    assert len(_entries(client)) == 2
    # Un documento sellado no se reabre por la API de usuario: se simula el estado resultante
    # de una reapertura (ronda vigente cancelada, documento desbloqueado) y el inconsistente
    # (ronda cancelada pero locked=1); en ninguno debe haber firmantes.
    from app.db import get_db
    db = get_db()
    db.execute("UPDATE rf_approval_rounds SET status='cancelled'")
    db.commit()
    assert _entries(client) == []
    db.execute("UPDATE rf_documents SET locked=0")
    db.commit()
    assert _entries(client) == []


def test_invalidated_signer_excluded(client, drp, cliente):
    _push(client)
    _open_round(drp, cliente)
    _seal(drp, cliente)
    from app.db import get_db
    db = get_db()
    db.execute("UPDATE rf_approval_signers SET invalidated_at=1.0 WHERE sign_order=1")
    db.commit()
    entries = _entries(client)
    assert [e["sign_order"] for e in entries] == [2]


def test_unknown_project_returns_empty(client):
    assert _entries(client, "/bridge/projects/no-existe/sealed-signers") == []


def test_invalid_project_id_rejected(client):
    assert client.get("/bridge/projects/a b/sealed-signers", headers=KEY).status_code == 400
    assert client.get("/bridge/projects/..%2Fx/sealed-signers", headers=KEY).status_code in (400, 404)
    assert client.get("/bridge/projects/" + "x" * 121 + "/sealed-signers", headers=KEY).status_code == 400


# ── orden canónico ────────────────────────────────────────────────────────────

def test_doc_type_order_is_book_order():
    assert DOC_TYPE_ORDER == [
        "HLRA", "VP", "URS", "FRS", "DS", "RA", "IRA", "RRM", "MTR",
        "PIQ", "IIQ", "RIQ", "POQ", "IOQ", "NCR", "ROQ",
        "PPQ", "IPQ", "RPQ", "VSR", "AEX", "EVRA", "EVPROT", "EVIR",
    ]


# ── firmas de REVISION de documentos sellados (Parte 4 de los libros) ──────────

def _firmar_revision(drp, cliente, doc_type="HLRA"):
    cli, uid = cliente
    drp._admin.post(f"/users/{uid}/grants", json={"project_id": "proj-1", "doc_type": doc_type})
    grant_self(drp, "proj-1", doc_type)
    r = cli.post(
        f"/projects/proj-1/documents/{doc_type}/review-signatures",
        json={"pin": "1234", "role_label": "Revisor tecnico", "content_fingerprint": _fp(drp, doc_type)},
    )
    assert r.status_code == 200, r.text


def test_review_entries_of_sealed_document(client, drp, cliente):
    _push(client)
    _firmar_revision(drp, cliente)
    _open_round(drp, cliente)
    _seal(drp, cliente)
    body = client.get(URL, headers=KEY).json()
    assert len(body["entries"]) == 2                     # el contrato de aprobacion no cambia
    rev = body["review_entries"]
    assert len(rev) == 1
    assert set(rev[0]) == ENTRY_FIELDS
    assert rev[0]["phase"] == "review" and rev[0]["round_status"] == "sealed"
    assert rev[0]["doc_type"] == "HLRA" and rev[0]["role_label"] == "Revisor tecnico"
    assert rev[0]["username"] == "firmante" and isinstance(rev[0]["signed_at"], float)
    assert rev[0]["audit_hash"] and rev[0]["json_hash"]


def test_review_entries_not_listed_until_sealed(client, drp, cliente):
    _push(client)
    _firmar_revision(drp, cliente)
    _open_round(drp, cliente)
    assert client.get(URL, headers=KEY).json()["review_entries"] == []


def test_review_entries_exclude_invalidated(client, drp, cliente):
    _push(client)
    _firmar_revision(drp, cliente)
    _open_round(drp, cliente)
    _seal(drp, cliente)
    from app.db import get_db
    db = get_db()
    db.execute("UPDATE rf_review_signatures SET invalidated_at=1.0")
    db.commit()
    assert client.get(URL, headers=KEY).json()["review_entries"] == []


def test_review_entries_other_project_empty(client, drp, cliente):
    _push(client)
    _firmar_revision(drp, cliente)
    _open_round(drp, cliente)
    _seal(drp, cliente)
    r = client.get("/bridge/projects/otro-proyecto/sealed-signers", headers=KEY).json()
    assert r["entries"] == [] and r["review_entries"] == []
