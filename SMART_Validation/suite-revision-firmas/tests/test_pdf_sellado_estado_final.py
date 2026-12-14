"""El PDF que se adjunta en la firma que SELLA se arma antes de sellar (include_pending=true).
Tiene que mostrar el estado final (Aprobado, sellado, conformidad vinculada), igual que la
pantalla después de sellar -- y ese estado anticipado solo se le entrega a quien está por sellar."""
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app
from tests.conftest import VALID_PDF_B64, accept_signature_consent, work_drp_for

SAMPLE_JSON = {"type": "HLRA", "document": {"status": "Borrador"}, "metadata": {"title": "Análisis"}, "secciones": []}
BASE = "/projects/proj-1/documents/HLRA"


@pytest.fixture
def drp_with_pin(drp_client):
    drp_client.post("/auth/set-pin", json={"pin": "9999"})
    accept_signature_consent(drp_client)
    return drp_client


def _invitar(drp, username):
    created = drp.post("/users", json={"username": username, "email": f"{username}@example.com",
                                       "display_name": username.capitalize(), "role": "cliente"})
    uid = created.json()["user_id"]
    token = created.json()["invite_link"].split("token=")[-1]
    cli = TestClient(app)
    cli.post("/invite/accept", json={"token": token, "password": "password123", "pin": "1234"})
    accept_signature_consent(cli)
    drp.post(f"/users/{uid}/grants", json={"project_id": "proj-1", "doc_type": "HLRA"})
    return cli, uid


@pytest.fixture
def ronda(drp_with_pin):
    """Ronda abierta: firmante1 (orden 1, cliente), firmante2 (orden 2, cliente) y el DRP de
    trabajo (orden 3, el que sella). Devuelve un dict con los clientes."""
    drp_with_pin.put(BASE, json={"json_data": SAMPLE_JSON})
    c1, u1 = _invitar(drp_with_pin, "primero")
    c2, u2 = _invitar(drp_with_pin, "segundo")
    otro, _uo = _invitar(drp_with_pin, "ajeno")
    work = work_drp_for(drp_with_pin, "proj-1", "HLRA")
    work.post(f"{BASE}/close-review", json={"pin": "9999"})
    r = work.post(f"{BASE}/approval-round", json={"signers": [
        {"user_id": u1, "role_label": "Revisor", "sign_order": 1},
        {"user_id": u2, "role_label": "Control", "sign_order": 2},
        {"user_id": work.uid, "role_label": "Aprobador CEO", "sign_order": 3},
    ]})
    assert r.status_code == 200, r.text
    fp = drp_with_pin.get(BASE).json()["content_fingerprint"]
    return {"drp": drp_with_pin, "work": work, "c1": c1, "c2": c2, "otro": otro, "fp": fp}


def _firmar(cli, fp, pin="1234", pdf=None):
    body = {"pin": pin, "justification_text": "ok", "content_fingerprint": fp}
    if pdf:
        body["pdf_base64"] = pdf
    return cli.post(f"{BASE}/approval-round/sign", json=body)


def _fh(resp):
    return next(s for s in resp.json()["data"]["secciones"] if s.get("tipo") == "firmas-horizontales")


def _firmas_previas(ronda):
    assert _firmar(ronda["c1"], ronda["fp"]).status_code == 200
    assert _firmar(ronda["c2"], ronda["fp"]).status_code == 200


# ─── Paridad: proyección de quien sella vs signed-render ya sellado ───────────────

def _marca_proyecto(nombre, logo):
    db = get_db()
    db.execute("UPDATE rf_projects SET partner_name=?, partner_logo=? WHERE id='proj-1'", (nombre, logo))
    db.commit()


def test_proyeccion_de_quien_sella_coincide_con_la_posterior_al_sello(ronda):
    _marca_proyecto("Marca B", "data:image/png;base64,QkJC")
    _firmas_previas(ronda)
    work = ronda["work"]
    antes = work.get(f"{BASE}/signed-render?include_pending=true")
    assert antes.status_code == 200
    assert _firmar(work, ronda["fp"], "9999", VALID_PDF_B64).json()["sealed"] is True
    despues = work.get(f"{BASE}/signed-render")

    a, d = antes.json()["data"], despues.json()["data"]
    assert a["document"]["status"] == d["document"]["status"] == "Aprobado"
    assert a["_partnerBranding"] == d["_partnerBranding"] == {"name": "Marca B", "logo": "data:image/png;base64,QkJC"}
    assert a.get("_marcaBlanca") == d.get("_marcaBlanca")
    fa, fd = _fh(antes), _fh(despues)
    assert fa["sellado"] is True and fd["sellado"] is True
    assert fa["fechaSellado"] == fd["fechaSellado"]  # solo el día; una medianoche entre medio es el único borde
    assert fa["jsonHash"] == fd["jsonHash"]
    assert len(fa["firmasAprobacion"]) == len(fd["firmasAprobacion"]) == 3
    for x, y in zip(fa["firmasAprobacion"], fd["firmasAprobacion"]):
        assert x["rol"] == y["rol"] and x["nombre"] == y["nombre"]
        assert x["firmaCursiva"] == y["firmaCursiva"]
        assert x["consentimiento"] is not None
        assert x["consentimiento"] == y["consentimiento"]
    # Resto del documento idéntico, salvo lo listado abajo.
    sin = lambda dct, sec: {k: v for k, v in dct.items() if k != "secciones"} | {
        "secciones": [s for s in sec if s.get("tipo") != "firmas-horizontales"]}
    assert sin(a, a["secciones"]) == sin(d, d["secciones"])
    # ÚNICAS diferencias admitidas: (1) pdfHash -- ausente en la anticipada (la huella de un PDF
    # no puede ir dentro de sí mismo) y marcada con pdfHashEnRegistro; (2) fecha/hora de la firma
    # del que sella (la anticipada usa la hora de la consulta, la grabada la del instante de
    # firmar: difieren en segundos); (3) fechaSellado ídem (mismo día).
    assert fa.get("pdfHash") is None and fa["pdfHashEnRegistro"] is True
    assert fd["pdfHash"] and not fd.get("pdfHashEnRegistro")
    assert set(fa) - set(fd) == {"pdfHashEnRegistro"}


def test_json_hash_anticipado_es_el_que_el_servidor_guarda(ronda):
    _firmas_previas(ronda)
    work = ronda["work"]
    anticipado = _fh(work.get(f"{BASE}/signed-render?include_pending=true"))["jsonHash"]
    assert _firmar(work, ronda["fp"], "9999", VALID_PDF_B64).status_code == 200
    guardado = get_db().execute("SELECT json_hash, json_data FROM rf_documents WHERE project_id='proj-1' AND doc_type='HLRA'").fetchone()
    assert anticipado == guardado["json_hash"]
    assert anticipado == hashlib.sha256(guardado["json_data"].encode()).hexdigest()
    assert json.loads(guardado["json_data"])["document"]["status"] == "Aprobado"


# ─── No se entrega a quien no sella ───────────────────────────────────────────────

def test_otro_usuario_no_recibe_el_estado_final(ronda):
    for cli in (ronda["otro"], ronda["drp"]):
        r = cli.get(f"{BASE}/signed-render?include_pending=true")
        if r.status_code != 200:
            assert r.status_code in (403, 404)
            continue
        assert r.json()["data"]["document"]["status"] == "Borrador"
        fh = _fh(r)
        assert fh["sellado"] is False and fh["jsonHash"] is None and not fh.get("pdfHashEnRegistro")


def test_firmante_que_no_sella_no_recibe_el_estado_final(ronda):
    # firmante 1 (orden 1 de 3): pide la proyección con su firma pendiente, sin estado final.
    r = ronda["c1"].get(f"{BASE}/signed-render?include_pending=true")
    assert r.json()["data"]["document"]["status"] == "Borrador"
    fh = _fh(r)
    assert fh["sellado"] is False and fh["jsonHash"] is None
    assert len(fh["firmasAprobacion"]) == 1 and fh["firmasAprobacion"][0]["consentimiento"] is None


def test_el_ultimo_sin_los_anteriores_firmados_no_recibe_el_estado_final(ronda):
    r = ronda["work"].get(f"{BASE}/signed-render?include_pending=true")
    assert r.json()["data"]["document"]["status"] == "Borrador"
    assert _fh(r)["sellado"] is False


def test_sin_include_pending_quien_sella_no_recibe_el_estado_final(ronda):
    _firmas_previas(ronda)
    r = ronda["work"].get(f"{BASE}/signed-render")
    assert r.json()["data"]["document"]["status"] == "Borrador"
    assert _fh(r)["sellado"] is False


# ─── Firma fallida: nada queda guardado ───────────────────────────────────────────

def _estado_doc():
    return get_db().execute(
        "SELECT locked, status, pdf_data, pdf_hash, json_hash, original_stored, json_data "
        "FROM rf_documents WHERE project_id='proj-1' AND doc_type='HLRA'").fetchone()


@pytest.mark.parametrize("caso", ["pin_malo", "pdf_invalido", "huella_vieja", "sin_pdf"])
def test_firma_fallida_no_deja_pdf_ni_estado_aprobado(ronda, caso):
    _firmas_previas(ronda)
    work, fp = ronda["work"], ronda["fp"]
    if caso == "pin_malo":
        r = _firmar(work, fp, "0000", VALID_PDF_B64)
    elif caso == "pdf_invalido":
        r = _firmar(work, fp, "9999", "bm8gZXMgdW4gcGRm")
    elif caso == "huella_vieja":
        r = _firmar(work, "0" * 64, "9999", VALID_PDF_B64)
    else:
        r = _firmar(work, fp, "9999")
    assert r.status_code >= 400, r.text
    d = _estado_doc()
    assert d["locked"] == 0 and d["status"] != "locked"
    assert not d["pdf_data"] and not d["pdf_hash"] and not d["json_hash"] and not d["original_stored"]
    assert json.loads(d["json_data"])["document"]["status"] == "Borrador"


@pytest.mark.parametrize("marca_vieja,marca_actual", [
    (("Marca A", "data:image/png;base64,QUFB"), ("Marca B", "data:image/png;base64,QkJC")),  # A fijada, ahora B
    (("Marca A", "data:image/png;base64,QUFB"), (None, None)),                                  # A fijada, ahora sin marca
    ((None, None), ("Marca B", "data:image/png;base64,QkJC")),                                  # sellado sin marca, ahora B
])
def test_marca_anticipada_es_la_actual_aunque_quede_un_snapshot_viejo(ronda, marca_vieja, marca_actual):
    """Defensa: aunque la fila conserve un snapshot de marca de un sellado anterior
    (branding_captured_at_signing=1), la proyección de quien sella usa la marca ACTUAL del
    proyecto, que es la que sign_approval fija al sellar."""
    _firmas_previas(ronda)
    db = get_db()
    db.execute("UPDATE rf_documents SET branding_captured_at_signing=1, branding_name_at_signing=?, "
               "branding_logo_at_signing=? WHERE project_id='proj-1' AND doc_type='HLRA'", marca_vieja)
    db.commit()
    _marca_proyecto(*marca_actual)
    work = ronda["work"]
    antes = work.get(f"{BASE}/signed-render?include_pending=true").json()["data"]
    assert _firmar(work, ronda["fp"], "9999", VALID_PDF_B64).status_code == 200
    despues = work.get(f"{BASE}/signed-render").json()["data"]
    esperado = {"name": marca_actual[0] or "", "logo": marca_actual[1]} if marca_actual[1] else None
    assert antes.get("_partnerBranding") == despues.get("_partnerBranding") == esperado
