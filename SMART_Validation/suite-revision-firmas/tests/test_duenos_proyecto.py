"""Segundo dueno de proyecto privado, asignacion de duenos (solo superadmin), dueno automatico
por correo en el puente, edicion de perfil y huerfanos al desactivar/borrar. Datos sinteticos."""
import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app
from tests.conftest import VALID_PDF_B64, accept_signature_consent, make_work_drp

SAMPLE_JSON = {"type": "HLRA", "metadata": {"title": "Análisis"}, "secciones": []}
BRIDGE = {"X-Bridge-Key": "test-bridge-key"}
P, D = "proj-duenos", "HLRA"


def _push(project_id=P, doc_type=D, **extra):
    c = TestClient(app)
    r = c.put(f"/bridge/projects/{project_id}/documents/{doc_type}",
              json={"json_data": SAMPLE_JSON, **extra}, headers=BRIDGE)
    assert r.status_code == 200, r.text


def _owners(project_id=P):
    r = get_db().execute(
        "SELECT owner_user_id, owner2_user_id FROM rf_projects WHERE id=?", (project_id,)
    ).fetchone()
    return (r["owner_user_id"], r["owner2_user_id"]) if r else None


def _set_owners(sa, a, b, project_id=P):
    return sa.put(f"/projects/{project_id}/owners", json={"owner_user_id": a, "owner2_user_id": b})


def _events(event_type):
    return [dict(r) for r in get_db().execute(
        "SELECT * FROM rf_system_audit_log WHERE event_type=? ORDER BY id", (event_type,)).fetchall()]


def _firmar_como_dueno(c, pin):
    """Cierra revision, se autoasigna el documento (el firmante de una ronda necesita grant,
    regla existente igual para el titular) y firma la aprobacion. Devuelve la respuesta."""
    assert c.post(f"/projects/{P}/documents/{D}/close-review", json={"pin": pin}).status_code == 200
    g = c.post(f"/users/{c.uid}/grants", json={"project_id": P, "doc_type": D})
    assert g.status_code == 200, g.text
    rnd = c.post(f"/projects/{P}/documents/{D}/approval-round",
                 json={"signers": [{"user_id": c.uid, "role_label": "Aprobador", "sign_order": 1}]})
    assert rnd.status_code == 200, rnd.text
    fp = c.get(f"/projects/{P}/documents/{D}").json()["content_fingerprint"]
    return c.post(f"/projects/{P}/documents/{D}/approval-round/sign",
                  json={"pin": pin, "justification_text": "Apruebo", "pdf_base64": VALID_PDF_B64,
                        "content_fingerprint": fp})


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


@pytest.fixture
def carla(sa):
    return make_work_drp(sa, username="carla-drp", pin="3333")


@pytest.fixture
def proyecto(sa, ana, beto, carla):
    """Proyecto privado del puente con titular=ana y segundo=beto; carla es una tercera DRP."""
    _push()
    assert _set_owners(sa, ana.uid, beto.uid).status_code == 200
    return P


# ─── Segundo dueno = mismos permisos que el titular ───────────────────────────

@pytest.mark.parametrize("quien", ["ana", "beto"])
def test_ambos_duenos_ven_y_gestionan(proyecto, sa, ana, beto, carla, quien):
    c = {"ana": ana, "beto": beto}[quien]
    assert P in [p["id"] for p in c.get("/projects").json()["projects"]]
    assert next(p for p in c.get("/projects").json()["projects"] if p["id"] == P)["is_owner"] is True
    assert c.get(f"/projects/{P}/documents/{D}").status_code == 200
    assert c.get(f"/projects/{P}/documents").status_code == 200
    assert c.get(f"/projects/{P}/signature-book").status_code == 200
    assert c.get(f"/projects/{P}/documents/{D}/people-book").status_code == 200
    r = c.patch(f"/projects/{P}/display-name", json={"display_name": f"Nombre {quien}"})
    assert r.status_code == 200, r.text
    # control negativo: la tercera no ve nada
    assert carla.get(f"/projects/{P}/documents/{D}").status_code == 404
    assert carla.get(f"/projects/{P}/signature-book").status_code == 404
    assert P not in [p["id"] for p in carla.get("/projects").json()["projects"]]


@pytest.mark.parametrize("quien", ["ana", "beto"])
def test_ambos_duenos_dan_grants(proyecto, sa, ana, beto, carla, quien):
    c = {"ana": ana, "beto": beto}[quien]
    r = c.post(f"/users/{carla.uid}/grants", json={"project_id": P, "doc_type": D})
    assert r.status_code == 200, r.text
    assert carla.get(f"/projects/{P}/documents/{D}").status_code == 200
    # control negativo: carla (solo con grant) no puede dar grants a otro
    r2 = carla.post(f"/users/{ana.uid}/grants", json={"project_id": P, "doc_type": D})
    assert r2.status_code == 404


@pytest.mark.parametrize("quien", ["ana", "beto"])
def test_ambos_duenos_firman(proyecto, sa, ana, beto, quien):
    c, pin = {"ana": (ana, "1111"), "beto": (beto, "2222")}[quien]
    assert get_db().execute("SELECT COUNT(*) AS n FROM rf_document_access_grants WHERE user_id=?",
                            (c.uid,)).fetchone()["n"] == 0
    assert c.get(f"/projects/{P}/documents/{D}").json()["can_sign"] is True  # dueno: sin grant
    sg = _firmar_como_dueno(c, pin)
    assert sg.status_code == 200, sg.text


def test_tercero_sin_grant_no_firma_y_no_tiene_can_sign(proyecto, sa, carla):
    assert carla.get(f"/projects/{P}/documents/{D}").status_code == 404
    r = carla.post(f"/projects/{P}/documents/{D}/close-review", json={"pin": "3333"})
    assert r.status_code == 404


def test_superadmin_no_firma_ni_ve_documentos_de_privado_con_duenos(proyecto, sa):
    assert sa.get(f"/projects/{P}/documents/{D}").status_code == 404
    assert sa.get(f"/projects/{P}/signature-book").status_code == 404
    # solo aparece como fila mínima de gestión de dueños (opción A), nunca como proyecto navegable
    assert [p.get("solo_duenos") for p in sa.get("/projects").json()["projects"] if p["id"] == P] == [True]
    assert sa.post(f"/projects/{P}/documents/{D}/close-review", json={"pin": "9999"}).status_code in (403, 404)


# ─── PUT owners: permisos ─────────────────────────────────────────────────────

def test_put_owners_solo_superadmin(proyecto, sa, ana, beto, carla):
    for c in (carla, ana, beto):  # DRP comun y los propios duenos
        r = _set_owners(c, carla.uid, None)
        assert r.status_code == 403, r.text
    assert _owners() == (ana.uid, beto.uid)
    # control positivo
    assert _set_owners(sa, carla.uid, None).status_code == 200
    assert _owners() == (carla.uid, None)


def test_put_owners_rechazado_a_partner_cliente_y_sin_sesion(sa, ana):
    _push()
    for rol in ("partner", "cliente"):
        u = sa.post("/users", json={"username": f"x-{rol}", "email": f"x-{rol}@example.com",
                                    "display_name": rol, "role": rol}).json()
        tok = sa.post("/users", json={"username": f"y-{rol}", "email": f"y-{rol}@example.com",
                                      "display_name": rol, "role": rol}).json()["invite_link"].split("token=")[-1]
        c = TestClient(app)
        assert c.post("/invite/accept", json={"token": tok, "password": "password123", "pin": "1234"}).status_code == 200
        assert _set_owners(c, ana.uid, None).status_code == 403
    assert TestClient(app).put(f"/projects/{P}/owners",
                               json={"owner_user_id": ana.uid, "owner2_user_id": None}).status_code == 401
    assert _owners() == (None, None)
    assert _set_owners(sa, ana.uid, None).status_code == 200


def test_get_owners_solo_superadmin(proyecto, sa, ana):
    assert ana.get(f"/projects/{P}/owners").status_code == 403
    r = sa.get(f"/projects/{P}/owners")
    assert r.status_code == 200
    ids = {c["id"] for c in r.json()["candidates"]}
    assert ana.uid in ids
    assert get_db().execute("SELECT id FROM rf_users WHERE is_superadmin=1").fetchone()["id"] not in ids


# ─── PUT owners: validaciones ─────────────────────────────────────────────────

def test_put_owners_validaciones(sa, ana, beto):
    _push()
    sa_id = get_db().execute("SELECT id FROM rf_users WHERE is_superadmin=1").fetchone()["id"]
    inactiva = make_work_drp(sa, username="inactiva-drp", pin="4444")
    assert sa.patch(f"/users/{inactiva.uid}/deactivate").status_code == 200
    partner = sa.post("/users", json={"username": "un-partner", "email": "un-partner@example.com",
                                      "display_name": "P", "role": "partner"}).json()["user_id"]
    casos = [
        ("no-existe-id", None, "inexistente"),
        (inactiva.uid, None, "inactiva"),
        (sa_id, None, "superadmin"),
        (ana.uid, sa_id, "segundo superadmin"),
        (partner, None, "partner"),
        (ana.uid, ana.uid, "iguales"),
    ]
    for a, b, nombre in casos:
        r = _set_owners(sa, a, b)
        assert r.status_code == 422, (nombre, r.text)
        assert _owners() == (None, None), nombre
    # control positivo
    assert _set_owners(sa, ana.uid, beto.uid).status_code == 200


def test_put_owners_campos_extra_y_proyecto_publico_o_inexistente(sa, ana):
    _push()
    r = sa.put(f"/projects/{P}/owners", json={"owner_user_id": ana.uid, "owner2_user_id": None, "x": 1})
    assert r.status_code == 422
    sa.post("/projects", json={"id": "publico-uno"})
    assert _set_owners(sa, ana.uid, None, "publico-uno").status_code == 409
    assert _set_owners(sa, ana.uid, None, "no-existe").status_code == 404
    assert _set_owners(sa, ana.uid, None).status_code == 200


def test_solo_segundo_queda_como_titular_y_se_puede_dejar_sin_duenos(sa, ana):
    _push()
    r = _set_owners(sa, None, ana.uid)
    assert r.status_code == 200 and r.json()["owner_user_id"] == ana.uid
    assert _owners() == (ana.uid, None)
    assert _set_owners(sa, None, None).status_code == 200
    assert _owners() == (None, None)
    # vuelve al regimen sin dueno: ana ya no ve, el superadmin gestiona
    assert ana.get(f"/projects/{P}/documents/{D}").status_code == 404
    assert sa.get(f"/projects/{P}/signature-book").status_code == 200


def test_put_owners_idempotente_y_auditoria_anterior_nuevo(sa, ana, beto):
    _push()
    assert _set_owners(sa, ana.uid, None).json()["changed"] is True
    assert _set_owners(sa, ana.uid, None).json()["changed"] is False
    assert len(_events("project_owners_changed")) == 1
    _set_owners(sa, beto.uid, ana.uid)
    ev = _events("project_owners_changed")
    assert len(ev) == 2
    d = ev[1]["description"]
    assert "Anterior: titular ana-drp [" in d and "Nuevo: titular beto-drp [" in d and "segundo ana-drp [" in d
    assert ana.uid in d and beto.uid in d
    assert ev[1]["project_id"] == P and ev[1]["username"] == "fbongiovanni"


# ─── Puente: dueno automatico por correo ──────────────────────────────────────

def test_puente_correo_coincide_crea_proyecto_con_dueno(sa, ana):
    _push(sender_email="ANA-DRP@Example.com")  # se normaliza a minuscula
    assert _owners() == (ana.uid, None)
    ev = _events("project_owner_auto_assigned")
    assert len(ev) == 1 and "ana-drp" in ev[0]["description"]
    assert "example.com" not in ev[0]["description"]  # el correo no va a la auditoria
    assert ana.get(f"/projects/{P}/documents/{D}").status_code == 200


def test_puente_ensure_project_con_correo_asigna(sa, ana):
    r = TestClient(app).put("/bridge/projects/p-ensure", json={"sender_email": "ana-drp@example.com"}, headers=BRIDGE)
    assert r.status_code == 200 and r.json()["created"] is True
    assert _owners("p-ensure") == (ana.uid, None)


def test_puente_sin_dueno_en_los_demas_casos(sa, ana):
    inactiva = make_work_drp(sa, username="inactiva-drp", pin="4444")
    sa.patch(f"/users/{inactiva.uid}/deactivate")
    sa.post("/users", json={"username": "un-cliente", "email": "un-cliente@example.com",
                            "display_name": "C", "role": "cliente"})
    sa.post("/users", json={"username": "un-partner", "email": "un-partner@example.com",
                            "display_name": "P", "role": "partner"})
    casos = ["nadie@example.com", "inactiva-drp@example.com", "fbongiovanni@test.local",
             "un-cliente@example.com", "un-partner@example.com", "no-es-correo", "", "a" * 300 + "@example.com"]
    for i, mail in enumerate(casos):
        pid = f"p-sin-{i}"
        _push(project_id=pid, sender_email=mail)
        assert _owners(pid) == (None, None), mail
    _push(project_id="p-sin-campo")
    assert _owners("p-sin-campo") == (None, None)
    # control positivo
    _push(project_id="p-con", sender_email="ana-drp@example.com")
    assert _owners("p-con") == (ana.uid, None)


def test_puente_proyecto_existente_no_cambia_de_dueno(sa, ana, beto):
    _push(sender_email="ana-drp@example.com")
    _push(doc_type="VP", sender_email="beto-drp@example.com")
    TestClient(app).put(f"/bridge/projects/{P}", json={"sender_email": "beto-drp@example.com"}, headers=BRIDGE)
    assert _owners() == (ana.uid, None)
    # proyecto sin dueno que ya existe tampoco lo gana por un envio posterior
    _push(project_id="p-viejo")
    _push(project_id="p-viejo", doc_type="VP", sender_email="beto-drp@example.com")
    assert _owners("p-viejo") == (None, None)
    assert len(_events("project_owner_auto_assigned")) == 1


def test_puente_correo_ambiguo_sin_dueno(sa, ana):
    # dos cuentas que difieren solo en mayusculas: ambiguo -> falla cerrado
    db = get_db()
    db.execute("UPDATE rf_users SET email='Ana-Drp@example.com' WHERE id=?", (ana.uid,))
    otra = make_work_drp(sa, username="otra-drp", pin="5555")
    db.execute("UPDATE rf_users SET email='ana-drp@EXAMPLE.com' WHERE id=?", (otra.uid,))
    db.commit()
    _push(sender_email="ana-drp@example.com")
    assert _owners() == (None, None)


# ─── PATCH profile ────────────────────────────────────────────────────────────

def test_profile_permisos(sa, ana, beto):
    r = ana.patch(f"/users/{beto.uid}/profile", json={"display_name": "Otro"})
    assert r.status_code == 403
    r = ana.patch(f"/users/{ana.uid}/profile", json={"display_name": "Otro"})
    assert r.status_code == 403
    assert TestClient(app).patch(f"/users/{beto.uid}/profile", json={"display_name": "X"}).status_code == 401
    ok = sa.patch(f"/users/{beto.uid}/profile", json={"display_name": "Beto Nuevo", "email": "beto-nuevo@example.com"})
    assert ok.status_code == 200, ok.text
    row = get_db().execute("SELECT email, display_name, username, role FROM rf_users WHERE id=?", (beto.uid,)).fetchone()
    assert (row["email"], row["display_name"], row["username"], row["role"]) == (
        "beto-nuevo@example.com", "Beto Nuevo", "beto-drp", "drp")


def test_profile_email_unico_y_validado(sa, ana, beto):
    r = sa.patch(f"/users/{beto.uid}/profile", json={"email": "ANA-drp@example.com"})
    assert r.status_code == 409
    assert sa.patch(f"/users/{beto.uid}/profile", json={"email": "no-es-correo"}).status_code == 422
    assert sa.patch(f"/users/{beto.uid}/profile", json={}).status_code == 422
    assert sa.patch(f"/users/{beto.uid}/profile", json={"display_name": "  "}).status_code == 422
    assert sa.patch(f"/users/{beto.uid}/profile", json={"display_name": "x" * 201}).status_code == 422
    assert sa.patch("/users/no-existe/profile", json={"display_name": "X"}).status_code == 404
    assert get_db().execute("SELECT email FROM rf_users WHERE id=?", (beto.uid,)).fetchone()["email"] == "beto-drp@example.com"
    # su propio correo (sin cambio) no es conflicto
    assert sa.patch(f"/users/{beto.uid}/profile", json={"email": "beto-drp@example.com"}).status_code == 200


def test_profile_rechaza_campos_extra(sa, beto):
    for extra in ({"username": "otro"}, {"role": "cliente"}, {"is_superadmin": True}, {"is_active": False}):
        r = sa.patch(f"/users/{beto.uid}/profile", json={"display_name": "Ok", **extra})
        assert r.status_code == 422, extra
    row = get_db().execute("SELECT username, role, is_superadmin, is_active, display_name FROM rf_users WHERE id=?",
                           (beto.uid,)).fetchone()
    assert (row["username"], row["role"], row["is_superadmin"], row["is_active"], row["display_name"]) == (
        "beto-drp", "drp", 0, 1, "beto-drp")


def test_profile_auditado_y_no_toca_firmas_hechas(proyecto, sa, ana):
    assert _firmar_como_dueno(ana, "1111").status_code == 200
    antes = get_db().execute("SELECT display_name_at_signing FROM rf_approval_signers WHERE user_id=?",
                             (ana.uid,)).fetchone()["display_name_at_signing"]
    assert sa.patch(f"/users/{ana.uid}/profile", json={"display_name": "Ana Renombrada"}).status_code == 200
    despues = get_db().execute("SELECT display_name_at_signing FROM rf_approval_signers WHERE user_id=?",
                               (ana.uid,)).fetchone()["display_name_at_signing"]
    assert antes == despues != "Ana Renombrada"
    ev = _events("user_profile_changed")
    assert len(ev) == 1 and "Anterior" in ev[0]["description"] and "Ana Renombrada" in ev[0]["description"]


# ─── Huerfanos ────────────────────────────────────────────────────────────────

def test_desactivar_titular_promueve_al_segundo(proyecto, sa, ana, beto):
    assert sa.patch(f"/users/{ana.uid}/deactivate").status_code == 200
    assert _owners() == (beto.uid, None)
    assert beto.get(f"/projects/{P}/documents/{D}").status_code == 200
    ev = _events("project_owner_removed")
    assert len(ev) == 1 and ev[0]["project_id"] == P
    assert "Anterior: titular ana-drp [" in ev[0]["description"] and "Nuevo: titular beto-drp [" in ev[0]["description"]
    assert len(_events("user_deactivated")) == 1


def test_desactivar_segundo_lo_quita(proyecto, sa, ana, beto):
    assert sa.patch(f"/users/{beto.uid}/deactivate").status_code == 200
    assert _owners() == (ana.uid, None)


def test_desactivar_unico_dueno_deja_sin_dueno_y_superadmin_gestiona(sa, ana):
    _push()
    _set_owners(sa, ana.uid, None)
    assert sa.get(f"/projects/{P}/signature-book").status_code == 404
    assert sa.patch(f"/users/{ana.uid}/deactivate").status_code == 200
    assert _owners() == (None, None)
    assert sa.get(f"/projects/{P}/signature-book").status_code == 200


def test_desactivar_no_dueno_no_toca_proyectos_y_reactivar_no_restituye(proyecto, sa, ana, beto, carla):
    assert sa.patch(f"/users/{carla.uid}/deactivate").status_code == 200
    assert _owners() == (ana.uid, beto.uid)
    assert len(_events("project_owner_removed")) == 0
    sa.patch(f"/users/{ana.uid}/deactivate")
    sa.patch(f"/users/{ana.uid}/reactivate")
    assert _owners() == (beto.uid, None)


def test_borrar_dueno_promueve_al_segundo(proyecto, sa, ana, beto):
    assert sa.delete(f"/users/{ana.uid}").status_code == 200
    assert _owners() == (beto.uid, None)
    ev = _events("project_owner_removed")
    assert len(ev) == 1 and "ana-drp" in ev[0]["description"]
    assert len(_events("user_deleted")) == 1


def test_borrar_con_firma_rechazado_no_toca_duenos(proyecto, sa, ana, beto):
    assert _firmar_como_dueno(ana, "1111").status_code == 200
    assert sa.delete(f"/users/{ana.uid}").status_code == 409
    assert _owners() == (ana.uid, beto.uid)


# ─── Cambio de rol ────────────────────────────────────────────────────────────

def test_cambiar_rol_a_no_drp_quita_como_dueno(proyecto, sa, ana, beto):
    assert sa.patch(f"/users/{ana.uid}/role", json={"role": "partner"}).status_code == 200
    assert _owners() == (beto.uid, None)
    ev = _events("project_owner_removed")
    assert len(ev) == 1 and "Anterior: titular ana-drp [" in ev[0]["description"]
    assert len(_events("user_role_changed")) == 1


def test_cambiar_rol_segundo_dueno_a_cliente(proyecto, sa, ana, beto):
    assert sa.patch(f"/users/{beto.uid}/role", json={"role": "cliente"}).status_code == 200
    assert _owners() == (ana.uid, None)


def test_cambiar_rol_drp_a_drp_o_no_dueno_no_toca_duenos(proyecto, sa, ana, beto, carla):
    assert sa.patch(f"/users/{ana.uid}/role", json={"role": "drp"}).status_code == 200
    assert sa.patch(f"/users/{carla.uid}/role", json={"role": "partner"}).status_code == 200
    assert _owners() == (ana.uid, beto.uid)
    assert len(_events("project_owner_removed")) == 0


# ─── Revision independiente: trazabilidad, carrera, dueño no habilitado, correo ───────────

def test_auditoria_incluye_cuenta_del_gestor_y_descarta_valores_invalidos(sa, ana):
    _push(sender_email="ana-drp@example.com", sender_username="gestor.demo")
    d = _events("project_owner_auto_assigned")[0]["description"]
    assert "disparado por la cuenta del gestor gestor.demo" in d and "ana-drp" in d
    assert "example.com" not in d
    # sin el campo: igual funciona (compatibilidad), sin la leyenda
    _push(project_id="p-b", sender_email="ana-drp@example.com")
    assert "disparado por" not in _events("project_owner_auto_assigned")[1]["description"]
    # username invalido (control / largo) se descarta, el envio no falla
    for i, bad in enumerate(["x\x07y", "u" * 81, "a‮b"]):
        _push(project_id=f"p-bad-{i}", sender_email="ana-drp@example.com", sender_username=bad)
    for ev in _events("project_owner_auto_assigned")[2:]:
        assert "disparado por" not in ev["description"]
    # username solo, sin correo: no asigna dueño
    _push(project_id="p-solo-user", sender_username="gestor.demo")
    assert _owners("p-solo-user") == (None, None)


def test_ensure_project_auditoria_con_cuenta_del_gestor(sa, ana):
    r = TestClient(app).put("/bridge/projects/p-ens", headers=BRIDGE,
                            json={"sender_email": "ana-drp@example.com", "sender_username": "gestor.demo"})
    assert r.status_code == 200
    assert "gestor.demo" in _events("project_owner_auto_assigned")[0]["description"]


def test_carrera_cuenta_desactivada_entre_lectura_y_alta_no_deja_dueno_invalido(sa, ana, monkeypatch):
    import app.routers.documents as docs, app.routers.bridge as br
    stale = {"id": ana.uid, "username": "ana-drp"}   # lectura vieja: la cuenta estaba activa
    get_db().execute("UPDATE rf_users SET is_active=0 WHERE id=?", (ana.uid,))
    get_db().commit()
    monkeypatch.setattr(docs, "find_auto_owner", lambda db, e: stale)
    monkeypatch.setattr(br, "find_auto_owner", lambda db, e: stale)
    _push(sender_email="ana-drp@example.com")
    assert _owners() == (None, None)
    r = TestClient(app).put("/bridge/projects/p-ens2", headers=BRIDGE, json={"sender_email": "ana-drp@example.com"})
    assert r.status_code == 200 and _owners("p-ens2") == (None, None)
    assert _events("project_owner_auto_assigned") == []
    # control positivo: con la cuenta activa la misma ruta asigna
    get_db().execute("UPDATE rf_users SET is_active=1 WHERE id=?", (ana.uid,))
    get_db().commit()
    _push(project_id="p-ok", sender_email="ana-drp@example.com")
    assert _owners("p-ok") == (ana.uid, None)


def test_carrera_cambio_de_rol_y_superadmin_tampoco(sa, ana, monkeypatch):
    import app.routers.documents as docs
    stale = {"id": ana.uid, "username": "ana-drp"}
    monkeypatch.setattr(docs, "find_auto_owner", lambda db, e: stale)
    get_db().execute("UPDATE rf_users SET role='partner' WHERE id=?", (ana.uid,))
    get_db().commit()
    _push(sender_email="x@example.com")
    assert _owners() == (None, None)
    get_db().execute("UPDATE rf_users SET role='drp', is_superadmin=1 WHERE id=?", (ana.uid,))
    get_db().commit()
    _push(project_id="p-2", sender_email="x@example.com")
    assert _owners("p-2") == (None, None)


def test_duenos_todos_inactivos_el_superadmin_recupera_gestion_sin_ver_documentos(proyecto, sa, ana, beto, carla):
    # control: con un dueño activo el superadmin NO gestiona ni lo ve
    assert sa.get(f"/projects/{P}/signature-book").status_code == 404
    assert [p.get("solo_duenos") for p in sa.get("/projects").json()["projects"] if p["id"] == P] == [True]
    db = get_db()
    db.execute("UPDATE rf_users SET is_active=0 WHERE id=?", (ana.uid,))
    db.commit()
    assert sa.get(f"/projects/{P}/signature-book").status_code == 404  # beto sigue activo
    db.execute("UPDATE rf_users SET role='partner' WHERE id=?", (beto.uid,))
    db.commit()
    # ahora ningun dueño es DRP activo: el superadmin gestiona y lo ve en la lista (completo)...
    assert [p.get("solo_duenos") for p in sa.get("/projects").json()["projects"] if p["id"] == P] == [None]
    assert sa.get(f"/projects/{P}/signature-book").status_code == 200
    assert _set_owners(sa, carla.uid, None).status_code == 200
    # ...pero sigue sin ver documentos ni firmar
    assert sa.get(f"/projects/{P}/documents/{D}").status_code == 404
    db.execute("UPDATE rf_projects SET owner_user_id=?, owner2_user_id=? WHERE id=?", (ana.uid, beto.uid, P))
    db.commit()
    assert sa.get(f"/projects/{P}/documents/{D}").status_code == 404
    assert sa.post(f"/projects/{P}/documents/{D}/close-review", json={"pin": "9999"}).status_code in (403, 404)
    # un DRP comun sigue sin gestionar
    assert carla.get(f"/projects/{P}/signature-book").status_code == 404


def test_get_owners_muestra_dueno_no_habilitado(proyecto, sa, ana, beto):
    get_db().execute("UPDATE rf_users SET is_active=0 WHERE id=?", (ana.uid,))
    get_db().commit()
    j = sa.get(f"/projects/{P}/owners").json()
    por_id = {c["id"]: c for c in j["current_owners"]}
    assert por_id[ana.uid]["enabled"] is False and por_id[ana.uid]["username"] == "ana-drp"
    assert por_id[beto.uid]["enabled"] is True
    assert ana.uid not in {c["id"] for c in j["candidates"]}
    # guardar sin elegir de nuevo al inactivo es rechazado por el servidor (nunca se conserva en silencio)
    assert _set_owners(sa, ana.uid, beto.uid).status_code == 422
    assert _owners() == (ana.uid, beto.uid)
    assert _set_owners(sa, beto.uid, None).status_code == 200


def test_profile_guarda_minuscula_y_alta_tambien(sa, beto):
    assert sa.patch(f"/users/{beto.uid}/profile", json={"email": "Beto.Nuevo@Example.COM"}).status_code == 200
    assert get_db().execute("SELECT email FROM rf_users WHERE id=?", (beto.uid,)).fetchone()["email"] == "beto.nuevo@example.com"
    r = sa.post("/users", json={"username": "otro-uno", "email": "Otro.Uno@Example.com", "display_name": "O", "role": "drp"})
    assert r.status_code == 200
    assert get_db().execute("SELECT email FROM rf_users WHERE username='otro-uno'").fetchone()["email"] == "otro.uno@example.com"
    # unicidad sin distinguir mayusculas, en alta y en edicion
    dup = sa.post("/users", json={"username": "otro-dos", "email": "BETO.NUEVO@example.com", "display_name": "O", "role": "drp"})
    assert dup.status_code == 409
    assert sa.patch(f"/users/{beto.uid}/profile", json={"email": "OTRO.uno@example.com"}).status_code == 409


def test_profile_carrera_de_unicidad_se_traduce_a_409(sa, ana, beto, monkeypatch):
    """Si otra escritura ocupa el correo entre el chequeo y el UPDATE, el UNIQUE de la columna
    (todo se guarda normalizado) produce 409 y no un 500."""
    import app.routers.users as u
    real = u.get_db()
    class Espia:
        def __init__(self, db): self.db = db
        def execute(self, sql, params=()):
            if sql.startswith("SELECT id FROM rf_users WHERE LOWER(email)"):
                self.db.execute("UPDATE rf_users SET email='tomado@example.com' WHERE id=?", (ana.uid,))
                return self.db.execute("SELECT id FROM rf_users WHERE 1=0")
            return self.db.execute(sql, params)
        def __getattr__(self, n): return getattr(self.db, n)
    monkeypatch.setattr(u, "get_db", lambda: Espia(real))
    r = sa.patch(f"/users/{beto.uid}/profile", json={"email": "tomado@example.com"})
    assert r.status_code == 409, r.text
    assert real.execute("SELECT email FROM rf_users WHERE id=?", (beto.uid,)).fetchone()["email"] == "beto-drp@example.com"


def test_interbloqueo_de_postgres_se_traduce_a_409():
    from app.db import translate_db_error

    class _Exc(Exception):
        pgcode = "40P01"
    out = translate_db_error(_Exc("deadlock detected"))
    assert out is not None and out.status_code == 409 and "reintent" in out.detail
    assert translate_db_error(ValueError("otro")) is None  # control: no disfraza cualquier error


# ── Fila mínima «solo dueños» para el superadministrador (opción A) ──────────────────────────

FILA_MINIMA = {"id", "display_name", "solo_duenos", "owners"}


def _fila(c, pid=P):
    return next((p for p in c.get("/projects?include_archived=true").json()["projects"] if p["id"] == pid), None)


def test_superadmin_ve_fila_minima_de_privado_con_dueno(proyecto, sa, ana, beto):
    fila = _fila(sa)
    assert fila is not None
    assert set(fila) == FILA_MINIMA  # conjunto exacto: nada de estado, conteos, firmantes ni contenido
    assert fila["solo_duenos"] is True and fila["id"] == P
    assert {o["username"] for o in fila["owners"]} == {"ana-drp", "beto-drp"}
    assert all(set(o) == {"username", "display_name"} for o in fila["owners"])


def test_superadmin_reasigna_y_quita_duenos_desde_la_fila(proyecto, sa, ana, beto, carla):
    assert _fila(sa)["solo_duenos"] is True
    assert sa.get(f"/projects/{P}/owners").status_code == 200
    assert _set_owners(sa, carla.uid, None).status_code == 200
    assert [o["username"] for o in _fila(sa)["owners"]] == ["carla-drp"]
    assert _set_owners(sa, None, None).status_code == 200
    # sin dueño: vuelve a ser un proyecto normal para el superadmin (no fila mínima)
    fila = _fila(sa)
    assert fila is not None and "solo_duenos" not in fila


def test_superadmin_sigue_sin_acceso_a_ningun_endpoint_del_proyecto(proyecto, sa):
    assert _fila(sa)["solo_duenos"] is True
    q = f"/projects/{P}"
    d = f"{q}/documents/{D}"
    casos = [
        ("get", d, None), ("get", f"{d}/original", None),
        ("get", f"{d}/signed-render", None), ("get", f"{d}/grants", None),
        ("get", f"{d}/people-book", None), ("get", f"{d}/comments", None),
        ("get", f"{d}/review-signatures", None), ("get", f"{d}/approval-round", None),
        ("get", f"{q}/audit-log", None),
        ("get", f"{q}/signature-book", None), ("get", f"{q}/book-package", None),
        ("put", d, {"json_data": SAMPLE_JSON}), ("delete", d, None),
        ("patch", f"{q}/documents/order", {"doc_types": [D]}),
        ("post", f"{d}/reopen", {"reason": "prueba"}), ("post", f"{d}/push-to-validacion", {}),
        ("post", f"{d}/sections/x/comments", {"content": "hola"}),
        ("patch", f"{d}/sections/x/comments/1/resolve", {}),
        ("post", f"{d}/review-signatures", {"pin": "9999", "content_fingerprint": "x"}),
        ("post", f"{d}/close-review", {"pin": "9999"}),
        ("post", f"{d}/approval-round", {"signers": []}),
        ("post", f"{d}/approval-round/sign", {"pin": "9999", "justification_text": "ok", "content_fingerprint": "x"}),
        ("patch", f"{q}/close", None), ("patch", f"{q}/archive", None), ("patch", f"{q}/reopen", None),
        ("patch", f"{q}/display-name", {"display_name": "Otro"}),
        ("patch", f"{q}/branding", {"partner_name": "X"}),
        ("delete", q, None),
    ]
    # el listado de documentos responde 200 pero VACÍO (comportamiento existente: filtra por acceso)
    r = sa.get(f"{q}/documents")
    assert r.status_code == 200 and r.json()["documents"] == []
    r = sa.get(f"{q}/dossier")  # idem: 200 sin documentos ni datos del proyecto
    assert r.status_code == 200 and r.json()["documents"] == [] and set(r.json()) == {"ok", "stale_comment_days", "documents"}
    for metodo, url, body in casos:
        kw = {"json": body} if body is not None else {}
        r = getattr(sa, metodo)(url, **kw)
        assert r.status_code in (403, 404), (metodo, url, r.status_code, r.text)
    # el proyecto y sus dueños siguen intactos tras todos los intentos
    assert get_db().execute("SELECT COUNT(*) c FROM rf_documents WHERE project_id=?", (P,)).fetchone()["c"] == 1
    fila = get_db().execute("SELECT status, display_name FROM rf_projects WHERE id=?", (P,)).fetchone()
    assert fila["status"] == "active" and fila["display_name"] != "Otro"


def test_otros_roles_no_ven_la_fila_y_el_dueno_ve_todo(proyecto, sa, ana, beto, carla):
    for c in (carla,):  # DRP común no dueño
        assert _fila(c) is None
        assert c.get(f"/projects/{P}/documents").json()["documents"] == []
        assert c.get(f"/projects/{P}/documents/{D}").status_code == 404
    # partner y cliente (sin grants en el proyecto)
    for rol in ("partner", "cliente"):
        r = sa.post("/users", json={"username": f"{rol}-x", "email": f"{rol}-x@example.com",
                                     "display_name": rol, "role": rol})
        assert r.status_code == 200, r.text
        cli = TestClient(app)
        tok = r.json()["invite_link"].split("token=")[-1]
        assert cli.post("/invite/accept", json={"token": tok, "password": "password123", "pin": "4444"}).status_code == 200
        lista = cli.get("/projects?include_archived=true")
        assert lista.status_code == 200
        assert all(p["id"] != P for p in lista.json()["projects"])
        assert not any(p.get("solo_duenos") for p in lista.json()["projects"])
    # control positivo: el dueño ve su proyecto completo, no la fila mínima
    fila = _fila(ana)
    assert fila is not None and "solo_duenos" not in fila and fila["is_owner"] is True
    assert ana.get(f"/projects/{P}/documents").status_code == 200
    assert ana.get(f"/projects/{P}/dossier").status_code == 200


def test_fila_minima_no_aplica_a_privado_con_dueno_inactivo_ni_a_publicos(proyecto, sa, ana, beto):
    _push("proj-publico")  # el puente crea privados; uno público se crea a mano
    get_db().execute("UPDATE rf_projects SET is_private=0 WHERE id=?", ("proj-publico",))
    get_db().commit()
    fila = _fila(sa, "proj-publico")
    assert fila is not None and "solo_duenos" not in fila and "status" in fila
