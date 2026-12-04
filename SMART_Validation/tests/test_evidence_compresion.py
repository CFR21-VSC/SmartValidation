"""
Compresion unica, sin perdida, en el servidor (decision 6 del dueño, paso 1.6/compresion).
El navegador sube la captura tal cual y manda la huella de lo que envia; el servidor verifica esa huella, valida el tipo
real y comprime UNA vez sin perdida (WebP sin perdida de esfuerzo maximo), conservando el original si lo comprimido no
es mas chico o si los pixeles no dan identicos. Responde las dos huellas: sha256_recibido (la del cliente) y sha256 (la
de lo guardado, canonica). Necesita Pillow: sin Pillow las pruebas se saltan (se cubren en la imagen Docker).
"""
import io
import json
import shutil
import sqlite3
import tempfile
import threading
import time

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw  # noqa: E402

import evidence_store  # noqa: E402
import image_opt  # noqa: E402
from _permisos_helper import cookie_para, dar_acceso, sembrar_proyecto, sembrar_usuario  # noqa: E402
from test_evidence_bytes import SECRET, jpeg, sha  # noqa: E402
from test_hallazgos_servidor import Srv  # noqa: E402
import requests  # noqa: E402


# ── imagenes de prueba (ficticias) ───────────────────────────────────────────────────────────

def captura(ancho=1280, alto=720, modo="RGB"):
    """Algo parecido a una captura de pantalla: fondo plano, barra, filas de tabla y texto."""
    im = Image.new("RGB", (ancho, alto), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, ancho, 48), fill=(11, 35, 65))
    d.text((16, 16), "Planilla de estabilidad PLA-001", fill=(255, 255, 255))
    for i in range(0, (alto - 80) // 28):
        y = 64 + i * 28
        d.rectangle((16, y, ancho - 16, y + 24), outline=(200, 200, 200), fill=(245, 247, 250) if i % 2 else (255, 255, 255))
        d.text((24, y + 6), f"Fila {i:03d}  Usuario de prueba  Resultado conforme", fill=(30, 30, 30))
    return im.convert(modo) if modo != "RGB" else im


def a_bytes(im, formato="PNG", **kw):
    b = io.BytesIO()
    im.save(b, formato, **kw)
    return b.getvalue()


def png_captura(**kw):
    return a_bytes(captura(**kw), "PNG", compress_level=1)      # compresion floja, como la del canvas del navegador


def pixeles(raw):
    im = Image.open(io.BytesIO(raw))
    im.load()
    return im.size, im.convert("RGBA").tobytes()


def foto_con_ruido(ancho=640, alto=480):
    import random
    rnd = random.Random(7)
    im = Image.frombytes("RGB", (ancho, alto), bytes(rnd.getrandbits(8) for _ in range(ancho * alto * 3)))
    return a_bytes(im, "PNG", compress_level=1)


# ── image_opt.comprimir_sin_perdida ──────────────────────────────────────────────────────────

def test_una_captura_se_comprime_a_webp_con_los_mismos_pixeles():
    raw = png_captura()
    r = image_opt.comprimir_sin_perdida(raw)
    assert r["comprimida"] is True and r["mime"] == "image/webp"
    assert r["bytes"][:4] == b"RIFF" and r["bytes"][8:12] == b"WEBP"
    assert len(r["bytes"]) < len(raw) * 0.5
    assert pixeles(r["bytes"]) == pixeles(raw)
    assert r["recibido_bytes"] == len(raw) and r["ms"] >= 0


@pytest.mark.parametrize("modo", ["RGB", "RGBA", "P", "L", "LA"])
def test_los_modos_de_color_comunes_dan_pixeles_identicos(modo):
    im = captura(400, 300)
    if modo == "RGBA":
        im = im.convert("RGBA")
        im.putpixel((5, 5), (10, 20, 30, 0))
        im.putpixel((6, 5), (10, 20, 30, 128))
    elif modo == "P":
        im = im.quantize(32)
    elif modo == "L":
        im = im.convert("L")
    elif modo == "LA":
        im = im.convert("LA")
    raw = a_bytes(im, "PNG", compress_level=1)
    r = image_opt.comprimir_sin_perdida(raw)
    if r["comprimida"]:
        assert pixeles(r["bytes"]) == pixeles(raw), modo
    else:
        assert r["bytes"] == raw                                   # si no se pudo, el original intacto


def test_png_con_transparencia_en_rgb_conserva_los_pixeles_vistos():
    im = captura(300, 200)
    raw = a_bytes(im, "PNG", compress_level=1, transparency=(255, 255, 255))     # tRNS: el blanco es transparente
    r = image_opt.comprimir_sin_perdida(raw)
    assert r["comprimida"] is False or pixeles(r["bytes"]) == pixeles(raw)


def test_jpeg_y_webp_y_lo_chico_se_guardan_tal_cual():
    j = a_bytes(captura(), "JPEG", quality=90)
    w = a_bytes(captura(), "WEBP", lossless=True)
    chico = a_bytes(Image.new("RGB", (8, 8), (1, 2, 3)), "PNG")
    for raw in (j, w, chico, jpeg()):
        r = image_opt.comprimir_sin_perdida(raw)
        assert r["comprimida"] is False and r["bytes"] == raw and r["mime"] == evidence_store.tipo_por_firma(raw)


def test_si_comprimido_no_es_mas_chico_se_conserva_el_original():
    raw = foto_con_ruido()
    r = image_opt.comprimir_sin_perdida(raw)
    assert r["bytes"] == raw or len(r["bytes"]) < len(raw) * 0.97
    assert r["bytes"] == raw or pixeles(r["bytes"]) == pixeles(raw)


def test_si_la_verificacion_pixel_a_pixel_falla_se_conserva_el_original(monkeypatch):
    raw = png_captura()
    monkeypatch.setattr(image_opt, "_mismos_pixeles", lambda a, b: False)
    r = image_opt.comprimir_sin_perdida(raw)
    assert r["comprimida"] is False and r["bytes"] == raw and r["motivo"] == "verificacion"


def test_limite_de_pixeles_guarda_tal_cual(monkeypatch):
    raw = png_captura(ancho=400, alto=300)
    monkeypatch.setattr(image_opt, "MAX_PIXELES", 1000)
    r = image_opt.comprimir_sin_perdida(raw)
    assert r["comprimida"] is False and r["bytes"] == raw and r["motivo"] == "demasiados_pixeles"


def test_imagen_rota_o_truncada_se_guarda_tal_cual():
    raw = png_captura()[:3000]
    r = image_opt.comprimir_sin_perdida(raw)
    assert r["comprimida"] is False and r["bytes"] == raw


def test_limite_de_tiempo_guarda_tal_cual_y_libera_la_puerta(monkeypatch):
    raw = png_captura()
    monkeypatch.setattr(image_opt, "LIMITE_SEGUNDOS", 0.2)
    original = image_opt._comprimir

    def lenta(*a, **k):
        time.sleep(1.0)
        return original(*a, **k)
    monkeypatch.setattr(image_opt, "_comprimir", lenta)
    t0 = time.time()
    r = image_opt.comprimir_sin_perdida(raw)
    assert time.time() - t0 < 0.9 and r["comprimida"] is False and r["bytes"] == raw and r["motivo"] == "tiempo"
    time.sleep(1.3)                                                # la tarea lenta termina y suelta la puerta
    monkeypatch.setattr(image_opt, "_comprimir", original)
    monkeypatch.setattr(image_opt, "LIMITE_SEGUNDOS", 20.0)
    assert image_opt.comprimir_sin_perdida(raw)["comprimida"] is True


def test_si_hay_demasiadas_comprimiendo_a_la_vez_se_guarda_tal_cual(monkeypatch):
    raw = png_captura()
    puerta = image_opt._PUERTA
    tomadas = 0
    while puerta.acquire(blocking=False):
        tomadas += 1
    try:
        monkeypatch.setattr(image_opt, "ESPERA_PUERTA", 0.05)
        r = image_opt.comprimir_sin_perdida(raw)
        assert r["comprimida"] is False and r["bytes"] == raw and r["motivo"] == "ocupado"
    finally:
        for _ in range(tomadas):
            puerta.release()


def test_sin_pillow_se_guarda_tal_cual_y_avisa_una_sola_vez(monkeypatch, capsys):
    raw = png_captura()
    monkeypatch.setattr(image_opt, "_PIL", False)
    monkeypatch.setattr(image_opt, "_aviso_sin_pillow_dado", False)
    for _ in range(3):
        r = image_opt.comprimir_sin_perdida(raw)
        assert r["comprimida"] is False and r["bytes"] == raw and r["motivo"] == "sin_pillow"
    assert capsys.readouterr().out.count("Pillow") == 1


def test_interruptor_de_compresion_apagado(monkeypatch):
    raw = png_captura()
    monkeypatch.setenv("EVIDENCE_COMPRESS", "0")
    r = image_opt.comprimir_sin_perdida(raw)
    assert r["comprimida"] is False and r["bytes"] == raw and r["motivo"] == "apagada"


# ── por el servidor real ─────────────────────────────────────────────────────────────────────

P = "proj_1900000801_aaaaaa"
SNAP = {"systemInfo": {}, "groups": [], "protocols": [],
        "tests": [{"id": "PLA-001", "finalized": False}], "projectData": {}}


class Ent:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sv_evcomp_")
        self.srv = Srv(self.tmp, AUTH_SECRET_KEY=SECRET, EVIDENCE_COMPRESS="1")
        self.db = self.srv.db_path
        sembrar_usuario(self.db, "ana", "analyst")
        sembrar_proyecto(self.db, P, "Proyecto de prueba")
        dar_acceso(self.db, "ana", P)
        c = sqlite3.connect(self.db)
        c.execute("UPDATE projects SET snapshot_json=? WHERE id=?", (json.dumps(SNAP), P))
        c.commit()
        c.close()

    def fila(self, sql, args=()):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            return c.execute(sql, args).fetchone()
        finally:
            c.close()

    def n_eventos(self, accion):
        return self.fila("SELECT COUNT(*) AS n FROM audit_events WHERE action=? AND project_id=?", (accion, P))["n"]

    def llamar(self, metodo, ruta, **kw):
        h = {"Cookie": "smart_token=" + cookie_para(self.db, SECRET, "ana")["smart_token"]}
        h.update(kw.pop("headers", {}))
        return requests.request(metodo, self.srv.base + ruta, headers=h, allow_redirects=False, timeout=60, **kw)

    def put(self, c, cuerpo, huella="auto"):
        h = {"X-Content-SHA256": sha(cuerpo) if huella == "auto" else huella}
        return self.llamar("PUT", f"/api/projects/{P}/evidence/{c}/file", data=cuerpo, headers=h)

    def get(self, c, query=""):
        return self.llamar("GET", f"/api/projects/{P}/evidence/{c}/file{query}")


def cid(n):
    return f"{P}_PLA-001_evidence_{n}"


@pytest.fixture(scope="module")
def ent():
    e = Ent()
    yield e
    e.srv.stop()
    shutil.rmtree(e.tmp, ignore_errors=True)


def test_put_de_una_captura_guarda_la_comprimida_y_devuelve_las_dos_huellas(ent):
    raw, c = png_captura(), cid("a1")
    r = ent.put(c, raw)
    j = r.json()
    assert r.status_code == 201 and j["ok"], r.text
    assert j["sha256_recibido"] == sha(raw) and j["sha256"] != sha(raw)
    g = ent.get(c)
    assert g.status_code == 200 and sha(g.content) == j["sha256"] and g.headers["Content-Type"] == "image/webp"
    assert g.headers["X-Content-SHA256"] == j["sha256"] and g.headers["ETag"] == f'"{j["sha256"]}"'
    assert j["size"] == len(g.content) < len(raw) * 0.5
    assert pixeles(g.content) == pixeles(raw)
    f = ent.fila("SELECT sha256, orig_sha256, mime, size_bytes, width, height, recodificada_antes FROM evidence_images "
                 "WHERE compound_id=?", (c,))
    assert (f["sha256"], f["orig_sha256"], f["mime"], f["size_bytes"], f["width"], f["height"]) == \
        (j["sha256"], sha(raw), "image/webp", len(g.content), 1280, 720)
    assert f["recodificada_antes"] != 1                    # no es una de las que recodifico el servidor viejo
    ind = ent.llamar("GET", f"/api/projects/{P}/evidence?index=1").json()["index"][c]
    assert ind["sha256"] == j["sha256"] and ind["orig_sha256"] == sha(raw) and ind["size"] == len(g.content)
    assert "recodificada" not in ind and ind["mime"] == "image/webp"


def test_reenvio_identico_es_idempotente_sin_recomprimir_ni_duplicar(ent, monkeypatch):
    raw, c = png_captura(ancho=900, alto=500), cid("idem")
    r1 = ent.put(c, raw).json()
    antes = ent.fila("SELECT updated_at, sha256 FROM evidence_images WHERE compound_id=?", (c,))
    altas, reemp = ent.n_eventos("evidence_upload"), ent.n_eventos("evidence_replace")
    r2 = ent.put(c, raw)
    assert r2.status_code == 200 and r2.json()["sha256"] == r1["sha256"] and r2.json()["sha256_recibido"] == sha(raw)
    assert r2.json()["size"] == r1["size"]
    despues = ent.fila("SELECT updated_at, sha256 FROM evidence_images WHERE compound_id=?", (c,))
    assert tuple(despues) == tuple(antes)
    assert (ent.n_eventos("evidence_upload"), ent.n_eventos("evidence_replace")) == (altas, reemp)
    assert ent.fila("SELECT COUNT(*) AS n FROM evidence_images WHERE compound_id=?", (c,))["n"] == 1


def test_huella_que_no_coincide_con_lo_recibido_da_422_y_no_guarda(ent):
    raw, c = png_captura(ancho=500, alto=300), cid("mala")
    r = ent.put(c, raw, huella=sha(raw + b"x"))
    assert r.status_code == 422 and r.json()["reason"] == "huella_no_coincide"
    assert ent.fila("SELECT 1 FROM evidence_images WHERE compound_id=?", (c,)) is None


def test_reemplazo_con_otra_captura_cambia_ambas_huellas_y_deja_evento(ent):
    c = cid("rep")
    a, b = png_captura(ancho=700, alto=400), png_captura(ancho=701, alto=400)
    ja = ent.put(c, a).json()
    reemp = ent.n_eventos("evidence_replace")
    jb = ent.put(c, b)
    assert jb.status_code == 200 and jb.json()["sha256_recibido"] == sha(b) and jb.json()["sha256"] != ja["sha256"]
    assert ent.n_eventos("evidence_replace") == reemp + 1
    g = ent.get(c)
    assert sha(g.content) == jb.json()["sha256"] and pixeles(g.content) == pixeles(b)


def test_el_jpeg_se_guarda_tal_cual(ent):
    j, c = a_bytes(captura(500, 300), "JPEG", quality=85), cid("jpg")
    r = ent.put(c, j).json()
    assert r["sha256"] == r["sha256_recibido"] == sha(j) and ent.get(c).content == j


def test_la_ruta_json_tambien_comprime_y_devuelve_las_dos_huellas(ent):
    import base64
    raw, c = png_captura(ancho=600, alto=350), cid("json")
    uri = "data:image/png;base64," + base64.b64encode(raw).decode()
    r = ent.llamar("POST", f"/api/projects/{P}/evidence/{c}", json={"data": uri})
    j = r.json()
    assert r.status_code == 200 and j["sha256_recibido"] == sha(raw) and j["sha256"] != sha(raw)
    assert sha(ent.get(c).content) == j["sha256"]


def test_el_reinicio_no_marca_como_recodificadas_las_comprimidas(ent):
    raw, c = png_captura(ancho=640, alto=360), cid("reinicio")
    ent.put(c, raw)
    ent.srv.stop()
    ent.srv = Srv(ent.tmp, AUTH_SECRET_KEY=SECRET, EVIDENCE_COMPRESS="1")
    assert ent.fila("SELECT recodificada_antes FROM evidence_images WHERE compound_id=?", (c,))["recodificada_antes"] != 1
    ind = ent.llamar("GET", f"/api/projects/{P}/evidence?index=1").json()["index"][c]
    assert "recodificada" not in ind and ind["orig_sha256"] == sha(raw)


def test_compresion_apagada_guarda_tal_cual(ent):
    e2 = Ent.__new__(Ent)
    tmp = tempfile.mkdtemp(prefix="sv_evcomp_off_")
    try:
        e2.tmp, e2.srv = tmp, Srv(tmp, AUTH_SECRET_KEY=SECRET, EVIDENCE_COMPRESS="0")
        e2.db = e2.srv.db_path
        sembrar_usuario(e2.db, "ana", "analyst")
        sembrar_proyecto(e2.db, P, "Proyecto de prueba")
        dar_acceso(e2.db, "ana", P)
        raw, c = png_captura(), cid("off")
        j = e2.put(c, raw).json()
        assert j["sha256"] == j["sha256_recibido"] == sha(raw)
    finally:
        e2.srv.stop()
        shutil.rmtree(tmp, ignore_errors=True)
