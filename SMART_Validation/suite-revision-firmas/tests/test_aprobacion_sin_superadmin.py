"""Task 3 (roles y proyectos privados): la aprobación final la firma una cuenta de trabajo DRP
(rol 'drp', no superadmin) y el superadministrador no firma documentos. Firmar exige
asignación (grant) para todos."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import VALID_PDF_B64, accept_signature_consent

SAMPLE_JSON = {"type": "HLRA", "metadata": {"title": "Análisis"}, "secciones": []}
P, D = "proj-1", "HLRA"


def _invite(admin, username, role, pin, grant=True):
    created = admin.post(
        "/users",
        json={"username": username, "email": f"{username}@example.com", "display_name": username, "role": role},
    )
    assert created.status_code == 200, created.text
    uid = created.json()["user_id"]
    token = created.json()["invite_link"].split("token=")[-1]
    cli = TestClient(app)
    acc = cli.post("/invite/accept", json={"token": token, "password": "password123", "pin": pin})
    assert acc.status_code == 200, acc.text
    accept_signature_consent(cli)
    if grant:
        g = admin.post(f"/users/{uid}/grants", json={"project_id": P, "doc_type": D})
        assert g.status_code == 200, g.text
    return cli, uid


@pytest.fixture
def sa(drp_client):
    drp_client.post("/auth/set-pin", json={"pin": "9999"})
    accept_signature_consent(drp_client)
    drp_client.put(f"/projects/{P}/documents/{D}", json={"json_data": SAMPLE_JSON})
    return drp_client


@pytest.fixture
def cliente(sa):
    return _invite(sa, "firmante", "cliente", "1234")


@pytest.fixture
def drp_normal(sa):
    return _invite(sa, "drp-trabajo", "drp", "5678")


def _sa_id():
    from app.db import get_db
    return get_db().execute("SELECT id FROM rf_users WHERE is_superadmin=1").fetchone()["id"]


def _fp(c):
    return c.get(f"/projects/{P}/documents/{D}").json()["content_fingerprint"]


def _close_review(drp_normal_cli):
    r = drp_normal_cli.post(f"/projects/{P}/documents/{D}/close-review", json={"pin": "5678"})
    assert r.status_code == 200, r.text


def _round(cli, signers):
    return cli.post(f"/projects/{P}/documents/{D}/approval-round", json={"signers": signers})


def test_ronda_con_ultimo_firmante_drp_normal_se_crea_y_sella(sa, cliente, drp_normal):
    cli, cid = cliente
    dcli, did = drp_normal
    _close_review(dcli)
    r = _round(dcli, [
        {"user_id": cid, "role_label": "Revisor", "sign_order": 1},
        {"user_id": did, "role_label": "Aprobador", "sign_order": 2},
    ])
    assert r.status_code == 200, r.text
    fp = _fp(sa)
    r1 = cli.post(f"/projects/{P}/documents/{D}/approval-round/sign",
                  json={"pin": "1234", "justification_text": "ok", "content_fingerprint": fp})
    assert r1.status_code == 200, r1.text
    r2 = dcli.post(f"/projects/{P}/documents/{D}/approval-round/sign",
                   json={"pin": "5678", "justification_text": "Apruebo", "pdf_base64": VALID_PDF_B64,
                         "content_fingerprint": fp})
    assert r2.status_code == 200, r2.text
    assert r2.json()["sealed"] is True
    doc = sa.get(f"/projects/{P}/documents/{D}").json()["document"]
    assert doc["locked"] == 1


def test_designar_superadmin_como_firmante_400(sa, cliente, drp_normal):
    cli, cid = cliente
    dcli, did = drp_normal
    _close_review(dcli)
    r = _round(dcli, [
        {"user_id": cid, "role_label": "Revisor", "sign_order": 1},
        {"user_id": _sa_id(), "role_label": "Aprobador", "sign_order": 2},
    ])
    assert r.status_code == 400
    assert "El superadministrador no firma documentos. Designá una cuenta de trabajo." in r.text


def test_ultimo_firmante_partner_400(sa, drp_normal):
    dcli, did = drp_normal
    pcli, pid = _invite(sa, "partner1", "partner", "4321")
    _close_review(dcli)
    r = _round(dcli, [
        {"user_id": did, "role_label": "Revisor", "sign_order": 1},
        {"user_id": pid, "role_label": "Aprobador", "sign_order": 2},
    ])
    assert r.status_code == 400
    assert "El último firmante tiene que ser una cuenta DRP." in r.text


def test_superadmin_no_firma_aprobacion_403(sa, drp_normal):
    from app.db import get_db
    dcli, did = drp_normal
    _close_review(dcli)
    r = _round(dcli, [{"user_id": did, "role_label": "Aprobador", "sign_order": 1}])
    assert r.status_code == 200, r.text
    # Aun con una fila de firmante forzada para el superadmin, no puede firmar.
    db = get_db()
    rid = db.execute("SELECT id FROM rf_approval_rounds").fetchone()["id"]
    db.execute(
        "INSERT INTO rf_approval_signers (round_id, user_id, username, role_label, sign_order) "
        "VALUES (?, ?, 'fbongiovanni', 'Aprobador', 2)", (rid, _sa_id()),
    )
    db.commit()
    r = sa.post(f"/projects/{P}/documents/{D}/approval-round/sign",
                json={"pin": "9999", "justification_text": "x", "pdf_base64": VALID_PDF_B64,
                      "content_fingerprint": _fp(sa)})
    assert r.status_code == 403
    assert "El superadministrador no firma documentos." in r.text


def test_superadmin_no_firma_revision_403(sa):
    r = sa.post(f"/projects/{P}/documents/{D}/review-signatures",
                json={"pin": "9999", "content_fingerprint": _fp(sa)})
    assert r.status_code == 403
    assert "El superadministrador no firma documentos." in r.text


def test_superadmin_can_sign_false(sa):
    r = sa.get(f"/projects/{P}/documents/{D}")
    assert r.status_code == 200
    assert r.json()["can_sign"] is False


def test_drp_sin_grant_sigue_sin_firmar_403(sa):
    dcli, did = _invite(sa, "sin-grant", "drp", "5678", grant=False)
    r = dcli.post(f"/projects/{P}/documents/{D}/review-signatures",
                  json={"pin": "5678", "content_fingerprint": _fp(sa)})
    assert r.status_code == 403
    assert "asignación" in r.text


def test_firmante_sin_grant_no_se_puede_designar(sa, drp_normal):
    dcli, did = drp_normal
    scli, sid = _invite(sa, "otro-drp", "drp", "1111", grant=False)
    _close_review(dcli)
    r = _round(dcli, [
        {"user_id": sid, "role_label": "Revisor", "sign_order": 1},
        {"user_id": did, "role_label": "Aprobador", "sign_order": 2},
    ])
    assert r.status_code == 400
    assert "acceso" in r.text
