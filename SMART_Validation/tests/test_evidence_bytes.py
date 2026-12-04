"""
Paso 1.2: el servidor guarda los bytes de la evidencia tal como llegan (no recodifica), valida el tipo REAL por la
firma, y la huella es una sola (sha256 == orig_sha256). Las imagenes ya recodificadas antes de este cambio se conservan
y quedan marcadas (recodificada_antes). server.py real en un proceso aparte, base descartable.
"""
import base64
import hashlib
import json
import shutil
import sqlite3
import struct
import tempfile
import zlib

import pytest
import requests

from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario
from test_hallazgos_servidor import Srv

SECRET = "t" * 40
P = "proj_1900000601_aaaaaa"
SNAP = {"systemInfo": {}, "groups": [], "protocols": [],
        "tests": [{"id": "PLA-001", "finalized": False}], "projectData": {}}


def png(ancho=64, alto=48, nivel=1, azar=0):
    """PNG valido sin Pillow, con compresion floja a proposito (como la del canvas del navegador)."""
    filas = b"".join(b"\x00" + bytes(((x * 3 + y + azar) % 251 for x in range(ancho * 3))) for y in range(alto))

    def trozo(tipo, datos):
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(filas, nivel)) + trozo(b"IEND", b""))


def jpeg(ancho=40, alto=30):
    """Cabecera JPEG minima (SOI + SOF0 + EOI): alcanza para firma y dimensiones; no es una foto decodificable."""
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, alto, ancho, 1) + b"\x01\x11\x00"
    return b"\xff\xd8\xff\xe0\x00\x04JF" + sof + b"\xff\xd9"


def webp_vp8x(ancho=50, alto=20):
    cuerpo = b"VP8X" + struct.pack("<I", 10) + b"\x00\x00\x00\x00" + (ancho - 1).to_bytes(3, "little") + (alto - 1).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", 4 + len(cuerpo)) + b"WEBP" + cuerpo


def uri(b, mime="image/png"):
    return f"data:{mime};base64," + base64.b64encode(b).decode()


def cid(n, p=P):
    return f"{p}_PLA-001_evidence_{n}"


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Ent:
    def __init__(self, tmp=None):
        self.tmp = tmp or tempfile.mkdtemp(prefix="sv_evbytes_")
        self.arrancar()

    def arrancar(self):
        self.srv = Srv(self.tmp, AUTH_SECRET_KEY=SECRET)
        self.db = self.srv.db_path
        if not self.fila("SELECT 1 FROM users WHERE username='ana'"):
            sembrar_usuario(self.db, "ana", "analyst")
            sembrar_usuario(self.db, "adm", "admin")
            sembrar_usuario(self.db, "sup", "admin", superadmin=True)
            sembrar_proyecto(self.db, P, "Proyecto de prueba")
            dar_acceso(self.db, "ana", P)
            dar_acceso(self.db, "adm", P)
            c = self.con()
            c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(SNAP), P))
            c.commit()
            c.close()

    def reiniciar(self):
        self.srv.stop()
        self.arrancar()

    def con(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def fila(self, sql, args=()):
        c = self.con()
        try:
            return c.execute(sql, args).fetchone()
        finally:
            c.close()

    def eventos(self, accion):
        c = self.con()
        try:
            return c.execute("SELECT username, detail FROM audit_events WHERE action=? AND project_id=? ORDER BY id",
                             (accion, P)).fetchall()
        finally:
            c.close()

    def llamar(self, usuario, metodo, ruta, **kw):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, usuario)["smart_token"]}
        h.update(kw.pop("headers", {}))
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=40, **kw)

    def subir(self, usuario, c, datos_uri):
        return self.llamar(usuario, "POST", f"/api/projects/{P}/evidence/{c}", json={"data": datos_uri})


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.srv.stop()
    shutil.rmtree(e.tmp, ignore_errors=True)


def test_los_bytes_se_guardan_tal_como_llegan_y_la_huella_es_una(ent):
    b = png(200, 150, nivel=1)                       # compresion floja: un recodificador la achicaria
    c = cid("exacta")
    r = ent.subir("ana", c, uri(b))
    assert r.status_code == 200 and r.json()["sha256"] == sha(b) and r.json()["size"] == len(b), r.text
    bajada = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence/{c}").json()
    assert base64.b64decode(bajada["data"].split(",", 1)[1]) == b          # byte a byte
    assert bajada["sha256"] == sha(b)
    f = ent.fila("SELECT sha256, orig_sha256, size_bytes, mime, width, height, created_by, updated_by, storage, "
                 "recodificada_antes FROM evidence_images WHERE compound_id=?", (c,))
    assert f["sha256"] == f["orig_sha256"] == sha(b)
    assert f["size_bytes"] == len(b) and f["mime"] == "image/png" and (f["width"], f["height"]) == (200, 150)
    assert f["created_by"] == "ana" and f["updated_by"] is None and f["storage"] == "db" and not f["recodificada_antes"]
    ind = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence?index=1").json()["index"][c]
    assert ind["sha256"] == sha(b) and ind["size"] == len(b) and "orig_sha256" not in ind and "recodificada" not in ind
    assert ind["mime"] == "image/png" and (ind["width"], ind["height"]) == (200, 150)


def test_dos_vias_de_subida_dan_la_misma_huella(ent):
    b = png(30, 30)
    a, m = cid("viaA"), cid("viaB")
    assert ent.subir("ana", a, uri(b)).status_code == 200
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/evidence", json={"images": {m: uri(b)}}).json()["saved"] == 1
    ind = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence?index=1").json()["index"]
    assert ind[a]["sha256"] == ind[m]["sha256"] == sha(b)


def test_jpeg_y_webp_se_aceptan_y_el_tipo_sale_de_la_firma(ent):
    j, w = jpeg(40, 30), webp_vp8x(50, 20)
    cj, cw = cid("jpg"), cid("webp")
    assert ent.subir("ana", cj, uri(j, "image/png")).status_code == 200      # declara PNG pero son bytes JPEG
    assert ent.subir("ana", cw, uri(w, "image/webp")).status_code == 200
    ind = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence?index=1").json()["index"]
    assert ind[cj]["mime"] == "image/jpeg" and (ind[cj]["width"], ind[cj]["height"]) == (40, 30)
    assert ind[cw]["mime"] == "image/webp" and (ind[cw]["width"], ind[cw]["height"]) == (50, 20)
    assert ent.llamar("ana", "GET", f"/api/projects/{P}/evidence/{cj}").json()["data"].startswith("data:image/jpeg;base64,")


@pytest.mark.parametrize("nombre,uri_mala", [
    ("html", uri(b"<html><script>alert(1)</script></html>", "text/html")),
    ("zip_como_png", uri(b"PK\x03\x04" + b"\x00" * 40, "image/png")),
    ("gif", uri(b"GIF89a" + b"\x00" * 40, "image/gif")),
    ("svg", uri(b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml")),
    ("sin_base64", "data:image/png,%89PNG"),
])
def test_tipo_no_admitido_da_415_y_no_guarda_nada(ent, nombre, uri_mala):
    c = cid("malo_" + nombre)
    r = ent.subir("ana", c, uri_mala)
    assert r.status_code == 415 and r.json()["reason"] == "tipo_no_admitido", r.text
    assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id=?", (c,)) is None


def test_subida_masiva_con_un_archivo_malo_no_guarda_ninguno(ent):
    bueno, malo = cid("lote_ok"), cid("lote_mal")
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence",
                   json={"images": {bueno: uri(png(10, 10)), malo: uri(b"MZ\x90\x00" + b"\x00" * 30)}})
    assert r.status_code == 415 and r.json()["ids"] == [malo], r.text
    assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id IN (?,?)", (bueno, malo)) is None


def test_base64_danado_despues_del_encabezado_es_415_y_no_guarda_nada(ent):
    """El encabezado es un PNG valido pero el resto del base64 esta roto (largo imposible): ni 500 ni lote a medias."""
    rota = uri(png(10, 10)).rstrip("=")
    rota = rota[:len(rota) - (len(rota.split(",", 1)[1]) % 4)] + "A"      # largo del base64 = 1 (mod 4)
    assert len(rota.split(",", 1)[1]) % 4 == 1
    sola = cid("rota_sola")
    r = ent.subir("ana", sola, rota)
    assert r.status_code == 415, r.text
    bueno, malo = cid("lote_ok2"), cid("lote_roto")
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence", json={"images": {bueno: uri(png(10, 10)), malo: rota}})
    assert r.status_code == 415 and r.json()["ids"] == [malo], r.text
    assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id IN (?,?,?)", (sola, bueno, malo)) is None


def test_reemplazar_cambia_la_huella_y_deja_el_evento_con_anterior_y_nueva(ent):
    c = cid("reemplazo")
    b1, b2 = png(20, 20, azar=1), png(20, 20, azar=2)
    assert ent.subir("ana", c, uri(b1)).status_code == 200
    antes = len(ent.eventos("evidence_replace"))
    assert ent.subir("adm", c, uri(b2)).status_code == 200
    f = ent.fila("SELECT sha256, orig_sha256, created_by, updated_by, created_at, updated_at FROM evidence_images "
                 "WHERE compound_id=?", (c,))
    assert f["sha256"] == f["orig_sha256"] == sha(b2)
    assert f["created_by"] == "ana" and f["updated_by"] == "adm"            # el alta no se pisa
    ev = ent.eventos("evidence_replace")
    assert len(ev) == antes + 1 and ev[-1]["username"] == "adm"
    assert sha(b1)[:12] in ev[-1]["detail"] and sha(b2)[:12] in ev[-1]["detail"]
    assert sha(b1) not in ev[-1]["detail"]                                  # solo 12 caracteres, no la huella entera


def test_subir_lo_mismo_otra_vez_no_repite_el_evento(ent):
    c = cid("idem")
    b = png(12, 12, azar=7)
    assert ent.subir("ana", c, uri(b)).status_code == 200
    altas, reemp = len(ent.eventos("evidence_upload")), len(ent.eventos("evidence_replace"))
    r = ent.subir("ana", c, uri(b))
    assert r.status_code == 200 and r.json()["sha256"] == sha(b)
    assert (len(ent.eventos("evidence_upload")), len(ent.eventos("evidence_replace"))) == (altas, reemp)


def test_el_tope_por_proyecto_cuenta_los_bytes_reales(ent):
    """size_bytes es el tamaño real: un PNG de ~N bytes suma N (no N*4/3 del texto) y el tope sigue valiendo."""
    c = cid("tope")
    b = png(300, 200)
    assert ent.subir("ana", c, uri(b)).status_code == 200
    assert ent.fila("SELECT size_bytes FROM evidence_images WHERE compound_id=?", (c,))["size_bytes"] == len(b)
    relleno = cid("relleno")
    con = ent.con()
    # mismo calculo que el servidor: size_bytes, o el largo del texto si es 0/NULL
    uso = con.execute("SELECT COALESCE(SUM(COALESCE(NULLIF(size_bytes, 0), LENGTH(data), 0)), 0) AS n "
                      "FROM evidence_images WHERE project_id=?", (P,)).fetchone()["n"]
    con.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
                "VALUES (?,?,?,?,?,?)", (relleno, P, uri(png(8, 8)), 500 * 1024 * 1024 - uso - 100, 1.0, "r"))
    con.commit()
    con.close()
    try:
        r = ent.subir("ana", cid("sobra"), uri(b))
        assert r.status_code == 413 and r.json()["reason"] == "tope_proyecto", r.text
        assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id=?", (cid("sobra"),)) is None
        r = ent.subir("ana", c, uri(b))
        assert r.status_code == 200, (r.text, uso, len(b))            # reemplazar por lo mismo no suma
    finally:
        con = ent.con()
        con.execute("DELETE FROM evidence_images WHERE compound_id=?", (relleno,))
        con.commit()
        con.close()


def test_optimizar_esta_retirado(ent):
    r = ent.llamar("adm", "POST", "/admin/evidence/optimize", json={"projectId": P})
    assert r.status_code == 410 and r.json()["reason"] == "retirado"


def test_filas_recodificadas_antes_se_conservan_y_se_marcan(ent):
    """Una fila con sha256 != orig_sha256 (la recodifico el servidor): al arrancar queda marcada, no se reescribe
    nada, el indice la sigue entregando con ambas huellas y storage-status las cuenta. Reiniciar de nuevo no cambia."""
    vieja, normal, sinhuella = cid("recod"), cid("normal"), cid("sinh")
    contenido = uri(b"RIFF\x04\x00\x00\x00WEBPlo-que-guardo-el-servidor")
    con = ent.con()
    con.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, orig_sha256) "
                "VALUES (?,?,?,?,?,?,?)", (vieja, P, contenido, len(contenido), 1.0, "a" * 64, "b" * 64))
    con.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256, orig_sha256) "
                "VALUES (?,?,?,?,?,?,?)", (normal, P, uri(png(5, 5)), 10, 1.0, "c" * 64, "c" * 64))
    con.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at) VALUES (?,?,?,?,?)",
                (sinhuella, P, uri(png(5, 5, azar=3)), 10, 1.0))
    con.commit()
    con.close()
    for _ in range(2):                                   # dos arranques seguidos: la marca es idempotente
        ent.reiniciar()
        f = ent.fila("SELECT data, sha256, orig_sha256, recodificada_antes FROM evidence_images WHERE compound_id=?", (vieja,))
        assert f["recodificada_antes"] == 1 and f["data"] == contenido and (f["sha256"], f["orig_sha256"]) == ("a" * 64, "b" * 64)
        assert ent.fila("SELECT recodificada_antes FROM evidence_images WHERE compound_id=?", (normal,))["recodificada_antes"] == 0
        assert ent.fila("SELECT recodificada_antes FROM evidence_images WHERE compound_id=?", (sinhuella,))["recodificada_antes"] == 0
    ind = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence?index=1").json()["index"]
    assert ind[vieja]["sha256"] == "a" * 64 and ind[vieja]["orig_sha256"] == "b" * 64 and ind[vieja]["recodificada"] is True
    assert "recodificada" not in ind[normal] and ind[normal]["sha256"] == "c" * 64
    est = ent.llamar("sup", "GET", "/admin/evidence/storage-status").json()
    marcadas = {r["compound_id"] for r in ent.con().execute(
        "SELECT compound_id FROM evidence_images WHERE recodificada_antes=1")}
    assert vieja in marcadas and normal not in marcadas and sinhuella not in marcadas
    assert est["recodificadas_antes"]["cantidad"] == len(marcadas)
    # Reemplazarla con una imagen nueva la saca de la marca (ya no es una recodificada)
    assert ent.subir("ana", vieja, uri(png(9, 9))).status_code == 200
    assert ent.fila("SELECT recodificada_antes FROM evidence_images WHERE compound_id=?", (vieja,))["recodificada_antes"] == 0
    ev = ent.eventos("evidence_replace")[-1]["detail"]
    assert "a" * 12 in ev                                  # la huella de lo que habia queda en el historial


def test_captura_desde_el_celular_sigue_igual(ent):
    """Recorrido de la captura movil (paso 1.13): la PC crea la sesion, el celular (sin cookie, con el token) sube una
    foto que queda guardada como evidencia pendiente, la PC la levanta con su sesion y la incorpora."""
    r = ent.llamar("ana", "POST", "/sync/session", json={"session_data": {"k": 1, "tests": [{"id": "PLA-001"}]}, "project_id": P})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    base = ent.srv.base
    b = png(16, 16, azar=5)
    foto = uri(b)
    r = requests.post(f"{base}/sync/photo", json={"token": token, "image": foto, "testId": "PLA-001", "step": 1}, timeout=20)
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["sha256"] == sha(b), r.text
    # el token ya no sirve para leer fotos; la PC las pide con su sesion
    assert requests.get(f"{base}/sync/photos/{token}?since=0", timeout=20).json()["photos"] == []
    lista = ent.llamar("ana", "GET", f"/api/projects/{P}/mobile-photos").json()["photos"]
    assert len(lista) == 1
    bajada = ent.llamar("ana", "GET", f"/api/projects/{P}/evidence/{lista[0]['compound_id']}").json()
    assert bajada["data"] == foto and bajada["sha256"] == sha(b)
    assert ent.llamar("ana", "POST", f"/api/projects/{P}/mobile-photos/{lista[0]['id']}/incorporate", json={}).status_code == 200
    assert requests.delete(f"{base}/sync/session/{token}", timeout=20).status_code in (200, 404)
