"""Revisión cerrada / firmada: ya no admite comentarios ni edición de contenido (decisión del dueño,
2026-12-07). Cada regla con su control positivo (abierta y sin firmar: funciona) y la vuelta
(reabrir: vuelve a funcionar)."""
import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app
from tests.conftest import accept_signature_consent, grant_self, make_work_drp

P, D = "proj-1", "HLRA"
BASE = f"/projects/{P}/documents/{D}"
JSON1 = {"type": "HLRA", "metadata": {"title": "Análisis"}, "secciones": []}
JSON2 = {"type": "HLRA", "metadata": {"title": "Análisis editado"}, "secciones": []}


def _cliente(admin, username, pin="1234"):
    created = admin.post("/users", json={"username": username, "email": f"{username}@example.com",
                                         "display_name": username, "role": "cliente"})
    assert created.status_code == 200, created.text
    token = created.json()["invite_link"].split("token=")[-1]
    cli = TestClient(app)
    assert cli.post("/invite/accept", json={"token": token, "password": "password123", "pin": pin}).status_code == 200
    accept_signature_consent(cli)
    assert admin.post(f"/users/{created.json()['user_id']}/grants", json={"project_id": P, "doc_type": D}).status_code == 200
    return cli


@pytest.fixture
def admin(drp_client):
    drp_client.post("/auth/set-pin", json={"pin": "9999"})
    accept_signature_consent(drp_client)
    assert drp_client.put(BASE, json={"json_data": JSON1}).status_code == 200
    return drp_client


@pytest.fixture
def work(admin):
    w = make_work_drp(admin)
    grant_self(w, P, D)
    return w


def _fp(admin):
    return admin.get(BASE).json()["content_fingerprint"]


def _firmar(cli, admin, pin="1234"):
    r = cli.post(f"{BASE}/review-signatures", json={"pin": pin, "content_fingerprint": _fp(admin)})
    assert r.status_code == 200, r.text


def _comentar(cli, texto="un comentario", sec="sec-0", **extra):
    return cli.post(f"{BASE}/sections/{sec}/comments", json={"content": texto, **extra})


def _eventos(admin):
    return [e["event_type"] for e in admin.get(f"{BASE}/people-book").json()["events"]]


def test_control_positivo_revision_abierta_y_sin_firmar(admin):
    ana = _cliente(admin, "ana")
    r = _comentar(ana)
    assert r.status_code == 200, r.text
    cid = r.json()["comment"]["id"]
    assert admin.patch(f"{BASE}/sections/sec-0/comments/{cid}/resolve").status_code == 200
    assert admin.put(BASE, json={"json_data": JSON2}).status_code == 200
    doc = admin.get(BASE).json()
    assert doc["comments_closed"] is None and doc["comments_closed_reason"] is None


def test_quien_firmo_no_comenta_ni_responde_pero_los_demas_si(admin):
    ana, beto = _cliente(admin, "ana"), _cliente(admin, "beto")
    raiz = _comentar(beto, "observación de beto")
    assert raiz.status_code == 200
    cid = raiz.json()["comment"]["id"]
    assert admin.patch(f"{BASE}/sections/sec-0/comments/{cid}/resolve").status_code == 200
    _firmar(ana, admin)

    r = _comentar(ana, "tarde")
    assert r.status_code == 409 and "Ya firmaste la revisión" in r.json()["detail"]
    assert _comentar(ana, "respuesta", parent_id=cid).status_code == 409
    assert "comment_rejected" in _eventos(admin)
    # la ronda sigue abierta para quien no firmó: beto sigue pudiendo comentar
    assert _comentar(beto, "otra observación").status_code == 200
    # y la pantalla de ana lo sabe
    d = ana.get(BASE).json()
    assert d["comments_closed"] == "signed" and "Ya firmaste" in d["comments_closed_reason"]
    assert beto.get(BASE).json()["comments_closed"] is None


def test_quien_firmo_no_resuelve_comentarios(admin, work):
    ana = _cliente(admin, "ana")
    _firmar(work, admin, pin="9999")
    # comentario nuevo de ana (ella no firmó) -> el DRP que ya firmó no puede resolverlo
    r = _comentar(ana, "pendiente")
    assert r.status_code == 200
    cid = r.json()["comment"]["id"]
    r2 = work.patch(f"{BASE}/sections/sec-0/comments/{cid}/resolve")
    assert r2.status_code == 409 and "Ya firmaste" in r2.json()["detail"]
    # otro DRP que no firmó (el superadmin) sí
    assert admin.patch(f"{BASE}/sections/sec-0/comments/{cid}/resolve").status_code == 200


def test_revision_cerrada_rechaza_comentar_resolver_y_editar_aunque_nadie_haya_firmado(admin, work):
    ana = _cliente(admin, "ana")
    cid = _comentar(ana, "viejo").json()["comment"]["id"]
    assert admin.patch(f"{BASE}/sections/sec-0/comments/{cid}/resolve").status_code == 200
    pendiente = _comentar(ana, "sigue abierto").json()["comment"]["id"]
    assert admin.patch(f"{BASE}/sections/sec-0/comments/{pendiente}/resolve").status_code == 200
    assert work.post(f"{BASE}/close-review", json={"pin": "9999"}).status_code == 200

    # edit_locked sigue en 0 (nadie firmó): el hueco era que el contenido seguía editable
    row = get_db().execute("SELECT edit_locked, review_closed_at FROM rf_documents WHERE project_id=?", (P,)).fetchone()
    assert row["edit_locked"] == 0 and row["review_closed_at"]
    r = admin.put(BASE, json={"json_data": JSON2})
    assert r.status_code == 409 and "cerrada" in r.json()["detail"]
    assert admin.get(BASE).json()["document"]["json_data"] == JSON1

    for quien in (ana, admin, work):
        r = _comentar(quien, "nuevo")
        assert r.status_code == 409 and "revisión de este documento está cerrada" in r.json()["detail"], quien
    assert _comentar(ana, "resp", parent_id=cid).status_code == 409
    assert admin.patch(f"{BASE}/sections/sec-0/comments/{cid}/resolve").status_code == 409
    assert {"comment_rejected", "comment_resolve_rejected"} <= set(_eventos(admin))

    # los comentarios previos siguen leyéndose (son parte del registro) y no cambió nada
    com = ana.get(f"{BASE}/comments").json()["comments"]
    assert [c["content"] for c in com] == ["viejo", "sigue abierto"]
    d = admin.get(BASE).json()
    assert d["comments_closed"] == "closed" and len(d["comments"]) == 2
    assert admin.get(f"/projects/{P}/documents").json()["documents"][0]["review_closed_at"]


def test_fase_de_aprobacion_rechaza_comentarios_y_edicion(admin, work):
    ana = _cliente(admin, "ana")
    assert work.post(f"{BASE}/close-review", json={"pin": "9999"}).status_code == 200
    ronda = work.post(f"{BASE}/approval-round", json={"signers": [
        {"user_id": work.uid, "role_label": "Aprobador", "sign_order": 1}]})
    assert ronda.status_code == 200, ronda.text
    assert _comentar(ana).status_code == 409
    assert admin.put(BASE, json={"json_data": JSON2}).status_code == 409
    # el guardia por ronda abierta vale por sí solo, sin depender del cierre de revisión
    get_db().execute("UPDATE rf_documents SET review_closed_at=NULL WHERE project_id=?", (P,))
    get_db().commit()
    r = _comentar(ana)
    assert r.status_code == 409 and "fase de aprobación" in r.json()["detail"]
    assert admin.put(BASE, json={"json_data": JSON2}).status_code == 409


def test_documento_sellado_rechaza_comentarios_y_edicion(admin):
    ana = _cliente(admin, "ana")
    get_db().execute("UPDATE rf_documents SET locked=1 WHERE project_id=?", (P,))
    get_db().commit()
    assert _comentar(ana).status_code == 409
    assert admin.put(BASE, json={"json_data": JSON2}).status_code == 409
    assert admin.get(BASE).json()["comments_closed"] == "closed"


def test_reabrir_vuelve_a_habilitar_comentarios_y_edicion(admin, work):
    ana = _cliente(admin, "ana")
    _firmar(ana, admin)
    assert work.post(f"{BASE}/close-review", json={"pin": "9999"}).status_code == 200
    assert _comentar(ana).status_code == 409
    assert admin.put(BASE, json={"json_data": JSON2}).status_code == 409

    assert admin.post(f"{BASE}/reopen", json={"reason": "corrección"}).status_code == 200
    # incluso quien había firmado: su firma quedó invalidada
    r = _comentar(ana, "después de reabrir")
    assert r.status_code == 200, r.text
    cid = r.json()["comment"]["id"]
    assert admin.patch(f"{BASE}/sections/sec-0/comments/{cid}/resolve").status_code == 200
    assert admin.put(BASE, json={"json_data": JSON2}).status_code == 200
    d = ana.get(BASE).json()
    assert d["comments_closed"] is None


def test_revision_cerrada_no_admite_firmar_la_revision_hasta_reabrir(admin, work):
    """Decisión del dueño (2026-12-07): cerrar y después firmar no va; hay que reabrir."""
    ana = _cliente(admin, "ana")
    assert work.post(f"{BASE}/close-review", json={"pin": "9999"}).status_code == 200
    r = ana.post(f"{BASE}/review-signatures", json={"pin": "1234", "content_fingerprint": _fp(admin)})
    assert r.status_code == 409 and "cerrada" in r.json()["detail"]
    assert admin.get(f"{BASE}/review-signatures").json()["signatures"] == []
    assert admin.post(f"{BASE}/reopen", json={"reason": "faltaba la firma de revisión"}).status_code == 200
    _firmar(ana, admin)   # control positivo: reabierta, la misma persona firma
