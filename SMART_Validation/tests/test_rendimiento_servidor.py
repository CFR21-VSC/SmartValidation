"""Optimizaciones del servidor medidas por conteo: consultas por pedido (batch y subida masiva de evidencias),
304 de imagen sin leer el almacenamiento, gzip que no se gasta en base64 de imagenes.
server.py real con R2 falso que ademas anota cada sentencia SQL (CONTAR_SQL=1). Base y carpeta descartables."""
import base64
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest
import requests

import evidence_store as es
from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_limpieza_servidor import _Srv2

SECRET = "t" * 40
P = "proj_1900000701_aaaaaa"
SHA = "b" * 64
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"contenido-ficticio-de-prueba" * 40


def cid(n):
    return f"{P}_PLA-001_evidence_{n}"


def uri(n):
    return "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n-fake-" + str(n).encode()).decode()


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_rend_")
        self.clave_r2 = es.clave_objeto(P, cid("enr2"), SHA)
        self.s = _Srv2(self.tmp, extra_env={"CONTAR_SQL": "1",
                                            "FAKE_R2_BYTES": f"{self.clave_r2}:{PNG_BYTES.hex()}:image/png"})
        self.db = self.s.db
        sembrar_usuario(self.db, "ana", "analyst")
        sembrar_usuario(self.db, "ajena", "analyst")      # sin acceso a P
        sembrar_proyecto(self.db, P, "Proyecto P")
        dar_acceso(self.db, "ana", P)
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, "
                  "storage, object_key, mime) VALUES (?,?,?,?,?,?,?,?,?)",
                  (cid("enr2"), P, "", 10, 1.0, SHA, "r2", self.clave_r2, "image/png"))
        for n in range(30):
            c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
                      "VALUES (?,?,?,?,?,?)", (cid(f"pre{n}"), P, uri(n), 10, 1.0, "c%063d" % n))
        c.commit()
        c.close()

    def llamar(self, usuario, metodo, ruta, **kw):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"], **kw.pop("headers", {})}
        return requests.request(metodo, self.s.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def lineas(self):
        return self.s.llamadas()

    def medir(self, f):
        """(respuesta, lineas nuevas del registro) de ejecutar f()."""
        antes = len(self.lineas())
        r = f()
        return r, self.lineas()[antes:]

    def cerrar(self):
        self.s.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.cerrar()


def _selects_evidencia(lineas):
    return [l for l in lineas if l.startswith("sql SELECT") and "FROM evidence_images" in l]


def test_304_de_imagen_no_lee_el_almacenamiento(ent):
    ruta = f"/api/projects/{P}/evidence/{cid('enr2')}"
    r, lin = ent.medir(lambda: ent.llamar("ana", "GET", ruta, headers={"If-None-Match": f'"{SHA}"'}))
    assert r.status_code == 304 and r.content == b""
    assert r.headers["ETag"] == f'"{SHA}"' and r.headers.get("X-Content-Type-Options") == "nosniff"
    assert not [l for l in lin if l.startswith(("get_bytes", "get ", "head"))], lin
    # sin If-None-Match (o con otro) sigue entregando la imagen, leyendola
    r, lin = ent.medir(lambda: ent.llamar("ana", "GET", ruta, headers={"If-None-Match": '"otro"'}))
    assert r.status_code == 200 and r.json()["data"].startswith("data:image/png")
    assert any(l.startswith("get_bytes") for l in lin)


def test_304_no_revela_existencia_a_quien_no_tiene_acceso(ent):
    h = {"If-None-Match": f'"{SHA}"'}
    for c in (cid("enr2"), cid("noexiste")):
        r = ent.llamar("ajena", "GET", f"/api/projects/{P}/evidence/{c}", headers=h)
        assert r.status_code in (403, 404) and r.status_code != 304, (c, r.status_code)
    # con acceso: id que no existe da 404 aunque mande If-None-Match
    assert ent.llamar("ana", "GET", f"/api/projects/{P}/evidence/{cid('noexiste')}", headers=h).status_code == 404
    # y el mismo 403/404 de siempre sin cabecera
    assert (ent.llamar("ajena", "GET", f"/api/projects/{P}/evidence/{cid('enr2')}").status_code
            == ent.llamar("ajena", "GET", f"/api/projects/{P}/evidence/{cid('enr2')}", headers=h).status_code)


def test_imagenes_en_base64_no_se_comprimen_con_gzip(ent):
    # el listado JSON (stats) sigue comprimiendo; el cuerpo de una imagen no
    r = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence/{cid('enr2')}", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and "gzip" not in r.raw.headers.get("Content-Encoding", "")
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/batch", headers={"Accept-Encoding": "gzip"},
                   json={"ids": [cid("enr2")] * 1 + [cid(f"pre{i}") for i in range(20)]})
    assert r.status_code == 200 and "gzip" not in r.raw.headers.get("Content-Encoding", "")
    r = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and "gzip" not in r.raw.headers.get("Content-Encoding", "")
    assert len(r.json()["images"]) >= 30


def test_guardado_completo_parsea_el_snapshot_guardado_una_sola_vez(ent):
    q = "proj_1900000703_cccccc"
    sembrar_proyecto(ent.db, q, "Proyecto Q")
    dar_acceso(ent.db, "ana", q)
    import json as _j
    snap = {"systemInfo": {}, "tests": [{"id": f"t{i}", "name": "prueba numero %d" % i, "x": "y" * 40} for i in range(120)],
            "groups": [], "protocols": []}
    c = sqlite3.connect(ent.db)
    c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (_j.dumps(snap), q))
    c.commit()
    largo = len(c.execute("SELECT snapshot_json FROM projects WHERE id=?", (q,)).fetchone()[0])
    c.close()
    rev = ent.llamar("ana", "GET", f"/api/projects/{q}/snapshot").json()["rev"]
    snap["tests"][0]["name"] = "cambiada"
    r, lin = ent.medir(lambda: ent.llamar("ana", "POST", f"/api/projects/{q}/snapshot",
                                          json={"snapshot": snap, "baseRev": rev}))
    assert r.status_code == 200 and r.json()["ok"], r.text
    assert lin.count(f"loads {largo}") == 1, [l for l in lin if l.startswith("loads")]
    # y lo guardado sigue sellado por elemento: el cambiado lleva sello nuevo, el resto conserva el suyo
    got = ent.llamar("ana", "GET", f"/api/projects/{q}/snapshot").json()["snapshot"]
    assert got["tests"][0]["name"] == "cambiada" and got["tests"][0]["_srev"] >= rev
