"""
Las cuentas de rol cliente ya no ingresan a SMART Validation: con la credencial correcta /auth/login responde
403 cliente_sin_acceso, sin sesion ni cookie, y deja `login_cliente_rechazado` en la bitacora. Con credencial
incorrecta (o cuenta inactiva / inexistente) responde el mismo 401 generico de siempre.

El servidor de prueba corre en modo produccion solo para que el tope de logins por minuto se cuente por la IP de
X-Forwarded-For (ultimo elemento): cada pedido usa una IP distinta y los casos no chocan con ese tope.
Base descartable, 127.0.0.1, datos inventados.
"""
import hashlib
import itertools
import os
import shutil
import sqlite3
import tempfile
import uuid

import pytest
import requests

from test_hallazgos_servidor import Srv
from _permisos_helper import PW_PRUEBA, sembrar_usuario

SCRATCH = os.environ.get("SV_SCRATCH_APROB") or os.path.join(tempfile.gettempdir(), "sv_tests_aprob")
GENERICO = {"ok": False, "error": "Credenciales incorrectas"}
_ip = itertools.count(1)


def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


def _sql(s, q, a=()):
    con = sqlite3.connect(s.db_path, timeout=10)
    try:
        r = con.execute(q, a).fetchall()
        con.commit()
        return r
    finally:
        con.close()


def _login(s, u, pw, se=None):
    """POST /auth/login desde una IP de origen distinta cada vez (ver docstring del modulo)."""
    se = se or requests.Session()
    r = se.post(s.base + "/auth/login", json={"username": u, "password": pw},
                headers={"X-Forwarded-For": "198.51.100.%d" % (next(_ip) % 250 + 1)}, timeout=10)
    return se, r


@pytest.fixture(scope="module")
def srv():
    os.makedirs(SCRATCH, exist_ok=True)
    d = tempfile.mkdtemp(prefix="clirech_", dir=SCRATCH)
    s = Srv(d, AUTH_SECRET_KEY="t" * 40, ENV="production", AUDIT_HMAC_KEY="u" * 40)
    sembrar_usuario(s.db_path, "adm", "admin")
    for u in ("cli_a", "cli_b", "cli_c", "cli_d", "cli_g"):
        sembrar_usuario(s.db_path, u, "client")
    sembrar_usuario(s.db_path, "cli_off", "client", activo=False)
    # cliente legado: sin password_hash, solo pin_hash
    sembrar_usuario(s.db_path, "cli_pin", "client")
    _sql(s, "UPDATE users SET password_hash=NULL, pin_hash=? WHERE username='cli_pin'", (_pbkdf2("4821-pin-prueba"),))
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def test_cliente_con_clave_correcta_recibe_403_sin_sesion(srv):
    se, r = _login(srv, "cli_a", PW_PRUEBA)
    assert r.status_code == 403
    j = r.json()
    assert j["ok"] is False and j["code"] == "cliente_sin_acceso"
    assert "cliente" in j["error"]
    assert "set-cookie" not in {k.lower() for k in r.headers}
    assert "smart_token" not in se.cookies.get_dict()
    s2 = se.get(srv.base + "/auth/session", timeout=10)
    assert s2.status_code == 401 and s2.json()["ok"] is False, s2.text


def test_rechazo_queda_en_bitacora_y_no_hay_login(srv):
    _login(srv, "cli_b", PW_PRUEBA)
    filas = _sql(srv, "SELECT action FROM audit_events WHERE username='cli_b'")
    acciones = [f[0] for f in filas]
    assert acciones.count("login_cliente_rechazado") == 1
    assert "login" not in acciones
    assert _sql(srv, "SELECT COUNT(*) FROM auth_sessions WHERE username='cli_b'")[0][0] == 0


def test_cliente_con_clave_mala_recibe_401_generico_igual_que_inexistente(srv):
    _, r1 = _login(srv, "cli_c", "clave-equivocada-9")
    _, r2 = _login(srv, "usuario-que-no-existe", "clave-equivocada-9")
    assert r1.status_code == r2.status_code == 401
    assert r1.json() == r2.json() == GENERICO
    assert "set-cookie" not in {k.lower() for k in r1.headers}
    # y no deja rastro de rechazo de cliente: es un intento fallido comun
    acciones = [f[0] for f in _sql(srv, "SELECT action FROM audit_events WHERE username='cli_c'")]
    assert "login_cliente_rechazado" not in acciones and "login_failed" in acciones


def test_cliente_legado_con_pin_correcto_recibe_403_sin_sesion(srv):
    se, r = _login(srv, "cli_pin", "4821-pin-prueba")
    assert r.status_code == 403 and r.json()["code"] == "cliente_sin_acceso"
    assert "set-cookie" not in {k.lower() for k in r.headers}
    assert "smart_token" not in se.cookies.get_dict()
    assert _sql(srv, "SELECT COUNT(*) FROM auth_sessions WHERE username='cli_pin'")[0][0] == 0


def test_control_positivo_administrador_entra(srv):
    se, r = _login(srv, "adm", PW_PRUEBA)
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["role"] == "admin"
    assert "smart_token=" in r.headers.get("Set-Cookie", "")
    acciones = [f[0] for f in _sql(srv, "SELECT action FROM audit_events WHERE username='adm'")]
    assert "login" in acciones and "login_cliente_rechazado" not in acciones


def test_cliente_inactivo_con_clave_correcta_recibe_401_generico(srv):
    se, r = _login(srv, "cli_off", PW_PRUEBA)
    assert r.status_code == 401 and r.json() == GENERICO
    assert "set-cookie" not in {k.lower() for k in r.headers}
    assert _sql(srv, "SELECT COUNT(*) FROM audit_events WHERE username='cli_off' "
                     "AND action='login_cliente_rechazado'")[0][0] == 0


def test_rechazos_de_cliente_no_cuentan_como_intento_fallido(srv):
    for _ in range(6):
        _, r = _login(srv, "cli_g", PW_PRUEBA)
        assert r.status_code == 403 and r.json()["code"] == "cliente_sin_acceso"
    fa, lu = _sql(srv, "SELECT failed_attempts, locked_until FROM users WHERE username='cli_g'")[0]
    assert (fa or 0) == 0 and not lu
    acciones = [f[0] for f in _sql(srv, "SELECT action FROM audit_events WHERE username='cli_g'")]
    assert acciones.count("login_cliente_rechazado") == 6
    assert "login_failed" not in acciones and "login_lockout" not in acciones
    # sigue siendo 403 (y no 429 de cuenta bloqueada) en el septimo intento
    _, r = _login(srv, "cli_g", PW_PRUEBA)
    assert r.status_code == 403
