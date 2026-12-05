"""Compresion gzip de respuestas: estaticos y JSON grandes viajan comprimidos, el PDF original se descarga igual
byte a byte y las cabeceras de seguridad no se pierden."""
import base64

from tests.conftest import VALID_PDF_B64
from tests.test_signing_integrity import SAMPLE_JSON, _seal_solo, drp_with_pin  # noqa: F401

SEGURIDAD = ("Content-Security-Policy", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy")


def test_estatico_grande_se_comprime_y_conserva_cabeceras(client):
    r = client.get("/app/login.html", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers.get("content-encoding") == "gzip"
    for h in SEGURIDAD:
        assert r.headers.get(h), h
    plano = client.get("/app/login.html", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plano.headers
    assert plano.content == r.content            # httpx descomprime: el contenido es el mismo


def test_sin_accept_encoding_no_se_comprime(client):
    r = client.get("/app/login.html", headers={"Accept-Encoding": "identity"})
    assert r.status_code == 200 and "content-encoding" not in r.headers
    assert r.headers.get("Content-Security-Policy")


def test_respuesta_chica_no_se_comprime(client):
    r = client.get("/", headers={"Accept-Encoding": "gzip"}, follow_redirects=False)
    assert "content-encoding" not in r.headers


def test_pdf_original_grande_vuelve_identico_con_gzip(drp_with_pin):
    from app.db import get_db
    drp_with_pin.put("/projects/proj-1/documents/HLRA", json={"json_data": SAMPLE_JSON})
    _seal_solo(drp_with_pin)
    grande = base64.b64decode(VALID_PDF_B64) + b"\n%" + (b"relleno-del-pdf " * 500)
    db = get_db()
    db.execute("UPDATE rf_documents SET pdf_data=? WHERE project_id=? AND doc_type=?",
               (base64.b64encode(grande).decode(), "proj-1", "HLRA"))
    db.commit()
    r = drp_with_pin.get("/projects/proj-1/documents/HLRA/original", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.headers.get("content-encoding") == "gzip"
    assert r.content == grande
    assert "attachment" in r.headers["content-disposition"]
    for h in SEGURIDAD:
        assert r.headers.get(h), h
