"""El arnes de pruebas no da por listo un servidor ajeno que se quedo con el puerto elegido.

Reproduce la carrera de los falsos rojos ("no such table: users", 401 en vez de 403): un proceso ajeno escucha en el
puerto que el arnes eligio, /health responde 200 desde ese proceso y el arnes siembra en una base que su servidor
todavia no armo. Con el arnes corregido, `Srv` detecta el segundo oyente y reintenta con otro puerto."""
import shutil
import socket
import sqlite3
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import requests

import test_hallazgos_servidor as _hs
from test_hallazgos_servidor import Srv


class _Ajeno(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"status":"ok","ajeno":true}')

    def log_message(self, *a):
        pass


@pytest.fixture()
def ajeno():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    httpd = HTTPServer(("127.0.0.1", puerto), _Ajeno)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield puerto
    httpd.shutdown()
    httpd.server_close()


def test_srv_no_acepta_un_puerto_ganado_por_otro_servidor(ajeno, monkeypatch):
    puertos = iter([ajeno])
    original = _hs._free_port
    monkeypatch.setattr(_hs, "_free_port", lambda: next(puertos, None) or original())
    tmp = tempfile.mkdtemp(prefix="sv_arr_")
    s = None
    try:
        s = Srv(tmp, ALLOW_NO_AUTH="true")
        assert s.port != ajeno, "el arnes dio por listo el servidor ajeno"
        assert requests.get(f"{s.base}/health", timeout=5).json().get("ajeno") is None
        con = sqlite3.connect(s.db_path)
        try:
            assert con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        finally:
            con.close()
    finally:
        if s:
            s.stop()
        shutil.rmtree(tmp, ignore_errors=True)
