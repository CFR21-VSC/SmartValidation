"""Correo del remitente que viaja al puente de Firmas (dueño automático al crear el proyecto).
Funciones puras sobre SQLite en memoria; sin red. Datos sintéticos."""
import os
import sqlite3

os.environ.setdefault("DATABASE_URL", "")
import pytest


@pytest.fixture(scope="module")
def srv():
    import server
    return server


@pytest.fixture
def db():
    d = sqlite3.connect(":memory:")
    d.row_factory = sqlite3.Row
    d.execute("CREATE TABLE users (username TEXT, email TEXT)")
    d.executemany("INSERT INTO users VALUES (?,?)", [
        ("con-correo", "  Persona.Demo@Example.COM "),
        ("sin-correo", None),
        ("correo-vacio", ""),
        ("correo-roto", "no-es-correo"),
        ("correo-largo", "a" * 250 + "@example.com"),
        ("con-espacio", "a b@example.com"),
    ])
    return d


def test_con_correo_minuscula_y_recortado(srv, db):
    assert srv._bridge_sender_email({"u": "con-correo"}, db) == "persona.demo@example.com"


@pytest.mark.parametrize("u", ["sin-correo", "correo-vacio", "correo-roto", "correo-largo", "con-espacio", "no-existe", "", None])
def test_sin_correo_valido_no_se_manda(srv, db, u):
    assert srv._bridge_sender_email({"u": u}, db) is None


def test_sin_usuario_no_se_manda(srv, db):
    assert srv._bridge_sender_email(None, db) is None
    assert srv._bridge_sender_email({}, db) is None


def test_ensure_body_con_y_sin_correo(srv):
    assert srv._bridge_ensure_body("Nombre", "a@example.com") == {"display_name": "Nombre", "sender_email": "a@example.com"}
    assert srv._bridge_ensure_body("Nombre", None) == {"display_name": "Nombre"}
    assert srv._bridge_ensure_body("Nombre") == {"display_name": "Nombre"}


@pytest.mark.parametrize("mail,esperado", [("a@example.com", True), (None, False), ("", False)])
def test_push_incluye_sender_email_solo_si_hay(srv, monkeypatch, mail, esperado):
    capturado = {}
    monkeypatch.setattr(srv, "_doc_resolve", lambda db, p, t, c: ({"x": 1}, None))
    monkeypatch.setattr(srv, "_doc_content", lambda row: {"type": "HLRA"})
    monkeypatch.setattr(srv, "_pcode_sel", lambda: "")
    monkeypatch.setattr(srv, "_bridge_project_identity", lambda r: {})

    class _DB:
        def execute(self, *a, **k):
            return self
        def fetchone(self):
            return None
    monkeypatch.setattr(srv, "_get_db", lambda: _DB())
    monkeypatch.setattr(srv, "_bridge_request", lambda m, path, body=None, **k: capturado.update(body=body) or {"ok": True})
    assert srv._bridge_push_document("P1", "HLRA", None, mail)["ok"]
    assert ("sender_email" in capturado["body"]) is esperado
    if esperado:
        assert capturado["body"]["sender_email"] == mail


def test_correo_y_usuario_salen_de_la_sesion_no_de_datos_del_cliente(srv, db):
    # La sesion autenticada solo aporta "u"; cualquier "email"/"sender_*" que viniera en el
    # dict (p. ej. copiado de un cuerpo de pedido) se ignora: el correo sale de la base.
    user = {"u": "con-correo", "email": "intruso@example.com", "sender_email": "intruso@example.com",
            "sender_username": "otro"}
    assert srv._bridge_sender_email(user, db) == "persona.demo@example.com"
    assert srv._bridge_sender_username(user) == "con-correo"


@pytest.mark.parametrize("u,esperado", [("ok.user", "ok.user"), ("  x  ", "x"), ("ab", None), ("a‮b", None),
                                         ("", None), (None, None), (5, None), ("u" * 81, None)])
def test_sender_username_validado(srv, u, esperado):
    assert srv._bridge_sender_username({"u": u}) == esperado
    assert srv._bridge_sender_username(None) is None


def test_bodies_incluyen_username_solo_si_hay(srv):
    assert srv._bridge_ensure_body("N", "a@example.com", "ana") == {
        "display_name": "N", "sender_email": "a@example.com", "sender_username": "ana"}
    assert srv._bridge_ensure_body("N", None, None) == {"display_name": "N"}


def test_push_incluye_sender_username(srv, monkeypatch):
    capturado = {}

    class _DB:
        def execute(self, *a, **k):
            return self
        def fetchone(self):
            return None
    monkeypatch.setattr(srv, "_get_db", lambda: _DB())
    monkeypatch.setattr(srv, "_doc_resolve", lambda db, p, t, c: ({"x": 1}, None))
    monkeypatch.setattr(srv, "_doc_content", lambda row: {"type": "HLRA"})
    monkeypatch.setattr(srv, "_pcode_sel", lambda: "")
    monkeypatch.setattr(srv, "_bridge_request", lambda m, path, body=None, **k: capturado.update(body=body) or {"ok": True})
    assert srv._bridge_push_document("P1", "HLRA", None, "a@example.com", "ana")["ok"]
    assert capturado["body"]["sender_username"] == "ana" and capturado["body"]["sender_email"] == "a@example.com"
    srv._bridge_push_document("P1", "HLRA", None, None, None)
    assert "sender_username" not in capturado["body"] and "sender_email" not in capturado["body"]
