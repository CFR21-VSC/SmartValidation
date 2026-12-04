"""
Hallazgos del servidor, segunda ronda (revision independiente): matriz de rutas por modo de
autenticacion con servidor real, Host/Origin/CORS del modo sin login, login sin secreto, columna
`code` ausente, relleno en segundo plano y DATA_DIR vacio. Bases descartables; nunca la real.
"""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import ThreadingHTTPServer

import pytest
import requests

from test_hallazgos_servidor import ROOT, SERVER_PY, Srv, _db, _free_port

SECRET = "t" * 40
AUDIT = "u" * 40

MODOS = {
    "a_sin_secreto": {},
    "b_con_secreto": {"AUTH_SECRET_KEY": SECRET},
    "c_produccion": {"AUTH_SECRET_KEY": SECRET, "ENV": "production", "AUDIT_HMAC_KEY": AUDIT},
}


@pytest.fixture(scope="module", params=list(MODOS))
def modo(request):
    d = tempfile.mkdtemp(prefix="smart_validation_test_modos_")
    s = Srv(d, **MODOS[request.param])
    s.modo = request.param
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def _pide(srv, metodo, ruta, **kw):
    kw.setdefault("timeout", 10)
    kw.setdefault("allow_redirects", False)
    return requests.request(metodo, srv.base + ruta, **kw)


def _es_login_o_401_de_sesion(r):
    if r.status_code == 401:
        return True
    return r.status_code in (301, 302, 303, 307) and "login" in r.headers.get("Location", "")


PUBLICAS = [
    ("GET", "/health", {}),
    ("GET", "/login.html", {}),
    ("GET", "/session-ended.html", {}),
    ("GET", "/api/config", {}),
    ("GET", "/favicon.ico", {}),
    ("GET", "/js/logica-modular.js", {}),
    ("GET", "/css/", {}),
    ("GET", "/captura/", {}),
    ("GET", "/sync/session/token-que-no-existe", {}),
    ("POST", "/sync/photo", {"json": {"foto": 1}}),
]


@pytest.mark.parametrize("metodo,ruta,kw", PUBLICAS)
def test_rutas_publicas_siguen_publicas(modo, metodo, ruta, kw):
    r = _pide(modo, metodo, ruta, **kw)
    assert not _es_login_o_401_de_sesion(r), (ruta, r.status_code, r.text[:120])
    assert r.status_code < 500, (ruta, r.status_code)
    if ruta.startswith("/sync/session/"):
        assert r.status_code == 404                     # token invalido, no 401 de sesion
    if ruta == "/sync/photo":
        assert "No autenticado" not in r.text           # su propio error (token), no el de sesion


def test_login_con_credenciales_invalidas(modo):
    r = _pide(modo, "POST", "/auth/login", json={"username": "nadie", "password": "mala-clave-1"})
    if modo.modo == "a_sin_secreto":
        assert r.status_code == 503                     # sin AUTH_SECRET_KEY el login no puede funcionar
        assert "AUTH_SECRET_KEY" in r.text
    else:
        assert r.status_code == 401
        assert "Credenciales incorrectas" in r.text     # no el de "No autenticado"


def test_bridge_con_api_key_invalida_da_su_propio_error(modo):
    r = _pide(modo, "POST", "/api/bridge/projects/p1/documents/URS/validate-and-push",
              headers={"X-Bridge-Key": "clave-falsa"}, json={})
    assert r.status_code in (401, 403)
    assert "No autorizado" in r.text and "No autenticado" not in r.text


@pytest.mark.parametrize("ruta", ["/", "/app.html", "/index.html", "/api/projects", "/auth/session", "/admin/users"])
def test_rutas_protegidas_siguen_protegidas(modo, ruta):
    r = _pide(modo, "GET", ruta)
    assert _es_login_o_401_de_sesion(r), (ruta, r.status_code, r.text[:120])


def test_post_y_put_sin_cookie_siguen_protegidos(modo):
    assert _pide(modo, "PUT", "/api/projects/x1/documents/URS", json={"a": 1}).status_code == 401
    assert _pide(modo, "POST", "/api/projects/x1/snapshot", json={"snapshot": {"a": 1}}).status_code == 401
    assert _pide(modo, "DELETE", "/api/projects/x1").status_code == 401


# ───────── Produccion: corte de arranque ─────────

def _arranca_y_espera(env_extra):
    d = tempfile.mkdtemp(prefix="smart_validation_test_prod_")
    env = {**os.environ, "DATA_DIR": d, "DB_PATH": os.path.join(d, "smart_validation.db"), "DATABASE_URL": "",
           "FIRMAS_BASE_URL": "", "BRIDGE_API_KEY": "", "PORT": str(_free_port())}
    for k in ("AUTH_SECRET_KEY", "ALLOW_NO_AUTH", "ALLOW_NO_AUTH_LAN", "ENV", "AUDIT_HMAC_KEY"):
        env.pop(k, None)
    env.update(env_extra)
    try:
        p = subprocess.run([sys.executable, "-u", str(SERVER_PY), env["PORT"]], cwd=str(ROOT), env=env,
                           capture_output=True, text=True, timeout=25)
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired as e:
        return None, (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_produccion_sin_secreto_no_arranca():
    rc, out = _arranca_y_espera({"ENV": "production", "ALLOW_NO_AUTH": "true", "ALLOW_NO_AUTH_LAN": "true"})
    assert rc == 1 and "AUTH_SECRET_KEY" in out


def test_produccion_sin_clave_de_auditoria_no_arranca():
    rc, out = _arranca_y_espera({"ENV": "production", "AUTH_SECRET_KEY": SECRET})
    assert rc == 1 and "AUDIT_HMAC_KEY" in out


# ───────── Sin login local: Host, Origin y CORS contra un servidor real ─────────

@pytest.fixture(scope="module")
def local_srv():
    d = tempfile.mkdtemp(prefix="smart_validation_test_local_")
    s = Srv(d, ALLOW_NO_AUTH="true")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def lan_srv():
    d = tempfile.mkdtemp(prefix="smart_validation_test_lan_")
    s = Srv(d, ALLOW_NO_AUTH="true", ALLOW_NO_AUTH_LAN="true")
    yield s
    s.stop()
    shutil.rmtree(d, ignore_errors=True)


def test_local_con_host_y_origin_locales_entra(local_srv):
    s = local_srv
    assert _pide(s, "GET", "/api/projects").status_code == 200
    h = {"Host": f"localhost:{s.port}", "Origin": f"http://localhost:{s.port}"}
    assert _pide(s, "GET", "/api/projects", headers=h).status_code == 200


def test_local_con_host_ajeno_no_entra_dns_rebinding(local_srv):
    r = _pide(local_srv, "GET", "/api/projects", headers={"Host": "evil.example"})
    assert r.status_code == 401
    r = _pide(local_srv, "GET", "/api/projects", headers={"Host": f"evil.example:{local_srv.port}"})
    assert r.status_code == 401


@pytest.mark.parametrize("origin", ["http://evil.example", "null", "http://localhost:1", "https://127.0.0.1"])
def test_local_con_origin_ajeno_no_entra(local_srv, origin):
    r = _pide(local_srv, "GET", "/api/projects", headers={"Origin": origin})
    assert r.status_code == 401
    r = _pide(local_srv, "PUT", "/api/projects/x1/documents/URS", headers={"Origin": origin}, json={"a": 1})
    assert r.status_code in (401, 403)      # 403: ahora lo corta antes la verificacion de Origin (CSRF); 401: sin identidad


def test_local_nunca_emite_cors_comodin(local_srv):
    s = local_srv
    r = _pide(s, "GET", "/api/projects")
    assert r.headers.get("Access-Control-Allow-Origin") != "*"
    r = _pide(s, "OPTIONS", "/api/projects", headers={"Origin": "http://evil.example",
                                                      "Access-Control-Request-Method": "GET"})
    assert "Access-Control-Allow-Origin" not in r.headers
    r = _pide(s, "GET", "/api/projects", headers={"Origin": "http://evil.example"})
    assert "Access-Control-Allow-Origin" not in r.headers
    mio = f"http://localhost:{s.port}"
    r = _pide(s, "OPTIONS", "/api/projects", headers={"Origin": mio, "Access-Control-Request-Method": "GET"})
    assert r.headers.get("Access-Control-Allow-Origin") == mio
    r = _pide(s, "GET", "/health", headers={"Origin": "null"})
    assert "Access-Control-Allow-Origin" not in r.headers


def test_lan_no_emite_cors_y_la_captura_sigue_andando(lan_srv):
    s = lan_srv
    r = _pide(s, "GET", "/api/projects", headers={"Host": "192.168.1.9:11294", "Origin": "http://evil.example"})
    assert r.status_code == 200                                   # opt-in explicito: sin restricciones de Host/Origin
    assert "Access-Control-Allow-Origin" not in r.headers          # pero nunca "*"
    assert _pide(s, "OPTIONS", "/api/projects", headers={"Origin": "http://x.example"}).headers.get(
        "Access-Control-Allow-Origin") is None
    # captura por QR: mismo origen (pagina + /sync/*), sin CORS
    r = _pide(s, "POST", "/sync/session", json={"session_data": {"k": 1}, "project_id": ""})
    tok = (r.json() or {}).get("token") if r.headers.get("Content-Type", "").startswith("application/json") else None
    assert r.status_code == 200 and tok
    assert _pide(s, "GET", f"/sync/session/{tok}").status_code == 200
    assert _pide(s, "GET", "/captura/").status_code == 200


def test_produccion_conserva_su_cors(modo):
    if modo.modo != "c_produccion":
        pytest.skip("solo produccion")
    r = _pide(modo, "GET", "/health", headers={"Origin": "http://evil.example"})
    assert r.headers.get("Access-Control-Allow-Origin") == "null"


# ───────── Columna `code` ausente: el servidor degrada sin 500 ─────────

class _Fake:
    def __init__(self, msg):
        self.msg = msg

    def execute(self, sql, *a):
        if sql.startswith("ALTER"):
            raise RuntimeError(self.msg)
        raise RuntimeError("no such column: code")


def test_migracion_code_solo_tolera_columna_existente(capfd):
    import server
    assert server._ensure_project_code_column(_Fake("duplicate column name: code")) is False   # verifica y no existe
    out = capfd.readouterr().out
    assert "code" in out                                                                            # la ausencia se loguea
    assert server._ensure_project_code_column(_Fake("disk I/O error")) is False
    assert "disk I/O error" in capfd.readouterr().out                                                # error distinto: se loguea


@pytest.fixture()
def srv_sin_code(monkeypatch):
    """Servidor en el mismo proceso, base descartable donde `projects` NO tiene la columna code."""
    import db_adapter
    import server
    d = tempfile.mkdtemp(prefix="smart_validation_test_nocode_")
    monkeypatch.setattr(db_adapter, "SQLITE_PATH", os.path.join(d, "smart_validation.db"))
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    monkeypatch.delenv("ALLOW_NO_AUTH_LAN", raising=False)
    from sv import config   # los indicadores viven en sv.config: se parchean ahi
    monkeypatch.setattr(config, "_IS_PROD", False)
    monkeypatch.setattr(config, "_AUTH_SECRET", "")
    monkeypatch.setattr(config, "_BRIDGE_API_KEY", "", raising=False)
    err = []

    def preparar():
        try:
            server._db_init()
            server._get_db().execute("ALTER TABLE projects DROP COLUMN code")
            monkeypatch.setattr(server, "_HAS_PROJECT_CODE", False)
        except Exception as e:     # pragma: no cover
            err.append(e)
        finally:
            server._release_db()

    t = threading.Thread(target=preparar)
    t.start()
    t.join(30)
    assert not err, err
    httpd = server._BoundedServer(("127.0.0.1", 0), server.SyncHandler)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{httpd.server_port}", httpd
    httpd.shutdown()
    httpd.server_close()
    shutil.rmtree(d, ignore_errors=True)


def test_sin_columna_code_lista_y_guardado_siguen_andando(srv_sin_code):
    base, _ = srv_sin_code
    pid = str(uuid.uuid4())
    snap = {"snapshot": {"systemInfo": {"codigoSistema": "X-1"}, "tests": [], "groups": [], "protocols": []},
            "projectName": "P"}
    r = requests.post(f"{base}/api/projects/{pid}/snapshot", json=snap, timeout=15)
    assert r.status_code == 200, r.text
    rev = r.json()["rev"]
    r = requests.get(f"{base}/api/projects", timeout=10)
    assert r.status_code == 200, r.text
    p = [x for x in r.json()["projects"] if x["id"] == pid][0]
    assert "code" not in p
    r = requests.get(f"{base}/api/projects/{pid}", timeout=10)
    assert r.status_code == 200 and "code" not in r.json()["project"]
    r = requests.post(f"{base}/api/projects/{pid}/snapshot/delta", timeout=15, json={
        "baseRev": rev, "changes": {"meta": {"systemInfo": {"codigoSistema": "X-2"}}}})
    assert r.status_code == 200, r.text


# ───────── Relleno en segundo plano ─────────

def test_relleno_no_bloquea_el_arranque_y_termina_solo():
    d = tempfile.mkdtemp(prefix="smart_validation_test_bf_")
    try:
        s = Srv(d, ALLOW_NO_AUTH="true")
        s.stop()
        time.sleep(1.0)
        con = _db(s.db_path)
        now = time.time()
        for i in range(50):
            con.execute("INSERT INTO projects (id, name, status, snapshot_json, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (f"bf-{i}", f"bf-{i}", "in_progress",
                         '{"systemInfo": {"codigoSistema": "BF-%d"}}' % i, now, now))
        con.execute("UPDATE projects SET code=NULL")
        con.commit()
        con.close()
        t0 = time.time()
        s2 = Srv(d, ALLOW_NO_AUTH="true")          # el constructor espera /health
        try:
            assert requests.get(f"{s2.base}/health", timeout=5).status_code == 200
            deadline = time.time() + 30
            while time.time() < deadline:
                con = _db(s2.db_path)
                n = con.execute("SELECT COUNT(*) AS n FROM projects WHERE code IS NULL").fetchone()["n"]
                con.close()
                if n == 0:
                    break
                time.sleep(0.2)
            assert n == 0
            con = _db(s2.db_path)
            assert con.execute("SELECT code FROM projects WHERE id='bf-7'").fetchone()["code"] == "BF-7"
            con.close()
        finally:
            s2.stop()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_relleno_por_lotes_tolera_filas_malas():
    import server
    filas = {"a": '{"systemInfo": {"codigoSistema": "A"}}', "b": "{roto", "c": '{"systemInfo": {"codigoSistema": "C"}}'}
    estado = {k: None for k in filas}

    class DB:
        def execute(self, sql, params=()):
            s = sql.strip().upper()
            outer = self

            class R:
                def __init__(self, rows):
                    self.rows = rows

                def fetchall(self):
                    return self.rows

                def fetchone(self):
                    return self.rows[0] if self.rows else None
            if s.startswith("SELECT ID"):
                return R([{"id": k} for k, v in estado.items() if v is None])
            if s.startswith("SELECT SNAPSHOT_JSON"):
                if params[0] == "a":
                    raise RuntimeError("fila con error de lectura")
                return R([{"snapshot_json": filas[params[0]]}])
            if s.startswith("UPDATE"):
                estado[params[1]] = params[0]
                return R([])
            return R([])

        def commit(self):
            pass

    n = server._backfill_project_codes(DB(), batch=2, pause=0)
    assert estado["c"] == "C" and estado["b"] == ""
    assert estado["a"] is None            # una fila con error no frena a las demas


# ───────── DATA_DIR vacio: misma regla que db_adapter ─────────

def test_data_dir_vacio_o_con_espacios_no_diverge_de_la_base():
    prog = ("import server, db_adapter, os;"
            "print(os.path.normpath(server.DATA_DIR));print(os.path.normpath(os.path.dirname(db_adapter.SQLITE_PATH)))")
    for valor in ("", "   "):
        env = {**os.environ, "DATA_DIR": valor, "DATABASE_URL": ""}
        env.pop("DB_PATH", None)
        out = subprocess.run([sys.executable, "-c", prog], cwd=str(ROOT), env=env, capture_output=True,
                             text=True, timeout=60).stdout.strip().splitlines()[-2:]
        assert out[0] and out[0] == out[1], (valor, out)
    d = tempfile.mkdtemp(prefix="smart_validation_test_dd_")
    try:
        env = {**os.environ, "DATA_DIR": f"  {d}  ", "DATABASE_URL": ""}
        env.pop("DB_PATH", None)
        out = subprocess.run([sys.executable, "-c", prog], cwd=str(ROOT), env=env, capture_output=True,
                             text=True, timeout=60).stdout.strip().splitlines()[-2:]
        assert out[0] == os.path.normpath(d) == out[1]
    finally:
        shutil.rmtree(d, ignore_errors=True)
