"""
Rutas del marco nuevo: GET / sirve app.html, /index.html sigue siendo la
pagina clasica, y con autenticacion requerida las tres rutas redirigen a login.
Usa bases descartables (nunca la real).
"""
import http.client
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
import requests

SERVER_PY = Path(__file__).resolve().parent.parent / "server.py"


def test_root_serves_shell(live_server):
    r = requests.get(f"{live_server}/", timeout=5)
    assert r.status_code == 200
    assert 'data-sv-app="marco"' in r.text


def test_index_html_still_serves_classic(live_server):
    r = requests.get(f"{live_server}/index.html", timeout=5)
    assert r.status_code == 200
    assert 'class="app-toolbar"' in r.text


def test_shell_has_same_security_headers(live_server):
    root = requests.get(f"{live_server}/", timeout=5)
    classic = requests.get(f"{live_server}/index.html", timeout=5)
    app = requests.get(f"{live_server}/app.html", timeout=5)
    for h in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Cache-Control"):
        assert classic.headers.get(h), f"index.html sin {h}"
        assert root.headers.get(h) == classic.headers.get(h), h
        assert app.headers.get(h) == classic.headers.get(h), h


@pytest.fixture(scope="module")
def auth_server():
    """server.py con autenticacion requerida (AUTH_SECRET_KEY, sin ALLOW_NO_AUTH)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    tmp = tempfile.mkdtemp(prefix="smart_validation_test_auth_")
    env = {
        **os.environ,
        "DATA_DIR": tmp,
        "DB_PATH": os.path.join(tmp, "smart_validation.db"),
        "AUTH_SECRET_KEY": "test-secret-" + "x" * 40,
        "FIRMAS_BASE_URL": "",
        "BRIDGE_API_KEY": "",
        "DATABASE_URL": "",
        "PORT": str(port),
    }
    env.pop("ALLOW_NO_AUTH", None)
    log = open(os.path.join(tmp, "server_test.log"), "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, "-u", str(SERVER_PY), str(port)],
                            cwd=str(SERVER_PY.parent), env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                if requests.get(f"{base}/health", timeout=1).status_code == 200:
                    break
            except requests.RequestException:
                pass
            if proc.poll() is not None:
                raise RuntimeError("server.py con auth no levanto")
            time.sleep(0.3)
        else:
            raise RuntimeError("server.py con auth no respondio /health")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.parametrize("path", ["/", "/app.html", "/index.html"])
def test_shell_requires_auth_when_auth_enabled(auth_server, path):
    r = requests.get(f"{auth_server}{path}", allow_redirects=False, timeout=5)
    assert r.status_code == 302
    assert r.headers["Location"].startswith("/login.html")


def test_double_slash_does_not_bypass_auth_guard(auth_server):
    """GET // da path vacio y _serve_static lo mapea a la app: tambien debe pasar por el guard."""
    host, port = auth_server.replace("http://", "").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=5)
    try:
        conn.putrequest("GET", "//")
        conn.endheaders()
        r = conn.getresponse()
        assert r.status == 302
        assert (r.getheader("Location") or "").startswith("/login.html")
    finally:
        conn.close()
