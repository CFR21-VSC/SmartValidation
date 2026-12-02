"""Tests de gestión de usuarios y accesos por documento (Capa 2)."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def cliente_client(drp_client):
    created = drp_client.post(
        "/users",
        json={"username": "cli-fix", "email": "cli-fix@example.com", "display_name": "Cli Fix", "role": "cliente"},
    )
    token = created.json()["invite_link"].split("token=")[-1]
    cli = TestClient(app)
    cli.post("/invite/accept", json={"token": token, "password": "password123", "pin": "1234"})
    return cli, created.json()["user_id"]


def _make_project(drp_client, project_id, doc_type):
    """Task 7: asignar en un proyecto que no existe responde 404 (igual que un privado ajeno,
    para no revelar cuáles existen) -- estos tests ahora crean el proyecto antes de asignar."""
    r = drp_client.put(
        f"/projects/{project_id}/documents/{doc_type}",
        json={"json_data": {"type": doc_type, "metadata": {"title": "x"}, "secciones": []}},
    )
    assert r.status_code == 200, r.text


def test_invite_link_puts_token_in_fragment_not_query_string(drp_client):
    """Ronda 20 (2026-09-21): el token vivía en el query string (?token=...), que SÍ se manda
    al servidor -- queda expuesto en logs de acceso/proxy y en el header Referer de cualquier
    pedido posterior desde esa página. Movido al fragmento (#token=...), que el navegador
    nunca envía al servidor. El endpoint sigue devolviendo el token utilizable (test_users.py
    ya lo extrae con .split("token=")[-1] en el resto del archivo, funciona igual con # o ?)."""
    r = drp_client.post(
        "/users",
        json={"username": "frag-check", "email": "frag-check@example.com", "display_name": "Frag Check", "role": "cliente"},
    )
    link = r.json()["invite_link"]
    assert "#token=" in link
    assert "?token=" not in link


def test_credentials_reset_link_puts_token_in_fragment_not_query_string(drp_client):
    created = drp_client.post(
        "/users",
        json={"username": "frag-reset", "email": "frag-reset@example.com", "display_name": "Frag Reset", "role": "cliente"},
    )
    user_id = created.json()["user_id"]
    r = drp_client.post(f"/users/{user_id}/reset-credentials")
    link = r.json()["invite_link"]
    assert "#token=" in link
    assert "?token=" not in link


def test_create_user_requires_auth(client):
    r = client.post("/users", json={"username": "a", "email": "a@a.com", "display_name": "A", "role": "cliente"})
    assert r.status_code == 401


def test_create_user_requires_drp_role(client, drp_client):
    # Invitar a un cliente y loguearlo, luego intentar crear usuarios con esa sesión.
    created = drp_client.post(
        "/users", json={"username": "cli", "email": "cli@example.com", "display_name": "Cli", "role": "cliente"}
    )
    token = created.json()["invite_link"].split("token=")[-1]
    client.post("/invite/accept", json={"token": token, "password": "password123", "pin": "1234"})

    r = client.post(
        "/users", json={"username": "otro", "email": "otro@example.com", "display_name": "Otro", "role": "cliente"}
    )
    assert r.status_code == 403


def test_create_user_rejects_invalid_role(drp_client):
    r = drp_client.post(
        "/users", json={"username": "x", "email": "x@x.com", "display_name": "X", "role": "auditor"}
    )
    assert r.status_code == 400


def test_create_user_accepts_partner_role(drp_client):
    """Rol intermedio agregado 2026-09-19 -- una empresa que colabora activamente en el
    proyecto (ej. EMARA) sin ser DRP."""
    r = drp_client.post(
        "/users",
        json={"username": "partner1", "email": "partner1@example.com", "display_name": "Partner Co", "role": "partner"},
    )
    assert r.status_code == 200, r.text


def test_create_user_rejects_invalid_username(drp_client):
    r = drp_client.post(
        "/users", json={"username": "a b", "email": "ab@x.com", "display_name": "AB", "role": "cliente"}
    )
    assert r.status_code == 400


def test_create_user_duplicate_email_conflict(drp_client):
    body = {"username": "dup", "email": "dup@example.com", "display_name": "Dup", "role": "cliente"}
    r1 = drp_client.post("/users", json=body)
    assert r1.status_code == 200
    r2 = drp_client.post("/users", json={**body, "username": "dup2"})
    assert r2.status_code == 409


def test_create_user_duplicate_username_conflict(drp_client):
    drp_client.post(
        "/users", json={"username": "mismo", "email": "u1@example.com", "display_name": "U1", "role": "cliente"}
    )
    r = drp_client.post(
        "/users", json={"username": "mismo", "email": "u2@example.com", "display_name": "U2", "role": "cliente"}
    )
    assert r.status_code == 409


def test_list_users(drp_client):
    drp_client.post(
        "/users", json={"username": "lu1", "email": "l1@example.com", "display_name": "L1", "role": "cliente"}
    )
    r = drp_client.get("/users")
    assert r.status_code == 200
    users = r.json()["users"]
    assert "l1@example.com" in [u["email"] for u in users]
    assert "lu1" in [u["username"] for u in users]


def test_grant_and_revoke_document_access(drp_client):
    created = drp_client.post(
        "/users", json={"username": "gr1", "email": "g1@example.com", "display_name": "G1", "role": "cliente"}
    )
    user_id = created.json()["user_id"]
    _make_project(drp_client, "proj-1", "HLRA")

    grant = drp_client.post(f"/users/{user_id}/grants", json={"project_id": "proj-1", "doc_type": "HLRA"})
    assert grant.status_code == 200

    listed = drp_client.get(f"/users/{user_id}/grants")
    assert listed.status_code == 200
    grants = listed.json()["grants"]
    assert len(grants) == 1
    assert grants[0]["doc_type"] == "HLRA"

    revoke = drp_client.delete(f"/users/{user_id}/grants/{grants[0]['id']}")
    assert revoke.status_code == 200

    listed2 = drp_client.get(f"/users/{user_id}/grants")
    assert listed2.json()["grants"] == []


def test_grant_document_access_unknown_user(drp_client):
    r = drp_client.post("/users/no-existe/grants", json={"project_id": "p", "doc_type": "URS"})
    assert r.status_code == 404


def test_grant_is_idempotent_per_user_project_doctype(drp_client):
    created = drp_client.post(
        "/users", json={"username": "gr2", "email": "g2@example.com", "display_name": "G2", "role": "cliente"}
    )
    user_id = created.json()["user_id"]
    body = {"project_id": "proj-9", "doc_type": "FRS"}
    _make_project(drp_client, "proj-9", "FRS")
    drp_client.post(f"/users/{user_id}/grants", json=body)
    drp_client.post(f"/users/{user_id}/grants", json=body)  # segunda vez, no debe duplicar
    grants = drp_client.get(f"/users/{user_id}/grants").json()["grants"]
    assert len(grants) == 1


def test_grant_notifies_by_email_only_once(drp_client, monkeypatch):
    """Otorgar acceso a un documento debe avisarle al usuario por mail (si no, nunca se
    entera que tiene algo para revisar/firmar) — pero solo la primera vez, no en cada
    reintento del mismo grant ya existente."""
    calls = []
    monkeypatch.setattr(
        "app.routers.users.email_resend.send_access_granted_email",
        lambda to, display_name, project_id, doc_type, link: calls.append((to, project_id, doc_type)),
    )
    created = drp_client.post(
        "/users", json={"username": "gr3", "email": "g3@example.com", "display_name": "G3", "role": "cliente"}
    )
    user_id = created.json()["user_id"]
    body = {"project_id": "proj-9", "doc_type": "FRS"}
    _make_project(drp_client, "proj-9", "FRS")

    drp_client.post(f"/users/{user_id}/grants", json=body)
    assert calls == [("g3@example.com", "proj-9", "FRS")]

    drp_client.post(f"/users/{user_id}/grants", json=body)  # ya tenía acceso -> no renotificar
    assert len(calls) == 1


# ─── Desactivar / reactivar / resetear credenciales (sección pedida 2026-09-03) ───

def _invite_and_activate(drp_client, username, email, role="cliente", password="password123", pin="1234"):
    created = drp_client.post(
        "/users", json={"username": username, "email": email, "display_name": username, "role": role}
    )
    user_id = created.json()["user_id"]
    token = created.json()["invite_link"].split("token=")[-1]
    cli = TestClient(app)
    accept = cli.post("/invite/accept", json={"token": token, "password": password, "pin": pin})
    assert accept.status_code == 200, accept.text
    return user_id, cli


def test_deactivate_blocks_new_login(drp_client):
    user_id, cli = _invite_and_activate(drp_client, "deact1", "deact1@example.com")
    r = drp_client.patch(f"/users/{user_id}/deactivate")
    assert r.status_code == 200, r.text

    relogin = cli.post("/auth/login", json={"username": "deact1", "password": "password123"})
    assert relogin.status_code == 401


def test_deactivate_kills_already_open_session_immediately(drp_client):
    """No alcanza con bloquear un login nuevo -- una sesión YA abierta tiene que cortarse
    al instante, no seguir sirviendo hasta que el token venza solo."""
    user_id, cli = _invite_and_activate(drp_client, "deact2", "deact2@example.com")
    still_works = cli.get("/auth/session")
    assert still_works.status_code == 200

    drp_client.patch(f"/users/{user_id}/deactivate")

    now_blocked = cli.get("/auth/session")
    assert now_blocked.status_code == 401


def test_deactivate_cannot_target_self(drp_client):
    # El propio DRP no aparece en /users (esa lista es de invitados) -- se resuelve
    # directo contra la base, mismo patrón que otros tests de esta suite.
    from app.db import get_db
    me = get_db().execute("SELECT id FROM rf_users WHERE is_superadmin=1").fetchone()
    r = drp_client.patch(f"/users/{me['id']}/deactivate")
    assert r.status_code == 400


def test_deactivate_by_non_superadmin_drp_hides_the_superadmin_account(drp_client):
    """Rol superadmin (2026-09-19, pedido del usuario: "ellos no deberían ver mi usuario
    superadministrador"): un DRP normal (no superadmin) no puede ni siquiera CONFIRMAR que
    la cuenta superadmin existe intentando tocarla -- 404, igual que un id inexistente, no el
    400 "último superadmin" que revelaría que sí existe."""
    from app.db import get_db
    me = get_db().execute("SELECT id FROM rf_users WHERE is_superadmin=1").fetchone()
    other_id, other_cli = _invite_and_activate(drp_client, "otrodrp", "otrodrp@example.com", role="drp")
    r = other_cli.patch(f"/users/{me['id']}/deactivate")
    assert r.status_code == 404


def test_superadmin_can_deactivate_another_superadmin(drp_client):
    """Un superadmin SÍ puede tocar la cuenta de otro superadmin (a diferencia de un DRP
    normal, bloqueado arriba con 404) -- _assert_target_not_hidden_superadmin solo protege de
    quien NO es superadmin."""
    from app.db import get_db
    db = get_db()
    original = db.execute("SELECT id FROM rf_users WHERE is_superadmin=1").fetchone()
    other_id, other_cli = _invite_and_activate(drp_client, "otrosuper", "otrosuper@example.com", role="drp")
    db.execute("UPDATE rf_users SET is_superadmin=1 WHERE id=?", (other_id,))
    db.commit()
    other_cli.post("/auth/login", json={"username": "otrosuper", "password": "password123"})
    r = other_cli.patch(f"/users/{original['id']}/deactivate")
    assert r.status_code == 200, r.text


def test_deactivate_unknown_user_404(drp_client):
    r = drp_client.patch("/users/no-existe/deactivate")
    assert r.status_code == 404


def test_deactivate_requires_drp(cliente_client):
    cli, uid = cliente_client
    r = cli.patch(f"/users/{uid}/deactivate")
    assert r.status_code == 403


def test_reactivate_allows_login_again(drp_client):
    user_id, cli = _invite_and_activate(drp_client, "react1", "react1@example.com")
    drp_client.patch(f"/users/{user_id}/deactivate")
    assert cli.post("/auth/login", json={"username": "react1", "password": "password123"}).status_code == 401

    r = drp_client.patch(f"/users/{user_id}/reactivate")
    assert r.status_code == 200, r.text

    relogin = cli.post("/auth/login", json={"username": "react1", "password": "password123"})
    assert relogin.status_code == 200


def test_deactivate_reactivate_preserves_grants(drp_client):
    """Desactivar/reactivar no debe tocar los accesos ya otorgados -- pedido explícito del
    usuario: quiere poder reactivar a alguien que vuelve a trabajar sin re-armarle todo."""
    user_id, _cli = _invite_and_activate(drp_client, "grantskeep", "grantskeep@example.com")
    _make_project(drp_client, "proj-1", "HLRA")
    drp_client.post(f"/users/{user_id}/grants", json={"project_id": "proj-1", "doc_type": "HLRA"})

    drp_client.patch(f"/users/{user_id}/deactivate")
    drp_client.patch(f"/users/{user_id}/reactivate")

    grants = drp_client.get(f"/users/{user_id}/grants").json()["grants"]
    assert len(grants) == 1
    assert grants[0]["project_id"] == "proj-1" and grants[0]["doc_type"] == "HLRA"


def test_reset_credentials_invalidates_old_password_and_session(drp_client):
    user_id, cli = _invite_and_activate(drp_client, "reset1", "reset1@example.com")
    assert cli.get("/auth/session").status_code == 200

    r = drp_client.post(f"/users/{user_id}/reset-credentials")
    assert r.status_code == 200, r.text
    assert r.json()["invite_link"]

    # Sesión vieja muerta, contraseña vieja ya no sirve.
    assert cli.get("/auth/session").status_code == 401
    old_login = cli.post("/auth/login", json={"username": "reset1", "password": "password123"})
    assert old_login.status_code == 401


def test_reset_credentials_link_lets_user_set_new_password(drp_client):
    from fastapi.testclient import TestClient
    from app.main import app

    user_id, _cli = _invite_and_activate(drp_client, "reset2", "reset2@example.com")
    r = drp_client.post(f"/users/{user_id}/reset-credentials")
    token = r.json()["invite_link"].split("token=")[-1]

    fresh = TestClient(app)
    accept = fresh.post("/invite/accept", json={"token": token, "password": "unaClaveNueva123", "pin": "9999"})
    assert accept.status_code == 200, accept.text

    login = fresh.post("/auth/login", json={"username": "reset2", "password": "unaClaveNueva123"})
    assert login.status_code == 200


def test_reset_credentials_unknown_user_404(drp_client):
    r = drp_client.post("/users/no-existe/reset-credentials")
    assert r.status_code == 404


def test_reset_credentials_requires_drp(cliente_client):
    cli, uid = cliente_client
    r = cli.post(f"/users/{uid}/reset-credentials")
    assert r.status_code == 403


# ── Links de activación: endurecimiento 2026-10-03 ───────────────────────────

def _token_of(response) -> str:
    return response.json()["invite_link"].split("token=")[-1]


def test_reset_credentials_kills_previous_unused_link(drp_client):
    """"Mail viejo, muere": un reseteo invalida el link anterior aunque nunca se haya usado
    (antes seguía sirviendo hasta su vencimiento, y con él se podía fijar el PIN de firma)."""
    from fastapi.testclient import TestClient
    from app.main import app

    created = drp_client.post(
        "/users",
        json={"username": "viejo1", "email": "viejo1@example.com", "display_name": "Viejo Uno", "role": "cliente"},
    )
    old_token = _token_of(created)
    new_token = _token_of(drp_client.post(f"/users/{created.json()['user_id']}/reset-credentials"))
    assert new_token != old_token

    anon = TestClient(app)
    assert anon.post("/invite/lookup", json={"token": old_token}).status_code == 404
    old_accept = anon.post("/invite/accept", json={"token": old_token, "password": "password123", "pin": "1234"})
    assert old_accept.status_code == 404
    assert anon.post("/invite/lookup", json={"token": new_token}).status_code == 200


def test_accepting_a_link_kills_every_other_pending_link(drp_client):
    """"Usado mata": al activar la cuenta no puede quedar ningún otro link vivo del mismo
    usuario (por ejemplo una fila vieja que hubiera quedado pendiente en la base)."""
    import time
    from fastapi.testclient import TestClient
    from app import security
    from app.db import get_db
    from app.main import app

    created = drp_client.post(
        "/users",
        json={"username": "mata1", "email": "mata1@example.com", "display_name": "Mata Uno", "role": "cliente"},
    )
    token = _token_of(created)
    db = get_db()
    stray = security.generate_invite_token()
    db.execute(
        "INSERT INTO rf_invites (token, user_id, created_at, expires_at) VALUES (?,?,?,?)",
        (security.hash_invite_token(stray), created.json()["user_id"], time.time(), time.time() + 3600),
    )
    db.commit()

    anon = TestClient(app)
    assert anon.post("/invite/accept", json={"token": token, "password": "password123", "pin": "1234"}).status_code == 200
    assert TestClient(app).post("/invite/lookup", json={"token": stray}).status_code == 404


def test_invite_token_is_stored_hashed_not_in_clear(drp_client):
    from app import security
    from app.db import get_db

    created = drp_client.post(
        "/users",
        json={"username": "hash1", "email": "hash1@example.com", "display_name": "Hash Uno", "role": "cliente"},
    )
    token = _token_of(created)
    stored = [r["token"] for r in get_db().execute("SELECT token FROM rf_invites").fetchall()]
    assert token not in stored
    assert security.hash_invite_token(token) in stored


def test_migration_hashes_legacy_clear_tokens_and_old_link_still_works(drp_client):
    """Un link ya enviado por mail antes del cambio (guardado en claro) tiene que seguir
    funcionando después de la migración, que además es idempotente."""
    import time
    from fastapi.testclient import TestClient
    from app import security
    from app.db import _migrate_hash_invite_tokens, get_db
    from app.main import app

    created = drp_client.post(
        "/users",
        json={"username": "legacy1", "email": "legacy1@example.com", "display_name": "Legacy Uno", "role": "cliente"},
    )
    db = get_db()
    db.execute("DELETE FROM rf_invites")
    legacy = security.generate_invite_token()
    db.execute(
        "INSERT INTO rf_invites (token, user_id, created_at, expires_at) VALUES (?,?,?,?)",
        (legacy, created.json()["user_id"], time.time(), time.time() + 3600),
    )
    db.commit()

    _migrate_hash_invite_tokens(db)
    _migrate_hash_invite_tokens(db)
    stored = [r["token"] for r in db.execute("SELECT token FROM rf_invites").fetchall()]
    assert stored == [security.hash_invite_token(legacy)]
    assert TestClient(app).post("/invite/lookup", json={"token": legacy}).status_code == 200


def test_invite_link_is_only_returned_to_the_superadmin(drp_client):
    """Con el link se define el PIN de firma: un DRP común no lo recibe (ni al crear un
    usuario ni al resetear), solo el superadministrador."""
    _other_id, other_cli = _invite_and_activate(drp_client, "drpcomun", "drpcomun@example.com", role="drp")

    created = other_cli.post(
        "/users",
        json={"username": "ext1", "email": "ext1@example.com", "display_name": "Externo Uno", "role": "cliente"},
    )
    assert created.status_code == 200, created.text
    assert created.json()["invite_link"] is None
    assert "token=" not in created.text

    reset = other_cli.post(f"/users/{created.json()['user_id']}/reset-credentials")
    assert reset.status_code == 200, reset.text
    assert reset.json()["invite_link"] is None
    assert "token=" not in reset.text

    assert drp_client.post(f"/users/{created.json()['user_id']}/reset-credentials").json()["invite_link"]


def test_invite_token_never_travels_in_the_url_path(client):
    """Las rutas viejas con el token en la URL (que quedaba en el log de accesos) ya no existen."""
    assert client.get("/invite/cualquier-token").status_code in (404, 405)
    assert client.post("/invite/cualquier-token/accept", json={"password": "password123", "pin": "1234"}).status_code in (404, 405)


def test_security_headers_are_sent_on_every_response(client):
    for path in ("/health", "/app/login.html"):
        r = client.get(path)
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
        assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert "frame-ancestors 'self'" in r.headers["Content-Security-Policy"]


def test_hsts_is_sent_in_production_only(client, monkeypatch):
    from app import config
    assert "Strict-Transport-Security" not in client.get("/health").headers
    monkeypatch.setattr(config, "IS_PROD", True)
    assert "max-age=" in client.get("/health").headers["Strict-Transport-Security"]
