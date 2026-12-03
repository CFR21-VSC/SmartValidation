"""Una excepcion no prevista en un do_* responde 500 con JSON generico, deja la traza en stderr sin datos
sensibles y no deja la conexion colgada."""
import http.client
import threading
from http.server import ThreadingHTTPServer

import pytest

import server

SECRETO = "dato-secreto-del-cuerpo-123"


@pytest.fixture
def servidor(monkeypatch):
    def _falla(self):
        raise RuntimeError(SECRETO)
    monkeypatch.setattr(server.SyncHandler, "_anti_scanner", _falla)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.SyncHandler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("metodo", ["GET", "POST", "PUT", "PATCH", "DELETE"])
def test_excepcion_no_prevista_responde_500_json(servidor, metodo, capfd):
    con = http.client.HTTPConnection("127.0.0.1", servidor, timeout=5)
    con.request(metodo, "/api/projects/PLA-001/rev?token=abc", body=b'{"clave":"' + SECRETO.encode() + b'"}',
                headers={"Content-Type": "application/json"})
    r = con.getresponse()
    cuerpo = r.read()
    assert r.status == 500
    assert r.getheader("Content-Type", "").startswith("application/json")
    assert cuerpo == b'{"ok": false, "error": "Error interno"}'
    salida = "\n".join(l for l in capfd.readouterr().err.splitlines() if l.startswith("[ERROR]"))
    assert "RuntimeError" in salida and "/api/projects/PLA-001/rev" in salida
    assert SECRETO not in salida and "token=abc" not in salida
    # la conexion sigue usable o se cierra limpia: nunca queda colgada
    con.close()
