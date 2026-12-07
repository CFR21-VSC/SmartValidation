"""
Los clientes ya no entran a SMART Validation. Ademas del login (test_login_cliente_rechazado.py):
  1. una sesion de cliente emitida ANTES del cambio (cookie firmada y vigente) se rechaza en todas las rutas
     con el mismo 401 de una sesion invalida; /auth/session ademas deja un evento acotado en la bitacora;
  2. no se puede crear una cuenta con rol client ni pasar una cuenta a ese rol; las cuentas cliente que ya
     existen se listan y se desactivan;
  3. el modo dev (ALLOW_NO_AUTH) y la captura movil siguen igual.
Base descartable, 127.0.0.1, datos inventados.
"""
import os
import shutil
import sqlite3
import tempfile

import pytest
import requests

from test_hallazgos_servidor import Srv
from _permisos_helper import PW_PRUEBA, cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario, sesion_directa

SCRATCH = os.environ.get("SV_SCRATCH_APROB") or os.path.join(tempfile.gettempdir(), "sv_tests_aprob")
SECRETO = "c" * 40
PID = "proy-cli-0001"


def _sql(s, q, a=()):
    con = sqlite3.connect(s.db_path, timeout=10)
    try:
        r = con.execute(q, a).fetchall()
        con.commit()
        return r
    finally:
        con.close()


def _acciones(s, usuario):
    return [f[0] for f in _sql(s, "SELECT action FROM audit_events WHERE username=?", (usuario,))]


@pytest.fixture(scope="module")
def srv():
    os.makedirs(SCRATCH, exist_ok=True)
    d = tempfile.mkdtemp(prefix="clises_", dir=SCRATCH)
    s = Srv(d, AUTH_SECRET_KEY=SECRETO, AUDIT_HMAC_KEY="u" * 40)
    sembrar_usuario(s.db_path, "sup", "admin", superadmin=True)
    sembrar_usuario(s.db_path, "adm", "admin")
    sembrar_usuario(s.db_path, "aud", "auditor")
    for u in ("cli_a", "cli_b", "cli_c", "cli_d", "cli_e"):
        sembrar_usuario(s.db_path, u, "client")
    sembrar_proyecto(s.db_path, PID, "Proyecto de cliente")
    dar_acceso(s.db_path, "cli_a", PID)
    dar_acceso(s.db_path, "aud", PID)
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def _ses(s, u):
    return sesion_directa(s.base, s.db_path, SECRETO, u)


# ---- 1. sesion de cliente preexistente ----------------------------------------------------------------------------

RUTAS_GET = ["/api/projects", f"/api/projects/{PID}/documents", f"/api/projects/{PID}/documents/URS",
             "/admin/users", "/api/me/last-project", "/", "/app.html"]


@pytest.mark.parametrize("ruta", RUTAS_GET)
def test_sesion_cliente_preexistente_rechazada_en_get(srv, ruta):
    se = _ses(srv, "cli_a")
    r = se.get(srv.base + ruta, timeout=10, allow_redirects=False)
    # API: 401 igual que una sesion invalida; paginas: redireccion al login (nunca 200 con contenido)
    assert r.status_code in (401, 302), (ruta, r.status_code)
    if r.status_code == 302:
        assert "/login" in r.headers.get("Location", "")
    else:
        assert r.json()["ok"] is False


@pytest.mark.parametrize("ruta,cuerpo", [
    ("/api/projects", {"name": "Intruso"}),
    ("/auth/change-credentials", {"current_password": PW_PRUEBA, "new_password": "otra-clave-larga-1"}),
    ("/auth/set-signing-pin", {"pin": "123456"}),
    ("/api/me/pin", {"pin": "123456"}),
    ("/admin/users", {"username": "colado", "role": "auditor", "password": "clave-de-prueba-1"}),
])
def test_sesion_cliente_preexistente_rechazada_en_post(srv, ruta, cuerpo):
    se = _ses(srv, "cli_b")
    r = se.post(srv.base + ruta, json=cuerpo, timeout=10)
    assert r.status_code == 401, (ruta, r.status_code, r.text)
    assert _sql(srv, "SELECT COUNT(*) FROM users WHERE username='colado'")[0][0] == 0


def test_sesion_cliente_rechazada_tambien_en_put_y_delete(srv):
    se = _ses(srv, "cli_a")
    assert se.put(srv.base + f"/api/projects/{PID}/documents/URS", json={"title": "x"}, timeout=10).status_code == 401
    assert se.delete(srv.base + f"/api/projects/{PID}", timeout=10).status_code == 401
    assert _sql(srv, "SELECT COUNT(*) FROM projects WHERE id=?", (PID,))[0][0] == 1


def test_auth_session_de_cliente_401_con_codigo_y_un_solo_evento(srv):
    se = _ses(srv, "cli_c")
    for _ in range(5):
        r = se.get(srv.base + "/auth/session", timeout=10)
        assert r.status_code == 401 and r.json()["ok"] is False and r.json()["code"] == "cliente_sin_acceso"
    # solo /auth/session audita y a lo sumo una vez por hora y usuario: 5 pedidos, un evento
    assert _acciones(srv, "cli_c").count("sesion_cliente_rechazada") == 1
    # pedidos a otras rutas no escriben en la bitacora
    n = len(_acciones(srv, "cli_c"))
    for _ in range(5):
        se.get(srv.base + "/api/projects", timeout=10)
    assert len(_acciones(srv, "cli_c")) == n


def test_auth_session_sin_cookie_o_con_basura_no_audita(srv):
    r = requests.get(srv.base + "/auth/session", timeout=10)
    assert r.status_code == 401 and "code" not in r.json()
    r = requests.get(srv.base + "/auth/session", cookies={"smart_token": "basura"}, timeout=10)
    assert r.status_code == 401 and "code" not in r.json()
    assert _sql(srv, "SELECT COUNT(*) FROM audit_events WHERE action='sesion_cliente_rechazada' "
                     "AND username NOT LIKE 'cli_%'")[0][0] == 0


def test_control_positivo_admin_y_auditor_siguen_entrando(srv):
    for u, rol in (("adm", "admin"), ("aud", "auditor")):
        se = _ses(srv, u)
        r = se.get(srv.base + "/auth/session", timeout=10)
        assert r.status_code == 200 and r.json()["role"] == rol, r.text
        assert se.get(srv.base + "/api/projects", timeout=10).status_code == 200
    # y un token con cookie_para (otra via) tambien
    r = requests.get(srv.base + "/auth/session", cookies=cookie_para(srv.db_path, SECRETO, "sup"), timeout=10)
    assert r.status_code == 200 and r.json()["isSuperadmin"] is True


def test_cuenta_que_pasa_a_cliente_en_la_base_pierde_su_sesion(srv):
    sembrar_usuario(srv.db_path, "ex_aud", "auditor")
    se = _ses(srv, "ex_aud")
    assert se.get(srv.base + "/auth/session", timeout=10).status_code == 200
    _sql(srv, "UPDATE users SET role='client' WHERE username='ex_aud'")
    # el token dice auditor y la base dice client: nunca vale
    assert se.get(srv.base + "/auth/session", timeout=10).status_code == 401


# ---- 2. gestion de usuarios ---------------------------------------------------------------------------------------

def test_crear_cuenta_con_rol_client_se_rechaza(srv):
    se = _ses(srv, "sup")
    for cuerpo in ({"username": "nuevo_cli", "role": "client", "pin": "123456"},
                   {"username": "nuevo_cli", "role": "client", "password": PW_PRUEBA},
                   {"username": "nuevo_cli"}):          # sin rol: antes era client por defecto
        r = se.post(srv.base + "/admin/users", json=cuerpo, timeout=10)
        assert r.status_code == 400, (cuerpo, r.status_code, r.text)
    assert _sql(srv, "SELECT COUNT(*) FROM users WHERE username='nuevo_cli'")[0][0] == 0
    j = se.post(srv.base + "/admin/users", json={"username": "nuevo_cli", "role": "client"}, timeout=10).json()
    assert j["code"] == "rol_cliente_no_permitido" and "cliente" in j["error"].lower()


def test_crear_cuenta_de_trabajo_sigue_funcionando(srv):
    se = _ses(srv, "sup")
    r = se.post(srv.base + "/admin/users", json={"username": "nuevo_aud", "role": "auditor", "password": PW_PRUEBA}, timeout=10)
    assert r.status_code == 201 and r.json()["role"] == "auditor", r.text


def test_cambiar_cuenta_a_rol_client_se_rechaza(srv):
    sembrar_usuario(srv.db_path, "para_cambiar", "analyst")
    uid = _sql(srv, "SELECT id FROM users WHERE username='para_cambiar'")[0][0]
    r = _ses(srv, "sup").patch(srv.base + f"/admin/users/{uid}", json={"role": "client"}, timeout=10)
    assert r.status_code == 400 and r.json()["code"] == "rol_cliente_no_permitido", r.text
    assert _sql(srv, "SELECT role FROM users WHERE id=?", (uid,))[0][0] == "analyst"
    # control positivo: otro cambio de rol permitido
    r = _ses(srv, "sup").patch(srv.base + f"/admin/users/{uid}", json={"role": "auditor"}, timeout=10)
    assert r.status_code == 200
    assert _sql(srv, "SELECT role FROM users WHERE id=?", (uid,))[0][0] == "auditor"


def test_cuenta_cliente_existente_se_lista_se_edita_y_se_desactiva(srv):
    se = _ses(srv, "sup")
    usuarios = se.get(srv.base + "/admin/users", timeout=10).json()["users"]
    cli = {u["username"]: u for u in usuarios if u["role"] == "client"}
    assert {"cli_a", "cli_b", "cli_c", "cli_d", "cli_e"} <= set(cli)
    uid = cli["cli_d"]["id"]
    # guardar el mismo rol (editar nombre desde la pantalla) no cuenta como "cambiar a client"
    r = se.patch(srv.base + f"/admin/users/{uid}", json={"display_name": "Nombre nuevo", "role": "client"}, timeout=10)
    assert r.status_code == 200, r.text
    r = se.patch(srv.base + f"/admin/users/{uid}", json={"is_active": False}, timeout=10)
    assert r.status_code == 200
    assert _sql(srv, "SELECT is_active, role FROM users WHERE id=?", (uid,))[0] == (0, "client")
    # y una cuenta cliente no se modifica por efecto del nuevo rechazo
    assert _sql(srv, "SELECT is_active, role FROM users WHERE username='cli_e'")[0] == (1, "client")


# ---- 3. modo dev y captura movil ----------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def srv_dev():
    os.makedirs(SCRATCH, exist_ok=True)
    d = tempfile.mkdtemp(prefix="clidev_", dir=SCRATCH)
    s = Srv(d, ALLOW_NO_AUTH="true", AUTH_SECRET_KEY=SECRETO)
    sembrar_usuario(s.db_path, "cli_x", "client")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def test_modo_dev_sigue_dando_identidad_de_desarrollo(srv_dev):
    r = requests.get(srv_dev.base + "/auth/session", timeout=10)
    assert r.status_code == 200 and r.json()["username"] == "dev" and r.json()["role"] == "admin"
    assert requests.get(srv_dev.base + "/api/projects", timeout=10).status_code == 200
    # el modo dev manda aun con una cookie de cliente: es la identidad del desarrollador local
    r = _ses(srv_dev, "cli_x").get(srv_dev.base + "/auth/session", timeout=10)
    assert r.status_code == 200 and r.json()["username"] == "dev"


def test_captura_movil_no_cambia_con_cookie_de_cliente(srv):
    # /captura es publica (su autenticacion es el token de la URL) y no se redirige al login
    for se in (requests.Session(), _ses(srv, "cli_a")):
        r = se.get(srv.base + "/captura/", timeout=10, allow_redirects=False)
        assert r.status_code == 200, r.status_code
    # /sync/session/<token> se resuelve antes de la sesion: la cookie de cliente no cambia la respuesta
    sin = requests.get(srv.base + "/sync/session/inexistente", timeout=10)
    con = _ses(srv, "cli_a").get(srv.base + "/sync/session/inexistente", timeout=10)
    assert sin.status_code == con.status_code and sin.status_code in (403, 404)
