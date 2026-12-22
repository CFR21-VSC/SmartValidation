"""Task 7 (roles y proyectos privados): los proyectos que llegan por el puente nacen
PRIVADOS y sin dueño -- los ve quien tiene una asignación (grant) -- y las asignaciones
tienen control de dueño (dueño del proyecto o superadmin). Proyectos públicos: sin cambios."""
import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app
from tests.conftest import VALID_PDF_B64, accept_signature_consent, make_work_drp

SAMPLE_JSON = {"type": "HLRA", "metadata": {"title": "Análisis"}, "secciones": []}
BRIDGE = {"X-Bridge-Key": "test-bridge-key"}
P, D = "proj-puente", "HLRA"


def _push(project_id=P, doc_type=D):
    c = TestClient(app)
    r = c.put(f"/bridge/projects/{project_id}/documents/{doc_type}", json={"json_data": SAMPLE_JSON}, headers=BRIDGE)
    assert r.status_code == 200, r.text


def _proj_row(project_id=P):
    return get_db().execute(
        "SELECT is_private, owner_user_id FROM rf_projects WHERE id=?", (project_id,)
    ).fetchone()


def _grant(admin, uid, project_id=P, doc_type=D):
    r = admin.post(f"/users/{uid}/grants", json={"project_id": project_id, "doc_type": doc_type})
    assert r.status_code == 200, r.text


@pytest.fixture
def sa(drp_client):
    drp_client.post("/auth/set-pin", json={"pin": "9999"})
    accept_signature_consent(drp_client)
    return drp_client


@pytest.fixture
def ana(sa):
    return make_work_drp(sa, username="ana-drp", pin="1111")


@pytest.fixture
def beto(sa):
    return make_work_drp(sa, username="beto-drp", pin="2222")


# ─── Nacimiento privado ───────────────────────────────────────────────────────

def test_proyecto_del_puente_nace_privado_sin_duenio(sa):
    c = TestClient(app)
    r = c.put("/bridge/projects/proj-nuevo", json={"display_name": "Nuevo"}, headers=BRIDGE)
    assert r.status_code == 200 and r.json()["created"] is True
    row = _proj_row("proj-nuevo")
    assert row["is_private"] == 1
    assert row["owner_user_id"] is None


def test_puente_no_cambia_un_proyecto_que_ya_existe(sa):
    sa.post("/projects", json={"id": "ya-publico"})
    c = TestClient(app)
    r = c.put("/bridge/projects/ya-publico", json={}, headers=BRIDGE)
    assert r.status_code == 200 and r.json()["created"] is False
    assert not _proj_row("ya-publico")["is_private"]


def test_documento_del_puente_en_proyecto_nuevo_nace_privado(sa):
    _push()
    row = _proj_row()
    assert row["is_private"] == 1
    assert row["owner_user_id"] is None


def test_documento_cargado_a_mano_en_proyecto_nuevo_sigue_publico(sa):
    r = sa.put("/projects/proj-manual/documents/HLRA", json={"json_data": SAMPLE_JSON})
    assert r.status_code == 200, r.text
    assert not _proj_row("proj-manual")["is_private"]


# ─── Visibilidad ──────────────────────────────────────────────────────────────

def test_drp_sin_grant_no_ve_ni_lista(sa, ana):
    _push()
    assert P not in [p["id"] for p in ana.get("/projects").json()["projects"]]
    assert ana.get(f"/projects/{P}/documents/{D}").status_code == 404
    assert ana.get(f"/projects/{P}/documents/{D}/people-book").status_code == 404
    assert ana.get(f"/projects/{P}/documents/{D}/grants").status_code == 404
    assert ana.patch(f"/projects/{P}/close").status_code == 404


def test_superadmin_ve_el_proyecto_sin_dueno_en_la_lista(sa):
    _push()
    assert P in [p["id"] for p in sa.get("/projects").json()["projects"]]


def test_drp_con_grant_ve_comenta_resuelve_y_firma(sa, ana):
    _push()
    _grant(sa, ana.uid)
    assert P in [p["id"] for p in ana.get("/projects").json()["projects"]]
    assert ana.get(f"/projects/{P}/documents/{D}").status_code == 200
    assert ana.get(f"/projects/{P}/documents/{D}/people-book").status_code == 200
    c = ana.post(f"/projects/{P}/documents/{D}/sections/s1/comments", json={"content": "Observación"})
    assert c.status_code == 200, c.text
    cid = c.json()["comment"]["id"]
    res = ana.patch(f"/projects/{P}/documents/{D}/sections/s1/comments/{cid}/resolve")
    assert res.status_code == 200, res.text  # pasa por assert_owner_if_private
    cr = ana.post(f"/projects/{P}/documents/{D}/close-review", json={"pin": "1111"})
    assert cr.status_code == 200, cr.text
    rnd = ana.post(f"/projects/{P}/documents/{D}/approval-round",
                   json={"signers": [{"user_id": ana.uid, "role_label": "Aprobador", "sign_order": 1}]})
    assert rnd.status_code == 200, rnd.text
    fp = ana.get(f"/projects/{P}/documents/{D}").json()["content_fingerprint"]
    sg = ana.post(f"/projects/{P}/documents/{D}/approval-round/sign",
                  json={"pin": "1111", "justification_text": "Apruebo", "pdf_base64": VALID_PDF_B64,
                        "content_fingerprint": fp})
    assert sg.status_code == 200, sg.text
    assert sg.json()["sealed"] is True


def test_grant_a_un_documento_no_abre_el_resto(sa, ana):
    _push()
    _push(doc_type="VP")
    _grant(sa, ana.uid)
    assert ana.get(f"/projects/{P}/documents/VP").status_code == 404


# ─── Control de dueño en las asignaciones ─────────────────────────────────────

def test_drp_no_se_autoasigna_en_privado_404(sa, ana):
    _push()
    r = ana.post(f"/users/{ana.uid}/grants", json={"project_id": P, "doc_type": D})
    assert r.status_code == 404
    assert r.json() == {"detail": "Proyecto no encontrado"}
    # mismo cuerpo que para un proyecto inexistente
    ine = ana.post(f"/users/{ana.uid}/grants", json={"project_id": "no-existe-nunca", "doc_type": D})
    assert ine.status_code == r.status_code and ine.json() == r.json()
    assert get_db().execute("SELECT COUNT(*) AS n FROM rf_document_access_grants").fetchone()["n"] == 0


def test_drp_con_grant_tampoco_asigna_a_otro_en_privado_sin_duenio(sa, ana, beto):
    _push()
    _grant(sa, ana.uid)
    r = ana.post(f"/users/{beto.uid}/grants", json={"project_id": P, "doc_type": D})
    assert r.status_code == 404
    rb = ana.post(f"/users/{beto.uid}/grants/bulk-project", json={"project_id": P})
    assert rb.status_code == 404


def test_bulk_privado_no_revela_existencia(sa, ana):
    sa.post("/projects", json={"id": "secreto-vacio", "is_private": True})  # privado, sin documentos
    r1 = ana.post(f"/users/{ana.uid}/grants/bulk-project", json={"project_id": "secreto-vacio"})
    r2 = ana.post(f"/users/{ana.uid}/grants/bulk-project", json={"project_id": "no-existe-nunca"})
    assert r1.status_code == r2.status_code == 404
    assert r1.json() == r2.json()


def test_dueno_de_privado_asigna(sa, ana):
    sa.post("/projects", json={"id": "del-sa", "is_private": True})
    sa.put("/projects/del-sa/documents/HLRA", json={"json_data": SAMPLE_JSON})
    r = sa.post(f"/users/{ana.uid}/grants/bulk-project", json={"project_id": "del-sa"})
    assert r.status_code == 200 and r.json()["granted"] == 1


def test_superadmin_asigna_en_privado_sin_duenio(sa, ana):
    _push()
    r = sa.post(f"/users/{ana.uid}/grants", json={"project_id": P, "doc_type": D})
    assert r.status_code == 200, r.text
    _push(doc_type="VP")
    b = sa.post(f"/users/{ana.uid}/grants/bulk-project", json={"project_id": P})
    assert b.status_code == 200 and b.json()["total_documents"] == 2


def test_asignar_a_superadmin_400(sa):
    _push()
    sa_id = get_db().execute("SELECT id FROM rf_users WHERE is_superadmin=1").fetchone()["id"]
    msg = "El superadministrador no recibe asignaciones de firma."
    r = sa.post(f"/users/{sa_id}/grants", json={"project_id": P, "doc_type": D})
    assert r.status_code == 400 and msg in r.text
    b = sa.post(f"/users/{sa_id}/grants/bulk-project", json={"project_id": P})
    assert b.status_code == 400 and msg in b.text


def test_revocar_en_privado_exige_dueno_o_superadmin(sa, ana, beto):
    _push()
    _grant(sa, ana.uid)
    _grant(sa, beto.uid)
    gid = get_db().execute("SELECT id FROM rf_document_access_grants WHERE user_id=?", (beto.uid,)).fetchone()["id"]
    r = ana.delete(f"/users/{beto.uid}/grants/{gid}")
    assert r.status_code == 404 and r.json() == {"detail": "Proyecto no encontrado"}
    assert get_db().execute("SELECT 1 FROM rf_document_access_grants WHERE id=?", (gid,)).fetchone()
    ok = sa.delete(f"/users/{beto.uid}/grants/{gid}")
    assert ok.status_code == 200
    assert not get_db().execute("SELECT 1 FROM rf_document_access_grants WHERE id=?", (gid,)).fetchone()


def test_list_grants_oculta_privados_ajenos(sa, ana, beto):
    _push()                                                   # privado sin dueño
    sa.post("/projects", json={"id": "del-sa", "is_private": True})
    sa.put("/projects/del-sa/documents/HLRA", json={"json_data": SAMPLE_JSON})
    sa.post("/projects", json={"id": "publico"})
    sa.put("/projects/publico/documents/HLRA", json={"json_data": SAMPLE_JSON})
    _grant(sa, beto.uid, P)
    _grant(sa, beto.uid, "del-sa")
    _grant(sa, beto.uid, "publico")
    vistos = {g["project_id"] for g in ana.get(f"/users/{beto.uid}/grants").json()["grants"]}
    assert vistos == {"publico"}
    todos = {g["project_id"] for g in sa.get(f"/users/{beto.uid}/grants").json()["grants"]}
    assert todos == {P, "del-sa", "publico"}


# ─── Regresión: proyectos públicos ────────────────────────────────────────────

def test_proyectos_publicos_existentes_sin_cambios(sa, ana, beto):
    pub = "proj-publico"
    r = sa.put(f"/projects/{pub}/documents/{D}", json={"json_data": SAMPLE_JSON})
    assert r.status_code == 200, r.text
    # cualquier DRP lo ve y lo lista sin asignación
    assert pub in [p["id"] for p in ana.get("/projects").json()["projects"]]
    assert ana.get(f"/projects/{pub}/documents/{D}").status_code == 200
    # sin asignación no firma
    assert ana.post(f"/projects/{pub}/documents/{D}/close-review", json={"pin": "1111"}).status_code == 403
    # cualquier DRP puede asignar en un público
    g = ana.post(f"/users/{beto.uid}/grants", json={"project_id": pub, "doc_type": D})
    assert g.status_code == 200, g.text
    ana_g = ana.post(f"/users/{ana.uid}/grants/bulk-project", json={"project_id": pub})
    assert ana_g.status_code == 200 and ana_g.json()["granted"] == 1
    # ya con asignación, el flujo completo funciona
    assert ana.post(f"/projects/{pub}/documents/{D}/close-review", json={"pin": "1111"}).status_code == 200
    assert ana.get(f"/users/{beto.uid}/grants").json()["grants"][0]["project_id"] == pub


# ─── Una asignación NO da derecho a gestionar el proyecto (privado sin dueño) ─

# (método, ruta con {P}/{D}, cuerpo): acciones de gestión del proyecto o de sus documentos.
_GESTION = [
    ("patch", "/projects/{P}/close", None),
    ("patch", "/projects/{P}/archive", None),
    ("patch", "/projects/{P}/reopen", None),
    ("patch", "/projects/{P}/display-name", {"display_name": "Otro nombre"}),
    ("patch", "/projects/{P}/branding", {"partner_name": "Empresa"}),
    ("delete", "/projects/{P}", None),
    ("get", "/projects/{P}/audit-log", None),
    ("patch", "/projects/{P}/documents/order", {"doc_types": ["VP", "HLRA"]}),
    ("put", "/projects/{P}/documents/{D}", {"json_data": SAMPLE_JSON}),
    ("delete", "/projects/{P}/documents/{D}", None),
    ("get", "/projects/{P}/documents/{D}/grants", None),
    ("post", "/projects/{P}/documents/{D}/push-to-validacion", {"confirmed": False}),
    ("post", "/projects/{P}/documents/{D}/reopen", {"reason": "motivo"}),
    ("get", "/projects/{P}/signature-book", None),
    ("get", "/projects/{P}/book-package", None),
]


def _call(cli, metodo, ruta, cuerpo):
    url = ruta.format(P=P, D=D)
    kw = {} if cuerpo is None else {"json": cuerpo}
    return getattr(cli, metodo)(url, **kw)


@pytest.mark.parametrize("metodo,ruta,cuerpo", _GESTION)
def test_asignacion_no_da_gestion_del_proyecto_sin_dueno(sa, ana, metodo, ruta, cuerpo):
    _push()
    _push(doc_type="VP")
    _grant(sa, ana.uid)  # una sola asignación, a HLRA
    r = _call(ana, metodo, ruta, cuerpo)
    assert r.status_code == 403, (r.status_code, r.text)
    # y nada cambió
    assert _proj_row()["is_private"] == 1
    assert get_db().execute("SELECT COUNT(*) AS n FROM rf_documents WHERE project_id=?", (P,)).fetchone()["n"] == 2


@pytest.mark.parametrize("metodo,ruta,cuerpo", _GESTION)
def test_sin_asignacion_la_gestion_da_404(sa, ana, metodo, ruta, cuerpo):
    _push()
    r = _call(ana, metodo, ruta, cuerpo)
    assert r.status_code == 404, (r.status_code, r.text)


def test_superadmin_gestiona_el_privado_sin_dueno(sa):
    _push()
    _push(doc_type="VP")
    assert sa.get(f"/projects/{P}/audit-log").status_code == 200
    assert sa.get(f"/projects/{P}/documents/{D}/grants").status_code == 200
    assert sa.patch(f"/projects/{P}/documents/order", json={"doc_types": ["VP", D]}).status_code == 200
    assert sa.patch(f"/projects/{P}/display-name", json={"display_name": "Nombre"}).status_code == 200
    assert sa.get(f"/projects/{P}/signature-book").status_code == 200
    assert sa.put(f"/projects/{P}/documents/{D}", json={"json_data": SAMPLE_JSON}).status_code == 200
    # reabrir un documento sin firmas ni cierre: llega a la lógica (409), no se frena por permisos
    assert sa.post(f"/projects/{P}/documents/{D}/reopen", json={"reason": "x"}).status_code in (400, 409)
    assert sa.patch(f"/projects/{P}/close").status_code == 200
    assert sa.patch(f"/projects/{P}/reopen").status_code == 409          # lo cerrado no se reabre
    assert sa.delete(f"/projects/{P}/documents/VP").status_code == 200
    assert sa.delete(f"/projects/{P}").status_code == 200


def test_participante_sigue_viendo_y_trabajando_solo_sus_documentos(sa, ana):
    _push()
    _push(doc_type="VP")
    _grant(sa, ana.uid)
    assert ana.get(f"/projects/{P}/documents/{D}").status_code == 200
    assert ana.get(f"/projects/{P}/documents/{D}/people-book").status_code == 200
    assert ana.get(f"/projects/{P}/documents/VP/people-book").status_code == 404
    assert ana.get(f"/projects/{P}/documents/VP").status_code == 404
    c = ana.post(f"/projects/{P}/documents/{D}/sections/s1/comments", json={"content": "x"})
    cid = c.json()["comment"]["id"]
    assert ana.patch(f"/projects/{P}/documents/{D}/sections/s1/comments/{cid}/resolve").status_code == 200
    assert [d["doc_type"] for d in ana.get(f"/projects/{P}/documents").json()["documents"]] == [D]
    assert ana.post(f"/projects/{P}/documents/{D}/close-review", json={"pin": "1111"}).status_code == 200
