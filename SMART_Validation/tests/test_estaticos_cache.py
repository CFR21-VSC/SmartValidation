"""Estaticos: ETag + 304, gzip en memoria, .html nunca inmutable."""
import gzip
import http.client

import pytest


def _get(base, path, headers=None):
    host, port = base.replace("http://", "").split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=10)
    try:
        c.request("GET", path, headers=headers or {})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        c.close()


def test_etag_y_304(live_server):
    st, h, body = _get(live_server, "/css/estilos.css", {"Accept-Encoding": "identity"})
    assert st == 200 and h.get("etag")
    assert "no-cache" in h["cache-control"]
    st2, h2, body2 = _get(live_server, "/css/estilos.css",
                          {"Accept-Encoding": "identity", "If-None-Match": h["etag"]})
    assert st2 == 304 and body2 == b""
    assert h2.get("x-content-type-options") == "nosniff"
    assert "no-cache" in h2["cache-control"]
    st3, _, _ = _get(live_server, "/css/estilos.css",
                     {"Accept-Encoding": "identity", "If-None-Match": '"otro"'})
    assert st3 == 200


def test_gzip_cuerpo_identico(live_server):
    _, _, plano = _get(live_server, "/css/estilos.css", {"Accept-Encoding": "identity"})
    st, h, comp = _get(live_server, "/css/estilos.css", {"Accept-Encoding": "gzip"})
    assert st == 200 and h.get("content-encoding") == "gzip"
    assert "accept-encoding" in h.get("vary", "").lower()
    assert int(h["content-length"]) == len(comp) < len(plano)
    assert gzip.decompress(comp) == plano
    # el ETag de la variante comprimida difiere de la plana
    _, hp, _ = _get(live_server, "/css/estilos.css", {"Accept-Encoding": "identity"})
    assert hp["etag"] != h["etag"]
    assert "content-encoding" not in hp


@pytest.mark.parametrize("ruta", ["/", "/index.html", "/app.html", "/index.html?v=123"])
def test_html_nunca_inmutable(live_server, ruta):
    st, h, _ = _get(live_server, ruta, {"Accept-Encoding": "gzip"})
    assert st == 200
    cc = h["cache-control"]
    assert "immutable" not in cc and "max-age" not in cc and "no-cache" in cc
    assert h.get("content-security-policy")


def test_js_con_v_revalida(live_server):
    st, h, _ = _get(live_server, "/js/logica-modular.js?v=1")
    assert st == 200 and "immutable" not in h["cache-control"]


def test_binario_sin_gzip(live_server):
    st, h, _ = _get(live_server, "/favicon.ico", {"Accept-Encoding": "gzip"})
    assert "content-encoding" not in h
