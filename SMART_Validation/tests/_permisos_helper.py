"""
Ayudas para las pruebas de permisos (roles y proyectos privados).

Todo escribe SOLO en la base descartable que se le pasa (db_path). Los helpers se adaptan al esquema real por
introspeccion (PRAGMA table_info): solo llenan las columnas que existen.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import uuid
from pathlib import Path

import requests

PW_PRUEBA = "clave-de-prueba-1"
SNAPSHOT_MINIMO = {"systemInfo": {}, "tests": [{"id": "t1", "name": "uno"}], "groups": [], "protocols": []}


def _con(db_path):
    con = sqlite3.connect(db_path, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def _columnas(con, tabla):
    # tabla viene siempre de constantes de este archivo
    return {r["name"] for r in con.execute(f"PRAGMA table_info({tabla})")}


def _insertar(con, tabla, valores):
    """INSERT solo con las columnas que existen en el esquema real."""
    cols = _columnas(con, tabla)
    usados = {k: v for k, v in valores.items() if k in cols}
    nombres = ", ".join(usados)
    marcas = ", ".join("?" for _ in usados)
    con.execute(f"INSERT INTO {tabla} ({nombres}) VALUES ({marcas})", tuple(usados.values()))


def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


def sembrar_usuario(db_path, username, role, *, superadmin=False, activo=True):
    """Crea un usuario y devuelve su users.id. El superadministrador es role='admin' + is_superadmin=1."""
    uid = str(uuid.uuid4())
    now = time.time()
    con = _con(db_path)
    try:
        _insertar(con, "users", {
            "id": uid, "username": username, "display_name": "Nombre " + username, "email": None,
            "password_hash": _pbkdf2(PW_PRUEBA), "role": role, "is_active": 1 if activo else 0,
            "is_superadmin": 1 if superadmin else 0, "pin_set": 1, "failed_attempts": 0,
            "locked_until": None, "created_at": now, "updated_at": now,
        })
        con.commit()
    finally:
        con.close()
    return uid


def sembrar_proyecto(db_path, project_id, name="P", *, creado_por=None, ejecutado_por="seed"):
    """Proyecto con snapshot minimo, documentos URS y PIQ, una ejecucion y una imagen de evidencia
    (compound_id = '{project_id}_TC-IQ-001_1')."""
    now = time.time()
    con = _con(db_path)
    try:
        _insertar(con, "projects", {
            "id": project_id, "name": name, "system_name": "S", "cliente": "C", "status": "in_progress",
            "snapshot_json": json.dumps(SNAPSHOT_MINIMO), "snapshot_rev": now, "created_by": creado_por,
            "created_at": now, "updated_at": now,
        })
        for t in ("URS", "PIQ"):
            _insertar(con, "documents", {
                "id": f"{project_id}_{t}", "project_id": project_id, "doc_type": t, "code": f"{t}-001",
                "title": t, "version": 1, "rev": 1, "status": "draft",
                "json_data": json.dumps({"docType": t, "title": t}), "created_by": "seed",
                "created_at": now, "updated_at": now,
            })
        _insertar(con, "test_executions", {
            "id": f"{project_id}_t1", "project_id": project_id, "test_id": "t1", "status": "pass", "notes": "n",
            "observations": "o", "evidence_ids": "[]", "finalized": 0, "executed_by": ejecutado_por,
            "executed_at": now, "updated_at": now,
        })
        cid = f"{project_id}_TC-IQ-001_1"
        data = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n-fake-" + cid.encode()).decode()
        _insertar(con, "evidence_images", {
            "compound_id": cid, "project_id": project_id, "data": data, "size_bytes": len(data),
            "updated_at": now, "sha256": "h-" + cid, "orig_sha256": "o-" + cid,
        })
        con.commit()
    finally:
        con.close()


def dar_acceso(db_path, username, project_id):
    """Fila en project_access (pertenencia al proyecto). Idempotente."""
    con = _con(db_path)
    try:
        u = con.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        assert u, f"usuario inexistente: {username}"
        con.execute("INSERT INTO project_access (user_id, project_id, access_level, granted_at) VALUES (?,?,?,?) "
                    "ON CONFLICT(user_id, project_id) DO NOTHING", (u["id"], project_id, "read", time.time()))
        con.commit()
    finally:
        con.close()


def _token(db_path, secret, username, extra=None):
    # Replica _create_token de server.py; si cambia alla, cambiar aca.
    con = _con(db_path)
    try:
        row = con.execute("SELECT display_name, role FROM users WHERE username=?", (username,)).fetchone()
        assert row, f"usuario inexistente: {username}"
        display, role = (row["display_name"] or username), (row["role"] or "client")
        expires = int(time.time()) + 8 * 3600
        nonce = secrets.token_hex(8)
        sig = hmac.HMAC(secret.encode(), f"{username}:{role}:{expires}:{nonce}".encode(), hashlib.sha256).hexdigest()
        payload = {"u": username, "d": display, "r": role, "e": expires, "n": nonce, "s": sig}
        payload.update(extra or {})
        token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
        con.execute("INSERT INTO auth_sessions (nonce, username, created_at, ip) VALUES (?,?,?,?)",
                    (nonce, username, time.time(), "test"))
        con.commit()
    finally:
        con.close()
    return token


def cookie_para(db_path, secret, username, *, display=None):
    """Cookie de sesion valida sin pasar por /auth/login (que tiene tope de 5 intentos por minuto).
    display: nombre visible a poner en el token (para probar que el servidor ignora el del token)."""
    extra = {"d": display} if display is not None else None
    return {"smart_token": _token(db_path, secret, username, extra)}


def sesion_directa(base_url, db_path, secreto, username):
    """requests.Session con la cookie smart_token ya puesta, sin pasar por /auth/login.

    Existe porque las cuentas de rol cliente ya NO pueden ingresar por /auth/login (403 cliente_sin_acceso).
    Las pruebas de aislamiento siguen vigilando que una SESION de cliente no lea ni escriba lo ajeno
    (defensa en profundidad: puede haber una sesion de cliente emitida antes del cambio, o un token con rol
    cliente), asi que simulan esa sesion preexistente: token firmado como _create_token del servidor
    (rol y nombre salen de la tabla users) y fila en auth_sessions como hace el login."""
    from urllib.parse import urlparse
    se = requests.Session()
    host = urlparse(base_url).hostname
    se.cookies.set("smart_token", _token(db_path, secreto, username), domain=host, path="/")
    return se


def cookie_falsificada_dev(db_path, secret, username):
    """Como cookie_para, pero el JSON trae ademas "__dev": true SIN cambiar la firma."""
    return {"smart_token": _token(db_path, secret, username, {"__dev": True})}
