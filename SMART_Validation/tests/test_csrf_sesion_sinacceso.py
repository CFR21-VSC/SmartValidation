"""
Tres arreglos del servidor, con autenticacion real y bases descartables:
  A. /auth/session y /api/me informan isSuperadmin.
  B. Verificacion de Origin/Referer en POST/PUT/PATCH/DELETE (CSRF), con excepciones server-to-server.
  C. Un usuario `client` sin FIRMAS_BASE_URL no cae en un bucle de redirecciones: ve /sin-acceso.html.
"""
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import time
import uuid

import pytest
import requests

from test_hallazgos_servidor import Srv
from _permisos_helper import sesion_directa

SCRATCH = os.environ.get("SV_SCRATCH_APROB") or (
    os.path.join(tempfile.gettempdir(), "sv_tests_aprob"))
CLAVE = "clave-de-prueba-1"
BRIDGE_KEY = "bridge-key-" + uuid.uuid4().hex
EVIL = "https://evil.example.com"


def _tmp(prefijo):
    os.makedirs(SCRATCH, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefijo, dir=SCRATCH)


def _pbkdf2(p):
    salt = os.urandom(16)
    return "pbkdf2_sha256$1000$%s$%s" % (salt.hex(), hashlib.pbkdf2_hmac("sha256", p.encode(), salt, 1000).hex())


def _siembra(s, usuarios):
    con = sqlite3.connect(s.db_path, timeout=10)
    now = time.time()
    for u, role, sa in usuarios:
        con.execute("INSERT INTO users (id,username,display_name,email,password_hash,role,is_active,is_superadmin,pin_set,"
                    "failed_attempts,locked_until,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), u, u, None, _pbkdf2(CLAVE), role, 1, 1 if sa else 0, 1, 0, None, now, now))
    con.commit()
    con.close()


_CACHE = {}


def _ses(s, u):
    """Sesion ya iniciada (una por usuario y servidor: el login tiene limite de intentos por minuto)."""
    k = (s.base, u)
    if k not in _CACHE and u == "cli":   # cliente: ya no ingresa por /auth/login; sesion preexistente simulada
        _CACHE[k] = sesion_directa(s.base, s.db_path, "t" * 40, u)
    if k not in _CACHE:
        se, r = _login(s, u)
        assert r.status_code == 200, r.text
        _CACHE[k] = se
    return _CACHE[k]


def _login(s, u, headers=None):
    se = requests.Session()
    r = se.post(s.base + "/auth/login", json={"username": u, "password": CLAVE}, headers=headers or {}, timeout=10)
    return se, r


@pytest.fixture(scope="module")
def srv():
    d = _tmp("csrf_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40, BRIDGE_API_KEY=BRIDGE_KEY)
    _siembra(s, [("sup", "admin", True), ("adm", "admin", False), ("aud", "auditor", False), ("cli", "client", False)])
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


# ───────── A. isSuperadmin ─────────

@pytest.mark.parametrize("u,esperado", [("sup", True), ("adm", False), ("aud", False), ("cli", False)])
def test_session_y_me_informan_isSuperadmin(srv, u, esperado):
    se = _ses(srv, u)
    s1 = se.get(srv.base + "/auth/session", timeout=10).json()
    assert s1["isSuperadmin"] is esperado
    m = se.get(srv.base + "/api/me", timeout=10).json()
    assert m["isSuperadmin"] is esperado


def test_isSuperadmin_en_modo_sin_login_es_false():
    d = _tmp("csrfdev_")
    s = Srv(d, ALLOW_NO_AUTH="true")
    try:
        assert requests.get(s.base + "/auth/session", timeout=10).json()["isSuperadmin"] is False
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


# ───────── B. CSRF por Origin / Referer ─────────

def _crear(se, s, headers=None, nombre=None):
    return se.post(s.base + "/api/projects", json={"name": nombre or "P" + uuid.uuid4().hex[:6]},
                   headers=headers or {}, timeout=10)


def test_csrf_mismo_origen_pasa(srv):
    se = _ses(srv, "adm")
    assert _crear(se, srv, {"Origin": srv.base}).status_code == 201


def test_csrf_origen_ajeno_403_y_no_ejecuta(srv):
    se = _ses(srv, "adm")
    nombre = "NO-DEBE-EXISTIR-" + uuid.uuid4().hex[:6]
    r = _crear(se, srv, {"Origin": EVIL}, nombre)
    assert r.status_code == 403 and "Origen no permitido" in r.text
    lista = se.get(srv.base + "/api/projects", timeout=10).json()["projects"]
    assert nombre not in [p["name"] for p in lista]


def test_csrf_sin_cabeceras_pasa(srv):
    se = _ses(srv, "adm")
    assert _crear(se, srv).status_code == 201          # sin Origin ni Referer (curl, pruebas, otros clientes)


def test_csrf_referer_de_respaldo(srv):
    se = _ses(srv, "adm")
    assert _crear(se, srv, {"Referer": EVIL + "/pagina"}).status_code == 403
    assert _crear(se, srv, {"Referer": srv.base + "/app.html"}).status_code == 201
    # Si hay Origin valido, manda el Origin (el Referer ajeno no lo invalida)
    assert _crear(se, srv, {"Origin": srv.base, "Referer": EVIL + "/x"}).status_code == 201


def test_csrf_origin_null_y_basura_se_rechazan(srv):
    se = _ses(srv, "adm")
    for o in ("null", "javascript:alert(1)", "http://", srv.base + ".evil.com"):
        assert _crear(se, srv, {"Origin": o}).status_code == 403, o


def test_csrf_otros_metodos(srv):
    se = _ses(srv, "sup")
    # roles y proyectos privados: el superadministrador no escribe documentos; el PUT lo hace el administrador que
    # creo el proyecto (queda con acceso). El borrado del proyecto sigue siendo del superadministrador.
    adm = _ses(srv, "adm")
    pid = _crear(adm, srv, {"Origin": srv.base}).json()["id"]
    d = srv.base + f"/api/projects/{pid}/documents/HLRA"
    assert se.put(d, json={"type": "HLRA"}, headers={"Origin": EVIL}, timeout=10).status_code == 403
    assert adm.put(d, json={"type": "HLRA"}, headers={"Origin": srv.base}, timeout=10).status_code in (200, 201)
    assert se.delete(srv.base + f"/api/projects/{pid}", headers={"Origin": EVIL}, timeout=10).status_code == 403
    assert se.patch(srv.base + "/admin/users/x", json={}, headers={"Origin": EVIL}, timeout=10).status_code == 403
    assert se.get(srv.base + "/api/projects", headers={"Origin": EVIL}, timeout=10).status_code == 200   # GET no se toca
    assert se.delete(srv.base + f"/api/projects/{pid}", headers={"Origin": srv.base}, timeout=10).status_code == 200


def test_csrf_login_desde_su_propio_origen_pasa_y_ajeno_no(srv):
    _, r = _login(srv, "adm", {"Origin": srv.base, "Referer": srv.base + "/login.html"})
    assert r.status_code == 200
    _, r = _login(srv, "adm", {"Origin": EVIL})
    assert r.status_code == 403


def test_csrf_detras_de_proxy_usa_host_publico_sin_confiar_en_x_forwarded(srv):
    # /auth/logout es publico (no depende de la cookie): aisla la decision de CSRF.
    url = srv.base + "/auth/logout"
    # Railway: Host publico + Origin publico (https) -> pasa aunque el socket sea http
    r = requests.post(url, json={}, headers={"Host": "app.up.railway.app", "Origin": "https://app.up.railway.app"}, timeout=10)
    assert r.status_code != 403, r.text
    # Control: con el mismo Host, un Origin distinto se rechaza
    r = requests.post(url, json={}, headers={"Host": "app.up.railway.app", "Origin": EVIL}, timeout=10)
    assert r.status_code == 403
    # X-Forwarded-* NO se usa para decidir: un origen ajeno que "declara" ser el host reenviado se rechaza
    h = {"Origin": EVIL, "X-Forwarded-Host": "evil.example.com", "X-Forwarded-Proto": "https", "Forwarded": "host=evil.example.com"}
    assert requests.post(url, json={}, headers=h, timeout=10).status_code == 403


def test_csrf_excepciones_servidor_a_servidor_y_token_propio(srv):
    h = {"Origin": EVIL}
    puente = srv.base + "/api/bridge/projects/p1/documents/URS/validate-and-push"
    # clave invalida: responde su propio 401 (no el 403 de CSRF); clave valida: llega al handler
    r = requests.post(puente, json={}, headers={**h, "X-Bridge-Key": "mala"}, timeout=10)
    assert r.status_code == 401 and "No autorizado" in r.text
    r = requests.post(puente, json={}, headers={**h, "X-Bridge-Key": BRIDGE_KEY}, timeout=10)
    assert r.status_code != 403 or "Origen no permitido" not in r.text
    assert "Origen no permitido" not in r.text
    r = requests.post(srv.base + "/sync/photo", json={"foto": 1}, headers=h, timeout=10)
    assert "Origen no permitido" not in r.text
    r = requests.delete(srv.base + "/sync/session/no-existe", headers=h, timeout=10)
    assert r.status_code == 404 and "Origen no permitido" not in r.text


def test_csrf_modo_produccion_solo_registra_por_defecto():
    d = _tmp("csrfprod_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40, ENV="production", AUDIT_HMAC_KEY="u" * 40)
    try:
        r = requests.post(s.base + "/auth/login", json={"username": "nadie", "password": "mala-clave-1"},
                          headers={"Origin": EVIL}, timeout=10)
        assert r.status_code == 401                     # el handler corrio: no se bloqueo
        assert "[csrf]" in s.output() and "evil.example.com" in s.output()
        assert "mala-clave" not in s.output()
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


def test_csrf_modo_produccion_bloquea_si_se_pide():
    d = _tmp("csrfprod2_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40, ENV="production", AUDIT_HMAC_KEY="u" * 40, CSRF_ORIGIN_CHECK="true")
    try:
        r = requests.post(s.base + "/auth/login", json={"username": "nadie", "password": "mala-clave-1"},
                          headers={"Origin": EVIL}, timeout=10)
        assert r.status_code == 403
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


def test_csrf_apagado_con_false():
    d = _tmp("csrfoff_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40, CSRF_ORIGIN_CHECK="false")
    try:
        r = requests.post(s.base + "/auth/login", json={"username": "nadie", "password": "mala-clave-1"},
                          headers={"Origin": EVIL}, timeout=10)
        assert r.status_code == 401
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


def test_csrf_origen_publico_configurado_en_produccion_pasa():
    d = _tmp("csrfpub_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40, ENV="production", AUDIT_HMAC_KEY="u" * 40, CSRF_ORIGIN_CHECK="true",
            PUBLIC_URL="https://smart.example.org")
    try:
        # el proxy podria entregar otro Host al origen; PUBLIC_URL cuenta como origen propio
        r = requests.post(s.base + "/auth/login", json={"username": "nadie", "password": "mala-clave-1"},
                          headers={"Origin": "https://smart.example.org"}, timeout=10)
        assert r.status_code == 401
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)


# ───────── C. cliente sin FIRMAS_BASE_URL ─────────

def test_cliente_sin_firmas_url_no_entra_en_bucle(srv):
    se = _ses(srv, "cli")
    r = se.get(srv.base + "/", allow_redirects=False, timeout=10)
    assert r.status_code == 302 and r.headers["Location"] == "/sin-acceso.html"
    r = se.get(srv.base + "/", timeout=10)                      # siguiendo redirecciones termina en 200
    assert r.status_code == 200 and r.url.endswith("/sin-acceso.html")
    assert "Cerrar sesión" in r.text and "portal de firmas" in r.text.lower()
    assert not re.search(r"<script(?![^>]*\ssrc=)", r.text, re.I)     # sin scripts inline
    assert not re.search(r"\son[a-z]+\s*=", r.text, re.I)             # sin manejadores inline
    for ruta in re.findall(r'(?:href|src)="(/[^"]+)"', r.text):
        assert se.get(srv.base + ruta, timeout=10).status_code == 200, ruta   # sus recursos son accesibles
    assert se.get(srv.base + "/app.html", allow_redirects=False, timeout=10).headers["Location"] == "/sin-acceso.html"


def test_sin_acceso_no_es_publico_ni_expone_datos(srv):
    r = requests.get(srv.base + "/sin-acceso.html", allow_redirects=False, timeout=10)
    assert r.status_code == 302 and "login" in r.headers["Location"]


def test_cliente_con_firmas_url_va_a_firmas():
    d = _tmp("csrfc_")
    s = Srv(d, AUTH_SECRET_KEY="t" * 40, FIRMAS_BASE_URL="http://127.0.0.1:9")
    try:
        _siembra(s, [("cli", "client", False)])
        se = sesion_directa(s.base, s.db_path, "t" * 40, "cli")   # el cliente ya no ingresa por /auth/login
        r = se.get(s.base + "/", allow_redirects=False, timeout=10)
        assert r.status_code == 302 and r.headers["Location"] == "http://127.0.0.1:9"
    finally:
        s.stop()
        shutil.rmtree(d, ignore_errors=True)
