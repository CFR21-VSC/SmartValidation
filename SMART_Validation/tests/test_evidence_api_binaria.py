"""
Paso 1.3: subida binaria confirmada con huella (PUT .../evidence/{cid}/file con X-Content-SHA256 obligatorio) y lectura
binaria con cache inmutable (GET .../file[?v=sha]). Aditivo: las rutas JSON y el indice ?index=1 siguen igual.
server.py real en un proceso aparte, base descartable.
"""
import hashlib
import json
import shutil
import tempfile

import pytest
import requests

from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_evidence_bytes import SECRET, jpeg, png, uri, webp_vp8x
from test_hallazgos_servidor import Srv, srvmod  # noqa: F401  (srvmod es fixture)

P = "proj_1900000701_aaaaaa"
PF = "proj_1900000702_bbbbbb"        # PLA-001 abierta, PLA-002 finalizada
OTRO = "proj_1900000703_cccccc"
SNAP = {"systemInfo": {}, "groups": [], "protocols": [], "projectData": {},
        "tests": [{"id": "PLA-001", "finalized": False}, {"id": "PLA-002", "finalized": True, "evidences": [{"uid": "f1"}]}]}
MB = 1024 * 1024


def sha(b):
    return hashlib.sha256(b).hexdigest()


def cid(n, p=P, t="PLA-001"):
    return f"{p}_{t}_evidence_{n}"


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_evbin_")
        self.srv = Srv(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        for u, rol in (("ana", "analyst"), ("adm", "admin"), ("aud", "auditor"), ("cli", "client"), ("ajeno", "analyst")):
            sembrar_usuario(self.db, u, rol)
        for p in (P, PF, OTRO):
            sembrar_proyecto(self.db, p, "Proyecto " + p[-6:])
        for u in ("ana", "adm", "aud", "cli"):
            dar_acceso(self.db, u, P)
            dar_acceso(self.db, u, PF)
        dar_acceso(self.db, "ajeno", OTRO)
        import sqlite3
        c = sqlite3.connect(self.db)
        for p in (P, PF):
            c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(SNAP), p))
        c.commit()
        c.close()

    def fila(self, sql, args=()):
        import sqlite3
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            return c.execute(sql, args).fetchone()
        finally:
            c.close()

    def eventos(self, accion, p=P):
        import sqlite3
        c = sqlite3.connect(self.db, timeout=10)
        try:
            return c.execute("SELECT detail FROM audit_events WHERE action=? AND project_id=?", (accion, p)).fetchall()
        finally:
            c.close()

    def llamar(self, usuario, metodo, ruta, **kw):
        h = {}
        if usuario:
            h["Cookie"] = "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]
        h.update(kw.pop("headers", {}))
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def put(self, usuario, c, cuerpo, huella="auto", p=P, **cab):
        h = dict(cab)
        if huella == "auto":
            huella = sha(cuerpo)
        if huella is not None:
            h["X-Content-SHA256"] = huella
        return self.llamar(usuario, "PUT", f"/api/projects/{p}/evidence/{c}/file", data=cuerpo, headers=h)

    def get(self, usuario, c, query="", p=P, **kw):
        return self.llamar(usuario, "GET", f"/api/projects/{p}/evidence/{c}/file{query}", **kw)


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.srv.stop()
    shutil.rmtree(e.tmp, ignore_errors=True)


def test_put_con_huella_correcta_guarda_y_get_devuelve_los_mismos_bytes(ent):
    b, c = png(120, 80), cid("ok")
    r = ent.put("ana", c, b)
    j = r.json()
    assert r.status_code == 201 and j["ok"] and j["sha256"] == sha(b) and j["size"] == len(b) and j["created_at"], r.text
    g = ent.get("ana", c)
    assert g.status_code == 200 and g.content == b
    assert g.headers["Content-Type"] == "image/png" and g.headers["X-Content-SHA256"] == sha(b)
    assert g.headers["ETag"] == f'"{sha(b)}"' and int(g.headers["Content-Length"]) == len(b)
    f = ent.fila("SELECT sha256, orig_sha256, mime, width, height, created_by, size_bytes FROM evidence_images "
                 "WHERE compound_id=?", (c,))
    assert (f["sha256"], f["orig_sha256"], f["mime"], f["width"], f["height"], f["created_by"], f["size_bytes"]) == \
        (sha(b), sha(b), "image/png", 120, 80, "ana", len(b))
    # el indice y la ruta JSON de siempre ven lo mismo
    ind = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence?index=1").json()["index"][c]
    assert ind["sha256"] == sha(b) and ind["size"] == len(b)
    assert ent.llamar("ana", "GET", f"/api/projects/{P}/evidence/{c}").json()["data"] == uri(b)


def test_put_con_huella_equivocada_da_422_y_no_cambia_la_tabla(ent):
    b, c = png(30, 30, azar=1), cid("mala")
    r = ent.put("ana", c, b, huella=sha(b + b"x"))
    assert r.status_code == 422 and r.json()["reason"] == "huella_no_coincide"
    assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id=?", (c,)) is None
    # y sobre una existente tampoco la toca
    b1 = png(30, 30, azar=2)
    assert ent.put("ana", c, b1).status_code == 201
    assert ent.put("ana", c, png(30, 30, azar=3), huella=sha(b1)).status_code == 422
    assert ent.fila("SELECT sha256 FROM evidence_images WHERE compound_id=?", (c,))["sha256"] == sha(b1)


@pytest.mark.parametrize("huella", [None, "", "zz" * 32, "A" * 10, "a" * 63])
def test_put_sin_huella_o_malformada_se_rechaza(ent, huella):
    b, c = png(10, 10), cid("sinhuella")
    r = ent.put("ana", c, b, huella=huella)
    assert r.status_code == 400 and r.json()["reason"] == "huella_requerida", r.text
    assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id=?", (c,)) is None


def test_put_repetido_es_idempotente_sin_eventos_duplicados(ent):
    b, c = png(15, 15, azar=9), cid("idem")
    assert ent.put("ana", c, b).status_code == 201
    altas, reemp = len(ent.eventos("evidence_upload")), len(ent.eventos("evidence_replace"))
    r = ent.put("ana", c, b)
    assert r.status_code == 200 and r.json()["sha256"] == sha(b)
    assert (len(ent.eventos("evidence_upload")), len(ent.eventos("evidence_replace"))) == (altas, reemp)


def test_put_que_reemplaza_deja_el_evento_con_las_dos_huellas(ent):
    c, b1, b2 = cid("rep"), png(18, 18, azar=4), png(18, 18, azar=5)
    assert ent.put("ana", c, b1).status_code == 201
    r = ent.put("adm", c, b2)
    assert r.status_code == 200 and r.json()["sha256"] == sha(b2)
    f = ent.fila("SELECT sha256, created_by, updated_by FROM evidence_images WHERE compound_id=?", (c,))
    assert (f["sha256"], f["created_by"], f["updated_by"]) == (sha(b2), "ana", "adm")
    detalle = ent.eventos("evidence_replace")[-1][0]
    assert sha(b1)[:12] in detalle and sha(b2)[:12] in detalle and sha(b2) not in detalle


def test_put_en_prueba_finalizada_da_409(ent):
    import sqlite3
    c = cid("f1", PF, "PLA-002")
    con = sqlite3.connect(ent.db)
    con.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
                "VALUES (?,?,?,?,?,?)", (c, PF, uri(png(5, 5)), 10, 1.0, "h"))
    con.commit()
    con.close()
    r = ent.put("ana", c, png(6, 6), p=PF)
    assert r.status_code == 409 and r.json()["reason"] == "finalizado"
    assert ent.fila("SELECT sha256 FROM evidence_images WHERE compound_id=?", (c,))["sha256"] == "h"
    # una nueva no referenciada en esa prueba finalizada tambien se rechaza
    assert ent.put("ana", cid("nueva", PF, "PLA-002"), png(6, 6), p=PF).status_code == 409


def test_put_de_id_ajeno_o_sin_prefijo_da_403(ent):
    assert ent.put("ana", "sin_prefijo_evidence_1", png(6, 6)).status_code == 403
    assert ent.put("ana", cid("x", OTRO), png(6, 6)).status_code == 403       # prefijo de otro proyecto
    import sqlite3
    c = cid("deotro")
    con = sqlite3.connect(ent.db)
    con.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
                "VALUES (?,?,?,?,?,?)", (c, OTRO, uri(png(5, 5)), 10, 1.0, "h"))
    con.commit()
    con.close()
    assert ent.put("ana", c, png(6, 6)).status_code == 403                    # fila de otro proyecto con ese id
    assert ent.fila("SELECT project_id, sha256 FROM evidence_images WHERE compound_id=?", (c,))["project_id"] == OTRO


def test_put_que_supera_el_tope_da_413(ent):
    import sqlite3
    b = png(40, 40, azar=6)
    con = sqlite3.connect(ent.db)
    uso = con.execute("SELECT COALESCE(SUM(COALESCE(NULLIF(size_bytes, 0), LENGTH(data), 0)), 0) FROM evidence_images "
                      "WHERE project_id=?", (P,)).fetchone()[0]
    con.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
                "VALUES (?,?,?,?,?,?)", (cid("lleno"), P, "data:image/png;base64,AAAA", 500 * MB - uso - 10, 1.0, "h"))
    con.commit()
    con.close()
    try:
        r = ent.put("ana", cid("tope"), b)
        assert r.status_code == 413 and r.json()["reason"] == "tope_proyecto"
        assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id=?", (cid("tope"),)) is None
    finally:
        con = sqlite3.connect(ent.db)
        con.execute("DELETE FROM evidence_images WHERE compound_id=?", (cid("lleno"),))
        con.commit()
        con.close()


def test_put_de_cuerpo_que_no_es_imagen_da_415_y_de_mas_de_8_mib_da_413(ent):
    c = cid("noimg")
    for malo in (b"<html>hola</html>", b"PK\x03\x04" + b"\0" * 50, b"GIF89a" + b"\0" * 50):
        r = ent.put("ana", c, malo)
        assert r.status_code == 415 and r.json()["reason"] == "tipo_no_admitido", r.text
    grande = b"\x89PNG\r\n\x1a\n" + b"\0" * (8 * MB)
    r = ent.put("ana", c, grande)
    assert r.status_code == 413
    assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id=?", (c,)) is None


def test_put_sin_cuerpo_o_con_gzip_se_rechaza(ent):
    c = cid("vacio")
    assert ent.put("ana", c, b"", huella=sha(b"")).status_code == 400
    h = {"X-Content-SHA256": sha(png(8, 8)), "Content-Encoding": "gzip"}
    r = ent.llamar("ana", "PUT", f"/api/projects/{P}/evidence/{c}/file", data=png(8, 8), headers=h)
    assert r.status_code == 415


def test_get_con_version_devuelve_cache_inmutable_y_304(ent):
    b, c = png(22, 22, azar=11), cid("cache")
    ent.put("ana", c, b)
    g = ent.get("ana", c, f"?v={sha(b)}")
    assert g.status_code == 200 and g.content == b
    assert g.headers["Cache-Control"] == "private, max-age=31536000, immutable"
    assert "Content-Encoding" not in g.headers                              # binario: nunca gzip
    g2 = ent.get("ana", c, f"?v={sha(b)}", headers={"If-None-Match": f'"{sha(b)}"', "Accept-Encoding": "gzip"})
    assert g2.status_code == 304 and not g2.content and "immutable" in g2.headers["Cache-Control"]
    g3 = ent.get("ana", c, "", headers={"Accept-Encoding": "gzip"})        # sin ?v: revalidar siempre
    assert g3.status_code == 200 and g3.headers["Cache-Control"] == "private, no-cache" and "Content-Encoding" not in g3.headers
    assert ent.get("ana", c, "", headers={"If-None-Match": f'"{sha(b)}"'}).status_code == 304


def test_get_con_version_vieja_tras_reemplazar_da_404_version_cambio(ent):
    c, b1, b2 = cid("vieja"), png(25, 25, azar=12), png(25, 25, azar=13)
    ent.put("ana", c, b1)
    ent.put("ana", c, b2)
    r = ent.get("ana", c, f"?v={sha(b1)}")
    assert r.status_code == 404 and r.json()["reason"] == "version_cambio"
    assert ent.get("ana", c, f"?v={sha(b2)}").content == b2


def test_get_de_lo_inexistente_da_404_y_el_tipo_sale_de_la_firma(ent):
    assert ent.get("ana", cid("noexiste")).status_code == 404
    j, c = jpeg(40, 30), cid("jpg")
    assert ent.put("ana", c, j).status_code == 201
    assert ent.get("ana", c).headers["Content-Type"] == "image/jpeg"
    w, cw = webp_vp8x(), cid("webp")
    assert ent.put("ana", cw, w).status_code == 201
    assert ent.get("ana", cw).headers["Content-Type"] == "image/webp"


def test_filas_viejas_se_sirven_con_nosniff_y_solo_como_imagen_si_la_firma_lo_dice(ent):
    """Una fila heredada con contenido que no es imagen (data URI de otro tipo) no se sirve como pagina."""
    import sqlite3
    c = cid("heredada")
    html = "data:text/html;base64,PGh0bWw+PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0PjwvaHRtbD4="
    con = sqlite3.connect(ent.db)
    con.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at) VALUES (?,?,?,?,?)",
                (c, P, html, 0, 1.0))
    con.commit()
    con.close()
    g = ent.get("ana", c)
    assert g.status_code == 200 and g.headers["Content-Type"] == "application/octet-stream"
    assert g.headers["Content-Disposition"] == "attachment" and g.headers["X-Content-Type-Options"].lower() == "nosniff"
    # la huella que no tenia se calculo y se guardo una vez
    h = ent.fila("SELECT sha256 FROM evidence_images WHERE compound_id=?", (c,))["sha256"]
    assert h == g.headers["X-Content-SHA256"] and len(h) == 64


# ---------- permisos ----------

def test_permisos_de_las_rutas_binarias(ent):
    b, c = png(14, 14, azar=21), cid("perm")
    assert ent.put("ana", c, b).status_code == 201
    # sin sesion
    assert ent.put(None, c, b).status_code == 401
    assert ent.get(None, c).status_code == 401
    # auditor: lee (leer_reporte_ejecuciones) pero no escribe; el rol client no entra a evidencias (404 sin_acceso)
    r = ent.put("aud", cid("xaud"), b)
    assert r.status_code == 403 and r.json()["reason"] == "sin_permiso", r.text
    assert ent.get("aud", c).status_code == 200
    for r in (ent.put("cli", cid("xcli"), b), ent.get("cli", c)):
        assert r.status_code == 404 and r.json()["reason"] == "sin_acceso", r.text
    # un usuario sin acceso al proyecto: 404 sin_acceso, tanto para leer como para escribir
    r = ent.get("ajeno", c)
    assert r.status_code == 404 and r.json()["reason"] == "sin_acceso"
    r = ent.put("ajeno", cid("y"), b)
    assert r.status_code == 404 and r.json()["reason"] == "sin_acceso"
    # el mismo id pedido bajo el proyecto de otro no se filtra
    assert ent.get("ajeno", c, p=OTRO).status_code == 404


def test_get_binario_tiene_cupo_aparte_del_global(srvmod, monkeypatch):
    """El limitador solo actua en produccion: se prueba la seleccion de cupo directamente. Las lecturas /file tienen su
    propio bucket (600 por minuto); el resto de la API sigue en el global (200) y no se mezclan."""
    monkeypatch.setattr(srvmod.config, "_IS_PROD", True)
    srvmod._GLOBAL_ATTEMPTS.clear()
    srvmod._FILE_ATTEMPTS.clear()

    class H(srvmod.SyncHandler):
        def __init__(self, metodo, ruta):
            self.command, self.path, self.headers = metodo, ruta, {"User-Agent": "navegador"}
            self.bloqueado = False

        def _get_client_ip(self):
            return "203.0.113.9"

        def send_response(self, *a, **k):
            self.bloqueado = True

        def send_header(self, *a, **k):
            pass

        def end_headers(self):
            pass

    ruta_file = f"/api/projects/{P}/evidence/{cid('cupo')}/file"
    bloqueadas = sum(H("GET", ruta_file)._anti_scanner() for _ in range(500))
    assert bloqueadas == 0                                              # 500 lecturas binarias: dentro del cupo propio
    assert sum(H("GET", ruta_file)._anti_scanner() for _ in range(200)) > 0   # pasado el cupo de 600 si se corta
    otras = sum(H("GET", f"/api/projects/{P}/evidence/{cid('cupo')}")._anti_scanner() for _ in range(230))
    assert otras == 30                                                  # el resto de la API sigue topada en 200
    srvmod._GLOBAL_ATTEMPTS.clear()
    srvmod._FILE_ATTEMPTS.clear()


def test_los_contadores_de_pedidos_se_ven_en_storage_status(ent):
    sembrar_usuario(ent.db, "sup", "admin", superadmin=True)
    antes = ent.llamar("sup", "GET", "/admin/evidence/storage-status").json()["pedidos_desde_arranque"]
    c = cid("cont")
    ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/{c}", json={"data": uri(png(6, 6, azar=41))})
    ent.llamar("ana", "POST", f"/api/projects/{P}/evidence", json={"images": {}})
    ent.llamar("ana", "GET", f"/api/projects/{P}/evidence/{c}")
    ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/batch", json={"ids": [c]})
    ent.get("ana", c)
    ent.put("ana", c, png(6, 6, azar=41))
    despues = ent.llamar("sup", "GET", "/admin/evidence/storage-status").json()["pedidos_desde_arranque"]
    for k in ("post_json_una", "post_json_masivo", "get_json_una", "get_lote", "get_binario", "put_binario"):
        assert despues.get(k, 0) == antes.get(k, 0) + 1, (k, antes, despues)


def test_put_desde_un_origen_ajeno_se_bloquea_por_csrf(ent):
    b, c = png(11, 11, azar=51), cid("csrf")
    r = ent.put("ana", c, b, Origin="https://sitio-ajeno.example")
    assert r.status_code == 403 and "Origen" in r.json()["error"]
    assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id=?", (c,)) is None
